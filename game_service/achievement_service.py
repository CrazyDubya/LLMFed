"""Promoter achievements: milestones a player-run promotion has reached, read from its real results.

Nothing is stored. Every achievement is worked out from what already
happened (shows, matches, title reigns, feuds, the board's grades, debuts,
celebrity appearances), so an achievement can't be earned twice, can't be
lost, and appears for promotions that reached it before this existed. Each
shows the day it was earned where the record has one, and progress where
it counts toward a number.
"""

from __future__ import annotations

import inspect
from datetime import date
from typing import Callable, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.game_models import (
    CelebrityAppearanceDB, ChampionshipDB, ChampionshipHistoryDB, ContractDB, DebutVignetteDB, GameFederationDB,
    GameWrestlerDB, MatchDB, OwnerTargetDB, ShowDB, ShowSegmentDB, StorylineDB,
)

Result = Tuple[bool, Optional[str], Optional[Tuple[int, int]]]  # earned, when, (progress, goal)


async def _shows(db: AsyncSession, fed_id: str) -> List[ShowDB]:
    return list((await db.scalars(
        select(ShowDB)
        .where(ShowDB.federation_id == fed_id, ShowDB.is_completed.is_(True), ShowDB.is_canceled.isnot(True))
        .order_by(ShowDB.game_date, ShowDB.id)
    )).all())


def _count(shows: List[ShowDB], goal: int) -> Result:
    done = len(shows) >= goal
    return done, shows[goal - 1].game_date if done else None, (min(len(shows), goal), goal)


def _first(shows: List[ShowDB], test: Callable[[ShowDB], bool]) -> Result:
    hit = next((s for s in shows if test(s)), None)
    return hit is not None, hit.game_date if hit else None, None


def _sold_out(s: ShowDB) -> bool:
    return bool(s.capacity) and (s.attendance or 0) >= s.capacity


def _sellout_streak(shows: List[ShowDB], goal: int) -> Result:
    run = best = 0
    when = None
    for s in shows:
        run = run + 1 if _sold_out(s) else 0
        if run > best:
            best = run
        if run >= goal and when is None:
            when = s.game_date
    return when is not None, when, (min(best, goal), goal)


async def _best_match(db: AsyncSession, fed_id: str, floor: float) -> Result:
    game_date = await db.scalar(
        select(ShowDB.game_date)
        .join(ShowSegmentDB, ShowSegmentDB.show_id == ShowDB.id)
        .join(MatchDB, MatchDB.id == ShowSegmentDB.match_id)
        .where(
            ShowDB.federation_id == fed_id, ShowDB.is_completed.is_(True), MatchDB.is_completed.is_(True),
            MatchDB.match_rating >= floor,
        )
        .order_by(ShowDB.game_date)
        .limit(1)
    )
    return game_date is not None, game_date, None


async def _title_changes(db: AsyncSession, fed_id: str) -> List[ChampionshipHistoryDB]:
    return list((await db.scalars(
        select(ChampionshipHistoryDB)
        .join(ChampionshipDB, ChampionshipDB.id == ChampionshipHistoryDB.championship_id)
        .where(ChampionshipDB.federation_id == fed_id)
        .order_by(ChampionshipHistoryDB.reign_start)
    )).all())


async def _long_reign(db: AsyncSession, fed_id: str, today: str, days: int) -> Result:
    for reign in await _title_changes(db, fed_id):
        try:
            start = date.fromisoformat(reign.reign_start)
            end = date.fromisoformat(reign.reign_end or today)
        except (TypeError, ValueError):
            continue
        if (end - start).days >= days:
            return True, date.fromordinal(start.toordinal() + days).isoformat(), None
    return False, None, None


async def _first_title_change(db: AsyncSession, fed_id: str, founded: Optional[str]) -> Result:
    for reign in await _title_changes(db, fed_id):
        if founded is None or (reign.reign_start or "") >= founded:
            return True, reign.reign_start, None
    return False, None, None


async def _star(db: AsyncSession, fed_id: str, pop: int) -> Result:
    ids = list((await db.scalars(
        select(ContractDB.wrestler_id)
        .where(ContractDB.federation_id == fed_id, ContractDB.status == "active")
    )).all())
    hit = (await db.scalar(
        select(GameWrestlerDB.id)
        .where(GameWrestlerDB.id.in_(ids), GameWrestlerDB.popularity >= pop)
        .limit(1)
    )) if ids else None
    return hit is not None, None, None


async def _feud_finished(db: AsyncSession, fed_id: str) -> Result:
    row = (await db.scalars(
        select(StorylineDB)
        .where(StorylineDB.federation_id == fed_id, StorylineDB.status == "resolved")
        .order_by(StorylineDB.updated_at)
        .limit(1)
    )).first()
    return row is not None, None, None


async def _sweep(db: AsyncSession, fed_id: str) -> Result:
    for row in (await db.scalars(
        select(OwnerTargetDB)
        .where(OwnerTargetDB.federation_id == fed_id, OwnerTargetDB.status == "graded")
        .order_by(OwnerTargetDB.ends_on)
    )).all():
        targets = (row.results or {}).get("targets", {})
        if targets and all(t.get("met") for t in targets.values()):
            return True, row.graded_on, None
    return False, None, None


async def _big_debut(db: AsyncSession, fed_id: str, pop: int) -> Result:
    row = (await db.scalars(
        select(DebutVignetteDB)
        .where(
            DebutVignetteDB.federation_id == fed_id,
            DebutVignetteDB.status == "debuted",
            DebutVignetteDB.pop_gain >= pop,
        )
        .order_by(DebutVignetteDB.ended_on)
        .limit(1)
    )).first()
    return row is not None, row.ended_on if row else None, None


async def _clean_cameo(db: AsyncSession, fed_id: str) -> Result:
    for appearance, day in (await db.execute(
        select(CelebrityAppearanceDB, ShowDB.game_date)
        .join(ShowDB, ShowDB.id == CelebrityAppearanceDB.show_id)
        .where(CelebrityAppearanceDB.federation_id == fed_id, CelebrityAppearanceDB.status == "appeared")
        .order_by(ShowDB.game_date)
    )).all():
        if not (appearance.outcome or {}).get("botched"):
            return True, day, None
    return False, None, None


# key, name, how to earn it, check
CATALOGUE: List[Tuple[str, str, str, Callable]] = [
    ("opening_night", "Opening night", "Run your first show.", lambda c: _count(c["shows"], 1)),
    ("first_ppv", "Pay-per-view", "Run your first PPV.",
     lambda c: _first(c["shows"], lambda s: s.show_type == "ppv")),
    ("ten_shows", "On the road", "Run 10 shows.", lambda c: _count(c["shows"], 10)),
    ("fifty_shows", "Built to last", "Run 50 shows.", lambda c: _count(c["shows"], 50)),
    ("sold_out", "Sold out", "Fill every seat for a show.", lambda c: _first(c["shows"], _sold_out)),
    ("hot_ticket", "Hot ticket", "Sell out three shows in a row.", lambda c: _sellout_streak(c["shows"], 3)),
    ("big_house", "Big house", "Draw 10,000 people to one show.",
     lambda c: _first(c["shows"], lambda s: (s.attendance or 0) >= 10_000)),
    ("four_stars", "Main event quality", "Put on a match rated 4 stars or better.",
     lambda c: _best_match(c["db"], c["fed"].id, 4.0)),
    ("classic", "A classic", "Put on a match rated 4.75 stars or better.",
     lambda c: _best_match(c["db"], c["fed"].id, 4.75)),
    ("great_show", "Must-see TV", "Run a show rated 4 stars or better.",
     lambda c: _first(c["shows"], lambda s: (s.overall_rating or 0) >= 4.0)),
    ("new_champion", "New champion", "Crown a new champion on one of your titles.",
     lambda c: _first_title_change(c["db"], c["fed"].id, c["fed"].founded_date)),
    ("long_reign", "Long reign", "Have a champion hold one of your titles for 100 days.",
     lambda c: _long_reign(c["db"], c["fed"].id, c["today"], 100)),
    ("star_maker", "Star maker", "Have someone on your roster reach 90 popularity.",
     lambda c: _star(c["db"], c["fed"].id, 90)),
    ("feud_finisher", "Feud finisher", "See a feud through to its end.",
     lambda c: _feud_finished(c["db"], c["fed"].id)),
    ("boards_favourite", "The board's favourite", "Meet all three of the board's targets in a quarter.",
     lambda c: _sweep(c["db"], c["fed"].id)),
    ("big_debut", "Worth the wait", "Debut someone after vignettes for 8 popularity or more.",
     lambda c: _big_debut(c["db"], c["fed"].id, 8)),
    ("star_power", "Star power", "Have a celebrity guest appear without anything going wrong.",
     lambda c: _clean_cameo(c["db"], c["fed"].id)),
]


async def achievements(db: AsyncSession, fed: GameFederationDB, today: Optional[str]) -> Dict:
    """Every achievement, earned or not, with when and progress. Only player-run promotions have them."""
    if fed.is_npc is not False:
        return {"federation_id": fed.id, "has_achievements": False, "earned": 0, "total": len(CATALOGUE),
                "achievements": []}
    context = {"db": db, "fed": fed, "shows": await _shows(db, fed.id), "today": today or date.today().isoformat()}
    rows = []
    for key, name, how, check in CATALOGUE:
        result = check(context)
        if inspect.isawaitable(result):
            result = await result
        earned, when, progress = result
        rows.append({"key": key, "name": name, "how": how, "earned": bool(earned), "earned_on": when,
                     "progress": list(progress) if progress else None})
    rows.sort(key=lambda r: (not r["earned"], r["earned_on"] or "9999", CATALOGUE_ORDER[r["key"]]))
    return {"federation_id": fed.id, "has_achievements": True, "earned": sum(r["earned"] for r in rows),
            "total": len(rows), "achievements": rows}


CATALOGUE_ORDER = {key: i for i, (key, *_rest) in enumerate(CATALOGUE)}
