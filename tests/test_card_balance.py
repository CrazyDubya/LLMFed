"""Card balance checks: warnings about how a card is put together, never a block."""

from game_service import card_balance_service as balance, forecast_service
from models.game_models import (
    ContractDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowSegmentDB,
)
from tests.test_forecast import _match, _seed, _wrestler
from tests.test_forecast import db  # noqa: F401  (pytest fixture)


def kinds(db, show):  # noqa: F811 (not the fixture)
    return [w["kind"] for w in balance.check(db, show)]


def _sign(db, wid, gender="male", injured=False):  # noqa: F811
    w = db.get(GameWrestlerDB, wid)
    w.gender, w.is_injured = gender, injured
    db.add(ContractDB(id=f"c-{wid}", world_id="w", federation_id="f", wrestler_id=wid, salary_weekly=500,
                      start_date="2026-01-01", end_date="2027-01-01"))
    db.flush()


def test_a_tidy_weekly_card_has_no_warnings(db):  # noqa: F811
    show = _seed(db)
    assert kinds(db, show) == []


def test_ppv_without_a_title_match(db):  # noqa: F811
    show = _seed(db, show_type="ppv")
    assert kinds(db, show) == []
    m = db.get(MatchDB, "m2")
    m.is_title_match, m.championship_id = False, None
    db.flush()
    assert kinds(db, show) == ["no_title_match"]


def test_women_on_the_roster_but_not_on_the_card(db):  # noqa: F811
    show = _seed(db)
    for wid in ("ivy", "jade"):
        _wrestler(db, wid, 60)
    db.flush()
    _sign(db, "ivy", "female")
    _sign(db, "jade", "female", injured=True)
    assert kinds(db, show) == []          # one fit woman cannot make a match
    db.get(GameWrestlerDB, "jade").is_injured = False
    db.flush()
    assert kinds(db, show) == ["no_womens_match"]
    db.get(GameWrestlerDB, "cole").gender = "female"
    db.flush()
    assert kinds(db, show) == []


def test_booked_twice_names_the_wrestler(db):  # noqa: F811
    show = _seed(db)
    _match(db, show, 4, "cole", "brute")
    db.flush()
    warning = next(w for w in balance.check(db, show) if w["kind"] == "booked_twice")
    assert warning["wrestlers"] == ["Brute", "Cole"]


def test_three_gimmick_matches(db):  # noqa: F811
    show = _seed(db)
    for wid in ("eve", "finn"):
        _wrestler(db, wid, 50)
    db.flush()
    _match(db, show, 4, "eve", "finn")
    for mid, kind in (("m1", "ladder"), ("m2", "cage")):
        db.get(MatchDB, mid).match_type = kind
    db.flush()
    assert "gimmick_heavy" not in kinds(db, show)
    db.get(MatchDB, "m4").match_type = "tables"
    db.flush()
    assert kinds(db, show) == ["gimmick_heavy"]


def test_one_match_cards_are_not_judged(db):  # noqa: F811
    show = _seed(db, show_type="ppv")
    db.query(ShowSegmentDB).filter_by(id="seg2").delete()
    db.query(MatchParticipantDB).filter_by(match_id="m2").delete()
    db.flush()
    assert kinds(db, show) == []


def test_forecast_carries_the_warnings(db):  # noqa: F811
    show = _seed(db, show_type="ppv")
    db.get(MatchDB, "m2").is_title_match = False
    db.get(MatchDB, "m2").championship_id = None
    db.flush()
    fc = forecast_service.forecast(db, show)
    assert [w["kind"] for w in fc["balance"]] == ["no_title_match"]
