"""Feud of the month: the world's best rivalry of the month before, named on the 1st.

A storyline running during the month is in the running if its wrestlers
faced each other in at least one completed match that month. Its score is its heat plus ten points
per star of those matches' average rating, so a hot feud with great matches
wins. Ties go to the higher heat, then the name.

On the first of each month the winner is named once: a news item, two
popularity points for each wrestler in it, and a line in the month's summary
(game_service.monthly_summary_service). Nothing here is random.
"""
from __future__ import annotations

from typing import Dict, Optional

from sqlalchemy.orm import Session

from models.defaults import unless_none
from models.game_models import (
    GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, StorylineDB,
    StorylineParticipantDB, WorldDB, WorldNewsDB,
)

CONFIG_KEY = "feud_of_the_month"
RATING_WEIGHT = 10
POPULARITY = 2
NEWS_CATEGORY = "feud_of_the_month"


def pick(db: Session, world: WorldDB, start: str, end: str) -> Optional[Dict]:
    rows = (db.query(MatchDB.id, MatchDB.match_rating)
            .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .filter(MatchDB.world_id == world.id, MatchDB.is_completed.is_(True), MatchDB.match_rating.isnot(None),
                    ShowDB.game_date >= start, ShowDB.game_date <= end).all())
    if not rows:
        return None
    ratings = dict(rows)
    who: Dict[str, set] = {}
    for mid, wid in db.query(MatchParticipantDB.match_id, MatchParticipantDB.wrestler_id).filter(
            MatchParticipantDB.match_id.in_(list(ratings)), MatchParticipantDB.role == "competitor"):
        who.setdefault(mid, set()).add(wid)
    # Only a storyline running during the month: started by its end, not ended before it began.
    stories = db.query(StorylineDB).filter(
        StorylineDB.world_id == world.id,
        (StorylineDB.start_date.is_(None)) | (StorylineDB.start_date <= end),
        (StorylineDB.end_date.is_(None)) | (StorylineDB.end_date >= start)).all()
    if not stories:
        return None
    cast: Dict[str, set] = {}
    for sid, wid in db.query(StorylineParticipantDB.storyline_id, StorylineParticipantDB.wrestler_id).filter(
            StorylineParticipantDB.storyline_id.in_([s.id for s in stories])):
        cast.setdefault(sid, set()).add(wid)
    best = None
    for sl in stories:
        people = cast.get(sl.id, set())
        if len(people) < 2:
            continue
        theirs = [ratings[mid] for mid, ws in who.items() if len(ws & people) >= 2]
        if not theirs:
            continue
        avg = sum(theirs) / len(theirs)
        score = (sl.heat or 0) + RATING_WEIGHT * avg
        key = (-round(score, 6), -(sl.heat or 0), sl.name or "", sl.id)
        if best is None or key < best[0]:
            best = (key, sl, avg, len(theirs), people)
    if best is None:
        return None
    _, sl, avg, n, people = best
    fed = db.get(GameFederationDB, sl.federation_id) if sl.federation_id else None
    names = [n2 for (n2,) in db.query(GameWrestlerDB.name).filter(GameWrestlerDB.id.in_(list(people)))
             .order_by(GameWrestlerDB.name)]
    return {"storyline_id": sl.id, "name": sl.name, "federation": fed.name if fed else None,
            "heat": sl.heat or 0, "matches": n, "average_rating": round(avg, 2), "wrestlers": names,
            "wrestler_ids": sorted(people)}


def named(world: WorldDB, month: str) -> Optional[Dict]:
    return ((world.world_config or {}).get(CONFIG_KEY) or {}).get(month)


def tick(db: Session, world: WorldDB, game_date: str) -> Optional[Dict]:
    """On the first of the month, name last month's feud once."""
    if not game_date.endswith("-01"):
        return None
    from game_service import monthly_summary_service as monthly
    month = monthly.previous_month(game_date)
    if named(world, month) is not None:
        return None
    start, end = monthly._bounds(month)
    winner = pick(db, world, start, end)
    if winner is None:
        return None
    for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(winner["wrestler_ids"])):
        if w.is_active:
            w.popularity = min(100, unless_none(w.popularity, 50) + POPULARITY)
    chosen = dict((world.world_config or {}).get(CONFIG_KEY) or {})
    chosen[month] = {k: winner[k] for k in ("storyline_id", "name", "federation", "average_rating", "wrestlers")}
    world.world_config = {**(world.world_config or {}), CONFIG_KEY: chosen}
    where = f" in {winner['federation']}" if winner["federation"] else ""
    db.add(WorldNewsDB(world_id=world.id, headline=f"FEUD OF THE MONTH: {winner['name']}"[:200],
                       body=(f"{' and '.join(winner['wrestlers'])}{where}: {winner['matches']} match(es) averaging "
                             f"{winner['average_rating']:.2f} stars, with the heat at {winner['heat']}."),
                       category=NEWS_CATEGORY, game_date=game_date, is_kayfabe=True, source="Monthly Review",
                       related_entities=winner["wrestler_ids"] + [winner["storyline_id"]]))
    db.flush()
    return chosen[month]
