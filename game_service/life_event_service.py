"""Answering what happens to your wrestlers outside the ring.

When something real happens to someone on a player's roster (a baby, a
bereavement, a divorce), their promoter hears about it and has
``ANSWER_DAYS`` to say something. Four answers:

- ``time_off``: two weeks at home. No bookings, and they come back fresh.
- ``help``: pay for the right support.
- ``money``: two weeks' pay, no strings.
- ``privacy``: keep it out of the news and off TV.

Each kind of event has answers that really help. One of those lifts morale
properly and takes the weight off, so a hard time stops costing them morale.
Any other answer is still a kindness, and counts for a little. Saying nothing
about something serious is noticed.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import lookups
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, LifeEventDB, PlayerDB, WorldDB

RESPONSES = ("time_off", "help", "money", "privacy")
MIN_SEVERITY = 4      # smaller news doesn't need the boss
SERIOUS = 6           # silence about something this heavy is noticed
ANSWER_DAYS = 10
LEAVE_WEEKS = 2
HELP_COST = 5_000
MONEY_WEEKS = 2
MONEY_FLOOR = 1_000

RIGHT_MORALE, KIND_MORALE, SILENCE_MORALE = 10, 3, -4
RIGHT_STABILITY = 8

WHAT_HELPS: Dict[str, tuple] = {
    "marriage": ("time_off", "money"),
    "child_born": ("time_off", "money"),
    "family_reconciliation": ("time_off",),
    "death_in_family": ("time_off", "privacy"),
    "divorce": ("time_off", "privacy"),
    "relationship_end": ("privacy",),
    "legal_trouble": ("help", "privacy"),
    "financial_trouble": ("money", "help"),
    "substance_issue": ("help", "time_off"),
    "mental_health": ("help", "time_off"),
    "public_controversy": ("privacy", "help"),
}

SAID = {
    "time_off": "{name} is home for two weeks, back on {until}.",
    "help": "You covered the cost of proper support for {name}.",
    "money": "You gave {name} {amount}, no strings attached.",
    "privacy": "You kept {name}'s business out of the news and off TV.",
}


class LifeEventError(ValueError):
    """An answer that can't be given; the message is for the promoter."""


def _after(day: str, days: int) -> str:
    return (date.fromisoformat(day[:10]) + timedelta(days=days)).isoformat()


def _waiting(db: Session, world_id: str, game_date: str, federation_id: Optional[str] = None):
    """(event, wrestler, contract) for unanswered events at promotions people run."""
    query = db.query(LifeEventDB, GameWrestlerDB, ContractDB).join(
        GameWrestlerDB, GameWrestlerDB.id == LifeEventDB.wrestler_id,
    ).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        LifeEventDB.world_id == world_id, LifeEventDB.response.is_(None),
        LifeEventDB.severity >= MIN_SEVERITY, LifeEventDB.game_date >= _after(game_date, -ANSWER_DAYS),
        LifeEventDB.game_date <= game_date, ContractDB.status == "active", GameWrestlerDB.is_active.is_(True),
    )
    if federation_id:
        query = query.filter(ContractDB.federation_id == federation_id)
    else:
        query = query.filter(ContractDB.federation_id.in_(
            db.query(PlayerDB.federation_id).filter(
                PlayerDB.world_id == world_id, PlayerDB.is_active.is_(True), PlayerDB.federation_id.isnot(None))))
    return query.order_by(LifeEventDB.game_date, GameWrestlerDB.name, LifeEventDB.id).all()


def _morale(wrestler: GameWrestlerDB, change: int) -> None:
    current = wrestler.morale if wrestler.morale is not None else 75
    wrestler.morale = max(0, min(100, current + change))


def _money_for(contract: ContractDB) -> float:
    return round(max(MONEY_FLOOR, (contract.salary_weekly or 0) * MONEY_WEEKS), 2)


def respond(db: Session, event: LifeEventDB, response: str, game_date: str) -> LifeEventDB:
    """The promoter answers. Each event can be answered once."""
    if response not in RESPONSES:
        raise LifeEventError(f"Answer with one of: {', '.join(RESPONSES)}.")
    if event.response is not None:
        raise LifeEventError("You've already answered that.")
    found = db.query(GameWrestlerDB, ContractDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        GameWrestlerDB.id == event.wrestler_id, ContractDB.status == "active").first()
    if found is None:
        raise LifeEventError("They're no longer on your roster.")
    wrestler, contract = found
    fed = db.get(GameFederationDB, contract.federation_id)
    words = {"name": wrestler.name, "until": "", "amount": ""}
    if response == "time_off":
        if wrestler.is_injured:
            raise LifeEventError(f"{wrestler.name} is already out.")
        until = _after(game_date, LEAVE_WEEKS * 7)
        wrestler.is_injured, wrestler.injury_return_date = True, until
        wrestler.injury = {"plan": "time_off", "weeks": LEAVE_WEEKS, "since": game_date, "cause": "time off",
                           "body_part": None, "severity": None}
        words["until"] = until
    elif response in ("help", "money"):
        amount = HELP_COST if response == "help" else _money_for(contract)
        if (fed.budget or 0) < amount:
            raise LifeEventError(f"You can't cover the ${amount:,.0f} right now.")
        fed.budget = (fed.budget or 0) - amount
        words["amount"] = f"${amount:,.0f}"
    else:
        event.is_public, event.storyline_potential = False, False
    right = response in WHAT_HELPS.get(event.event_type, ())
    _morale(wrestler, RIGHT_MORALE if right else KIND_MORALE)
    if right:
        _settle(db, event, game_date)
    event.response, event.responded_on = response, game_date
    event.outcome = SAID[response].format(**words) + (
        " It was what they needed." if right else " They appreciated the thought.")
    db.flush()
    return event


def _settle(db: Session, event: LifeEventDB, game_date: str) -> None:
    """The weight comes off: their home life steadies, and a hard time stops here."""
    from game_service.persona_service import STRUGGLE_LABELS
    from models.game_models import WrestlerBackstoryDB
    home = lookups.one(db, WrestlerBackstoryDB, wrestler_id=event.wrestler_id)
    if home is not None:
        home.personal_life_stability = min(100, (home.personal_life_stability or 0) + RIGHT_STABILITY)
    if (event.morale_impact or 0) < 0:
        event.is_active, event.resolved_date = False, game_date
        label = STRUGGLE_LABELS.get(event.event_type)
        if home is not None and label in (home.personal_struggles or []):
            home.personal_struggles = [s for s in home.personal_struggles if s != label]


def tick(db: Session, world: WorldDB, game_date: str, private_event: Callable) -> None:
    """Tell promoters what's new, and note where something serious met silence."""
    for event, wrestler, contract in _waiting(db, world.id, game_date):
        if event.game_date == game_date:
            private_event(f"[ROSTER] {event.description} You can answer it under Talent.",
                          federation_ids=[contract.federation_id])
        elif event.game_date <= _after(game_date, -ANSWER_DAYS):
            event.response, event.responded_on = "none", game_date
            if (event.severity or 0) >= SERIOUS:
                _morale(wrestler, SILENCE_MORALE)
                event.outcome = f"{wrestler.name} never heard from you about it."
                private_event(f"[ROSTER] {event.outcome}", federation_ids=[contract.federation_id])
    db.flush()


def overview(db: Session, world: WorldDB, federation_id: str) -> dict:
    """What the promoter can answer now, and what they said lately."""
    today = world.current_game_date
    waiting = [{
        "id": event.id, "wrestler_id": wrestler.id, "name": wrestler.name, "event_type": event.event_type,
        "summary": event.description, "game_date": event.game_date, "answer_by": _after(event.game_date, ANSWER_DAYS),
        "in_confidence": not event.is_public, "good_news": (event.morale_impact or 0) >= 0,
        "responses": [r for r in RESPONSES if r != "time_off" or not wrestler.is_injured],
        "help_cost": HELP_COST, "money_cost": _money_for(contract),
    } for event, wrestler, contract in _waiting(db, world.id, today, federation_id)
        if event.game_date > _after(today, -ANSWER_DAYS)]
    recent: List[dict] = [{"id": event.id, "name": wrestler.name, "outcome": event.outcome, "on": event.responded_on}
                          for event, wrestler in db.query(LifeEventDB, GameWrestlerDB).join(
        GameWrestlerDB, GameWrestlerDB.id == LifeEventDB.wrestler_id,
    ).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == federation_id, ContractDB.status == "active", LifeEventDB.outcome.isnot(None),
    ).order_by(LifeEventDB.responded_on.desc(), LifeEventDB.id).limit(5)]
    return {"federation_id": federation_id, "game_date": today, "waiting": waiting, "recent": recent}
