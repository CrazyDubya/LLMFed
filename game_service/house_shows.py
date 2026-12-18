"""House shows: the untelevised loop.

A house show is a cheap night in one market, off TV. It doesn't touch the
TV rating, prestige or the fans' mood about the TV product, and nothing that
happens there ends a feud. What it does:

- earns that market's gate at lower ticket prices, in a cheaper building;
- grows the promotion's strength in that market faster than a TV taping;
- sells merch to the people in the building;
- shakes off ring rust for everyone who worked;
- lets you try pairings: each match's rating says whether it's worth a TV slot.
"""

from __future__ import annotations

from typing import Iterable, Optional


from game_service import lifecycle_constants as LC
from models.game_models import GameFederationDB, GameWrestlerDB, MatchParticipantDB, ShowDB, ShowSegmentDB
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

HOUSE_SHOW = "house_show"

VENUE_COST_FACTOR = 0.4  # no TV truck, no pyro
TICKET_FACTOR = 0.6
REGION_WEIGHT = 2.0  # how much the local market decides the crowd
MARKET_GROWTH_FACTOR = 1.5
MERCH_PER_HEAD = 4.0
TV_WORTHY_RATING = 3.5
NEEDS_WORK_RATING = 2.5


def is_house(show: Optional[ShowDB]) -> bool:
    return show is not None and show.show_type == HOUSE_SHOW


def venue_cost(cost: Optional[float]) -> Optional[float]:
    return None if cost is None else round(cost * VENUE_COST_FACTOR, 2)


def verdict(rating: Optional[float]) -> str:
    if rating is None:
        return "didn't happen"
    if rating >= TV_WORTHY_RATING:
        return "worth a TV slot"
    if rating < NEEDS_WORK_RATING:
        return "needs work"
    return "solid"


async def _pairings(db: AsyncSession, segments: Iterable[ShowSegmentDB]) -> tuple[list[dict], set[str]]:
    from models.game_models import MatchDB
    out, worked = [], set()
    for seg in sorted(segments, key=lambda s: s.position):
        if seg.segment_type != "match" or not seg.match_id:
            continue
        match = await db.get(MatchDB, seg.match_id)
        ids = [p.wrestler_id for p in await db.scalars(select(MatchParticipantDB).where(MatchParticipantDB.match_id == seg.match_id, MatchParticipantDB.role == "competitor").order_by(MatchParticipantDB.wrestler_id))]
        if not ids:
            continue
        worked.update(ids)
        names = {w.id: w.name for w in await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.id.in_(ids)))}
        rating = match.match_rating if match is not None and match.is_completed else None
        out.append({"match_id": seg.match_id, "wrestler_ids": ids, "wrestlers": [names.get(i, "?") for i in ids],
                    "rating": rating, "verdict": verdict(rating)})
    return out, worked


async def wrap_up(db: AsyncSession, show: ShowDB, fed: GameFederationDB, segments: list[ShowSegmentDB],
            attendance: int) -> dict:
    """After a house show: the market, the merch, ring rust and what each pairing showed."""
    from game_service import merch_service
    from game_service.inter_federation_service import grow_show_market

    pairings, worked = await _pairings(db, segments)

    before = (fed.regional_strength or {}).get(show.region, 50) if show.region else None
    if show.region:
        grow_show_market(fed, show.region, show.overall_rating or 0,
                         attendance / (show.capacity or 5000), factor=MARKET_GROWTH_FACTOR)
    after = (fed.regional_strength or {}).get(show.region, 50) if show.region else None

    merch = round(attendance * MERCH_PER_HEAD, 2)
    paid = await merch_service.after_show(db, fed, show.game_date, merch, worked)
    fed.weekly_revenue = (fed.weekly_revenue or 0.0) + merch - paid

    rusty = []
    for w in await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.id.in_(worked)).order_by(GameWrestlerDB.name)):
        if (w.ring_rust_days or 0) > LC.RING_RUST_NO_PENALTY_DAYS:
            rusty.append(w.name)
        w.ring_rust_days = 0
        w.last_booked_date = show.game_date

    return {
        "house_show": True,
        "region": show.region,
        "market_strength": None if after is None else {"before": before, "after": after},
        "merch_revenue": merch,
        "merch_paid_to_talent": paid,
        "segments": {},  # the TV audience's fan segments don't move
        "rust_shaken_off": rusty,
        "pairings": pairings,
    }
