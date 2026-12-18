"""
Developmental: a promotion's wrestling school.

A promoter opens a school, scouts an indie scene for raw prospects, enrolls
the ones worth a slot and watches them grow week by week until they are ready
to be called up to the main roster on a rookie deal. A prospect's true ceiling
stays hidden: the scouting report gives a range, narrower when the scouting
trip cost more. A head coach (a veteran on the roster or a retired legend)
speeds training. AI promotions run small schools of their own.

Everything rolls from the world seed, so replays match.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Callable, Optional


from game_service import rng
from game_service.lifecycle_constants import (
    DEBUT_MIN_AVG_RING, DEBUT_MIN_PSYCHOLOGY, DEBUT_MIN_WEEKS, DEBUT_RING_STATS, MAX_STAT_CAP, MENTOR_MIN_PSYCHOLOGY,
)
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, SchoolDB, TraineeDB, WorldDB, WrestlerStatsDB,
)
from models.ids import stable_key
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

LEVELS = {
    1: {"cost": 25000, "weekly": 1500, "gain": 1, "slots": 3, "label": "Garage school"},
    2: {"cost": 50000, "weekly": 3000, "gain": 2, "slots": 5, "label": "Training centre"},
    3: {"cost": 100000, "weekly": 6000, "gain": 3, "slots": 8, "label": "Performance centre"},
}
SCOUTING = {
    "quick": {"cost": 2000, "prospects": 2, "spread": 15, "label": "Quick look"},
    "full": {"cost": 8000, "prospects": 3, "spread": 5, "label": "Full report"},
}
# Each scene turns out a kind of wrestler: the stats it leans on, and how high its best prospects go.
REGIONS = {
    "northeast": {"label": "Northeast indies", "leans": ("technical", "psychology"), "ceiling": (55, 90)},
    "south": {"label": "Southern circuit", "leans": ("brawling", "toughness"), "ceiling": (55, 88)},
    "west": {"label": "West Coast", "leans": ("aerial", "speed"), "ceiling": (52, 92)},
    "midwest": {"label": "Midwest", "leans": ("power", "stamina"), "ceiling": (55, 86)},
    "mexico": {"label": "Lucha in Mexico", "leans": ("aerial", "charisma"), "ceiling": (58, 94)},
    "japan": {"label": "Japan excursion", "leans": ("technical", "toughness"), "ceiling": (60, 95)},
    "uk": {"label": "UK scene", "leans": ("submission", "technical"), "ceiling": (55, 90)},
}
TRAINED_STATS = ("power", "technical", "aerial", "brawling", "submission", "speed", "stamina", "psychology",
                 "selling", "mic_skill")
SCOUT_COOLDOWN_DAYS = 7
PROSPECT_SHELF_DAYS = 30  # an unsigned prospect goes elsewhere after this
SIGNING_FEE = 1000
ROOKIE_SALARY = 500
ROOKIE_YEARS = 2
HURT_CHANCE = 0.03
AI_SCHOOL_BUDGET = 150000


def _roll(world: WorldDB, label: str) -> float:
    with rng.seeded(rng.world_seed(world), label, world.id):
        return random.random()


def _days_after(day: str, n: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=n)).isoformat()


async def _school(db: AsyncSession, world_id: str, federation_id: str) -> Optional[SchoolDB]:
    return (await db.scalars(select(SchoolDB).where(SchoolDB.world_id == world_id, SchoolDB.federation_id == federation_id))).first()


async def _fed(db: AsyncSession, world: WorldDB, federation_id: str) -> GameFederationDB:
    fed = (await db.scalars(select(GameFederationDB).filter_by(id=federation_id, world_id=world.id))).first()
    if fed is None:
        raise ValueError("Federation not found")
    return fed


def _spend(fed: GameFederationDB, amount: float, what: str) -> None:
    if (fed.budget or 0) < amount:
        raise ValueError(f"{what} costs ${amount:,.0f} and you have ${fed.budget or 0:,.0f}.")
    fed.budget = (fed.budget or 0) - amount


async def _enrolled(db: AsyncSession, world_id: str, federation_id: str) -> list[TraineeDB]:
    return list((await db.scalars(select(TraineeDB).where(TraineeDB.world_id == world_id, TraineeDB.federation_id == federation_id, TraineeDB.status == "enrolled").order_by(TraineeDB.enrolled_date, TraineeDB.id))).all())


async def _trainee(db: AsyncSession, world: WorldDB, federation_id: str, trainee_id: str) -> TraineeDB:
    t = (await db.scalars(select(TraineeDB).filter_by(id=trainee_id, world_id=world.id, federation_id=federation_id))).first()
    if t is None:
        raise ValueError("Prospect not found")
    return t


def ring_average(stats: Optional[WrestlerStatsDB]) -> float:
    if stats is None:
        return 0.0
    return sum(getattr(stats, a, 0) or 0 for a in DEBUT_RING_STATS) / len(DEBUT_RING_STATS)


def is_ready(t: TraineeDB, stats: Optional[WrestlerStatsDB]) -> bool:
    return (t.weeks >= DEBUT_MIN_WEEKS and ring_average(stats) > DEBUT_MIN_AVG_RING
            and (getattr(stats, "psychology", 0) or 0) > DEBUT_MIN_PSYCHOLOGY)


# ---------------------------------------------------------------------------
# The school
# ---------------------------------------------------------------------------

async def open_school(db: AsyncSession, world: WorldDB, federation_id: str, log_event: Callable) -> SchoolDB:
    fed = await _fed(db, world, federation_id)
    if await _school(db, world.id, federation_id):
        raise ValueError("You already run a school.")
    _spend(fed, LEVELS[1]["cost"], "Opening a school")
    s = SchoolDB(world_id=world.id, federation_id=federation_id, level=1, opened_date=world.current_game_date)
    db.add(s)
    await db.flush()
    log_event("school", f"{fed.name} opens a wrestling school.", [federation_id], importance=4)
    return s


async def upgrade(db: AsyncSession, world: WorldDB, federation_id: str) -> SchoolDB:
    s = await _school(db, world.id, federation_id)
    if s is None:
        raise ValueError("Open a school first.")
    if s.level >= max(LEVELS):
        raise ValueError("Your school is already a performance centre.")
    _spend(await _fed(db, world, federation_id), LEVELS[s.level + 1]["cost"], f"A {LEVELS[s.level + 1]['label'].lower()}")
    s.level += 1
    await db.flush()
    return s


async def _wrestler_with_stats(db: AsyncSession, wrestler_id: str) -> Optional[GameWrestlerDB]:
    return (await db.scalars(
        select(GameWrestlerDB)
        .where(GameWrestlerDB.id == wrestler_id)
        .options(selectinload(GameWrestlerDB.stats))
    )).first()


async def coach_candidates(db: AsyncSession, world: WorldDB, federation_id: str) -> list[GameWrestlerDB]:
    """Veterans on your roster and retired legends who know the game well enough to teach it."""
    roster = {c.wrestler_id for c in list((await db.scalars(select(ContractDB).where(ContractDB.federation_id == federation_id, ContractDB.status == "active"))).all())}
    out = []
    for w in list((await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world.id).options(selectinload(GameWrestlerDB.stats)).order_by(GameWrestlerDB.name))).all()):
        on_roster = w.id in roster and w.is_active and w.career_phase in ("veteran", "declining", "prime")
        legend = not w.is_active and w.retirement_date is not None
        stats = w.stats
        if (on_roster or legend) and stats is not None and (stats.psychology or 0) >= MENTOR_MIN_PSYCHOLOGY:
            out.append(w)
    return out


async def set_coach(db: AsyncSession, world: WorldDB, federation_id: str, wrestler_id: Optional[str]) -> SchoolDB:
    s = await _school(db, world.id, federation_id)
    if s is None:
        raise ValueError("Open a school first.")
    if wrestler_id is None:
        s.coach_id = None
        return s
    if wrestler_id not in {w.id for w in await coach_candidates(db, world, federation_id)}:
        raise ValueError("Pick a veteran on your roster or a retired legend who knows the game.")
    taken = (await db.scalars(select(SchoolDB).where(SchoolDB.world_id == world.id, SchoolDB.coach_id == wrestler_id, SchoolDB.id != s.id))).first()
    if taken is not None:
        raise ValueError("They already coach at another school.")
    s.coach_id = wrestler_id
    await db.flush()
    return s


# ---------------------------------------------------------------------------
# Scouting
# ---------------------------------------------------------------------------

async def _make_prospect(db: AsyncSession, world: WorldDB, federation_id: str, region: str, spread: int) -> TraineeDB:
    from game_service.world_service import _generate_npc_wrestler

    scene = REGIONS[region]
    year = int((world.current_game_date or "2026-01-01")[:4])
    from game_service import divisions, name_pool
    w, stats = _generate_npc_wrestler(world.id, year, women_share=divisions.women_share(world),
                                      taken=await name_pool.taken_in_world(db, world.id))
    w.age = random.randint(18, 23)
    w.birth_date = f"{year - w.age}-{random.randint(1, 12):02d}-{random.randint(1, 28):02d}"
    w.experience_years = 0
    w.popularity = random.randint(3, 15)
    w.is_active = False  # not on any roster or the free agent list while scouted or in school
    w.career_phase = "rookie"
    potential = random.randint(*scene["ceiling"])
    for name in TRAINED_STATS + ("toughness", "charisma"):
        base = random.randint(18, 34) + (8 if name in scene["leans"] else 0)
        setattr(stats, name, min(base, potential - 5))
    db.add(w)
    await db.flush()
    stats.wrestler_id = w.id
    db.add(stats)
    low = max(30, potential - spread + random.randint(-spread // 2, spread // 2))
    t = TraineeDB(world_id=world.id, federation_id=federation_id, wrestler_id=w.id, status="scouted",
                  region=region, potential=potential, report_low=min(low, potential), scouted_date=world.current_game_date,
                  report_high=max(potential, min(99, low + 2 * spread)))
    db.add(t)
    return t


async def scout(db: AsyncSession, world: WorldDB, federation_id: str, region: str, depth: str) -> list[TraineeDB]:
    if region not in REGIONS:
        raise ValueError("Unknown scene.")
    if depth not in SCOUTING:
        raise ValueError("Pick a quick look or a full report.")
    fed = await _fed(db, world, federation_id)
    s = await _school(db, world.id, federation_id)
    if s is None:
        raise ValueError("Open a school first.")
    today = world.current_game_date
    if s.last_scouted_date and s.last_scouted_date > _days_after(today, -SCOUT_COOLDOWN_DAYS):
        raise ValueError(f"Your scout is still on the road. Next trip from {_days_after(s.last_scouted_date, 7)}.")
    plan = SCOUTING[depth]
    _spend(fed, plan["cost"], f"A {plan['label'].lower()}")
    s.last_scouted_date = today
    out = []
    with rng.seeded(rng.world_seed(world), f"scout:{stable_key(federation_id)}:{today}", world.id):
        for _ in range(plan["prospects"]):
            out.append(await _make_prospect(db, world, federation_id, region, plan["spread"]))
    await db.flush()
    return out


async def enroll(db: AsyncSession, world: WorldDB, federation_id: str, trainee_id: str, log_event: Callable) -> TraineeDB:
    s = await _school(db, world.id, federation_id)
    if s is None:
        raise ValueError("Open a school first.")
    t = await _trainee(db, world, federation_id, trainee_id)
    if t.status != "scouted":
        raise ValueError("Only a scouted prospect can be enrolled.")
    if len(await _enrolled(db, world.id, federation_id)) >= LEVELS[s.level]["slots"]:
        raise ValueError(f"Your school is full ({LEVELS[s.level]['slots']} places). Upgrade it or call someone up.")
    fed = await _fed(db, world, federation_id)
    _spend(fed, SIGNING_FEE, "Signing a trainee")
    t.status, t.enrolled_date = "enrolled", world.current_game_date
    w = await db.get(GameWrestlerDB, t.wrestler_id)
    log_event("school", f"{w.name} joins the {fed.short_name or fed.name} school.", [w.id, federation_id],
              importance=3)
    return t


async def call_up(db: AsyncSession, world: WorldDB, federation_id: str, trainee_id: str, log_event: Callable) -> TraineeDB:
    t = await _trainee(db, world, federation_id, trainee_id)
    if t.status != "enrolled":
        raise ValueError("Only a trainee in your school can be called up.")
    w = await _wrestler_with_stats(db, t.wrestler_id)
    if not is_ready(t, w.stats):
        raise ValueError(f"{w.name} isn't ready yet: they need {DEBUT_MIN_WEEKS} weeks and ring work above "
                         f"{DEBUT_MIN_AVG_RING}.")
    today = world.current_game_date
    fed = await _fed(db, world, federation_id)
    from game_service import league_rules
    await league_rules.check(db, world, federation_id, add_wrestlers=1, add_salary=ROOKIE_SALARY)
    w.is_active, w.debut_date, w.career_phase = True, today, "rookie"
    w.popularity = max(w.popularity or 0, 10)
    db.add(ContractDB(world_id=world.id, wrestler_id=w.id, federation_id=federation_id, salary_weekly=ROOKIE_SALARY,
                      start_date=today, end_date=_days_after(today, 365 * ROOKIE_YEARS), is_exclusive=True))
    t.status, t.finished_date = "called_up", today
    s = await _school(db, world.id, federation_id)
    if s is not None:
        s.graduates = (s.graduates or 0) + 1
    log_event("debut", f"{w.name} is called up from the {fed.short_name or fed.name} school after {t.weeks} weeks.",
              [w.id, federation_id], importance=5)
    await db.flush()
    return t


async def release(db: AsyncSession, world: WorldDB, federation_id: str, trainee_id: str) -> TraineeDB:
    """Let a prospect go. One who trained here leaves as a free agent anyone can sign."""
    t = await _trainee(db, world, federation_id, trainee_id)
    if t.status not in ("scouted", "enrolled"):
        raise ValueError("That prospect has already moved on.")
    w = await db.get(GameWrestlerDB, t.wrestler_id)
    if t.status == "enrolled":
        w.is_active = True
        t.status = "released"
    else:
        t.status = "passed"
    t.finished_date = world.current_game_date
    return t


# ---------------------------------------------------------------------------
# The week in school
# ---------------------------------------------------------------------------

async def _train(db: AsyncSession, world: WorldDB, s: SchoolDB, t: TraineeDB, today: str) -> Optional[str]:
    w = await _wrestler_with_stats(db, t.wrestler_id)
    stats = w.stats
    if stats is None:
        return None
    key = f"school:{stable_key(t.wrestler_id)}:{today}"
    if t.hurt_weeks:
        t.hurt_weeks -= 1
        t.last_report = "Sat out hurt."
        return None
    if _roll(world, key + ":hurt") < HURT_CHANCE:
        t.hurt_weeks = 1 + int(_roll(world, key + ":weeks") * 3)
        t.last_report = f"Hurt in training, out {t.hurt_weeks} weeks."
        return f"{w.name} got hurt in training"
    was_ready = is_ready(t, stats)
    t.weeks += 1
    gain = LEVELS[s.level]["gain"]
    coach = await _wrestler_with_stats(db, s.coach_id) if s.coach_id else None
    coach_psych = (coach.stats.psychology or 0) if coach is not None and coach.stats is not None else 0
    lines = []
    with rng.seeded(rng.world_seed(world), key, world.id):
        for name in TRAINED_STATS:
            cur = getattr(stats, name) or 0
            ceiling = min(t.potential, MAX_STAT_CAP)
            if cur >= ceiling:
                continue
            step = gain + (1 if coach_psych and random.random() < coach_psych / 150 else 0)
            step += 1 if random.random() < 0.15 else 0
            new = min(ceiling, cur + step)
            setattr(stats, name, new)
            if new - cur >= 2:
                lines.append(name.replace("_", " "))
    t.last_report = ("Big week: " + ", ".join(lines[:3]) + ".") if lines else "Steady week."
    if not was_ready and is_ready(t, stats):
        t.last_report += " Ready to call up."
        return f"{w.name} is ready to call up"
    return None


async def _ai_school(db: AsyncSession, world: WorldDB, fed: GameFederationDB, today: str, log_event: Callable) -> list[str]:
    """An AI promotion opens a school when it can afford one, scouts once a month and calls up who's ready."""
    events = []
    s = await _school(db, world.id, fed.id)
    if s is None:
        if (fed.budget or 0) < AI_SCHOOL_BUDGET:
            return events
        await open_school(db, world, fed.id, log_event)
        s = await _school(db, world.id, fed.id)
    for t in list(await _enrolled(db, world.id, fed.id)):
        w_stats = (await _wrestler_with_stats(db, t.wrestler_id)).stats
        if is_ready(t, w_stats):
            await call_up(db, world, fed.id, t.id, log_event)
            events.append(f"{fed.short_name or fed.name} called up a trainee")
    free = LEVELS[s.level]["slots"] - len(await _enrolled(db, world.id, fed.id))
    if free > 0 and int(today[8:10]) <= 7 and (fed.budget or 0) > 20000:
        regions = sorted(REGIONS)
        region = regions[int(_roll(world, f"ai-scout:{stable_key(fed.id)}:{today}") * len(regions))]
        try:
            prospects = await scout(db, world, fed.id, region, "quick")
        except ValueError:
            return events
        best = max(prospects, key=lambda p: (p.report_low + p.report_high, p.id))
        try:
            await enroll(db, world, fed.id, best.id, log_event)
        except ValueError:
            pass
    return events


async def tick(db: AsyncSession, world: WorldDB, game_date: str, log_event: Callable) -> list[str]:
    """Each school day (Thursdays): tuition is paid, trainees train, unsigned prospects drift away."""
    events = []
    for fed in list((await db.scalars(select(GameFederationDB).where(GameFederationDB.world_id == world.id, GameFederationDB.is_active).order_by(GameFederationDB.id))).all()):
        if fed.is_npc:
            events.extend(await _ai_school(db, world, fed, game_date, log_event))
        s = await _school(db, world.id, fed.id)
        if s is None:
            continue
        fed.budget = (fed.budget or 0) - LEVELS[s.level]["weekly"]
        for t in await _enrolled(db, world.id, fed.id):
            note = await _train(db, world, s, t, game_date)
            if note:
                events.append(note)
    cutoff = _days_after(game_date, -PROSPECT_SHELF_DAYS)
    for t in list((await db.scalars(select(TraineeDB).where(TraineeDB.world_id == world.id, TraineeDB.status == "scouted", TraineeDB.scouted_date < cutoff))).all()):
        t.status, t.finished_date = "passed", game_date
    await db.flush()
    return events


# ---------------------------------------------------------------------------
# Reading it
# ---------------------------------------------------------------------------

async def _row(db: AsyncSession, t: TraineeDB) -> dict:
    w = await _wrestler_with_stats(db, t.wrestler_id)
    stats = w.stats
    return {
        "id": t.id, "wrestler_id": w.id, "name": w.name, "age": w.age, "status": t.status,
        "region": REGIONS[t.region]["label"], "report": [t.report_low, t.report_high],
        "ring": round(ring_average(stats), 1), "psychology": getattr(stats, "psychology", 0) or 0,
        "leans": list(REGIONS[t.region]["leans"]), "weeks": t.weeks, "hurt_weeks": t.hurt_weeks,
        "ready": t.status == "enrolled" and is_ready(t, stats), "last_report": t.last_report,
        "scouted_date": t.scouted_date,
        "expires": _days_after(t.scouted_date, PROSPECT_SHELF_DAYS) if t.status == "scouted" else None,
    }


async def view(db: AsyncSession, world: WorldDB, federation_id: str) -> dict:
    s = await _school(db, world.id, federation_id)
    fed = await _fed(db, world, federation_id)
    base = {
        "budget": fed.budget or 0,
        "levels": [{"level": k, **v} for k, v in LEVELS.items()],
        "regions": [{"key": k, "label": v["label"], "leans": list(v["leans"])} for k, v in REGIONS.items()],
        "scouting": [{"key": k, **v} for k, v in SCOUTING.items()],
        "ready_rule": {"weeks": DEBUT_MIN_WEEKS, "ring": DEBUT_MIN_AVG_RING, "psychology": DEBUT_MIN_PSYCHOLOGY},
    }
    if s is None:
        return {**base, "school": None, "scouted": [], "enrolled": [], "alumni": [], "coaches": []}
    coach = await db.get(GameWrestlerDB, s.coach_id) if s.coach_id else None
    rows = list((await db.scalars(select(TraineeDB).where(TraineeDB.world_id == world.id, TraineeDB.federation_id == federation_id, TraineeDB.status.in_(("scouted", "enrolled", "called_up"))).order_by(TraineeDB.scouted_date.desc(), TraineeDB.id))).all())
    today = world.current_game_date
    next_trip = _days_after(s.last_scouted_date, SCOUT_COOLDOWN_DAYS) if s.last_scouted_date else today
    return {
        **base,
        "school": {"level": s.level, "label": LEVELS[s.level]["label"], "slots": LEVELS[s.level]["slots"],
                   "weekly": LEVELS[s.level]["weekly"], "opened": s.opened_date, "graduates": s.graduates or 0,
                   "coach": {"id": coach.id, "name": coach.name, "retired": not coach.is_active} if coach else None,
                   "next_trip": max(next_trip, today)},
        "scouted": [await _row(db, t) for t in rows if t.status == "scouted"],
        "enrolled": [await _row(db, t) for t in rows if t.status == "enrolled"],
        "alumni": [await _row(db, t) for t in rows if t.status == "called_up"][:10],
        "coaches": [{"id": w.id, "name": w.name, "retired": not w.is_active,
                     "psychology": w.stats.psychology if w.stats else 0}
                    for w in await coach_candidates(db, world, federation_id)][:20],
    }
