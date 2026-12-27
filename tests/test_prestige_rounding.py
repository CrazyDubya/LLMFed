"""Half a point of prestige is worth the same to every promotion."""

import pytest

from game_service import viewership_service as vs


def _show(small, sid, **kw):
    return small.show(sid, "home", show_type="weekly", is_completed=True, **{"overall_rating": 3.0, **kw})


@pytest.mark.parametrize("start", [50, 51])
def test_half_points_count_on_about_half_the_shows(small, start):
    fed = small.fed("home", prestige=start)
    _show(small, "before", tv_rating=1.0)
    gained = 0
    for i in range(200):
        fed.prestige = start
        show = _show(small, f"s{i}", tv_rating=9.0)
        vs.update_federation_fanbase(small.db, fed, show)
        gained += fed.prestige - start
        show.tv_rating = None
        small.db.flush()
    assert 75 <= gained <= 125


def test_whole_points_are_unchanged(small):
    fed = small.fed("home", prestige=50)
    vs.update_federation_fanbase(small.db, fed, _show(small, "bad", overall_rating=1.0))
    assert fed.prestige == 49
    vs.update_federation_fanbase(small.db, fed, _show(small, "great", overall_rating=4.5, capacity=100, attendance=95))
    assert fed.prestige == 50


def test_a_bad_show_on_a_good_night_loses_half_a_point(small):
    show = _show(small, "s")
    assert {vs.whole_points(-0.5, type("S", (), {"id": f"x{i}", "game_date": show.game_date})) for i in range(20)} == {-1, 0}
