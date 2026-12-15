"""Pick'em: call who wins each match on an upcoming show, then climb the world's leaderboard.

Anyone who plays or watches a world can pick. The promoter booking a show can't
pick on it, because they set the planned finish. Picks can change until the show
runs; then each is scored once: right (1 point, 2 for calling an underdog),
wrong, or void when the match has no winner or the show is called off.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from game_service.promoter_deal_service import joint_deal
from models.core_models import PlayerDB, UserDB
from models.show_models import MatchDB, MatchParticipantDB, PickemPickDB, ShowDB, ShowSegmentDB
from models.wrestler_models import GameWrestlerDB

POINTS_RIGHT = 1
POINTS_UNDERDOG = 2
# A side is an underdog when its average popularity trails the strongest other side by this much.
UNDERDOG_GAP = 10
LEADERBOARD_SIZE = 25


class PickemError(ValueError):
    """A pick that can't be made; the message says why."""


def _competitors(db: Session, match_id: str) -> List[MatchParticipantDB]:
    return db.query(MatchParticipantDB).filter(
        MatchParticipantDB.match_id == match_id,
        MatchParticipantDB.role == "competitor",
    ).order_by(MatchParticipantDB.id).all()


def _sides(match: MatchDB, competitors: List[MatchParticipantDB]) -> List[List[MatchParticipantDB]]:
    """Group tag, mixed-tag, and handicap competitors by booked team, when available."""
    if match.match_type in ("tag_team", "mixed_tag", "handicap") and all(p.booked_team is not None for p in competitors):
        teams: Dict[int, List[MatchParticipantDB]] = {}
        for p in competitors:
            teams.setdefault(p.booked_team, []).append(p)
        return list(teams.values())
    return [[p] for p in competitors]


def _popularity(db: Session, wrestler_ids: List[str]) -> Dict[str, int]:
    rows = db.query(GameWrestlerDB.id, GameWrestlerDB.popularity).filter(
        GameWrestlerDB.id.in_(wrestler_ids)).all()
    return {r.id: (r.popularity or 0) for r in rows}


def _names(db: Session, wrestler_ids: List[str]) -> Dict[str, str]:
    if not wrestler_ids:
        return {}
    return dict(db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(GameWrestlerDB.id.in_(wrestler_ids)).all())


def _is_underdog(db: Session, sides: List[List[MatchParticipantDB]], wrestler_id: str) -> bool:
    pop = _popularity(db, [p.wrestler_id for side in sides for p in side])

    def strength(side):
        return sum(pop.get(p.wrestler_id, 0) for p in side) / len(side)

    mine = next(side for side in sides if any(p.wrestler_id == wrestler_id for p in side))
    others = [strength(side) for side in sides if side is not mine]
    return bool(others) and strength(mine) <= max(others) - UNDERDOG_GAP


def books_show(db: Session, user_id: str, show: ShowDB) -> bool:
    """True when this user promotes the host or the guest of a joint supershow."""
    federation_ids = [show.federation_id]
    deal = joint_deal(db, show.id)
    guest_id = (deal.terms or {}).get("guest_federation_id") if deal else None
    if guest_id:
        federation_ids.append(guest_id)
    return db.query(PlayerDB.id).filter(
        PlayerDB.user_id == user_id,
        PlayerDB.world_id == show.world_id,
        PlayerDB.federation_id.in_(federation_ids),
        PlayerDB.player_type == "promoter",
    ).first() is not None


def _open(show: ShowDB) -> bool:
    """Picks close when the show runs, is called off, or goes live."""
    return not show.is_completed and not show.is_canceled and not show.live_state


def _show(db: Session, world_id: str, show_id: str) -> ShowDB:
    show = db.query(ShowDB).filter(ShowDB.id == show_id, ShowDB.world_id == world_id).first()
    if show is None:
        raise PickemError("Show not found")
    return show


def _show_matches(db: Session, show: ShowDB) -> List[MatchDB]:
    return db.query(MatchDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).filter(
        ShowSegmentDB.show_id == show.id,
        ShowSegmentDB.segment_type == "match",
        ShowSegmentDB.slot.is_(None),
    ).order_by(ShowSegmentDB.position).all()


def make_pick(db: Session, world_id: str, user_id: str, show_id: str, match_id: str, wrestler_id: str) -> PickemPickDB:
    """Make or change a pick. Raises PickemError when the pick can't stand."""
    show = _show(db, world_id, show_id)
    if not _open(show):
        raise PickemError("Picks are closed: this show has already run or was called off")
    if books_show(db, user_id, show):
        raise PickemError("You book this show, so you can't pick its matches")
    match = next((m for m in _show_matches(db, show) if m.id == match_id), None)
    if match is None:
        raise PickemError("Match not found on this show")
    if match.is_completed:
        raise PickemError("Picks are closed: this match has already happened")
    competitors = _competitors(db, match.id)
    if wrestler_id not in {p.wrestler_id for p in competitors}:
        raise PickemError("That wrestler isn't in this match")
    sides = _sides(match, competitors)
    if len(sides) < 2:
        raise PickemError("This match doesn't have two sides yet")
    underdog = _is_underdog(db, sides, wrestler_id)

    pick = db.query(PickemPickDB).filter(
        PickemPickDB.match_id == match.id, PickemPickDB.user_id == user_id).first()
    if pick is None:
        pick = PickemPickDB(world_id=world_id, show_id=show.id, match_id=match.id, user_id=user_id)
        db.add(pick)
    pick.wrestler_id = wrestler_id
    pick.underdog = underdog
    pick.result = None
    pick.points = 0
    db.flush()
    return pick


def clear_pick(db: Session, world_id: str, user_id: str, show_id: str, match_id: str) -> bool:
    show = _show(db, world_id, show_id)
    if not _open(show):
        raise PickemError("Picks are closed: this show has already run or was called off")
    deleted = db.query(PickemPickDB).filter(
        PickemPickDB.show_id == show.id, PickemPickDB.match_id == match_id,
        PickemPickDB.user_id == user_id, PickemPickDB.result.is_(None),
    ).delete(synchronize_session=False)
    return deleted > 0


def settle_show(db: Session, show: ShowDB) -> int:
    """Score every open pick on a show that has run or was called off. Safe to call again."""
    if not show.is_completed and not show.is_canceled:
        return 0
    picks = db.query(PickemPickDB).filter(
        PickemPickDB.show_id == show.id, PickemPickDB.result.is_(None)).all()
    if not picks:
        return 0
    winners: Dict[str, set] = {}
    for pick in picks:
        if pick.match_id not in winners:
            match = db.get(MatchDB, pick.match_id)
            if show.is_canceled or match is None or not match.is_completed:
                winners[pick.match_id] = set()
            else:
                sides = _sides(match, _competitors(db, match.id))
                winners[pick.match_id] = {
                    p.wrestler_id for side in sides if any(member.is_winner for member in side) for p in side
                }
        won = winners[pick.match_id]
        if not won:
            pick.result, pick.points = "void", 0
        elif pick.wrestler_id in won:
            pick.result, pick.points = "right", POINTS_UNDERDOG if pick.underdog else POINTS_RIGHT
        else:
            pick.result, pick.points = "wrong", 0
    db.flush()
    return len(picks)


def settle_world(db: Session, world_id: str) -> int:
    """Score open picks on any show in the world that has run or was called off."""
    shows = db.query(ShowDB).join(PickemPickDB, PickemPickDB.show_id == ShowDB.id).filter(
        PickemPickDB.world_id == world_id,
        PickemPickDB.result.is_(None),
        (ShowDB.is_completed.is_(True)) | (ShowDB.is_canceled.is_(True)),
    ).distinct().all()
    return sum(settle_show(db, show) for show in shows)


def card(db: Session, world_id: str, show_id: str, user_id: str) -> Dict:
    """A show's matches to pick, with this user's picks. Planned finishes stay hidden."""
    show = _show(db, world_id, show_id)
    settle_show(db, show)
    matches = _show_matches(db, show)
    mine = {p.match_id: p for p in db.query(PickemPickDB).filter(
        PickemPickDB.show_id == show.id, PickemPickDB.user_id == user_id)}
    counts: Dict[str, Dict[str, int]] = {}
    for match_id, wrestler_id, n in db.query(
            PickemPickDB.match_id, PickemPickDB.wrestler_id, func.count()).filter(
            PickemPickDB.show_id == show.id).group_by(PickemPickDB.match_id, PickemPickDB.wrestler_id):
        counts.setdefault(match_id, {})[wrestler_id] = n
    open_show = _open(show)
    rows = []
    for match in matches:
        competitors = _competitors(db, match.id)
        names = _names(db, [p.wrestler_id for p in competitors])
        sides = _sides(match, competitors)
        pick = mine.get(match.id)
        # Others' calls stay hidden until you've made yours or picks have closed.
        show_counts = not open_show or pick is not None
        played = match.is_completed and not open_show
        rows.append({
            "match_id": match.id,
            "match_type": match.match_type,
            "is_title_match": bool(match.is_title_match),
            "stipulation": match.stipulation,
            "open": open_show and not match.is_completed and len(sides) >= 2,
            "sides": [[{
                "wrestler_id": p.wrestler_id,
                "name": names.get(p.wrestler_id, "Unknown"),
                "won": bool(p.is_winner) if played else None,
                "picks": counts.get(match.id, {}).get(p.wrestler_id, 0) if show_counts else None,
            } for p in side] for side in sides],
            "your_pick": None if pick is None else {
                "wrestler_id": pick.wrestler_id,
                "underdog": pick.underdog,
                "result": pick.result,
                "points": pick.points,
            },
        })
    return {
        "show_id": show.id,
        "name": show.name,
        "game_date": show.game_date,
        "status": "open" if open_show else ("canceled" if show.is_canceled else
                                            "completed" if show.is_completed else "live"),
        "you_book_it": books_show(db, user_id, show),
        "points_right": POINTS_RIGHT,
        "points_underdog": POINTS_UNDERDOG,
        "matches": rows,
    }


def upcoming(db: Session, world_id: str, user_id: str, limit: int = 6) -> List[Dict]:
    """Shows still open for picks, soonest first, with how many of their matches this user has called."""
    shows = db.query(ShowDB).filter(
        ShowDB.world_id == world_id, ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False),
        ShowDB.live_state.is_(None),
    ).order_by(ShowDB.game_date, ShowDB.created_at).limit(limit * 3).all()
    out = []
    for show in shows:
        matches = [m for m in _show_matches(db, show) if not m.is_completed]
        if not matches:
            continue
        picked = db.query(func.count(PickemPickDB.id)).filter(
            PickemPickDB.show_id == show.id, PickemPickDB.user_id == user_id).scalar() or 0
        out.append({
            "show_id": show.id, "name": show.name, "game_date": show.game_date,
            "matches": len(matches), "picked": picked, "you_book_it": books_show(db, user_id, show),
        })
        if len(out) >= limit:
            break
    return out


def leaderboard(db: Session, world_id: str, user_id: Optional[str] = None) -> Dict:
    """The world's pick'em table: points, then right calls, then fewest picks."""
    settle_world(db, world_id)
    rows = db.query(
        PickemPickDB.user_id,
        func.sum(PickemPickDB.points),
        func.sum(func.cast(PickemPickDB.result == "right", type_=PickemPickDB.points.type)),
        func.sum(func.cast(PickemPickDB.result == "wrong", type_=PickemPickDB.points.type)),
        func.sum(func.cast((PickemPickDB.result == "right") & PickemPickDB.underdog,
                           type_=PickemPickDB.points.type)),
    ).filter(
        PickemPickDB.world_id == world_id, PickemPickDB.result.in_(("right", "wrong")),
    ).group_by(PickemPickDB.user_id).all()
    table = []
    for uid, points, right, wrong, upsets in rows:
        right, wrong = int(right or 0), int(wrong or 0)
        table.append({
            "user_id": uid, "points": int(points or 0), "right": right, "wrong": wrong,
            "upsets": int(upsets or 0), "accuracy": round(right / (right + wrong), 2) if right + wrong else None,
        })
    table.sort(key=lambda r: (-r["points"], -r["right"], r["right"] + r["wrong"]))
    users = {u.id: u for u in db.query(UserDB).filter(UserDB.id.in_([r["user_id"] for r in table]))} if table else {}
    ranked, you = [], None
    for i, row in enumerate(table, start=1):
        user = users.get(row["user_id"])
        entry = {
            "rank": i,
            "name": (user.display_name or user.username) if user else "Someone",
            "is_you": row["user_id"] == user_id,
            **{k: v for k, v in row.items() if k != "user_id"},
        }
        if entry["is_you"]:
            you = entry
        if i <= LEADERBOARD_SIZE:
            ranked.append(entry)
    return {"leaders": ranked, "you": you, "players": len(table)}
