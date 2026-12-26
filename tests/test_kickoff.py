"""Kickoff pre-show: up to two free matches before a PPV, outside its rating, adding up to 5% buys."""

import pytest

from game_service import forecast_service, kickoff_service as kickoff, viewership_service as vs
from models.game_models import GameFederationDB, MatchDB, ShowDB, ShowSegmentDB
from tests.test_booking_routes import booking_client  # noqa: F401 — shared fixture
from tests.test_forecast import _match, _seed, _wrestler
from tests.test_forecast import db  # noqa: F401  (pytest fixture)


def _kick(db, show, pos, a, b):  # noqa: F811
    m = _match(db, show, pos, a, b)
    db.flush()
    kickoff.mark(db, show, db.query(ShowSegmentDB).filter_by(match_id=m.id).one())
    return m


def _order(db, show):  # noqa: F811
    return [s.match_id or s.segment_type for s in db.query(ShowSegmentDB).filter_by(show_id=show.id)
            .order_by(ShowSegmentDB.position)]


def test_kickoff_goes_to_the_front_in_booking_order(db):  # noqa: F811
    show = _seed(db, show_type="ppv")
    for wid in ("eve", "finn", "gus", "hal"):
        _wrestler(db, wid, 50)
    db.flush()
    _kick(db, show, 4, "eve", "finn")
    _kick(db, show, 5, "gus", "hal")
    assert _order(db, show) == ["m4", "m5", "m1", "m2", "promo"]
    with pytest.raises(kickoff.KickoffError, match="2 matches at most"):
        _kick(db, show, 6, "eve", "gus")


def test_only_a_ppv_has_one(db):  # noqa: F811
    show = _seed(db)
    with pytest.raises(kickoff.KickoffError, match="pay-per-view"):
        kickoff.mark(db, show, db.get(ShowSegmentDB, "seg1"))


def test_buys_boost_follows_the_kickoff_rating(db):  # noqa: F811
    show = _seed(db, show_type="ppv")
    m = db.get(MatchDB, "m1")
    kickoff.mark(db, show, db.get(ShowSegmentDB, "seg1"))
    assert kickoff.buys_boost(db, show) == 0.0            # not run yet
    m.is_completed = True
    for rating, boost in ((2.0, 0.0), (2.5, 0.0), (3.75, 0.025), (5.0, 0.05)):
        m.match_rating = rating
        db.flush()
        assert kickoff.buys_boost(db, show) == boost
    fed = db.get(GameFederationDB, "f")
    m.match_rating = 5.0
    db.flush()
    with_kick = vs.ppv_buys_before_noise(db, show, fed, 50.0)
    m.notes = {}
    db.flush()
    assert abs(with_kick - vs.ppv_buys_before_noise(db, show, fed, 50.0) * 1.05) <= 1


def test_forecast_leaves_the_kickoff_out_of_the_show_rating(db):  # noqa: F811
    show = _seed(db, show_type="ppv")
    plain = forecast_service.forecast(db, show)
    kickoff.mark(db, show, db.get(ShowSegmentDB, "seg1"))      # the weaker match
    fc = forecast_service.forecast(db, db.get(ShowDB, "s"))
    kick_rows = [r for r in fc["matches"] if r["kickoff"]]
    assert [r["wrestlers"] for r in kick_rows] == [["Cole", "Dax"]]
    assert fc["show_rating"]["mid"] > plain["show_rating"]["mid"]


def test_route_books_a_kickoff_match(booking_client):  # noqa: F811
    b = booking_client
    body = {"participant_ids": b.wrestler_ids, "kickoff": True}
    r = b.client.post(f"/game/shows/{b.show_id}/matches", json=body)
    assert r.status_code == 400 and "pay-per-view" in r.json()["message"]
    with b.sessions.begin() as s:
        s.get(ShowDB, b.show_id).show_type = "ppv"
    r = b.client.post(f"/game/shows/{b.show_id}/matches", json=body)
    assert r.status_code == 201, r.text
    with b.sessions() as s:
        assert s.get(MatchDB, r.json()["match_id"]).notes["kickoff"] is True
