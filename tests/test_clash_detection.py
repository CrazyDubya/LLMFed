"""PPV clashes: rival pay-per-views on the same night split the buyers and warn the booker."""

from game_service import card_balance_service as balance, clash_service, viewership_service as vs
from models.game_models import GameFederationDB, ShowDB
from tests.test_forecast import _seed
from tests.test_forecast import db  # noqa: F401  (pytest fixture)


def _rival(db, fed_id="r", prestige=60, date="2026-06-02", show_type="ppv", canceled=False):  # noqa: F811
    if db.get(GameFederationDB, fed_id) is None:
        db.add(GameFederationDB(id=fed_id, world_id="w", name=f"Rival {fed_id.upper()}", prestige=prestige,
                                momentum=50))
    show = ShowDB(id=f"s-{fed_id}-{date}-{show_type}", world_id="w", federation_id=fed_id, name="Mayhem",
                  show_type=show_type, game_date=date, capacity=8000, is_canceled=canceled)
    db.add(show)
    db.flush()
    return show


def test_no_rival_keeps_every_buy(db):  # noqa: F811
    show = _seed(db, show_type="ppv")
    _rival(db, date="2026-06-09")
    _rival(db, fed_id="q", show_type="weekly")
    _rival(db, fed_id="x", canceled=True)
    assert clash_service.rival_ppvs(db, show) == []
    assert clash_service.buys_multiplier(db, show) == 1.0
    assert clash_service.warning(db, show) is None


def test_equal_promotions_split_evenly(db):  # noqa: F811
    show = _seed(db, show_type="ppv")
    _rival(db, prestige=60)
    assert clash_service.buys_multiplier(db, show) == 0.75


def test_bigger_promotion_keeps_more(db):  # noqa: F811
    show = _seed(db, show_type="ppv")
    db.get(GameFederationDB, "f").prestige = 80
    rival = _rival(db, prestige=20)
    assert clash_service.buys_multiplier(db, show) == 0.9
    assert clash_service.buys_multiplier(db, rival) == 0.6


def test_more_rivals_cut_deeper_but_never_below_half(db):  # noqa: F811
    show = _seed(db, show_type="ppv")
    _rival(db, fed_id="r", prestige=60)
    _rival(db, fed_id="q", prestige=60)
    two_way = 0.5 + 0.5 / 3
    assert abs(clash_service.buys_multiplier(db, show) - round(two_way, 4)) < 1e-9
    db.get(GameFederationDB, "f").prestige = 0
    assert clash_service.buys_multiplier(db, show) > clash_service.FLOOR


def test_clash_lowers_ppv_buys(db):  # noqa: F811
    show = _seed(db, show_type="ppv")
    fed = db.get(GameFederationDB, "f")
    alone = vs.ppv_buys_before_noise(db, show, fed, 50.0)
    _rival(db, prestige=60)
    assert abs(vs.ppv_buys_before_noise(db, show, fed, 50.0) - alone * 0.75) <= 1


def test_warning_names_the_rival_show(db):  # noqa: F811
    show = _seed(db, show_type="ppv")
    _rival(db, prestige=60)
    warnings = balance.check(db, show)
    assert warnings[0]["kind"] == "ppv_clash"
    assert warnings[0]["rivals"] == ["Rival R's Mayhem"] and warnings[0]["keep_percent"] == 75
    assert "75%" in warnings[0]["message"]
