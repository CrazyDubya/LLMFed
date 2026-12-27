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

from sqlalchemy.orm import Session

from game_service import lookups
from models.defaults import unless_none
from models.game_models import (
    GameWrestlerDB, MatchParticipantDB, PromoDB, ShowDB, ShowSegmentDB,
)

VIEWERS_PER_POINT = 1_000_000
MAX_SWING = 0.12          # no single segment moves the audience more than 12%
POPULARITY_NUDGE = 1      # for the wrestlers in the best and worst segment
MIN_SWING_FOR_NUDGE = 0.02

REACTION_SHIFT = {"pop": 0.02, "heat": 0.015, "mixed": 0.0, "silence": -0.03, "rejected": -0.04}


def segment_people(db: Session, seg: ShowSegmentDB, casts: dict[str, list[str]] | None = None) -> list[str]:
    if seg.match_id and casts is not None:
        return casts.get(seg.match_id, [])
    if seg.match_id:
        return [p.wrestler_id for p in db.query(MatchParticipantDB).filter_by(match_id=seg.match_id)
                .order_by(MatchParticipantDB.id)]
    if seg.promo_id:
        promo = db.get(PromoDB, seg.promo_id)
        return [w for w in (promo.wrestler_id, promo.target_wrestler_id) if w] if promo else []
    from game_service.angle_service import cast_ids
    return cast_ids(getattr(seg, "angle", None))


def _label(seg: ShowSegmentDB, people: list[str], wrestlers: dict[str, GameWrestlerDB]) -> str:
    if seg.match_id and people:
        names = [wrestlers[w].name for w in people if w in wrestlers]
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


def build(db: Session, show: ShowDB, segments: list[ShowSegmentDB]) -> list[dict] | None:
    if not show.tv_rating:
        return None
    ran = [s for s in sorted(segments, key=lambda s: s.position) if s.is_completed and s.rating is not None]
    if not ran:
        return None
    casts: dict[str, list[str]] = {}
    for match_id, wid in db.query(MatchParticipantDB.match_id, MatchParticipantDB.wrestler_id).filter(
        MatchParticipantDB.match_id.in_({s.match_id for s in ran if s.match_id}),
    ).order_by(MatchParticipantDB.id):
        casts.setdefault(match_id, []).append(wid)
    seen_in = [segment_people(db, seg, casts) for seg in ran]
    wrestlers = lookups.by_ids(db, GameWrestlerDB, (wid for people in seen_in for wid in people))
    rows, level, minute = [], 1.0, 0
    for i, (seg, people) in enumerate(zip(ran, seen_in)):
        pops = [wrestlers[wid].popularity or 0 for wid in people if wid in wrestlers]
        change = swing(seg, max(pops, default=50), i, len(ran))
        level *= 1 + change
        rows.append({"segment_id": seg.id, "position": seg.position, "label": _label(seg, people, wrestlers),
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


def apply(db: Session, show: ShowDB, segments: list[ShowSegmentDB], events: list[str]) -> None:
    rows = build(db, show, segments)
    show.quarter_hours = rows
    if not rows:
        return
    for row in rows:
        mark = row.get("mark")
        if mark is None or abs(row["change"]) < MIN_SWING_FOR_NUDGE:
            continue
        nudge = POPULARITY_NUDGE if mark == "gained_most" else -POPULARITY_NUDGE
        for w in lookups.by_ids(db, GameWrestlerDB, row["wrestler_ids"]).values():
            w.popularity = max(0, min(100, unless_none(w.popularity, 50) + nudge))
        verb = "drew" if mark == "gained_most" else "lost"
        events.append(f"{row['label']} {verb} the most viewers ({row['delta']:+,}).")
