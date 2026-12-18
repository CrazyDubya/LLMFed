"""Pick'em: call who wins each match on an upcoming show, then climb the world's leaderboard.

Anyone who plays or watches a world can pick. The promoter booking a show can't
pick on it, because they set the planned finish. Picks can change until the show
runs; then each is scored once: right (1 point, 2 for calling an underdog),
wrong, or void when the match has no winner or the show is called off.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import func, delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from core_engine import match_rules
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


async def _competitors(db: AsyncSession, match_id: str) -> List[MatchParticipantDB]:
    return list((await db.scalars(
        select(MatchParticipantDB)
        .options(selectinload(MatchParticipantDB.match).selectinload(MatchDB.participants))
        .where(MatchParticipantDB.match_id == match_id, MatchParticipantDB.role == "competitor")
        .order_by(MatchParticipantDB.id)
    )).all())


def _sides(match: MatchDB, competitors: List[MatchParticipantDB]) -> List[List[MatchParticipantDB]]:
    """Group a match's competitors into sides: teams in a tag match, one wrestler each otherwise."""
    if match_rules.wins_as_side(match.match_type) and all(p.booked_team is not None for p in competitors):
        teams: Dict[int, List[MatchParticipantDB]] = {}
        for p in competitors:
            teams.setdefault(p.booked_team, []).append(p)
        return list(teams.values())
    return [[p] for p in competitors]


async def _popularity(db: AsyncSession, wrestler_ids: List[str]) -> Dict[str, int]:
    rows = list((await db.execute(select(GameWrestlerDB.id, GameWrestlerDB.popularity).where(GameWrestlerDB.id.in_(wrestler_ids)))).all())
    return {r.id: (r.popularity or 0) for r in rows}


async def _names(db: AsyncSession, wrestler_ids: List[str]) -> Dict[str, str]:
    if not wrestler_ids:
        return {}
    return dict(list((await db.execute(select(GameWrestlerDB.id, GameWrestlerDB.name).where(GameWrestlerDB.id.in_(wrestler_ids)))).all()))


async def _is_underdog(db: AsyncSession, sides: List[List[MatchParticipantDB]], wrestler_id: str) -> bool:
    pop = await _popularity(db, [p.wrestler_id for side in sides for p in side])

    def strength(side):
        return sum(pop.get(p.wrestler_id, 0) for p in side) / len(side)

    mine = next(side for side in sides if any(p.wrestler_id == wrestler_id for p in side))
    others = [strength(side) for side in sides if side is not mine]
    return bool(others) and strength(mine) <= max(others) - UNDERDOG_GAP


async def books_show(db: AsyncSession, user_id: str, show: ShowDB) -> bool:
    """True when this user is the promoter running the show's federation."""
    return (await db.execute(select(PlayerDB.id).where(PlayerDB.user_id == user_id, PlayerDB.world_id == show.world_id, PlayerDB.federation_id == show.federation_id, PlayerDB.player_type == "promoter"))).first() is not None


def _open(show: ShowDB) -> bool:
    """Picks close when the show runs, is called off, or goes live."""
    return not show.is_completed and not show.is_canceled and not show.live_state


async def _show(db: AsyncSession, world_id: str, show_id: str) -> ShowDB:
    show = (await db.scalars(select(ShowDB).where(ShowDB.id == show_id, ShowDB.world_id == world_id))).first()
    if show is None:
        raise PickemError("Show not found")
    return show


async def _show_matches(db: AsyncSession, show: ShowDB) -> List[MatchDB]:
    return list((await db.scalars(select(MatchDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).where(ShowSegmentDB.show_id == show.id, ShowSegmentDB.segment_type == "match", ShowSegmentDB.slot.is_(None)).order_by(ShowSegmentDB.position))).all())


async def make_pick(db: AsyncSession, world_id: str, user_id: str, show_id: str, match_id: str, wrestler_id: str) -> PickemPickDB:
    """Make or change a pick. Raises PickemError when the pick can't stand."""
    show = await _show(db, world_id, show_id)
    if not _open(show):
        raise PickemError("Picks are closed: this show has already run or was called off")
    if await books_show(db, user_id, show):
        raise PickemError("You book this show, so you can't pick its matches")
    match = next((m for m in await _show_matches(db, show) if m.id == match_id), None)
    if match is None:
        raise PickemError("Match not found on this show")
    if match.is_completed:
        raise PickemError("Picks are closed: this match has already happened")
    competitors = await _competitors(db, match.id)
    if wrestler_id not in {p.wrestler_id for p in competitors}:
        raise PickemError("That wrestler isn't in this match")
    sides = _sides(match, competitors)
    if len(sides) < 2:
        raise PickemError("This match doesn't have two sides yet")
    underdog = await _is_underdog(db, sides, wrestler_id)

    pick = (await db.scalars(select(PickemPickDB).where(PickemPickDB.match_id == match.id, PickemPickDB.user_id == user_id))).first()
    if pick is None:
        pick = PickemPickDB(world_id=world_id, show_id=show.id, match_id=match.id, user_id=user_id)
        db.add(pick)
    pick.wrestler_id = wrestler_id
    pick.underdog = underdog
    pick.result = None
    pick.points = 0
    await db.flush()
    return pick


async def clear_pick(db: AsyncSession, world_id: str, user_id: str, show_id: str, match_id: str) -> bool:
    show = await _show(db, world_id, show_id)
    if not _open(show):
        raise PickemError("Picks are closed: this show has already run or was called off")
    deleted = (await db.execute(delete(PickemPickDB).where(PickemPickDB.show_id == show.id, PickemPickDB.match_id == match_id, PickemPickDB.user_id == user_id, PickemPickDB.result.is_(None)).execution_options(synchronize_session=False))).rowcount
    return deleted > 0


async def settle_show(db: AsyncSession, show: ShowDB) -> int:
    """Score every open pick on a show that has run or was called off. Safe to call again."""
    if not show.is_completed and not show.is_canceled:
        return 0
    picks = list((await db.scalars(select(PickemPickDB).where(PickemPickDB.show_id == show.id, PickemPickDB.result.is_(None)))).all())
    if not picks:
        return 0
    winners: Dict[str, set] = {}
    for pick in picks:
        if pick.match_id not in winners:
            match = await db.get(MatchDB, pick.match_id)
            if show.is_canceled or match is None or not match.is_completed:
                winners[pick.match_id] = set()
            else:
                winners[pick.match_id] = {p.wrestler_id for p in await _competitors(db, match.id) if p.is_winner}
        won = winners[pick.match_id]
        if not won:
            pick.result, pick.points = "void", 0
        elif pick.wrestler_id in won:
            pick.result, pick.points = "right", POINTS_UNDERDOG if pick.underdog else POINTS_RIGHT
        else:
            pick.result, pick.points = "wrong", 0
    await db.flush()
    return len(picks)


async def settle_world(db: AsyncSession, world_id: str) -> int:
    """Score open picks on any show in the world that has run or was called off."""
    shows = list((await db.scalars(select(ShowDB).join(PickemPickDB, PickemPickDB.show_id == ShowDB.id).where(PickemPickDB.world_id == world_id, PickemPickDB.result.is_(None), (ShowDB.is_completed.is_(True)) | (ShowDB.is_canceled.is_(True))).distinct())).all())
    return sum([await settle_show(db, show) for show in shows])


async def card(db: AsyncSession, world_id: str, show_id: str, user_id: str) -> Dict:
    """A show's matches to pick, with this user's picks. Planned finishes stay hidden."""
    show = await _show(db, world_id, show_id)
    await settle_show(db, show)
    matches = await _show_matches(db, show)
    mine = {p.match_id: p for p in await db.scalars(select(PickemPickDB).where(PickemPickDB.show_id == show.id, PickemPickDB.user_id == user_id))}
    counts: Dict[str, Dict[str, int]] = {}
    for match_id, wrestler_id, n in await db.execute(select(PickemPickDB.match_id, PickemPickDB.wrestler_id, func.count()).where(PickemPickDB.show_id == show.id).group_by(PickemPickDB.match_id, PickemPickDB.wrestler_id)):
        counts.setdefault(match_id, {})[wrestler_id] = n
    open_show = _open(show)
    rows = []
    for match in matches:
        competitors = await _competitors(db, match.id)
        names = await _names(db, [p.wrestler_id for p in competitors])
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
        "you_book_it": await books_show(db, user_id, show),
        "points_right": POINTS_RIGHT,
        "points_underdog": POINTS_UNDERDOG,
        "matches": rows,
    }


async def upcoming(db: AsyncSession, world_id: str, user_id: str, limit: int = 6) -> List[Dict]:
    """Shows still open for picks, soonest first, with how many of their matches this user has called."""
    shows = list((await db.scalars(select(ShowDB).where(ShowDB.world_id == world_id, ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False), ShowDB.live_state.is_(None)).order_by(ShowDB.game_date, ShowDB.created_at).limit(limit * 3))).all())
    out = []
    for show in shows:
        matches = [m for m in await _show_matches(db, show) if not m.is_completed]
        if not matches:
            continue
        picked = await db.scalar(select(func.count(PickemPickDB.id)).where(PickemPickDB.show_id == show.id, PickemPickDB.user_id == user_id)) or 0
        out.append({
            "show_id": show.id, "name": show.name, "game_date": show.game_date,
            "matches": len(matches), "picked": picked, "you_book_it": await books_show(db, user_id, show),
        })
        if len(out) >= limit:
            break
    return out


async def leaderboard(db: AsyncSession, world_id: str, user_id: Optional[str] = None) -> Dict:
    """The world's pick'em table: points, then right calls, then fewest picks."""
    await settle_world(db, world_id)
    rows = list((await db.execute(select(PickemPickDB.user_id, func.sum(PickemPickDB.points), func.sum(func.cast(PickemPickDB.result == "right", type_=PickemPickDB.points.type)), func.sum(func.cast(PickemPickDB.result == "wrong", type_=PickemPickDB.points.type)), func.sum(func.cast((PickemPickDB.result == "right") & PickemPickDB.underdog,
                           type_=PickemPickDB.points.type))).where(PickemPickDB.world_id == world_id, PickemPickDB.result.in_(("right", "wrong"))).group_by(PickemPickDB.user_id))).all())
    table = []
    for uid, points, right, wrong, upsets in rows:
        right, wrong = int(right or 0), int(wrong or 0)
        table.append({
            "user_id": uid, "points": int(points or 0), "right": right, "wrong": wrong,
            "upsets": int(upsets or 0), "accuracy": round(right / (right + wrong), 2) if right + wrong else None,
        })
    table.sort(key=lambda r: (-r["points"], -r["right"], r["right"] + r["wrong"]))
    users = {u.id: u for u in await db.scalars(select(UserDB).where(UserDB.id.in_([r["user_id"] for r in table])))} if table else {}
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
