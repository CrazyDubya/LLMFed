"""Career asks: wrestlers ask the booker for more than matches.

A wrestler on the roster can ask for a raise, their release, time off, a
gimmick change, or complain that they aren't being booked. Each ask is a
Locker Room request (:class:`~models.intent_models.WrestlerIntentDB`) and each
has a cost when the booker turns it down or lets it sit until it expires:

- a raise left unpaid costs morale and makes their next contract ask 10% higher;
- a release refused costs more morale and makes their next ask 25% higher;
- time off refused costs condition and morale;
- a gimmick change refused costs morale and a little popularity;
- a booking complaint ignored costs morale, and their friends lose a little too.

Asks come from a daily seeded roll (:func:`tick`), only for wrestlers the game
runs (``is_npc``) who have something to ask about. They share the Locker Room
caps (one open request per wrestler, five per federation a week) and have a
weekly cap of their own so they don't crowd out match requests. AI-run
federations answer them with :func:`evaluate`.
"""

from __future__ import annotations

import logging
import random
from datetime import date, timedelta
from typing import List, Optional, Tuple

from sqlalchemy.orm import Session

from game_service import rng
from models.ids import stable_key
from models.game_models import (
    ChampionshipDB,
    ContractDB,
    GameFederationDB,
    GameWrestlerDB,
    WrestlerIntentDB,
)

logger = logging.getLogger(__name__)

ASK_TYPES = ("raise_request", "release_request", "time_off", "gimmick_change", "booking_complaint")

LABELS = {
    "raise_request": "raise request",
    "release_request": "release request",
    "time_off": "time off request",
    "gimmick_change": "gimmick change pitch",
    "booking_complaint": "booking complaint",
}

ASK_CHANCE = 0.03  # per wrestler per day, when they have a reason to ask
WEEKLY_CAP = 2  # career asks per federation per week

# Reasons to ask.
TIRED_CONDITION = 40
UNHAPPY_MORALE = 25
RELEASE_MIN_DAYS_LEFT = 60
UNDERPAID_SHARE = 0.80
UNUSED_DAYS = 21
STALE_POPULARITY = 40
STALE_GIMMICK = 60

# What granting does.
RAISE_MIN, RAISE_MAX = 0.10, 0.20
TIME_OFF_MIN_WEEKS, TIME_OFF_MAX_WEEKS = 2, 4
TIME_OFF_RETURN_MORALE = 10

# What ignoring costs (on top of the usual morale hit for a denial or expiry).
RAISE_GRUDGE = 0.10  # next renewal ask
RELEASE_GRUDGE = 0.25
GRUDGE_DAYS = 365
GRUDGE_CAP = 0.35
RELEASE_MORALE = 10
TIME_OFF_CONDITION = 10
TIME_OFF_MORALE = 5
GIMMICK_MORALE = 5
GIMMICK_POPULARITY = 2
COMPLAINT_MORALE = 6
COMPLAINT_ALLY_MORALE = 2

# NPC booker.
KEEP_STAR_POPULARITY = 70
RAISE_MIN_POPULARITY = 50
STALE_ENOUGH_TO_CHANGE = 70

COSTS = {
    "raise_request": "Their morale drops and their next contract ask goes up 10%.",
    "release_request": "Their morale drops hard and their next contract ask goes up 25%.",
    "time_off": "They keep working tired: condition and morale drop.",
    "gimmick_change": "Their morale drops and the crowd cools on them a little.",
    "booking_complaint": "Their morale drops, and their friends in the locker room lose a little too.",
}


def _after(day: str, days: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()


def _days_between(start: str, end: str) -> Optional[int]:
    try:
        return (date.fromisoformat(end) - date.fromisoformat(start)).days
    except (TypeError, ValueError):
        return None


def active_contract(db: Session, wrestler_id: str, federation_id: Optional[str] = None) -> Optional[ContractDB]:
    query = db.query(ContractDB).filter(
        ContractDB.wrestler_id == wrestler_id, ContractDB.status == "active",
        ContractDB.loan_deal_id.is_(None),
    )
    if federation_id:
        query = query.filter(ContractDB.federation_id == federation_id)
    return query.order_by(ContractDB.start_date.desc()).first()


def _holds_title(db: Session, wrestler_id: str) -> bool:
    return db.query(ChampionshipDB).filter(ChampionshipDB.current_holder_id == wrestler_id).first() is not None


# -- what they want -------------------------------------------------------------

def want(db: Session, wrestler: GameWrestlerDB, contract: ContractDB,
         game_date: str) -> Optional[Tuple[str, dict]]:
    """The one thing this wrestler would ask for today, most pressing first, or None."""
    from game_service import contract_renewal_service, drive_service, ticker_query_helpers

    drive = drive_service.of_wrestler(db, wrestler.id)
    condition = wrestler.condition if wrestler.condition is not None else 100
    morale = wrestler.morale if wrestler.morale is not None else 75
    if not wrestler.is_injured and condition < TIRED_CONDITION:
        return "time_off", {"condition": condition}
    days_left = _days_between(game_date, contract.end_date) if contract.end_date else None
    if morale < UNHAPPY_MORALE and (days_left is None or days_left > RELEASE_MIN_DAYS_LEFT):
        return "release_request", {"morale": morale, "days_left": days_left}
    salary = contract.salary_weekly or 0
    market = contract_renewal_service.market_salary(db, wrestler)
    if salary and salary < market * (drive.underpaid_share or UNDERPAID_SHARE):
        return "raise_request", {"salary_from": salary, "market": market}
    unused = _days_between(wrestler.last_booked_date, game_date) if wrestler.last_booked_date else None
    if unused is None:
        unused = _days_between(contract.start_date, game_date)
    if unused is not None and unused >= (drive.unused_days or UNUSED_DAYS) and not wrestler.is_injured:
        return "booking_complaint", {"days_unused": unused}
    gimmick = ticker_query_helpers.get_active_gimmick(db, wrestler.id)
    staleness = (gimmick.staleness or 0) if gimmick else 0
    if (wrestler.popularity or 0) < STALE_POPULARITY and staleness >= STALE_GIMMICK:
        return "gimmick_change", {"staleness": staleness}
    return None


def _career_asks_this_week(db: Session, federation_id: str, game_date: str) -> int:
    return db.query(WrestlerIntentDB).filter(
        WrestlerIntentDB.federation_id == federation_id,
        WrestlerIntentDB.intent_type.in_(ASK_TYPES),
        WrestlerIntentDB.created_date > _after(game_date, -7),
    ).count()


def _roll(world, label: str) -> float:
    with rng.seeded(rng.world_seed(world), label, world.id):
        return random.random()


def _file(db: Session, world, wrestler: GameWrestlerDB, contract: ContractDB, ask_type: str, details: dict,
          game_date: str) -> Optional[WrestlerIntentDB]:
    from game_service import intent_service

    return intent_service.create_intent(
        db, world.id, wrestler.id, ask_type, game_date, federation_id=contract.federation_id,
        payload=dict(details, cost=COSTS[ask_type], source_reason=ask_type),
    )


def ask_for_release(db: Session, world, wrestler: GameWrestlerDB, contract: ContractDB,
                    game_date: str) -> Optional[WrestlerIntentDB]:
    """Someone at rock bottom asks out, unless their deal is nearly up or they're on loan.

    None when they can't: they already have a request open, or the booker's desk is full this week.
    """
    days_left = _days_between(game_date, contract.end_date) if contract.end_date else None
    if contract.loan_deal_id or (days_left is not None and days_left <= RELEASE_MIN_DAYS_LEFT):
        return None
    if _career_asks_this_week(db, contract.federation_id, game_date) >= WEEKLY_CAP:
        return None
    details = {"morale": wrestler.morale, "days_left": days_left}
    return _file(db, world, wrestler, contract, "release_request", details, game_date)


def tick(db: Session, world, game_date: str) -> List[WrestlerIntentDB]:
    """Each day a few unhappy, tired, unused or underpaid wrestlers ask for something."""
    rows = db.query(GameWrestlerDB.id, ContractDB.id, ContractDB.federation_id).join(
        ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id,
    ).filter(
        GameWrestlerDB.world_id == world.id,
        GameWrestlerDB.is_active == True,  # noqa: E712
        GameWrestlerDB.is_npc != False,  # noqa: E712
        ContractDB.status == "active",
        ContractDB.loan_deal_id.is_(None),
    ).order_by(GameWrestlerDB.id).all()
    created: List[WrestlerIntentDB] = []
    seen = set()
    for wrestler_id, contract_id, federation_id in rows:
        if wrestler_id in seen:
            continue
        seen.add(wrestler_id)
        if _roll(world, f"career-ask:{stable_key(wrestler_id)}:{game_date}") >= ASK_CHANCE:
            continue
        if _career_asks_this_week(db, federation_id, game_date) >= WEEKLY_CAP:
            continue
        wrestler, contract = db.get(GameWrestlerDB, wrestler_id), db.get(ContractDB, contract_id)
        if wrestler is None or contract is None:
            continue
        wanted = want(db, wrestler, contract, game_date)
        if wanted is None:
            continue
        ask_type, details = wanted
        intent = _file(db, world, wrestler, contract, ask_type, details, game_date)
        if intent is not None:
            created.append(intent)
    return created


# -- the booker's answer ------------------------------------------------------------

def _morale(wrestler: GameWrestlerDB, delta: int) -> None:
    current = wrestler.morale if wrestler.morale is not None else 75
    wrestler.morale = max(0, min(100, current + delta))


def grant(db: Session, intent: WrestlerIntentDB, wrestler: GameWrestlerDB, game_date: str) -> str:
    """Do what they asked. Returns the new status: settled at once, or waiting for a show."""
    payload = dict(intent.payload or {})
    kind = intent.intent_type
    if kind == "booking_complaint":
        intent.payload = payload
        return "granted"  # the next show books them (it's one of intent_service.MATCH_TYPES)
    contract = active_contract(db, wrestler.id, intent.federation_id)
    if kind == "raise_request":
        if contract is None:
            raise ValueError(f"{wrestler.name} has no contract to raise.")
        with rng.seeded(rng.world_seed(wrestler.world), f"raise:{stable_key(intent.id)}", wrestler.world_id):
            bump = random.uniform(RAISE_MIN, RAISE_MAX)
        old = contract.salary_weekly or 0
        new = float(int(round(old * (1 + bump) / 50.0)) * 50) or old
        new = max(new, old + 50)
        from game_service import league_rules
        league_rules.check(db, wrestler.world, intent.federation_id, add_salary=new - old)
        contract.salary_weekly = new
        payload.update(salary_from=old, salary_to=contract.salary_weekly)
    elif kind == "release_request":
        if contract is None:
            raise ValueError(f"{wrestler.name} has no contract to release.")
        if _holds_title(db, wrestler.id):
            raise ValueError(f"{wrestler.name} holds a title. Have them drop it first.")
        from game_service import league_rules
        league_rules.check(db, wrestler.world, intent.federation_id, add_wrestlers=-1)
        contract.end_date = game_date  # the next day's contract check lets them go
        from game_service import contract_renewal_service as renewals
        from models.game_models import ContractRenewalDB
        for talk in db.query(ContractRenewalDB).filter(
            ContractRenewalDB.contract_id == contract.id,
            ContractRenewalDB.status.in_(renewals.OPEN),
        ).all():
            renewals._close(talk, "released", game_date, "Released at their own request.")
        payload.update(released_on=game_date)
    elif kind == "time_off":
        if wrestler.is_injured:
            raise ValueError(f"{wrestler.name} is already out.")
        with rng.seeded(rng.world_seed(wrestler.world), f"time-off:{stable_key(intent.id)}", wrestler.world_id):
            weeks = random.randint(TIME_OFF_MIN_WEEKS, TIME_OFF_MAX_WEEKS)
        wrestler.is_injured = True
        wrestler.injury_return_date = _after(game_date, weeks * 7)
        wrestler.injury = {"plan": "time_off", "weeks": weeks, "since": game_date, "cause": "time off",
                           "body_part": None, "severity": None}
        payload.update(weeks=weeks, back_on=wrestler.injury_return_date)
    elif kind == "gimmick_change":
        from game_service import persona_service
        with rng.seeded(rng.world_seed(wrestler.world), f"gimmick-ask:{stable_key(intent.id)}", wrestler.world_id):
            gimmick = persona_service.execute_gimmick_change(
                db, wrestler, game_date, reason="asking the booker for a fresh start")
        payload.update(archetype=gimmick.archetype)
    intent.payload = payload
    return "fulfilled"


def ignored(db: Session, intent: WrestlerIntentDB, wrestler: GameWrestlerDB) -> None:
    """The extra cost of saying no, or of never answering."""
    kind = intent.intent_type
    if kind == "release_request":
        _morale(wrestler, -RELEASE_MORALE)
    elif kind == "time_off":
        _morale(wrestler, -TIME_OFF_MORALE)
        condition = wrestler.condition if wrestler.condition is not None else 100
        wrestler.condition = max(0, condition - TIME_OFF_CONDITION)
    elif kind == "gimmick_change":
        _morale(wrestler, -GIMMICK_MORALE)
        wrestler.popularity = max(0, (wrestler.popularity or 0) - GIMMICK_POPULARITY)
    elif kind == "booking_complaint":
        _morale(wrestler, -COMPLAINT_MORALE)
        for ally_id in _allies(db, wrestler):
            ally = db.get(GameWrestlerDB, ally_id)
            if ally is not None and ally.is_active:
                _morale(ally, -COMPLAINT_ALLY_MORALE)
    # A raise costs only the usual morale now; the grudge shows at renewal (see grudge()).


def _allies(db: Session, wrestler: GameWrestlerDB) -> List[str]:
    from game_service import record_book
    from models.game_models import WrestlerRelationshipDB as Rel
    rows = db.query(Rel).filter(
        Rel.world_id == wrestler.world_id,
        Rel.kayfabe_alignment.in_(record_book.ALLY_KINDS),
        (Rel.wrestler1_id == wrestler.id) | (Rel.wrestler2_id == wrestler.id),
    ).order_by(Rel.id).all()
    out = []
    for row in rows:
        other = row.wrestler2_id if row.wrestler1_id == wrestler.id else row.wrestler1_id
        if other and other not in out:
            out.append(other)
    return out


def grudge(db: Session, wrestler_id: str, federation_id: str, game_date: Optional[str] = None) -> float:
    """How much more they ask at renewal for raises and releases this federation refused."""
    query = db.query(WrestlerIntentDB).filter(
        WrestlerIntentDB.wrestler_id == wrestler_id,
        WrestlerIntentDB.federation_id == federation_id,
        WrestlerIntentDB.intent_type.in_(("raise_request", "release_request")),
        WrestlerIntentDB.status.in_(("denied", "expired")),
    )
    if game_date:
        query = query.filter(WrestlerIntentDB.created_date > _after(game_date, -GRUDGE_DAYS))
    total = 0.0
    for intent in query.all():
        total += RELEASE_GRUDGE if intent.intent_type == "release_request" else RAISE_GRUDGE
    return min(total, GRUDGE_CAP)


def evaluate(db: Session, intent: WrestlerIntentDB, wrestler: GameWrestlerDB) -> Tuple[str, int, str]:
    """How an AI booker answers a career ask: (decision, score, note)."""
    from game_service import contract_renewal_service
    kind = intent.intent_type
    popularity = wrestler.popularity or 0
    if kind == "raise_request":
        contract = active_contract(db, wrestler.id, intent.federation_id)
        fed = db.get(GameFederationDB, intent.federation_id)
        if contract is None or fed is None:
            return "deny", 0, "No contract on file"
        affordable = (contract.salary_weekly or 0) * (1 + RAISE_MAX) <= contract_renewal_service.federation_cap(fed)
        if popularity >= RAISE_MIN_POPULARITY and affordable:
            return "grant", popularity, "Worth paying to keep happy"
        return "deny", popularity, "Not in the budget"
    if kind == "release_request":
        if popularity >= KEEP_STAR_POPULARITY or _holds_title(db, wrestler.id):
            return "deny", popularity, "Too valuable to let go"
        return "grant", popularity, "Let them go"
    if kind == "time_off":
        if wrestler.is_injured:
            return "deny", popularity, "Already out"
        if _holds_title(db, wrestler.id):
            return "deny", popularity, "The champion has to work"
        return "grant", popularity, "Rest them"
    if kind == "gimmick_change":
        staleness = (intent.payload or {}).get("staleness") or 0
        if staleness >= STALE_ENOUGH_TO_CHANGE:
            return "grant", staleness, "The act has run its course"
        return "deny", staleness, "Give the act more time"
    return "grant", popularity, "Find them a spot on the card"
