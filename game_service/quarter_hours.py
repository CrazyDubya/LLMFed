"""Quarter-hour ratings: how many viewers each segment of a TV show held or lost.

A weekly TV show used to end with one rating and nothing more. Now the
show's audience is walked segment by segment: a strong segment holds and
grows the audience, a weak one loses it. The chart is stored on the show,
the segment that gained most and the one that lost most are marked, and the
wrestlers in them gain or lose a point of popularity, so the numbers feed
who gets pushed.

The walk ends on the show's TV rating, so the chart explains the number the
show already got rather than inventing a second one. A rating point is
treated as a million viewers.

Only TV shows (those with a TV rating) get a chart; PPV buys and house-show
gates are settled before the first bell.
"""

from __future__ import annotations


from models.game_models import (
    GameWrestlerDB, MatchParticipantDB, PromoDB, ShowDB, ShowSegmentDB,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

VIEWERS_PER_POINT = 1_000_000
MAX_SWING = 0.12          # no single segment moves the audience more than 12%
POPULARITY_NUDGE = 1      # for the wrestlers in the best and worst segment
MIN_SWING_FOR_NUDGE = 0.02

REACTION_SHIFT = {"pop": 0.02, "heat": 0.015, "mixed": 0.0, "silence": -0.03, "rejected": -0.04}


async def segment_people(db: AsyncSession, seg: ShowSegmentDB) -> list[str]:
    if seg.match_id:
        return [p.wrestler_id for p in await db.scalars(select(MatchParticipantDB).filter_by(match_id=seg.match_id).order_by(MatchParticipantDB.id))]
    if seg.promo_id:
        promo = await db.get(PromoDB, seg.promo_id)
        return [w for w in (promo.wrestler_id, promo.target_wrestler_id) if w] if promo else []
    angle = getattr(seg, "angle", None) or {}
    return [w for w in (angle.get("wrestler_id"), angle.get("target_wrestler_id")) if w]


async def _label(db: AsyncSession, seg: ShowSegmentDB, people: list[str]) -> str:
    if seg.match_id and people:
        by_id = {w.id: w.name for w in await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.id.in_(people)))}
        names = [by_id[w] for w in people if w in by_id]
        return " vs ".join(names) if seg.segment_type == "match" else ", ".join(names)
    return seg.description or seg.segment_type.capitalize()


def swing(seg: ShowSegmentDB, star: int, index: int, total: int) -> float:
    """The share of the audience a segment adds (positive) or loses (negative)."""
    rating = seg.rating if seg.rating is not None else 2.5
    change = (rating - 3.0) * 0.04
    change += REACTION_SHIFT.get(seg.crowd_reaction or "mixed", 0.0)
    if star >= 80:
        change += 0.02
    elif star < 35:
        change -= 0.01
    if index == total - 1 and total > 1:
        change += 0.03            # people tune in for the main event
    elif 0 < index < total - 1:
        change -= 0.01            # the mid-card always leaks a little
    return max(-MAX_SWING, min(MAX_SWING, change))


async def build(db: AsyncSession, show: ShowDB, segments: list[ShowSegmentDB]) -> list[dict] | None:
    if not show.tv_rating:
        return None
    ran = [s for s in sorted(segments, key=lambda s: s.position) if s.is_completed and s.rating is not None]
    if not ran:
        return None
    rows, level, minute = [], 1.0, 0
    for i, seg in enumerate(ran):
        people = await segment_people(db, seg)
        pops = [w.popularity or 0 for w in await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.id.in_(people)))] \
            if people else []
        change = swing(seg, max(pops, default=50), i, len(ran))
        level *= 1 + change
        rows.append({"segment_id": seg.id, "position": seg.position, "label": await _label(db, seg, people),
                     "segment_type": seg.segment_type, "minute": minute, "level": level,
                     "change": round(change, 3), "wrestler_ids": people})
        minute += seg.actual_duration_minutes or seg.planned_duration_minutes or 10
    # Scale so the show ends on its rating: the chart explains the number.
    final = show.tv_rating * VIEWERS_PER_POINT
    scale = final / rows[-1]["level"]
    before = round(scale)
    for row in rows:
        viewers = round(row.pop("level") * scale)
        row["viewers"] = viewers
        row["delta"] = viewers - before
        before = viewers
    best = max(rows, key=lambda r: r["delta"])
    worst = min(rows, key=lambda r: r["delta"])
    if best["delta"] > 0:
        best["mark"] = "gained_most"
    if worst["delta"] < 0 and worst is not best:
        worst["mark"] = "lost_most"
    return rows


async def apply(db: AsyncSession, show: ShowDB, segments: list[ShowSegmentDB], events: list[str]) -> None:
    rows = await build(db, show, segments)
    show.quarter_hours = rows
    if not rows:
        return
    for row in rows:
        mark = row.get("mark")
        if mark is None or abs(row["change"]) < MIN_SWING_FOR_NUDGE:
            continue
        nudge = POPULARITY_NUDGE if mark == "gained_most" else -POPULARITY_NUDGE
        for w in await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.id.in_(row["wrestler_ids"]))):
            w.popularity = max(0, min(100, (w.popularity or 50) + nudge))
        verb = "drew" if mark == "gained_most" else "lost"
        events.append(f"{row['label']} {verb} the most viewers ({row['delta']:+,}).")
