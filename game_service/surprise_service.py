"""Surprises: secret debuts, returns and one-night legend appearances.

A promoter books a surprise as an angle (interview, backstage confrontation or
attack) on an upcoming card, with the surprise wrestler as its lead. Until the
show runs, the card shows "Surprise appearance" to everyone who can't book
that show, and the wrestler's name stays off it.

What kind of surprise it is comes from the wrestler:

- debut: signed to this promotion and never booked since signing;
- return: signed here and off TV for at least ``RETURN_DAYS``;
- legend: retired. A legend works one night for an appearance fee and goes
  back to retirement.

The pop depends on whether the press found out. Each day before the show,
a dirt sheet writer with sources inside the promotion may run the story
(more likely the better their sources and the longer the secret has to
keep). A leaked surprise still happens, but the crowd knew it was coming and
the pop is half. Everything rolls from the world seed.

On the night the pop lifts the segment's rating and the show's momentum, and a
debut or return gains popularity from it.
"""

from __future__ import annotations

import random
from datetime import date
from typing import Callable, List, Optional, Tuple


from game_service import rng
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, ShowDB, ShowSegmentDB, WorldDB,
)
from models.ids import stable_key
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

KINDS = ("debut", "return", "legend")
HIDDEN_DESCRIPTION = "Surprise appearance"
RETURN_DAYS = 30
MAX_LEAD_DAYS = 60  # a surprise can be booked up to this far ahead

# Leaks: a daily chance per planned surprise.
LEAK_BASE = 0.01
LEAK_PER_SOURCE = 0.0006  # a writer with 50 sources adds 3% a day

# Pop, in points; a leak halves it.
POP_BASE = {"debut": 8, "return": 10, "legend": 15}
LEAK_FACTOR = 0.5
RATING_PER_POP = 1 / 20  # 20 points of pop = one more star on the segment
MAX_RATING_BONUS = 1.5
MOMENTUM_PER_POP = 1 / 3
POPULARITY_PER_POP = 1 / 5
LEGEND_FEE_PER_POPULARITY = 100.0


def _roll(world: Optional[WorldDB], label: str) -> float:
    """A draw from the world seed that leaves the shared random stream alone."""
    seed = rng.world_seed(world) if world is not None else None
    if seed is None:  # unseeded worlds still differ from one another
        label = f"{label}:{world.id if world is not None else ''}"
    return random.Random(rng.derive(seed or 0, label)).random()


def _days(start: str, end: str) -> Optional[int]:
    try:
        return (date.fromisoformat(end) - date.fromisoformat(start)).days
    except (TypeError, ValueError):
        return None


async def _contract(db: AsyncSession, wrestler_id: str, federation_id: str) -> Optional[ContractDB]:
    return (await db.scalars(select(ContractDB).where(ContractDB.wrestler_id == wrestler_id, ContractDB.federation_id == federation_id, ContractDB.status == "active").order_by(ContractDB.start_date.desc()))).first()


async def kind_for(db: AsyncSession, wrestler: GameWrestlerDB, federation_id: str, game_date: str) -> Optional[str]:
    """Which surprise this wrestler can be for this promotion on this date, or None."""
    if wrestler.retirement_date:
        return "legend"
    if not wrestler.is_active:
        return None
    contract = await _contract(db, wrestler.id, federation_id)
    if contract is None:
        return None
    last = wrestler.last_booked_date
    if last is None or (contract.start_date and last < contract.start_date):
        return "debut"
    away = _days(last, game_date)
    if away is not None and away >= RETURN_DAYS:
        return "return"
    return None


async def why_not(db: AsyncSession, wrestler: GameWrestlerDB, federation_id: str, game_date: str) -> str:
    if not wrestler.is_active and not wrestler.retirement_date:
        return f"{wrestler.name} isn't available."
    if await _contract(db, wrestler.id, federation_id) is None:
        return f"{wrestler.name} isn't signed to this promotion. Sign them first, or pick a retired legend."
    return (f"{wrestler.name} has been on TV lately. A surprise needs a debut, someone off TV for "
            f"{RETURN_DAYS}+ days, or a retired legend.")


def surprise_of(seg: ShowSegmentDB) -> Optional[dict]:
    return (seg.angle or {}).get("surprise")


async def book(db: AsyncSession, show: ShowDB, kind: str, wrestler_id: str, target_wrestler_id: Optional[str] = None,
         *, position: Optional[int] = None, booked_by_federation_id: Optional[str] = None) -> ShowSegmentDB:
    """Put a surprise on an upcoming card, as an angle led by the surprise wrestler."""
    from game_service import show_service

    federation_id = booked_by_federation_id or show.federation_id
    wrestler = await db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None or wrestler.world_id != show.world_id:
        raise ValueError("Wrestler not found in this world")
    surprise = await kind_for(db, wrestler, federation_id, show.game_date)
    if surprise is None:
        raise ValueError(await why_not(db, wrestler, federation_id, show.game_date))
    world = await db.get(WorldDB, show.world_id)
    lead = _days(world.current_game_date, show.game_date) if world else None
    if lead is not None and lead > MAX_LEAD_DAYS:
        raise ValueError(f"Book a surprise at most {MAX_LEAD_DAYS} days ahead; secrets don't keep longer.")
    if any((surprise_of(s) or {}).get("wrestler_id") == wrestler_id for s in await planned(db, show.world_id)):
        raise ValueError(f"{wrestler.name} is already a surprise on another card.")
    seg = await show_service.book_angle_segment(
        db, show.id, kind, wrestler_id, target_wrestler_id, description=HIDDEN_DESCRIPTION,
        position=position, booked_by_federation_id=booked_by_federation_id,
    )
    _attach(seg, surprise, wrestler_id, federation_id, world.current_game_date if world else show.game_date)
    await db.flush()
    return seg


def _attach(seg: ShowSegmentDB, surprise: str, wrestler_id: str, federation_id: str, booked_on: str) -> None:
    seg.angle = {**(seg.angle or {}), "surprise": {
        "type": surprise, "wrestler_id": wrestler_id, "federation_id": federation_id,
        "booked_on": booked_on, "leaked_by": None, "leaked_on": None, "revealed": False,
    }}


async def planned(db: AsyncSession, world_id: str) -> List[ShowSegmentDB]:
    """Surprise segments on cards that haven't run yet."""
    rows = list((await db.scalars(select(ShowSegmentDB).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id).where(ShowDB.world_id == world_id, ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False), ShowSegmentDB.is_completed.is_(False), ShowSegmentDB.angle.isnot(None)).order_by(ShowDB.game_date, ShowSegmentDB.id))).all())
    return [seg for seg in rows if surprise_of(seg) and not surprise_of(seg).get("revealed")]


# -- leaks ------------------------------------------------------------------------

async def leak_chance(db: AsyncSession, world_id: str, federation_id: str) -> Tuple[float, Optional[object]]:
    """Today's chance the press runs this promotion's surprise, and the writer most likely to."""
    from game_service import press_service
    writers = await press_service.reporters(db, world_id)
    best = max(writers, key=lambda r: ((r.sources or {}).get(federation_id, 0), r.key), default=None)
    sources = (best.sources or {}).get(federation_id, 0) if best else 0
    return LEAK_BASE + LEAK_PER_SOURCE * sources, best


async def tick(db: AsyncSession, world: WorldDB, game_date: str, log_event: Callable) -> List[str]:
    """Each day, the press may find out about a planned surprise."""
    from game_service import press_service
    lines = []
    for seg in await planned(db, world.id):
        info = dict(surprise_of(seg))
        if info.get("leaked_by"):
            continue
        show = await db.get(ShowDB, seg.show_id)
        if show is None or show.game_date < game_date:
            continue
        chance, writer = await leak_chance(db, world.id, info["federation_id"])
        if _roll(world, f"surprise-leak:{stable_key(seg.id)}:{game_date}") >= chance:
            continue
        wrestler = await db.get(GameWrestlerDB, info["wrestler_id"])
        fed = await db.get(GameFederationDB, info["federation_id"])
        name = wrestler.name if wrestler else "a big name"
        fed_name = (fed.short_name or fed.name) if fed else "a promotion"
        what = {"debut": "debut for", "return": "return at", "legend": "make a one-night appearance at"}[info["type"]]
        source = writer.outlet if writer else "Rumor mill"
        byline = f"{writer.name}, {writer.outlet}" if writer else "the rumor mill"
        await press_service._post(
            db, world.id, game_date, f"Spoiler: {name} expected to {what} {show.name}",
            f"Word from {byline} is that {name} will {what} {fed_name}'s {show.name} on {show.game_date}.",
            category="rumors", source=source, kayfabe=False,
            related=[info["federation_id"], info["wrestler_id"], show.id],
        )
        info.update(leaked_by=writer.key if writer else "rumor", leaked_on=game_date)
        seg.angle = {**seg.angle, "surprise": info}
        line = f"The press found out about the surprise planned for {show.name}: {name}."
        log_event("surprise_leaked", line, [info["wrestler_id"]], 5)
        lines.append(line)
    if lines:
        await db.flush()
    return lines


# -- on the night -------------------------------------------------------------------

def pop(db: AsyncSession, info: dict, wrestler: GameWrestlerDB) -> int:
    base = POP_BASE[info["type"]]
    popularity = wrestler.popularity or 0
    if info["type"] == "legend":
        points = base + popularity / 5
    elif info["type"] == "return":
        away = info.get("away_days") or RETURN_DAYS
        points = base + min(10, away // 14) + popularity / 10
    else:
        points = base + popularity / 10
    if info.get("leaked_by"):
        points *= LEAK_FACTOR
    return int(round(points))


async def prepare(db: AsyncSession, seg: ShowSegmentDB, show: ShowDB) -> None:
    """Just before the segment runs: put the real line on the card."""
    info = surprise_of(seg)
    if not info or info.get("revealed"):
        return
    wrestler = await db.get(GameWrestlerDB, info["wrestler_id"])
    if wrestler is None:
        return
    target = await db.get(GameWrestlerDB, (seg.angle or {}).get("target_wrestler_id") or "")
    opener = {"debut": f"Debut! {wrestler.name} arrives",
              "return": f"{wrestler.name} is back",
              "legend": f"Legend {wrestler.name} appears for one night"}[info["type"]]
    kind = (seg.angle or {}).get("kind")
    if target is not None:
        opener += {"attack": f" and attacks {target.name}", "backstage": f" and confronts {target.name}",
                   "interview": f" and calls out {target.name}"}.get(kind, "")
    seg.description = opener
    if info["type"] == "return" and wrestler.last_booked_date:
        info = {**info, "away_days": _days(wrestler.last_booked_date, show.game_date)}
        seg.angle = {**seg.angle, "surprise": info}


async def reveal(db: AsyncSession, seg: ShowSegmentDB, show: ShowDB, rating: float,
           log_event: Callable) -> Tuple[float, int, List[str]]:
    """After the angle runs: the pop. Returns (new rating, momentum change, lines)."""
    info = dict(surprise_of(seg) or {})
    if not info or info.get("revealed"):
        return rating, 0, []
    wrestler = await db.get(GameWrestlerDB, info["wrestler_id"])
    if wrestler is None:
        return rating, 0, []
    points = pop(db, info, wrestler)
    bonus = min(MAX_RATING_BONUS, points * RATING_PER_POP)
    new_rating = round(min(5.0, rating + bonus), 2)
    seg.rating = new_rating
    seg.crowd_reaction = "pop" if points >= 10 else seg.crowd_reaction
    lines = []
    if info["type"] == "legend":
        fed = await db.get(GameFederationDB, info["federation_id"])
        fee = round((wrestler.popularity or 0) * LEGEND_FEE_PER_POPULARITY, 2)
        if fed is not None:
            fed.budget = (fed.budget or 0) - fee
        info["fee"] = fee
    else:
        wrestler.popularity = min(100, (wrestler.popularity or 0) + int(round(points * POPULARITY_PER_POP)))
        wrestler.last_booked_date = show.game_date
    if info.get("leaked_by"):
        lines.append(f"The crowd saw {wrestler.name} coming after the leak; the pop was half what it could have been.")
    else:
        lines.append(f"Nobody saw {wrestler.name} coming. The building came unglued.")
    info.update(revealed=True, pop=points, rating_bonus=round(bonus, 2))
    seg.angle = {**seg.angle, "surprise": info}
    log_event(f"surprise_{info['type']}", f"{seg.description}.", [wrestler.id], 7)
    await db.flush()
    return new_rating, int(round(points * MOMENTUM_PER_POP)), lines


def public_view(seg: ShowSegmentDB) -> bool:
    """Whether the cast of this segment is hidden from people who can't book the show."""
    info = surprise_of(seg)
    return bool(info and not info.get("revealed"))


# -- AI promotions ----------------------------------------------------------------------

NPC_CHANCE = 0.25


async def npc_pick(db: AsyncSession, show: ShowDB, used: set) -> Optional[Tuple[GameWrestlerDB, Optional[GameWrestlerDB], str]]:
    """A debut or return the AI booker could spring tonight, who they'd go after, and which it is. Two reads."""
    rows = list((await db.execute(select(GameWrestlerDB, ContractDB.start_date).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).where(ContractDB.federation_id == show.federation_id, ContractDB.status == "active", GameWrestlerDB.is_active.is_(True), GameWrestlerDB.is_injured.is_(False)).order_by(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id))).all())
    taken = {(surprise_of(s) or {}).get("wrestler_id") for s in await planned(db, show.world_id)}
    for wrestler, signed in rows:
        if wrestler.id in used or wrestler.id in taken or (wrestler.popularity or 0) < 50:
            continue
        last = wrestler.last_booked_date
        away = _days(last, show.game_date) if last else None
        fresh = last is None or (signed and last < signed)
        if not fresh and (away is None or away < RETURN_DAYS):
            continue
        rivals = [w for w, _ in rows if w.id != wrestler.id and w.id not in used and w.alignment != wrestler.alignment]
        return wrestler, (rivals[0] if rivals else None), "debut" if fresh else "return"
    return None


async def npc_surprise(db: AsyncSession, show: ShowDB, used: set, position: int) -> Optional[ShowSegmentDB]:
    if _roll(await db.get(WorldDB, show.world_id), f"npc-surprise:{stable_key(show.id)}") >= NPC_CHANCE:
        return None
    pick = await npc_pick(db, show, used)
    if pick is None:
        return None
    wrestler, target, surprise = pick
    from game_service import angle_service, brand_service
    ids = {wrestler.id} | ({target.id} if target else set())
    try:
        await brand_service.check_booking(db, show, ids)
    except ValueError:
        return None
    kind = "attack" if target is not None else "interview"
    seg = await angle_service.add_to_card(db, show, kind, wrestler, target, position=position,
                                    description=HIDDEN_DESCRIPTION)
    _attach(seg, surprise, wrestler.id,
            show.federation_id, show.game_date)
    await db.flush()
    return seg


def describe_for(seg: ShowSegmentDB) -> str:
    return HIDDEN_DESCRIPTION if public_view(seg) else (seg.description or HIDDEN_DESCRIPTION)
