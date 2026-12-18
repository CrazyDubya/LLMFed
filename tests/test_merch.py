"""Merch follows stars: who sells, who gets paid, and what it does backstage."""

from contextlib import contextmanager

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import contract_renewal_service as renewals
from game_service import merch_service as merch
from models.game_models import (
    Base, ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, GimmickHistoryDB, MerchSalesDB,
    UserDB, WorldDB,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _world(db, wrestlers=(("star", 90, "face"), ("mid", 50, "face"), ("heel", 90, "heel"))):
    world = WorldDB(id="w1", name="W", current_game_date="2026-03-10", current_tick=5)
    fed = GameFederationDB(id="f1", world_id="w1", name="Fed", short_name="FED", is_npc=True,
                           prestige=50, budget=100_000, is_active=True)
    db.add_all([world, fed])
    for wid, pop, align in wrestlers:
        db.add(GameWrestlerDB(id=wid, world_id="w1", name=wid.title(), popularity=pop, alignment=align,
                              morale=60, is_active=True))
        db.add(ContractDB(world_id="w1", federation_id="f1", wrestler_id=wid, start_date="2026-01-01",
                          end_date="2026-06-01", salary_weekly=2000, merchandise_split=0.1))
    db.flush()
    return world, fed


class Log(list):
    def __call__(self, kind, text, involved=None, importance=5):
        self.append((kind, text))


def test_appeal_follows_popularity_alignment_and_bumps():
    star = GameWrestlerDB(popularity=90, alignment="face")
    mid = GameWrestlerDB(popularity=45, alignment="face")
    heel = GameWrestlerDB(popularity=90, alignment="heel")
    assert merch.appeal(star) == pytest.approx(4 * merch.appeal(mid))
    assert merch.appeal(heel) < merch.appeal(star)
    assert merch.appeal(star, fresh=True) == pytest.approx(merch.appeal(star) * merch.FRESH_GIMMICK_BOOST)
    assert merch.appeal(star, champion=True) == pytest.approx(merch.appeal(star) * merch.CHAMPION_BOOST)
    assert merch.appeal(star, worked=True) == pytest.approx(merch.appeal(star) * merch.WORKED_SHOW_BOOST)


def test_a_show_splits_merch_by_who_sells_and_pays_their_cut(db):
    _, fed = _world(db)
    paid = merch.after_show(db, fed, "2026-03-10", 1000.0, worked_ids=[])
    rows = {r.wrestler_id: r for r in db.query(MerchSalesDB).all()}
    assert sum(r.revenue for r in rows.values()) == pytest.approx(1000.0, abs=0.05)
    assert rows["star"].revenue > rows["heel"].revenue > rows["mid"].revenue
    assert paid == pytest.approx(100.0, abs=0.05)
    assert rows["star"].cut == pytest.approx(rows["star"].revenue * 0.1, abs=0.01)
    assert all(r.month == "2026-03" for r in rows.values())


def test_working_the_show_and_holding_a_title_sell_more(db):
    _, fed = _world(db, wrestlers=(("a", 70, "face"), ("b", 70, "face"), ("c", 70, "face")))
    db.add(ChampionshipDB(world_id="w1", federation_id="f1", name="World", current_holder_id="c", is_active=True))
    db.flush()
    merch.after_show(db, fed, "2026-03-10", 900.0, worked_ids=["a"])
    rows = {r.wrestler_id: r for r in db.query(MerchSalesDB).all()}
    assert rows["a"].revenue > rows["c"].revenue > rows["b"].revenue
    assert rows["a"].shows == 1 and rows["b"].shows == 0


def test_a_fresh_gimmick_sells_more_but_a_first_gimmick_does_not(db):
    _, fed = _world(db, wrestlers=(("new", 70, "face"), ("old", 70, "face")))
    new, old = db.get(GameWrestlerDB, "new"), db.get(GameWrestlerDB, "old")
    new.gimmick_changes = 1
    db.add_all([GimmickHistoryDB(wrestler_id="new", gimmick_name="New", start_date="2026-02-20", is_active=True),
                GimmickHistoryDB(wrestler_id="old", gimmick_name="Old", start_date="2026-02-20", is_active=True)])
    db.flush()
    assert merch._fresh(db, new, "2026-03-10") and not merch._fresh(db, old, "2026-03-10")
    assert not merch._fresh(db, new, "2026-07-01")


def test_a_bigger_split_pays_more(db):
    _, fed = _world(db, wrestlers=(("a", 70, "face"),))
    db.query(ContractDB).one().merchandise_split = 0.25
    assert merch.after_show(db, fed, "2026-03-10", 400.0, worked_ids=[]) == pytest.approx(100.0)


def test_no_money_or_no_roster_pays_nothing(db):
    _, fed = _world(db, wrestlers=())
    assert merch.after_show(db, fed, "2026-03-10", 500.0, worked_ids=[]) == 0.0
    assert merch.after_show(db, fed, "2026-03-10", 0.0, worked_ids=[]) == 0.0


def test_months_add_up_and_the_report_ranks_sellers(db):
    _, fed = _world(db)
    merch.after_show(db, fed, "2026-01-20", 1000.0, worked_ids=[])
    merch.after_show(db, fed, "2026-03-10", 1000.0, worked_ids=["mid"])
    merch.after_show(db, fed, "2026-03-17", 1000.0, worked_ids=["mid"])
    assert db.query(MerchSalesDB).filter_by(month="2026-03").count() == 3
    report = merch.report(db, fed, "2026-03-20")
    assert report["months"] == ["2026-03", "2026-02", "2026-01"]
    assert [t["rank"] for t in report["top_sellers"]] == [1, 2, 3]
    assert report["top_sellers"][0]["wrestler"] == "Star"
    assert report["this_month"]["revenue"] == pytest.approx(2000.0, abs=0.1)
    assert report["this_month"]["paid_to_talent"] == pytest.approx(200.0, abs=0.1)
    assert sum(t["share"] for t in report["top_sellers"]) == pytest.approx(1.0, abs=0.01)


def test_months_back_crosses_the_year():
    assert merch._months_back("2026-02-14", 3) == ["2026-02", "2026-01", "2025-12"]


def test_last_months_top_sellers_get_a_morale_lift_on_the_first(db):
    world, fed = _world(db, wrestlers=(("a", 90, "face"), ("b", 80, "face"), ("c", 70, "face"), ("d", 30, "face")))
    merch.after_show(db, fed, "2026-03-10", 1000.0, worked_ids=[])
    log = Log()
    assert merch.monthly(db, world, "2026-03-15", log) == []
    events = merch.monthly(db, world, "2026-04-01", log)
    assert events == ["Fed merch leaders: A, B, C"]
    morale = {w.id: w.morale for w in db.query(GameWrestlerDB).all()}
    assert morale == {"a": 63, "b": 63, "c": 63, "d": 60}
    assert log[0][0] == "merch_top_sellers"


def test_a_top_seller_asks_for_more_at_renewal(db):
    _, fed = _world(db)
    merch.after_show(db, fed, "2026-03-10", 5000.0, worked_ids=[])
    contract = db.query(ContractDB).filter_by(wrestler_id="star").one()
    star = db.get(GameWrestlerDB, "star")
    contract.salary_weekly = renewals.market_salary(db, star)  # so the floor and ceiling don't bind
    assert merch.renewal_bonus(db, "f1", "star", "2026-03-20") == merch.RENEWAL_ASK_BONUS[1]
    assert merch.renewal_bonus(db, "f1", "star", None) == 0.0
    plain = renewals.wrestler_ask(db, contract, star)
    top = renewals.wrestler_ask(db, contract, star, "2026-03-20")
    assert top > plain
    assert top == pytest.approx(plain * 1.10, rel=0.03)


# -- route ------------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "merch.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as db:
        for uid in ("u-host", "u-out"):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
        db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"} for n in ("host", "out")}

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


def test_the_promoter_sees_their_merch_and_outsiders_dont(api):
    client, tokens, sessions = api
    r = client.post("/game/new-game", headers=tokens["host"], json={
        "world": {"name": "Merch", "world_config": {"seed": 4}, "history_years": 0},
        "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
    assert r.status_code == 201, r.text
    wid = r.json()["world_id"]
    with sessions() as db:
        fid = db.query(GameFederationDB).filter_by(world_id=wid, is_npc=False).one().id
        rival = db.query(GameFederationDB).filter_by(world_id=wid, is_npc=True).first().id
    mine = client.get(f"/game/federations/{fid}/merch", headers=tokens["host"])
    assert mine.status_code == 200, mine.text
    assert mine.json()["top_sellers"] == [] and mine.json()["this_month"]["revenue"] == 0
    assert client.get(f"/game/federations/{fid}/merch", headers=tokens["out"]).status_code in (403, 404)
    assert client.get(f"/game/federations/{rival}/merch", headers=tokens["host"]).status_code in (403, 404)


def test_a_played_show_pays_the_roster_out_of_the_promotions_take(db):
    from game_service import show_service
    from game_service.show_simulation_service import simulate_show
    from tests.test_fan_voice import _quiet, _world as played_world
    world, fed, _title, roster = played_world(db)
    show = show_service.create_show(db, world.id, fed.id, "Live TV", game_date=world.current_game_date)
    show_service.book_match(db, show.id, world.id, [w.id for w in roster[:2]])
    db.flush()
    simulate_show(db, show, world, _quiet)
    db.flush()
    impact = show.audience_impact or {}
    if not impact.get("merch_revenue"):
        pytest.skip("federation has no fan base buying merch")
    rows = db.query(MerchSalesDB).filter_by(federation_id=fed.id).all()
    assert sum(r.revenue for r in rows) == pytest.approx(impact["merch_revenue"], abs=0.1)
    assert sum(r.cut for r in rows) == pytest.approx(impact["merch_paid_to_talent"], abs=0.1)
    worked = {r.wrestler_id for r in rows if r.shows}
    assert worked == {roster[0].id, roster[1].id}


# -- query-count regressions ------------------------------------------------

@contextmanager
def _capture_sql(db):
    statements = []

    def _listener(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", _listener)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", _listener)


def _select_count(statements):
    return sum(1 for stmt in statements if stmt.lstrip().upper().startswith("SELECT"))


def _seeded_roster(roster_size: int):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    world = WorldDB(id="w1", name="W", current_game_date="2026-03-10", current_tick=5)
    fed = GameFederationDB(id="f1", world_id="w1", name="Fed", short_name="FED", is_npc=True,
                           prestige=50, budget=100_000, is_active=True)
    session.add_all([world, fed])
    for i in range(roster_size):
        wid = f"w_{i:02d}"
        repackaged = i % 2 == 0
        session.add(GameWrestlerDB(
            id=wid, world_id="w1", name=f"Wrestler {i}", popularity=70, alignment="face",
            morale=60, is_active=True, gimmick_changes=1 if repackaged else 0,
        ))
        session.add(ContractDB(
            world_id="w1", federation_id="f1", wrestler_id=wid, start_date="2026-01-01",
            end_date="2026-06-01", salary_weekly=2000, merchandise_split=0.1,
        ))
        if repackaged:
            session.add(GimmickHistoryDB(
                wrestler_id=wid, gimmick_name=f"Gim {i}",
                start_date="2026-02-20" if i % 4 == 0 else "2025-01-01",
                is_active=True,
            ))
    session.add(ChampionshipDB(world_id="w1", federation_id="f1", name="World",
                               current_holder_id="w_00", is_active=True))
    session.flush()
    return engine, session, fed


def test_after_show_uses_constant_select_queries_as_roster_grows():
    counts = {}
    for size in (5, 25):
        engine, session, fed = _seeded_roster(size)
        try:
            with _capture_sql(session) as first_sql:
                merch.after_show(session, fed, "2026-03-10", 1000.0, worked_ids=["w_00", "w_01"])
            with _capture_sql(session) as second_sql:
                merch.after_show(session, fed, "2026-03-17", 1000.0, worked_ids=["w_00", "w_01"])
            counts[size] = (_select_count(first_sql), _select_count(second_sql))
            rows = {r.wrestler_id: r for r in session.query(MerchSalesDB).all()}
            assert len(rows) == size
            # w_04 has a fresh repackaged gimmick (2026-02-20); w_02 has a stale one (2025-01-01)
            assert rows["w_04"].revenue > rows["w_02"].revenue
        finally:
            session.close()
            engine.dispose()

    assert counts[5] == counts[25]
    assert counts[25] == (4, 4)


def test_after_show_skips_gimmick_query_and_ignores_invalid_start_dates(db):
    _, fed = _world(db, wrestlers=(("a", 70, "face"), ("b", 70, "face"), ("c", 70, "face")))
    db.flush()

    # No wrestler has gimmick_changes > 0 -> skips GimmickHistoryDB query entirely (3 SELECTs)
    with _capture_sql(db) as sql_no_gimmick:
        merch.after_show(db, fed, "2026-03-10", 900.0, worked_ids=[])
    assert _select_count(sql_no_gimmick) == 3
    assert not any("gimmick_history" in stmt.lower() for stmt in sql_no_gimmick)

    # Empty or invalid game_date skips GimmickHistoryDB query
    a = db.get(GameWrestlerDB, "a")
    b = db.get(GameWrestlerDB, "b")
    c = db.get(GameWrestlerDB, "c")
    a.gimmick_changes = 1
    b.gimmick_changes = 1
    c.gimmick_changes = 1
    db.add_all([
        GimmickHistoryDB(wrestler_id="a", gimmick_name="Fresh", start_date="2026-02-20", is_active=True),
        GimmickHistoryDB(wrestler_id="b", gimmick_name="NullDate", start_date=None, is_active=True),
        GimmickHistoryDB(wrestler_id="c", gimmick_name="BadDate", start_date="not-a-date", is_active=True),
    ])
    db.flush()

    with _capture_sql(db) as sql_invalid_date:
        assert merch._fresh_wrestler_ids(db, [a, b, c], "") == set()
        assert merch._fresh_wrestler_ids(db, [a, b, c], "bad-date") == set()
    assert _select_count(sql_invalid_date) == 0

    # Valid game_date: only 'a' gets fresh boost; NULL and unparseable start_dates are ignored
    merch.after_show(db, fed, "2026-03-17", 900.0, worked_ids=[])
    rows = {r.wrestler_id: r for r in db.query(MerchSalesDB).filter_by(month="2026-03").all()}
    assert rows["a"].revenue > rows["b"].revenue == pytest.approx(rows["c"].revenue, abs=0.01)


def test_report_runs_at_most_two_select_queries(db):
    _, fed = _world(db)
    db.flush()

    # Empty sales: only 1 SELECT (merch_sales), no wrestler name lookup
    with _capture_sql(db) as empty_sql:
        empty_rep = merch.report(db, fed, "2026-03-20")
    assert _select_count(empty_sql) == 1
    assert empty_rep["top_sellers"] == []
    assert empty_rep["this_month"] == {"revenue": 0, "paid_to_talent": 0}

    # Multi-month sales: at most 2 SELECTs (merch_sales + game_wrestlers)
    merch.after_show(db, fed, "2026-01-20", 1000.0, worked_ids=[])
    merch.after_show(db, fed, "2026-02-15", 1000.0, worked_ids=[])
    merch.after_show(db, fed, "2026-03-10", 1000.0, worked_ids=["mid"])
    db.flush()

    with _capture_sql(db) as rep_sql:
        rep = merch.report(db, fed, "2026-03-20")
    assert _select_count(rep_sql) <= 2
    assert rep["this_month"]["revenue"] == pytest.approx(1000.0, abs=0.1)
    assert rep["this_month"]["paid_to_talent"] == pytest.approx(100.0, abs=0.1)
    assert len(rep["top_sellers"]) == 3
    assert sum(t["revenue"] for t in rep["top_sellers"]) == pytest.approx(3000.0, abs=0.2)
