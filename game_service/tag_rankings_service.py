"""Tag team rankings: a promotion's teams ordered by what they've done together.

A team counts when it is active and both partners are under an active
contract with the promotion. Only matches the two worked together, on the
same side, count: same 90-day window, points and weighting as the singles
rankings (game_service.rankings_service), so a team that wins good matches
lately ranks high. A tenth of the team's chemistry is added, the way
popularity is for singles, and a team with no matches together isn't ranked.

The team holding a tag title sits above the list; the best-ranked team not
holding it, with neither partner injured, is number one contender for each
tag title. Movement compares with the list a week ago.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from game_service.rankings_service import (
    LIST_SIZE, MOVEMENT_DAYS, RESULT_POINTS, WINDOW_DAYS, _parse, _quality, _recency, roster,
)
from game_service.record_book import _matches
from models.game_models import ChampionshipDB, GameFederationDB, GameWrestlerDB, TagTeamDB, WorldDB

CHEMISTRY_WEIGHT = 0.1


def _teams(db: Session, fed: GameFederationDB, crew: List[GameWrestlerDB]) -> List[TagTeamDB]:
    ids = {w.id for w in crew}
    teams = (db.query(TagTeamDB)
             .filter(TagTeamDB.world_id == fed.world_id, TagTeamDB.is_active.isnot(False))
             .order_by(TagTeamDB.id).all())
    return [t for t in teams if t.wrestler1_id in ids and t.wrestler2_id in ids]


def _together(rows: List[dict], teams: List[TagTeamDB], today: date) -> Dict[str, dict]:
    """Points and record for each team from matches both partners worked on the same side."""
    start = today - timedelta(days=WINDOW_DAYS)
    by_match: Dict[str, Dict[str, dict]] = defaultdict(dict)
    for row in rows:
        by_match[row["match"].id][row["wrestler_id"]] = row
    out: Dict[str, dict] = {t.id: {"points": 0.0, "wins": 0, "losses": 0, "draws": 0, "ratings": []}
                            for t in teams}
    pairs = [parts for parts in by_match.values() if len(parts) > 1]
    for team in teams:
        for parts in pairs:
            a, b = parts.get(team.wrestler1_id), parts.get(team.wrestler2_id)
            if a is None or b is None or a["result"] != b["result"]:
                continue  # not both there, or on opposite sides
            day = _parse(a["date"])
            if day is None or day > today or day <= start:
                continue
            match = a["match"]
            entry = out[team.id]
            entry["points"] += RESULT_POINTS[a["result"]] * _quality(match.match_rating) * _recency((today - day).days)
            entry[{"win": "wins", "loss": "losses", "draw": "draws"}[a["result"]]] += 1
            if match.match_rating is not None:
                entry["ratings"].append(match.match_rating)
    return out


def _ranked(teams: List[TagTeamDB], tally: Dict[str, dict], champion_team_ids: set) -> List[dict]:
    rows = []
    for t in teams:
        if t.id in champion_team_ids:
            continue
        s = tally[t.id]
        if not (s["wins"] or s["losses"] or s["draws"]):
            continue
        avg = round(sum(s["ratings"]) / len(s["ratings"]), 2) if s["ratings"] else None
        rows.append({"team_id": t.id, "name": t.name, "wrestler_ids": [t.wrestler1_id, t.wrestler2_id],
                     "score": round(s["points"] + (t.team_chemistry or 0) * CHEMISTRY_WEIGHT, 1),
                     "wins": s["wins"], "losses": s["losses"], "draws": s["draws"], "avg_rating": avg})
    rows.sort(key=lambda r: (-r["score"], -r["wins"], r["name"], r["team_id"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows


def tag_rankings(db: Session, fed: GameFederationDB, today_str: Optional[str]) -> Dict:
    world = db.get(WorldDB, fed.world_id)
    today = _parse(today_str) or _parse(getattr(world, "current_game_date", None)) or date.today()
    crew = roster(db, fed.id)
    teams = _teams(db, fed, crew)
    titles = (db.query(ChampionshipDB)
              .filter(ChampionshipDB.federation_id == fed.id, ChampionshipDB.is_active.isnot(False),
                      ChampionshipDB.is_tag_team.is_(True))
              .order_by(ChampionshipDB.prestige.desc(), ChampionshipDB.name, ChampionshipDB.id).all())
    holders = {t.current_holder_id for t in titles if t.current_holder_id}
    champion_teams = {t.id for t in teams if t.wrestler1_id in holders or t.wrestler2_id in holders}
    week_ago = today - timedelta(days=MOVEMENT_DAYS)
    matches = _matches(db, fed.world_id, since=(week_ago - timedelta(days=WINDOW_DAYS)).isoformat(),
                       among={wid for t in teams for wid in (t.wrestler1_id, t.wrestler2_id)})
    now = _ranked(teams, _together(matches, teams, today), champion_teams)
    before = {r["team_id"]: r["rank"] for r in _ranked(teams, _together(matches, teams, week_ago), champion_teams)}
    for r in now:
        prev = before.get(r["team_id"])
        r["movement"] = None if prev is None else prev - r["rank"]
        r["new"] = prev is None
    injured = {w.id for w in crew if w.is_injured}
    by_id = {t.id: t for t in teams}
    out_titles = []
    for title in titles:
        champ = next((t for t in teams if title.current_holder_id in (t.wrestler1_id, t.wrestler2_id)), None)
        contender = next((r for r in now if not ({r["wrestler_ids"][0], r["wrestler_ids"][1]} & injured)), None)
        out_titles.append({"championship_id": title.id, "title": title.name,
                           "champion_team_id": champ.id if champ else None,
                           "champion_team": champ.name if champ else None,
                           "contender_team_id": contender["team_id"] if contender else None,
                           "contender_team": by_id[contender["team_id"]].name if contender else None})
    return {"federation_id": fed.id, "as_of": today.isoformat(), "window_days": WINDOW_DAYS,
            "ranked": now[:LIST_SIZE], "total_ranked": len(now), "titles": out_titles}
