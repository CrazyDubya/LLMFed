"""Celebrity guests: a famous face on the show to pull in viewers who don't watch wrestling.

A promotion can book one celebrity per show from a pool of fictional stars,
either sitting **ringside** or **involved** in the main event's finish. The
celebrity is paid when the show runs and brings mainstream attention scaled
by their fame (1 to 5):

* attendance rises by 2 points of fill per fame (never past capacity);
* a weekly show's TV rating rises 3% per fame, a PPV's buys 4% per fame.

Being involved doubles the attention, but wrestling fans don't love it: the
show loses a tenth of a star per two fame unless the celebrity is an athlete,
and there's a chance (their risk) the involvement goes wrong on air, which
costs another 0.3 stars. Celebrities lose their pull when overused: a
promotion that had one on either of its previous two shows gets half.

The roll for a botch uses its own seeded generator, so a celebrity never
changes what the rest of the show draws from ``random``.

Everyone in the pool is made up. None is meant to be a real person.
"""

from __future__ import annotations

import hashlib
import random
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.game_models import CelebrityAppearanceDB, GameFederationDB, ShowDB

POOL: Dict[str, Dict] = {
    "dex_harlow": {"name": "Dex Harlow", "known_for": "action film star", "fame": 5, "fee": 60_000,
                   "athlete": False, "risk": 0.15},
    "mina_vale": {"name": "Mina Vale", "known_for": "pop singer", "fame": 5, "fee": 55_000,
                  "athlete": False, "risk": 0.1},
    "brick_duvall": {"name": "Brick Duvall", "known_for": "retired football linebacker", "fame": 4,
                     "fee": 35_000, "athlete": True, "risk": 0.05},
    "jade_okafor": {"name": "Jade Okafor", "known_for": "late-night talk show host", "fame": 4, "fee": 30_000,
                    "athlete": False, "risk": 0.1},
    "viktor_lanz": {"name": "Viktor Lanz", "known_for": "mixed martial arts champion", "fame": 3, "fee": 20_000,
                    "athlete": True, "risk": 0.05},
    "rocco_pinetti": {"name": "Rocco Pinetti", "known_for": "reality TV chef", "fame": 3, "fee": 15_000,
                      "athlete": False, "risk": 0.2},
    "tess_monroe": {"name": "Tess Monroe", "known_for": "stand-up comedian", "fame": 2, "fee": 8_000,
                    "athlete": False, "risk": 0.15},
    "sunny_park": {"name": "Sunny Park", "known_for": "video game streamer", "fame": 2, "fee": 6_000,
                   "athlete": False, "risk": 0.1},
}
ROLES = {"ringside": "Sitting ringside", "involved": "Involved in the main event"}
FILL_PER_FAME = 0.02
TV_PER_FAME = 0.03
PPV_PER_FAME = 0.04
INVOLVED_MULT = 2.0
DISLIKE_PER_TWO_FAME = 0.1
BOTCH_COST = 0.3
FATIGUE_SHOWS = 2
FATIGUE_MULT = 0.5
PPV_PRICE = 49.99


class CelebrityError(ValueError):
    """A celebrity booking that can't be made."""


async def _row(db: AsyncSession, show_id: str) -> Optional[CelebrityAppearanceDB]:
    return (await db.scalars(
        select(CelebrityAppearanceDB)
        .where(CelebrityAppearanceDB.show_id == show_id, CelebrityAppearanceDB.status != "canceled")
        .limit(1)
    )).first()


async def _recent(db: AsyncSession, show: ShowDB) -> bool:
    """Did either of the promotion's previous two shows have a celebrity?"""
    ids = list((await db.scalars(
        select(ShowDB.id)
        .where(
            ShowDB.federation_id == show.federation_id, ShowDB.id != show.id,
            ShowDB.is_completed.is_(True), ShowDB.game_date <= show.game_date,
        )
        .order_by(ShowDB.game_date.desc(), ShowDB.id.desc())
        .limit(FATIGUE_SHOWS)
    )).all())
    if not ids:
        return False
    return (await db.scalar(
        select(CelebrityAppearanceDB.id)
        .where(CelebrityAppearanceDB.show_id.in_(ids), CelebrityAppearanceDB.status == "appeared")
        .limit(1)
    )) is not None


async def book(db: AsyncSession, show: ShowDB, key: str, role: str) -> CelebrityAppearanceDB:
    if show.is_completed or show.is_canceled:
        raise CelebrityError("That show is over.")
    if key not in POOL:
        raise CelebrityError("That celebrity isn't available.")
    if role not in ROLES:
        raise CelebrityError(f"A celebrity can be: {', '.join(ROLES.values()).lower()}.")
    if await _row(db, show.id) is not None:
        raise CelebrityError("This show already has a celebrity booked.")
    row = CelebrityAppearanceDB(world_id=show.world_id, federation_id=show.federation_id, show_id=show.id,
                                celebrity=key, role=role, fee=float(POOL[key]["fee"]), status="booked")
    db.add(row)
    await db.flush()
    return row


async def cancel(db: AsyncSession, show: ShowDB) -> CelebrityAppearanceDB:
    row = await _row(db, show.id)
    if row is None or row.status != "booked":
        raise CelebrityError("No celebrity is booked for this show.")
    row.status = "canceled"
    return row


def _botched(show_id: str, risk: float) -> bool:
    seed = int.from_bytes(hashlib.sha256(f"celebrity:{show_id}".encode()).digest()[:8], "big")
    return random.Random(seed).random() < risk


async def apply_to_show(
    db: AsyncSession, show: ShowDB, fed: Optional[GameFederationDB], ticket_price: float,
) -> Optional[Dict]:
    """After the show's numbers are in: the celebrity's pull, cost and any trouble. Writes the outcome.

    Only a player-run promotion books celebrities, so AI-run shows skip the lookup.
    """
    if fed is None or fed.is_npc is not False:
        return None
    row = await _row(db, show.id)
    if row is None or row.status != "booked":
        return None
    star = POOL.get(row.celebrity)
    if star is None:
        return None
    fame = star["fame"]
    mult = INVOLVED_MULT if row.role == "involved" else 1.0
    tired = await _recent(db, show)
    if tired:
        mult *= FATIGUE_MULT
    capacity = show.capacity or 5000
    before = show.attendance or 0
    show.attendance = min(capacity, before + int(round(capacity * FILL_PER_FAME * fame * mult)))
    extra_gate = round((show.attendance - before) * (ticket_price or 0), 2)
    show.gate_revenue = round((show.gate_revenue or 0) + extra_gate, 2)
    fed.weekly_revenue = (fed.weekly_revenue or 0) + extra_gate - row.fee
    extra_buys = 0
    if show.show_type == "ppv" and show.ppv_buys:
        extra_buys = int(round(show.ppv_buys * PPV_PER_FAME * fame * mult))
        show.ppv_buys += extra_buys
        fed.weekly_revenue += extra_buys * PPV_PRICE
    if show.show_type == "weekly" and show.tv_rating:
        show.tv_rating = round(show.tv_rating * (1 + TV_PER_FAME * fame * mult), 2)
    rating_change = 0.0
    botched = False
    if row.role == "involved":
        if not star["athlete"]:
            rating_change -= DISLIKE_PER_TWO_FAME * fame / 2
        botched = _botched(show.id, star["risk"])
        if botched:
            rating_change -= BOTCH_COST
    if rating_change and show.overall_rating is not None:
        show.overall_rating = round(max(0.0, show.overall_rating + rating_change), 1)
    if botched:
        line = f"{star['name']}'s big moment on {show.name} went wrong on live TV."
    else:
        line = f"{star['name']} ({star['known_for']}) was {ROLES[row.role].lower()} on {show.name}."
    if tired:
        line += " Fans have seen a lot of celebrities lately, so the buzz was smaller."
    outcome = {"attendance_added": show.attendance - before, "gate_added": extra_gate, "buys_added": extra_buys,
               "rating_change": round(rating_change, 2), "botched": botched, "fatigued": tired, "line": line}
    row.status, row.outcome = "appeared", outcome
    return outcome


def serialize(row: Optional[CelebrityAppearanceDB]) -> Optional[Dict]:
    if row is None:
        return None
    star = POOL.get(row.celebrity, {})
    return {"id": row.id, "show_id": row.show_id, "celebrity": row.celebrity, "name": star.get("name"),
            "known_for": star.get("known_for"), "role": row.role, "role_label": ROLES.get(row.role),
            "fee": row.fee, "status": row.status, "outcome": row.outcome}


async def options(db: AsyncSession, show: ShowDB) -> Dict:
    """The pool, what's booked for this show, and whether fans are tired of celebrities."""
    pool: List[Dict] = [{"key": k, **{f: v for f, v in s.items()}} for k, s in POOL.items()]
    pool.sort(key=lambda s: (-s["fame"], s["fee"], s["key"]))
    return {"show_id": show.id, "booked": serialize(await _row(db, show.id)), "pool": pool,
            "roles": [{"key": k, "label": v} for k, v in ROLES.items()], "fatigued": await _recent(db, show)}
