"""League seasons: a table for the player-run promotions in a shared world, and a champion each year.

In a multiplayer world with two or more promotions run by people, each
calendar year is a season. The promotions are ranked on three things:

* **Revenue:** what the promotion's weekly books netted this year. Only the
  rank is shown; rivals never see each other's money.
* **Ratings:** the average star rating of the promotion's shows this year.
* **Trophies:** season challenges met this year.

On each, first place scores one point per rival beaten (with three
promotions: 2, 1 and 0); ties share. The most points leads the table, show
ratings then decide a tie. On Dec 31 the leader is crowned league champion:
a news item, and the title kept in the world's record.

Nothing here is random.
"""
from __future__ import annotations

from typing import Callable, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from models.game_models import (
    FinanceWeekDB, GameFederationDB, PlayerDB, SeasonChallengeDB, ShowDB, WorldDB, WorldNewsDB,
)

CONFIG_KEY = "league_champions"
CATEGORIES = ("revenue", "ratings", "trophies")


def league_feds(db: Session, world: WorldDB) -> List[GameFederationDB]:
    if world is None or not world.is_multiplayer:
        return []
    ids = sorted({r[0] for r in db.query(PlayerDB.federation_id).filter(
        PlayerDB.world_id == world.id, PlayerDB.is_active.is_(True), PlayerDB.player_type == "promoter",
        PlayerDB.federation_id.isnot(None))})
    if len(ids) < 2:
        return []
    return db.query(GameFederationDB).filter(GameFederationDB.id.in_(ids)).order_by(GameFederationDB.name).all()


def _rank_points(values: Dict[str, float]) -> Dict[str, float]:
    """One point per rival beaten; a tie shares the places it covers."""
    out = {}
    for fid, v in values.items():
        beaten = sum(1 for other, w in values.items() if other != fid and w < v)
        tied = sum(1 for other, w in values.items() if other != fid and w == v)
        out[fid] = beaten + tied / 2.0
    return out


def standings(db: Session, world: WorldDB, year: Optional[int] = None) -> Dict:
    feds = league_feds(db, world)
    year = year or int((world.current_game_date or "2026")[:4])
    start, end = f"{year}-01-01", f"{year}-12-31"
    if not feds:
        return {"world_id": world.id, "year": year, "league": False, "table": [], "champion": None}
    ids = [f.id for f in feds]
    revenue = {fid: float(v or 0) for fid, v in db.query(FinanceWeekDB.federation_id, func.sum(FinanceWeekDB.net))
               .filter(FinanceWeekDB.federation_id.in_(ids), FinanceWeekDB.week_ending >= start,
                       FinanceWeekDB.week_ending <= end).group_by(FinanceWeekDB.federation_id)}
    ratings = {fid: float(v or 0) for fid, v in db.query(ShowDB.federation_id, func.avg(ShowDB.overall_rating))
               .filter(ShowDB.federation_id.in_(ids), ShowDB.is_completed.is_(True),
                       ShowDB.overall_rating.isnot(None), ShowDB.game_date >= start, ShowDB.game_date <= end)
               .group_by(ShowDB.federation_id)}
    trophies = {fid: float(n) for fid, n in db.query(SeasonChallengeDB.federation_id, func.count(SeasonChallengeDB.id))
                .filter(SeasonChallengeDB.federation_id.in_(ids), SeasonChallengeDB.year == year,
                        SeasonChallengeDB.status == "completed").group_by(SeasonChallengeDB.federation_id)}
    values = {"revenue": {f: revenue.get(f, 0.0) for f in ids}, "ratings": {f: ratings.get(f, 0.0) for f in ids},
              "trophies": {f: trophies.get(f, 0.0) for f in ids}}
    points = {c: _rank_points(values[c]) for c in CATEGORIES}
    rows = []
    for fed in feds:
        rank_in = {c: 1 + sum(1 for o in ids if values[c][o] > values[c][fed.id]) for c in CATEGORIES}
        rows.append({
            "federation_id": fed.id, "name": fed.name,
            "points": round(sum(points[c][fed.id] for c in CATEGORIES), 1),
            "revenue_rank": rank_in["revenue"],
            "average_rating": round(values["ratings"][fed.id], 2) if fed.id in ratings else None,
            "trophies": int(values["trophies"][fed.id]),
        })
    rows.sort(key=lambda r: (-r["points"], -(r["average_rating"] or 0), r["name"]))
    for i, r in enumerate(rows):
        r["position"] = i + 1
    champions = (world.world_config or {}).get(CONFIG_KEY) or {}
    return {"world_id": world.id, "year": year, "league": True, "table": rows,
            "champion": champions.get(str(year)),
            "past_champions": [{"year": int(y), **c} for y, c in sorted(champions.items(), reverse=True)]}


def tick(db: Session, world: WorldDB, game_date: str, log_event: Optional[Callable] = None) -> Optional[Dict]:
    """On Dec 31, crown the season's league champion once."""
    if not game_date.endswith("-12-31"):
        return None
    year = int(game_date[:4])
    champions = dict((world.world_config or {}).get(CONFIG_KEY) or {})
    if str(year) in champions:
        return None
    table = standings(db, world, year)
    if not table["table"]:
        return None
    top = table["table"][0]
    champions[str(year)] = {"federation_id": top["federation_id"], "name": top["name"], "points": top["points"]}
    world.world_config = {**(world.world_config or {}), CONFIG_KEY: champions}
    db.add(WorldNewsDB(world_id=world.id, headline=f"LEAGUE CHAMPION: {top['name']} takes the {year} season",
                       body=f"{top['name']} finished top of the league table with {top['points']:g} points.",
                       category="league", game_date=game_date, is_kayfabe=False, source="League Office",
                       related_entities=[top["federation_id"]]))
    if log_event is not None:
        log_event("league_champion", f"{top['name']} are the {year} league champions.", [top["federation_id"]], 8)
    db.flush()
    return champions[str(year)]
