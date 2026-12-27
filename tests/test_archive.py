"""Old worlds shed match detail, and nothing a screen needs."""

import pytest

from game_service import archive_service as archive
from game_service.world_ticker import WorldTicker
from models.game_models import MatchDB, MatchEventDB, SocialMediaPostDB, WorldStateDB

TODAY = "2028-03-06"


def _spots():
    return [{"tick": t, "attacker": "a", "defender": "b", "description": f"spot {t}",
             "highlight_tier": 3 if t == 6 else 2 if t == 3 else 1} for t in range(7)]


@pytest.fixture
def world(small):
    small.world.current_game_date = TODAY
    small.fed("home")
    small.wrestler("a", fed="home")
    small.wrestler("b", fed="home")

    def card(mid, day, **kw):
        small.show(f"s-{mid}", "home", day=day, is_completed=True)
        match = small.match(mid, ["a"], ["b"], show=f"s-{mid}", simulation_log=_spots(), **kw)
        small.add(MatchEventDB(match_id=mid, tick=1, event_type="power", description="x"))
        return match
    return small, card


def _ticks(small, mid):
    return [s["tick"] for s in small.db.get(MatchDB, mid).simulation_log]


def test_what_goes_and_what_stays(world):
    small, card = world
    card("ancient", "2026-01-05")
    card("classic", "2026-02-05", match_rating=4.8)
    card("recent", "2027-12-01")
    card("live", "2028-03-01")

    done = archive.weekly(small.db, small.world, TODAY)
    small.db.commit()

    assert done == {"events": 3, "matches": 1, "posts": 0}
    assert _ticks(small, "ancient") == [3, 6]
    assert small.db.get(MatchDB, "ancient").notes == {"highlights_only": True}
    assert all(len(_ticks(small, m)) == 7 for m in ("classic", "recent", "live"))
    assert [e.match_id for e in small.db.query(MatchEventDB)] == ["live"]
    assert archive.weekly(small.db, small.world, TODAY) == {"events": 0, "matches": 0, "posts": 0}


def test_the_booths_lines_still_point_at_their_spots(world):
    small, card = world
    card("called", "2026-01-05", commentary={"lines": [{"spot_index": 1, "line": "Oh!"}, {"spot_index": 6}]})
    archive.weekly(small.db, small.world, TODAY)
    assert [(s["index"], s["tick"]) for s in small.db.get(MatchDB, "called").simulation_log] == [
        (1, 1), (3, 3), (6, 6)]


def test_an_old_world_catches_up_a_few_shows_at_a_time(world, monkeypatch):
    small, card = world
    monkeypatch.setattr(archive, "SHOWS_PER_WEEK", 2)
    for i in range(5):
        card(f"m{i}", "2026-01-05" if i < 3 else "2026-01-12")
    trimmed = [archive.weekly(small.db, small.world, TODAY)["matches"] for _ in range(4)]
    assert trimmed == [2, 2, 1, 0]


def test_quiet_old_posts_go_and_viral_ones_stay(world):
    small, _ = world
    for pid, day, viral in (("old", "2026-01-05", False), ("viral", "2026-01-05", True), ("new", "2028-03-01", False)):
        small.add(SocialMediaPostDB(id=pid, world_id="w", wrestler_id="a", game_date=day, content="x", is_viral=viral))
    assert archive.weekly(small.db, small.world, TODAY)["posts"] == 1
    small.db.expire_all()
    assert {p.id for p in small.db.query(SocialMediaPostDB)} == {"viral", "new"}


def test_the_ticker_tidies_on_mondays(world):
    small, card = world
    card("ancient", "2026-01-05")
    small.world.current_game_date = "2028-03-05"
    small.db.commit()
    WorldTicker(small.db, "w").tick(1)
    assert _ticks(small, "ancient") == [3, 6]
    assert small.db.query(WorldStateDB).filter_by(key="day_problems").count() == 0
