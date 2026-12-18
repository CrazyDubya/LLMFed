"""Backstage incidents: a fight, a missed show, a pranked rookie, someone refusing to work with someone.

Now and then, more often when the locker room is unhappy, something goes wrong
backstage at a promotion a person runs. It waits for the promoter, who handles
it one of four ways:

* ``fine``: a week's pay (at least $500) goes back to the promotion. The one at
  fault is sore about it; whoever they wronged feels looked after.
* ``suspend``: one to four weeks off with no bookings. Harder on the one at
  fault, and the locker room sees it was taken seriously.
* ``talk``: a quiet word. Nobody loses anything, and nobody feels much better.
* ``storyline``: turn it into a feud on TV (fights, pranks and refusals, which
  involve two people). Both get airtime out of it and the bad blood heats up.

Leave it a week and it is ``ignored``: the one at fault learns they can get
away with it, whoever they wronged feels let down, and the rest of the roster
notices. While a refusal is open, the two can't be booked together.

Only promotions a person runs have incidents, and only wrestlers the AI plays
cause them or are part of them. Worlds can turn them off with
``world_config["backstage_incidents"] = False``. Seeded worlds roll them the
same way every replay.
"""

from __future__ import annotations

import inspect

import random
from datetime import date, timedelta
from typing import Callable, Dict, List, Optional, Sequence, Tuple


from game_service import rng
from models.game_models import (
    BackstageIncidentDB, ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, WorldDB,
    WrestlerRelationshipDB,
)
from models.ids import stable_key
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

SETTING = "backstage_incidents"
KINDS = ("fight", "no_show", "prank", "refusal")
RESPONSES = ("fine", "suspend", "talk", "storyline")
TWO_PERSON = ("fight", "prank", "refusal")
LABELS = {"fight": "Fight", "no_show": "Missed show", "prank": "Prank", "refusal": "Refusal"}
RESPONSE_LABELS = {"fine": "Fine", "suspend": "Suspend", "talk": "Talk to them", "storyline": "Make it a storyline"}

BASE_CHANCE = 0.035  # a day, per promotion, with a happy roster
MAX_CHANCE = 0.09  # a day, with a miserable one
MAX_OPEN = 2  # open incidents at one promotion
IGNORED_AFTER_DAYS = 7
MIN_FINE = 500.0
SUSPEND_WEEKS = (1, 4)
ROOKIE_YEARS = 2

# Morale changes: (at fault, the other one, the rest of the roster)
ON_OCCUR = {"fight": (-3, -3, 0), "no_show": (0, 0, 0), "prank": (0, -5, 0), "refusal": (-2, -2, 0)}
ON_RESPONSE = {
    "fine": (-6, 3, 1),
    "suspend": (-10, 4, 2),
    "talk": (2, 1, 0),
    "storyline": (3, 3, 0),
}
ON_IGNORED = (2, -3, -1)
FIGHT_TRUST_HIT = 15
STORYLINE_HEAT = 15

TEMPLATES = {
    "fight": [
        "{a} and {b} got into a fight in catering and had to be pulled apart.",
        "{a} shoved {b} into a wall in the hallway after a row over spots. Punches followed.",
        "Agents broke up {a} and {b} in the parking lot after the show.",
    ],
    "no_show": [
        "{a} missed the last loop of house shows and didn't call anyone.",
        "{a} no-showed a town and told nobody why.",
        "{a} missed the flight and the show, and only answered the phone the next morning.",
    ],
    "prank": [
        "{a} cut up {b}'s gear an hour before the show. {b} is a rookie and didn't find it funny.",
        "{a} filled {b}'s boots with shaving cream again. The rookie is fed up.",
        "{a} left {b} stranded at the venue as a rib. {b} had to find their own way to the hotel.",
    ],
    "refusal": [
        "{a} says they won't work with {b} anymore. They won't say why.",
        "{a} told the agents they won't get in the ring with {b} until something is done about it.",
        "{a} refuses to be booked with {b}, saying {b} works stiff and doesn't care who gets hurt.",
    ],
}


class IncidentError(ValueError):
    pass


# -- setting and lookups --------------------------------------------------------------------

def enabled(world: Optional[WorldDB]) -> bool:
    return world is not None and (world.world_config or {}).get(SETTING, True) is not False


def _after(game_date: str, days: int) -> str:
    return (date.fromisoformat(game_date) + timedelta(days=days)).isoformat()


async def _run_by_a_person(db: AsyncSession, world_id: str) -> List[GameFederationDB]:
    return list((await db.scalars(select(GameFederationDB).join(PlayerDB, PlayerDB.federation_id == GameFederationDB.id).where(GameFederationDB.world_id == world_id, GameFederationDB.is_npc.is_(False), PlayerDB.world_id == world_id, PlayerDB.player_type == "promoter", PlayerDB.is_active.is_(True)).distinct().order_by(GameFederationDB.id))).all())


async def _roster(db: AsyncSession, federation_id: str) -> List[GameWrestlerDB]:
    """The AI-played wrestlers on the promotion's own roster, fit to be part of something."""
    return list((await db.scalars(select(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).where(ContractDB.federation_id == federation_id, ContractDB.status == "active", ContractDB.loan_deal_id.is_(None), GameWrestlerDB.is_active.is_(True), GameWrestlerDB.is_npc.isnot(False), GameWrestlerDB.is_injured.isnot(True)).distinct().order_by(GameWrestlerDB.id))).all())


async def open_incidents(db: AsyncSession, federation_id: str) -> List[BackstageIncidentDB]:
    return list((await db.scalars(select(BackstageIncidentDB).where(BackstageIncidentDB.federation_id == federation_id, BackstageIncidentDB.status == "open").order_by(BackstageIncidentDB.occurred_on, BackstageIncidentDB.id))).all())


async def _relationship(db: AsyncSession, world_id: str, a: str, b: str) -> Optional[WrestlerRelationshipDB]:
    first, second = sorted((a, b))
    return (await db.scalars(select(WrestlerRelationshipDB).filter_by(world_id=world_id, wrestler1_id=first, wrestler2_id=second))).first()


async def _relationship_or_new(db: AsyncSession, world_id: str, a: str, b: str) -> WrestlerRelationshipDB:
    row = await _relationship(db, world_id, a, b)
    if row is None:
        first, second = sorted((a, b))
        row = WrestlerRelationshipDB(world_id=world_id, wrestler1_id=first, wrestler2_id=second,
                                     matches_together=0, total_rating=0.0, chemistry_score=0.0,
                                     rivalry_heat=0, trust_level=50)
        db.add(row)
        await db.flush()
    return row


def _morale(wrestler: Optional[GameWrestlerDB], change: int) -> None:
    if wrestler is not None and change:
        wrestler.morale = max(0, min(100, (wrestler.morale if wrestler.morale is not None else 75) + change))


async def _spread(db: AsyncSession, incident: BackstageIncidentDB, changes: Tuple[int, int, int]) -> None:
    at_fault, other, rest = changes
    _morale(await db.get(GameWrestlerDB, incident.wrestler_id), at_fault)
    if incident.other_id:
        _morale(await db.get(GameWrestlerDB, incident.other_id), other)
    if rest:
        involved = {incident.wrestler_id, incident.other_id}
        for wrestler in await _roster(db, incident.federation_id):
            if wrestler.id not in involved:
                _morale(wrestler, rest)


# -- making incidents happen ---------------------------------------------------------------

def daily_chance(roster: Sequence[GameWrestlerDB]) -> float:
    """More likely the unhappier the locker room."""
    if not roster:
        return 0.0
    morale = sum((w.morale if w.morale is not None else 75) for w in roster) / len(roster)
    scale = max(0.0, min(1.0, (75 - morale) / 50))
    return BASE_CHANCE + (MAX_CHANCE - BASE_CHANCE) * scale


def _weight(wrestler: GameWrestlerDB) -> float:
    morale = wrestler.morale if wrestler.morale is not None else 75
    return 1.0 + max(0, 70 - morale) / 10


def _pick(roster: List[GameWrestlerDB], weights: Optional[List[float]] = None) -> GameWrestlerDB:
    return random.choices(roster, weights=weights or [_weight(w) for w in roster])[0]


async def _bad_blood(db: AsyncSession, world_id: str, a: GameWrestlerDB, others: List[GameWrestlerDB]) -> GameWrestlerDB:
    """Someone they don't get on with, more likely the less they trust them."""
    weights = []
    for other in others:
        rel = await _relationship(db, world_id, a.id, other.id)
        trust = rel.trust_level if rel is not None and rel.trust_level is not None else 50
        weights.append(1.0 + max(0, 60 - trust) / 5 + (5 if rel is not None and rel.real_relationship == "enemies"
                                                       else 0))
    return _pick(others, weights)


def _rookies(roster: List[GameWrestlerDB]) -> List[GameWrestlerDB]:
    return [w for w in roster if (w.experience_years or 0) <= ROOKIE_YEARS or w.career_phase == "rookie"]


async def _involved(db: AsyncSession, federation_id: str) -> set:
    """Everyone already part of an open incident at this promotion."""
    ids = set()
    for row in await open_incidents(db, federation_id):
        ids.update({row.wrestler_id, row.other_id} - {None})
    return ids


async def roll(db: AsyncSession, world: WorldDB, fed: GameFederationDB, game_date: str) -> Optional[BackstageIncidentDB]:
    """Maybe something happens at this promotion today."""
    if len(await open_incidents(db, fed.id)) >= MAX_OPEN:
        return None
    with rng.seeded(rng.world_seed(world), f"incident:{stable_key(fed.id)}:{game_date}", world.id):
        roster = [w for w in await _roster(db, fed.id) if w.id not in await _involved(db, fed.id)]
        if len(roster) < 2 or random.random() >= daily_chance(roster):
            return None
        kind = random.choice(KINDS)
        rookies = _rookies(roster)
        if kind == "prank" and not [w for w in roster if w not in rookies]:
            kind = "fight"
        if kind == "prank" and not rookies:
            kind = "refusal"
        if kind == "prank":
            veterans = [w for w in roster if w not in rookies]
            a = _pick(veterans)
            b = _pick(rookies, [1.0] * len(rookies))
        elif kind == "no_show":
            a, b = _pick(roster), None
        else:
            a = _pick(roster)
            b = await _bad_blood(db, world.id, a, [w for w in roster if w.id != a.id])
        summary = random.choice(TEMPLATES[kind]).format(a=a.name, b=b.name if b else "")
        incident = BackstageIncidentDB(
            world_id=world.id, federation_id=fed.id, kind=kind, wrestler_id=a.id,
            other_id=b.id if b else None, occurred_on=game_date, summary=summary, status="open",
        )
        db.add(incident)
        await db.flush()
    await _spread(db, incident, ON_OCCUR[kind])
    if kind in ("fight", "refusal") and b is not None:
        rel = await _relationship_or_new(db, world.id, a.id, b.id)
        rel.trust_level = max(0, (rel.trust_level if rel.trust_level is not None else 50) - FIGHT_TRUST_HIT)
        if kind == "fight":
            rel.real_relationship = "enemies"
    return incident


async def _close_stale(db: AsyncSession, world: WorldDB, game_date: str) -> List[BackstageIncidentDB]:
    """Void incidents whose people left; mark week-old ones ignored."""
    closed = []
    cutoff = _after(game_date, -IGNORED_AFTER_DAYS)
    rows = list((await db.scalars(select(BackstageIncidentDB).where(BackstageIncidentDB.world_id == world.id, BackstageIncidentDB.status == "open").order_by(BackstageIncidentDB.id))).all())
    for row in rows:
        on_roster = {w.id for w in await db.scalars(select(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).where(ContractDB.federation_id == row.federation_id, ContractDB.status == "active", GameWrestlerDB.is_active.is_(True)))}
        if row.wrestler_id not in on_roster or (row.other_id and row.other_id not in on_roster):
            row.status, row.handled_on, row.outcome = "void", game_date, "Dropped: someone involved left."
            closed.append(row)
        elif row.occurred_on <= cutoff:
            row.status, row.handled_on = "ignored", game_date
            row.outcome = "Nothing was done. The locker room noticed."
            await _spread(db, row, ON_IGNORED)
            closed.append(row)
    return closed


async def _emit_private(private_event: Callable, *args, **kwargs) -> None:
    res = await _emit_private(private_event, *args, **kwargs)
    if inspect.isawaitable(res):
        await res


async def tick(db: AsyncSession, world: WorldDB, game_date: str, private_event: Callable) -> List[BackstageIncidentDB]:
    """The day's backstage trouble: close what went stale, then maybe something new at each promotion."""
    for row in await _close_stale(db, world, game_date):
        if row.status == "ignored":
            await _emit_private(private_event, f"[LOCKER ROOM] A week went by with nothing done about it: {row.summary}",
                          federation_ids=[row.federation_id])
    if not enabled(world):
        return []
    new = []
    for fed in await _run_by_a_person(db, world.id):
        incident = await roll(db, world, fed, game_date)
        if incident is not None:
            new.append(incident)
            await _emit_private(private_event, f"[LOCKER ROOM] {incident.summary} It's yours to handle.",
                          federation_ids=[fed.id])
    return new


# -- the promoter's call -------------------------------------------------------------------

async def fine_for(db: AsyncSession, incident: BackstageIncidentDB) -> float:
    contract = (await db.scalars(select(ContractDB).where(ContractDB.wrestler_id == incident.wrestler_id, ContractDB.federation_id == incident.federation_id, ContractDB.status == "active"))).first()
    return max(MIN_FINE, round(contract.salary_weekly or 0)) if contract is not None else MIN_FINE


def allowed(incident: BackstageIncidentDB) -> List[str]:
    return [r for r in RESPONSES if r != "storyline" or (incident.kind in TWO_PERSON and incident.other_id)]


async def _storyline(db: AsyncSession, incident: BackstageIncidentDB, a: GameWrestlerDB, b: GameWrestlerDB,
               game_date: str) -> str:
    from game_service import storyline_service
    world = await db.get(WorldDB, incident.world_id)
    with rng.seeded(rng.world_seed(world), f"incident-story:{stable_key(incident.id)}", world.id):
        story = await storyline_service.create_storyline(
            db, incident.world_id, incident.federation_id, [a.id, b.id], "feud",
            name=f"{a.name} vs. {b.name}: Bad Blood",
            description=f"It started backstage. {incident.summary} Now it's on TV.",
            game_date=game_date, kayfabe_level=60,
        )
    rel = await _relationship_or_new(db, incident.world_id, a.id, b.id)
    rel.rivalry_heat = min(100, (rel.rivalry_heat or 0) + STORYLINE_HEAT)
    return story.id


async def respond(db: AsyncSession, incident: BackstageIncidentDB, response: str, game_date: str,
            weeks: int = 2) -> BackstageIncidentDB:
    """The promoter handles an open incident."""
    if incident.status != "open":
        raise IncidentError("That has already been dealt with.")
    if response not in RESPONSES:
        raise IncidentError(f"Respond with one of: {', '.join(RESPONSES)}.")
    if response not in allowed(incident):
        raise IncidentError("Only a fight, a prank or a refusal between two wrestlers can become a storyline.")
    a = await db.get(GameWrestlerDB, incident.wrestler_id)
    b = await db.get(GameWrestlerDB, incident.other_id) if incident.other_id else None
    fed = await db.get(GameFederationDB, incident.federation_id)
    if response == "fine":
        amount = await fine_for(db, incident)
        fed.budget = (fed.budget or 0) + amount
        incident.fine_amount = amount
        incident.outcome = f"{a.name} was fined ${amount:,.0f}."
    elif response == "suspend":
        if not SUSPEND_WEEKS[0] <= int(weeks) <= SUSPEND_WEEKS[1]:
            raise IncidentError(f"A suspension is {SUSPEND_WEEKS[0]} to {SUSPEND_WEEKS[1]} weeks.")
        if a.is_injured:
            raise IncidentError(f"{a.name} is already out.")
        weeks = int(weeks)
        until = _after(game_date, weeks * 7)
        a.is_injured = True
        a.injury_return_date = until
        a.injury = {"plan": "suspended", "weeks": weeks, "since": game_date, "cause": "suspension",
                    "body_part": None, "severity": None}
        incident.suspended_until = until
        incident.outcome = f"{a.name} is suspended for {weeks} week{'s' if weeks != 1 else ''}, back {until}."
    elif response == "talk":
        incident.outcome = f"You had a quiet word with {a.name}" + (f" and {b.name}." if b else ".")
    else:
        incident.storyline_id = await _storyline(db, incident, a, b, game_date)
        incident.outcome = f"{a.name} and {b.name} are taking it to TV."
    incident.status, incident.response, incident.handled_on = "handled", response, game_date
    await _spread(db, incident, ON_RESPONSE[response])
    await db.flush()
    return incident


async def check_booking(db: AsyncSession, federation_id: Optional[str], wrestler_ids: Sequence[str]) -> None:
    """An open refusal keeps the two out of the same match."""
    if not federation_id or len(wrestler_ids) < 2:
        return
    fed = await db.get(GameFederationDB, federation_id)  # usually already loaded: no query
    if fed is None or fed.is_npc is not False:
        return  # only promotions a person runs have incidents
    booked = set(wrestler_ids)
    for row in await db.scalars(select(BackstageIncidentDB).where(BackstageIncidentDB.federation_id == federation_id, BackstageIncidentDB.status == "open", BackstageIncidentDB.kind == "refusal")):
        if row.wrestler_id in booked and row.other_id in booked:
            a, b = await db.get(GameWrestlerDB, row.wrestler_id), await db.get(GameWrestlerDB, row.other_id)
            raise IncidentError(f"{a.name} refuses to work with {b.name}. Settle it backstage first.")


# -- reading -------------------------------------------------------------------------------

async def serialize(db: AsyncSession, row: BackstageIncidentDB, game_date: Optional[str] = None) -> Dict:
    a = await db.get(GameWrestlerDB, row.wrestler_id)
    b = await db.get(GameWrestlerDB, row.other_id) if row.other_id else None
    out = {
        "id": row.id, "kind": row.kind, "label": LABELS.get(row.kind, row.kind),
        "wrestler": {"id": a.id, "name": a.name} if a else None,
        "other": {"id": b.id, "name": b.name} if b else None,
        "occurred_on": row.occurred_on, "summary": row.summary, "status": row.status,
        "response": row.response, "handled_on": row.handled_on, "outcome": row.outcome,
        "fine_amount": row.fine_amount, "suspended_until": row.suspended_until, "storyline_id": row.storyline_id,
    }
    if row.status == "open":
        out["responses"] = allowed(row)
        out["fine_preview"] = await fine_for(db, row)
        if game_date:
            out["ignored_on"] = _after(row.occurred_on, IGNORED_AFTER_DAYS)
    return out


async def overview(db: AsyncSession, fed: GameFederationDB, game_date: str) -> Dict:
    recent = list((await db.scalars(select(BackstageIncidentDB).where(BackstageIncidentDB.federation_id == fed.id, BackstageIncidentDB.status != "open").order_by(BackstageIncidentDB.handled_on.desc(), BackstageIncidentDB.id.desc()).limit(20))).all())
    return {
        "federation_id": fed.id, "game_date": game_date,
        "open": [await serialize(db, r, game_date) for r in await open_incidents(db, fed.id)],
        "recent": [await serialize(db, r) for r in recent],
        "suspend_weeks": list(SUSPEND_WEEKS),
    }
