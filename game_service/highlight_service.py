"""Highlight packages: every Sunday, the week's best moments go out on social media.

The package takes the matches played on the past seven days' shows (the
Sunday included) and picks each match's best spot from its play-by-play: a
finisher or the finish first, then near-falls, reversals and big moves, the
biggest hit breaking a tie. Botches and shoots are left out. The five best
spots of the week, ranked by how big the moment was, then the match's rating
and crowd heat, are posted on the world's social feed as clips from the
wrestler who hit them. Each featured wrestler gains a popularity point, and
anyone who follows them gets an alert (kind ``follow``).

A package goes out once a week. Nothing here is random.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List, Optional

from sqlalchemy.orm import Session, undefer

from game_service import notification_service
from models.defaults import unless_none
from models.game_models import (
    GameWrestlerDB, MatchDB, ShowDB, ShowSegmentDB, SocialMediaPostDB, WorldDB, WrestlerFollowDB,
)

CONFIG_KEY = "highlight_packages"
CLIPS = 5
DAYS = 7
POPULARITY = 1
SUNDAY = 6


def _best_spot(log) -> Optional[Dict]:
    best = None
    for s in log or []:
        if not isinstance(s, dict) or s.get("is_botch") or s.get("is_shoot") or not s.get("description") \
                or not s.get("attacker") or s.get("move_type") == "entrance":
            continue
        key = (s.get("highlight_tier") or 1, s.get("damage") or 0, s.get("tick") or 0)
        if best is None or key > best[0]:
            best = (key, s)
    return best[1] if best else None


def package(db: Session, world: WorldDB, game_date: str) -> List[Dict]:
    """The week's best spots, best first."""
    end = date.fromisoformat(game_date[:10])
    start = (end - timedelta(days=DAYS - 1)).isoformat()
    rows = (db.query(MatchDB, ShowDB).options(undefer(MatchDB.simulation_log))
            .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .filter(ShowDB.world_id == world.id, ShowDB.is_completed.is_(True), ShowDB.is_canceled.is_(False),
                    ShowDB.game_date >= start, ShowDB.game_date <= end.isoformat(), MatchDB.is_completed.is_(True))
            .all())
    picks = []
    for match, show in rows:
        spot = _best_spot(match.simulation_log)
        if spot is None:
            continue
        picks.append(((-(spot.get("highlight_tier") or 1), -(match.match_rating or 0), -(match.crowd_heat or 0),
                       match.id), match, show, spot))
    picks.sort(key=lambda p: p[0])
    return [{"match_id": m.id, "show": sh.name, "show_id": sh.id, "date": sh.game_date,
             "wrestler_id": sp["attacker"], "move": sp.get("move"), "tier": sp.get("highlight_tier") or 1,
             "rating": round(m.match_rating or 0, 2), "description": sp["description"]}
            for _, m, sh, sp in picks[:CLIPS]]


def tick(db: Session, world: WorldDB, game_date: str) -> List[Dict]:
    """On Sundays, post the week's highlight package once."""
    if date.fromisoformat(game_date[:10]).weekday() != SUNDAY:
        return []
    done = (world.world_config or {}).get(CONFIG_KEY) or []
    if game_date in done:
        return []
    clips = package(db, world, game_date)
    if not clips:
        return []  # a quiet week leaves the world untouched
    world.world_config = {**(world.world_config or {}), CONFIG_KEY: (list(done) + [game_date])[-8:]}
    people = {w.id: w for w in db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id.in_({c["wrestler_id"] for c in clips}))}
    featured = set()
    for rank, c in enumerate(clips, 1):
        w = people.get(c["wrestler_id"])
        if w is None:
            continue
        db.add(SocialMediaPostDB(
            wrestler_id=w.id, world_id=world.id, game_date=game_date, platform="youtube", post_type="kayfabe",
            content=f"Highlight of the week #{rank}: {c['description']} ({c['show']}, {c['date']})"[:1000],
            engagement_score=min(100, 40 + 10 * c["tier"] + int(c["rating"] * 5)), fan_reaction="positive",
            popularity_impact=POPULARITY if w.id not in featured else 0, is_viral=rank == 1))
        if w.id not in featured and w.is_active:
            w.popularity = min(100, unless_none(w.popularity, 50) + POPULARITY)
        featured.add(w.id)
    for f in db.query(WrestlerFollowDB).filter(WrestlerFollowDB.world_id == world.id,
                                               WrestlerFollowDB.wrestler_id.in_(featured)):
        name = people[f.wrestler_id].name
        notification_service.notify(db, f.user_id, "follow", f"{name} made this week's highlight package",
                                    next(c["description"] for c in clips if c["wrestler_id"] == f.wrestler_id),
                                    world_id=world.id, link=f"/wrestlers/{f.wrestler_id}",
                                    key=f"highlight:{f.id}:{game_date}")
    db.flush()
    return clips
