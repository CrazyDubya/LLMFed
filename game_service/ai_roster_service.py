"""AI promotions keep a full locker room, and a hopeless one gets new owners.

Contracts run out, people retire and are released, and nothing used to replace
them, so after a few years an AI promotion was down to a handful of names.
Once a week each AI promotion that's short signs one free agent it can afford.

It leaves players a market: it never signs someone who has an offer waiting,
never takes the last :data:`LEAVE_FREE` free agents, and passes over the few
biggest names in a world that has player promoters, for them to go after.

An AI promotion more than :data:`HOPELESS` in debt is bought: the debt is
cleared and it starts again small, instead of sitting there broke for good.
So is one in any debt with fewer than :data:`SKELETON` wrestlers left: it can't
afford to sign anyone, so it would never get back on its feet.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Callable, List

from sqlalchemy.orm import Session

from game_service import divisions
from game_service.contract_renewal_service import federation_cap
from game_service.salary_calculator import calculate_salary_from_db
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, TalentOfferDB, WorldDB

HOPELESS = -300_000.0
FRESH_START, FRESH_PRESTIGE = 200_000.0, 25
SMALLEST = 8
SKELETON = SMALLEST // 2
BIGGEST = 22
LEAVE_FREE = 6
STARS_FOR_PLAYERS = 3
WEEKS_OF_PAY = 26  # it needs this much of the new payroll in the bank
CONTRACT_WEEKS = 52
MIN_OF_EACH = 4  # men and women: fewer can't fill a card


def target(fed: GameFederationDB) -> int:
    """How many wrestlers a promotion this size wants."""
    return round(SMALLEST + (BIGGEST - SMALLEST) * max(0, min(100, fed.prestige or 0)) / 100)


def weekly(db: Session, world: WorldDB, game_date: str, log_event: Callable) -> List[str]:
    """One signing each for the AI promotions that are short, the shortest first."""
    feds = db.query(GameFederationDB).filter(
        GameFederationDB.world_id == world.id, GameFederationDB.is_npc.is_(True), GameFederationDB.is_active.is_(True)).all()
    active = db.query(ContractDB).filter(ContractDB.world_id == world.id, ContractDB.status == "active").all()
    rosters = {f.id: [c for c in active if c.federation_id == f.id] for f in feds}
    lines = []
    for fed in feds:
        budget = fed.budget or 0
        if budget < HOPELESS or (budget < 0 and len(rosters[fed.id]) < SKELETON):
            fed.budget, fed.prestige = FRESH_START, max(FRESH_PRESTIGE, fed.prestige or 0)
            lines.append(f"{fed.name} has new owners, who paid off its debts.")
            log_event("business", lines[-1], [fed.id], importance=7)
    short = sorted((f for f in feds if len(rosters[f.id]) < target(f)), key=lambda f: (len(rosters[f.id]) - target(f), f.id))
    if not short:
        return lines
    db.flush()
    taken = {c.wrestler_id for c in active} | {o for (o,) in db.query(TalentOfferDB.wrestler_id).filter(
        TalentOfferDB.world_id == world.id, TalentOfferDB.status == "pending")}
    free = [w for w in db.query(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active.is_(True), GameWrestlerDB.is_npc.is_(True),
    ).order_by(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id).all() if w.id not in taken and not w.is_injured]
    if db.query(PlayerDB.id).filter(PlayerDB.world_id == world.id, PlayerDB.is_active.is_(True), PlayerDB.federation_id.isnot(None)).first():
        free = free[STARS_FOR_PLAYERS:]
    genders = dict(db.query(GameWrestlerDB.id, GameWrestlerDB.gender).filter(GameWrestlerDB.world_id == world.id))
    for fed in short:
        if len(free) <= LEAVE_FREE:
            break
        roster = rosters[fed.id]
        women = sum(genders.get(c.wrestler_id) == divisions.FEMALE for c in roster)
        need = divisions.FEMALE if women < MIN_OF_EACH else divisions.MALE if len(roster) - women < MIN_OF_EACH else None
        payroll = sum(c.salary_weekly or 0 for c in roster)
        for w in sorted(free, key=lambda w: need is not None and w.gender != need):  # stable: still the best first
            salary = float(calculate_salary_from_db(db, w.id))
            if salary > federation_cap(fed) or (payroll + salary) * WEEKS_OF_PAY > (fed.budget or 0):
                continue
            db.add(ContractDB(
                world_id=world.id, wrestler_id=w.id, federation_id=fed.id, status="active", salary_weekly=salary, start_date=game_date,
                end_date=(date.fromisoformat(game_date) + timedelta(weeks=CONTRACT_WEEKS)).isoformat(), is_exclusive=True))
            free.remove(w)
            line = f"{fed.short_name or fed.name} signs {w.name}."
            log_event("signing", line, [w.id, fed.id], importance=4)
            lines.append(line)
            break
    db.flush()
    return lines
