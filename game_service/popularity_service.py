"""Popularity settles toward what a wrestler has earned lately.

Every match moves popularity a few points, and winners gain more than losers
lose, so over a year regular winners hit 100 and stay there while everyone
else sinks. Once a week each wrestler now drifts a tenth of the way toward the
level their last eight weeks support:

- a base for everyone, a little higher for a great talker;
- their share of wins, and how good their matches were;
- a belt around their waist.

Someone who hasn't wrestled in those weeks fades toward the base. The injured
are left alone: the crowd waits for them. Matches still matter as much as
before on the night; this only stops the ends of the scale from filling up.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, Tuple

from sqlalchemy.orm import Session

from models.game_models import (
    ChampionshipDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, WorldDB, WrestlerStatsDB,
)

WINDOW_DAYS = 56
RATE = 0.10
BASE = 38
PER_CHARISMA = 0.25     # per point of charisma above or below 50
WIN_SHARE = 30          # all wins against all losses
PER_STAR = 6            # per star above or below an average (3.0) match
CHAMPION = 12
FEW_MATCHES = 3         # fewer than this and the win share counts for less


def earned(charisma: int, wins: int, matches: int, rating: float, champion: bool) -> float:
    """The popularity this run of form supports, 5 to 100."""
    level = BASE + PER_CHARISMA * ((charisma if charisma is not None else 50) - 50)
    if matches:
        weight = min(1.0, matches / FEW_MATCHES)
        level += weight * (WIN_SHARE * (wins / matches - 0.5) + PER_STAR * (rating - 3.0) + 5)
    if champion:
        level += CHAMPION
    return max(5.0, min(100.0, level))


def step(popularity: int, target: float) -> int:
    """One week's move: a tenth of the gap, whole points, never past the target."""
    return int((target - popularity) * RATE)


def _form(db: Session, world_id: str, since: str, until: str) -> Dict[str, Tuple[int, int, float]]:
    """wrestler id -> (wins, matches, average rating) over the window."""
    totals: Dict[str, list] = {}
    for wid, won, rating in db.query(
        MatchParticipantDB.wrestler_id, MatchParticipantDB.is_winner, MatchDB.match_rating,
    ).join(MatchDB, MatchDB.id == MatchParticipantDB.match_id).join(
        ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id,
    ).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id).filter(
        ShowDB.world_id == world_id, ShowDB.game_date > since, ShowDB.game_date <= until,
        ShowDB.is_completed.is_(True), MatchDB.is_completed.is_(True), MatchParticipantDB.role == "competitor",
    ):
        row = totals.setdefault(wid, [0, 0, 0.0])
        row[0] += bool(won)
        row[1] += 1
        row[2] += rating if rating is not None else 3.0
    return {wid: (w, n, r / n) for wid, (w, n, r) in totals.items()}


def weekly_settle(db: Session, world: WorldDB, game_date: str) -> int:
    """Move everyone a step toward what they've earned. Returns how many moved."""
    since = (date.fromisoformat(game_date) - timedelta(days=WINDOW_DAYS)).isoformat()
    form = _form(db, world.id, since, game_date)
    champions = {wid for (wid,) in db.query(ChampionshipDB.current_holder_id).filter(
        ChampionshipDB.world_id == world.id, ChampionshipDB.is_active.is_(True),
        ChampionshipDB.current_holder_id.isnot(None))}
    moved = 0
    for wrestler, charisma in db.query(GameWrestlerDB, WrestlerStatsDB.charisma).outerjoin(
        WrestlerStatsDB, WrestlerStatsDB.wrestler_id == GameWrestlerDB.id,
    ).filter(GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active.is_(True)):
        if wrestler.is_injured or (wrestler.id not in form and not wrestler.last_booked_date):
            continue  # away hurt, or hasn't had their first match yet
        change = step(wrestler.popularity or 0, earned(
            charisma, *form.get(wrestler.id, (0, 0, 3.0)), wrestler.id in champions))
        if change:
            wrestler.popularity = max(0, min(100, (wrestler.popularity or 0) + change))
            moved += 1
    return moved
