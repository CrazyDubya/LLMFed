"""The promotion war: how the promotions in a world stack up against each other.

Everything here is public, the way ratings and market share are in the real
business: market share, momentum and prestige now, and over the last weeks
each promotion's show ratings and the weeks it won. A promotion wins a game
week (Monday to Sunday) when its shows that week averaged the best rating of
any promotion that ran one. Head to head counts, for each pair of promotions
where at least one is player-run, the weeks both ran shows and which rated
higher.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from itertools import combinations
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from models.core_models import PlayerDB
from models.game_models import GameFederationDB, ShowDB, WorldDB

DEFAULT_WEEKS = 12


def _date(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d")


def week_start(game_date: str) -> str:
    day = _date(game_date)
    return (day - timedelta(days=day.weekday())).strftime("%Y-%m-%d")


def _mean(values: List[float]) -> float:
    return round(sum(values) / len(values), 2)


def _avg(values: List[float]) -> Optional[float]:
    return _mean(values) if values else None


def scoreboard(db: Session, world: WorldDB, viewer_user_id: Optional[str], weeks: int = DEFAULT_WEEKS) -> dict:
    today = world.current_game_date
    first_week = (_date(week_start(today)) - timedelta(weeks=weeks - 1)).strftime("%Y-%m-%d")

    feds = db.query(GameFederationDB).filter(
        GameFederationDB.world_id == world.id, GameFederationDB.is_active.is_(True),
    ).order_by(GameFederationDB.name, GameFederationDB.id).all()
    players = db.query(PlayerDB.user_id, PlayerDB.federation_id).filter(
        PlayerDB.world_id == world.id, PlayerDB.is_active.is_(True),
        PlayerDB.player_type == "promoter", PlayerDB.federation_id.is_not(None),
    ).all()
    player_run = {fed_id for _, fed_id in players}
    yours = {fed_id for user_id, fed_id in players if user_id == viewer_user_id}

    shows = db.query(ShowDB).filter(
        ShowDB.world_id == world.id,
        ShowDB.is_completed.is_(True),
        ShowDB.is_canceled.is_(False),
        ShowDB.game_date >= first_week,
        ShowDB.game_date <= today,
    ).order_by(ShowDB.game_date, ShowDB.id).all()

    ratings: Dict[str, List[float]] = defaultdict(list)
    tv: Dict[str, List[float]] = defaultdict(list)
    best: Dict[str, ShowDB] = {}
    by_week: Dict[str, Dict[str, List[float]]] = defaultdict(lambda: defaultdict(list))
    for show in shows:
        if show.overall_rating is None:
            continue
        ratings[show.federation_id].append(show.overall_rating)
        if show.tv_rating is not None:
            tv[show.federation_id].append(show.tv_rating)
        if show.federation_id not in best or show.overall_rating > best[show.federation_id].overall_rating:
            best[show.federation_id] = show
        by_week[week_start(show.game_date)][show.federation_id].append(show.overall_rating)

    names = {fed.id: fed.short_name or fed.name for fed in feds}
    weeks_won: Dict[str, int] = defaultdict(int)
    week_rows = []
    for start in sorted(by_week, reverse=True):
        averages = {fed_id: _mean(values) for fed_id, values in by_week[start].items() if fed_id in names}
        if not averages:
            continue
        top = max(averages.values())
        leaders = [fed_id for fed_id, avg in averages.items() if avg == top]
        winner = leaders[0] if len(leaders) == 1 else None
        if winner:
            weeks_won[winner] += 1
        week_rows.append({
            "week_of": start,
            "winner_federation_id": winner,
            "ratings": [
                {"federation_id": fed_id, "name": names[fed_id], "average_rating": avg}
                for fed_id, avg in sorted(averages.items(), key=lambda item: (-item[1], names[item[0]]))
            ],
        })

    head_to_head = []
    for a, b in combinations([fed.id for fed in feds], 2):
        if a not in player_run and b not in player_run:
            continue
        a_wins = b_wins = ties = 0
        for week in by_week.values():
            if a in week and b in week:
                a_avg, b_avg = _mean(week[a]), _mean(week[b])
                if a_avg > b_avg:
                    a_wins += 1
                elif b_avg > a_avg:
                    b_wins += 1
                else:
                    ties += 1
        if a_wins or b_wins or ties:
            head_to_head.append({
                "federation_id": a, "name": names[a], "wins": a_wins,
                "opponent_id": b, "opponent_name": names[b], "losses": b_wins, "ties": ties,
            })

    promotions = []
    for fed in feds:
        top_show = best.get(fed.id)
        promotions.append({
            "federation_id": fed.id,
            "name": fed.name,
            "short_name": fed.short_name,
            "player_run": fed.id in player_run,
            "is_yours": fed.id in yours,
            "market_share": fed.market_share or 0.0,
            "momentum": fed.momentum or 0,
            "prestige": fed.prestige or 0,
            "shows": len(ratings[fed.id]),
            "average_rating": _avg(ratings[fed.id]),
            "average_tv_rating": _avg(tv[fed.id]),
            "weeks_won": weeks_won[fed.id],
            "best_show": {
                "show_id": top_show.id, "name": top_show.name, "game_date": top_show.game_date,
                "rating": top_show.overall_rating,
            } if top_show else None,
        })
    promotions.sort(key=lambda p: (-p["market_share"], -p["weeks_won"], p["name"]))
    return {
        "world_id": world.id,
        "game_date": today,
        "since": first_week,
        "weeks": weeks,
        "promotions": promotions,
        "head_to_head": head_to_head,
        "recent_weeks": week_rows,
    }
