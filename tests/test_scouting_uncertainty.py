"""Scouting uncertainty: prospects' stats are ranges that hold the true value and narrow with scouting."""

import itertools
from types import SimpleNamespace

from game_service import scouting_service as scouting
from models.game_models import GameFederationDB, WrestlerStatsDB
from tests.test_federation_shortlist import HOME, auth, scouting as scouting_fixture  # noqa: F401  (fixture)


def _stats(**over):
    base = {s: 50 for s in scouting.STATS}
    base.update(over)
    return SimpleNamespace(**base)


def test_ranges_always_hold_the_true_value_and_narrow():
    for true, level in itertools.product((0, 3, 37, 50, 88, 100), range(4)):
        stats = _stats(power=true)
        r = scouting.report("fed", "wrestler", stats, level)["stats"]["power"]
        assert r["low"] <= true <= r["high"] and 0 <= r["low"] and r["high"] <= 100
    widths = [scouting.report("fed", "w", _stats(power=50), lv)["stats"]["power"] for lv in range(4)]
    spans = [r["high"] - r["low"] for r in widths]
    assert spans == sorted(spans, reverse=True) and spans[-1] == 0 and spans[0] == 30


def test_window_isnt_centred_on_the_truth_and_is_stable():
    shifts = {scouting._shift("fed", f"w{i}", "power", 15) for i in range(40)}
    assert len(shifts) > 3 and max(shifts) <= 7 and min(shifts) >= -7
    a = scouting.report("fed", "w1", _stats(power=61), 1)
    assert a == scouting.report("fed", "w1", _stats(power=61), 1)


def test_exact_at_level_three():
    rep = scouting.report("fed", "w", _stats(charisma=77), 3)
    assert rep["exact"] and rep["stats"]["charisma"] == {"low": 77, "high": 77} and rep["next_cost"] is None


def test_scouting_route_narrows_and_charges(scouting_fixture):  # noqa: F811
    client, sessions = scouting_fixture
    assert client.post(f"{HOME}/prospect/scout", headers=auth("promoter")).status_code == 409   # not shortlisted
    assert client.post(HOME, json={"wrestler_id": "prospect"}, headers=auth("promoter")).status_code == 204
    with sessions.begin() as db:
        db.get(GameFederationDB, "home-fed").budget = 6000
        if db.query(WrestlerStatsDB).filter_by(wrestler_id="prospect").first() is None:
            db.add(WrestlerStatsDB(wrestler_id="prospect", power=72))
    before = client.get(HOME, headers=auth("promoter")).json()[0]["report"]["stats"]["power"]
    r = client.post(f"{HOME}/prospect/scout", headers=auth("promoter"))
    assert r.status_code == 200, r.text
    after = r.json()["stats"]["power"]
    assert r.json()["level"] == 1 and after["high"] - after["low"] < before["high"] - before["low"]
    assert client.post(f"{HOME}/prospect/scout", headers=auth("promoter")).status_code == 200
    broke = client.post(f"{HOME}/prospect/scout", headers=auth("promoter"))
    assert broke.status_code == 409 and "budget" in broke.text
    with sessions() as db:
        assert db.get(GameFederationDB, "home-fed").budget == 1000
    assert client.post(f"{HOME}/prospect/scout", headers=auth("rival")).status_code == 403
