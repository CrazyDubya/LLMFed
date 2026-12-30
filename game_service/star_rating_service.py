"""Your own star ratings: rate any match you've seen, and see where you and the game disagree.

A rating is yours alone: half stars from 0 to 5, changed or taken back
whenever you like. It changes nothing in the world. Others in the world see
only the average, once :data:`SHARED_FROM` of them have rated the same match.
A per-world note holds up to :data:`KEPT` ratings a person, the oldest going first.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from game_service import world_notes
from models.game_models import GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB

KEY = "star_ratings"
KEPT, SHARED_FROM, LISTED = 1000, 2, 10


class StarRatingError(ValueError):
    """Can't be done; the text says why."""


def _all(db: Session, world_id: str) -> Dict[str, Dict[str, float]]:
    return {user: dict(rows) for user, rows in world_notes.load(db, world_id, KEY).items()}


def rate(db: Session, match: MatchDB, user_id: str, stars: Optional[float]) -> None:
    """Rate a finished match, or take your rating back with None."""
    if not match.is_completed:
        raise StarRatingError("That match hasn't happened yet.")
    everybody = _all(db, match.world_id)
    mine = everybody.get(user_id, {})
    mine.pop(match.id, None)  # so a changed rating counts as the newest
    if stars is not None:
        if not 0 <= stars <= 5 or stars * 2 != int(stars * 2):
            raise StarRatingError("Rate it from 0 to 5, in halves.")
        mine[match.id] = float(stars)
    everybody[user_id] = dict(list(mine.items())[-KEPT:])
    world_notes.save(db, match.world_id, KEY, everybody)


def of(db: Session, match: MatchDB, user_id: str) -> Dict[str, Any]:
    """Your rating of a match next to the game's, and everybody's average once there are a few."""
    return of_many(db, match.world_id, [match], user_id)[match.id]


def of_many(db: Session, world_id: str, matches: Iterable[MatchDB], user_id: str) -> Dict[str, Dict[str, Any]]:
    """:func:`of` for matches of one world, by match id, reading the ratings once."""
    everybody = _all(db, world_id)
    mine = everybody.get(user_id, {})
    out: Dict[str, Dict[str, Any]] = {}
    for match in matches:
        given = [rows[match.id] for rows in everybody.values() if match.id in rows]
        out[match.id] = {
            "match_id": match.id, "yours": mine.get(match.id), "game": match.match_rating,
            "average": round(sum(given) / len(given), 2) if len(given) >= SHARED_FROM else None, "raters": len(given),
        }
    return out


def view(db: Session, world_id: str, user_id: str) -> Dict[str, Any]:
    """Your list: your favorites, where you and the game are furthest apart, and which way you lean."""
    mine = _all(db, world_id).get(user_id, {})
    rows: List[Dict[str, Any]] = []
    if mine:
        names: Dict[str, List[str]] = {}
        for mid, name in db.query(MatchParticipantDB.match_id, GameWrestlerDB.name).join(
                GameWrestlerDB, GameWrestlerDB.id == MatchParticipantDB.wrestler_id).filter(
                MatchParticipantDB.match_id.in_(mine), MatchParticipantDB.role == "competitor").order_by(MatchParticipantDB.id):
            names.setdefault(mid, []).append(name)
        for match, show in db.query(MatchDB, ShowDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(
                ShowDB, ShowDB.id == ShowSegmentDB.show_id).filter(MatchDB.id.in_(mine)):
            game = match.match_rating
            rows.append({"match_id": match.id, "show_id": show.id, "show": show.name, "date": show.game_date,
                         "names": names.get(match.id, []), "yours": mine[match.id], "game": game,
                         "apart": round(mine[match.id] - game, 2) if game is not None else None})
    apart = [r["apart"] for r in rows if r["apart"] is not None]
    return {
        "count": len(rows), "lean": round(sum(apart) / len(apart), 2) if apart else None,
        "favorites": sorted(rows, key=lambda r: (-r["yours"], -(r["game"] or 0), r["date"], r["match_id"]))[:LISTED],
        "arguments": [r for r in sorted(rows, key=lambda r: (-abs(r["apart"] or 0), r["date"], r["match_id"]))
                      if abs(r["apart"] or 0) >= 1][:LISTED],
    }
