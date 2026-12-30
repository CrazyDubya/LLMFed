"""Backstage incidents: what happens, how the promoter handles it, and what doing nothing costs."""

from contextlib import contextmanager
from datetime import date, timedelta

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import incident_service as incidents
from game_service import injuries
from game_service.ticker_query_helpers import get_federation_roster
from game_service.wrestler_lifecycle_service import recover_injury
from models.db_models import Base
from models.game_models import (
    BackstageIncidentDB, ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, StorylineDB, UserDB, WorldDB,
    WrestlerRelationshipDB,
)

TODAY = "2026-04-01"


class Feed:
    def __init__(self):
        self.lines = []

    def __call__(self, text, **kwargs):
        self.lines.append((text, kwargs))


def _world(db, seed=None):
    config = {"seed": seed} if seed is not None else {}
    db.add(WorldDB(id="w", name="Locker Room", current_game_date=TODAY, world_config=config))
    for fid, npc in (("home", False), ("away", False), ("ai", True)):
        db.add(GameFederationDB(id=fid, world_id="w", name=fid.title(), short_name=fid.upper(), is_npc=npc,
                                budget=100_000))
    db.flush()
    for user, fid in (("u-home", "home"), ("u-away", "away")):
        db.add(UserDB(id=user, username=user, email=f"{user}@example.test", password_hash="x"))
        db.flush()
        db.add(PlayerDB(user_id=user, world_id="w", player_type="promoter", federation_id=fid))
    db.flush()


def _wrestler(db, wid, fed, *, morale=75, years=8, salary=2000):
    db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title(), morale=morale, experience_years=years,
                          career_phase="rookie" if years <= 1 else "prime"))
    db.flush()
    db.add(ContractDB(id=f"c-{wid}", world_id="w", federation_id=fed, wrestler_id=wid, status="active",
                      salary_weekly=salary, start_date="2026-01-01", end_date="2027-01-01"))
    db.flush()


def _roster(db, fed, n, **kw):
    for i in range(n):
        _wrestler(db, f"{fed}{i}", fed, **kw)


def _session(seed=None):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    _world(session, seed)
    return engine, session


@pytest.fixture
def db():
    engine, session = _session()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def always(monkeypatch):
    """Make something happen every day."""
    monkeypatch.setattr(incidents, "BASE_CHANCE", 1.0)
    monkeypatch.setattr(incidents, "MAX_CHANCE", 1.0)


@pytest.fixture
def never(monkeypatch):
    """Prevent new incidents from rolling during stale-cleanup tests."""
    monkeypatch.setattr(incidents, "BASE_CHANCE", 0.0)
    monkeypatch.setattr(incidents, "MAX_CHANCE", 0.0)


def _w(db):
    return db.get(WorldDB, "w")


def _incident(db, kind="fight", a="home0", b="home1", fed="home", on=TODAY):
    row = BackstageIncidentDB(world_id="w", federation_id=fed, kind=kind, wrestler_id=a,
                              other_id=b if kind != "no_show" else None, occurred_on=on,
                              summary=f"{a} {kind} {b}.", status="open")
    db.add(row)
    db.flush()
    return row


def test_only_promotions_a_person_runs_have_incidents(db, always):
    _roster(db, "home", 4)
    _roster(db, "away", 4)
    _roster(db, "ai", 4)
    feed = Feed()
    new = incidents.tick(db, _w(db), TODAY, feed)
    assert {i.federation_id for i in new} == {"home", "away"}
    assert all(line[1]["federation_ids"] in (["home"], ["away"]) for line in feed.lines)
    assert all(line[0].startswith("[LOCKER ROOM]") for line in feed.lines)


def test_the_setting_turns_them_off(db, always):
    _roster(db, "home", 4)
    _w(db).world_config = {incidents.SETTING: False}
    assert incidents.tick(db, _w(db), TODAY, Feed()) == []


def test_unhappy_rooms_have_more_trouble(db):
    _roster(db, "home", 4, morale=80)
    roster = get_federation_roster(
        db, "home", active_only=True, exclude_loans=True,
        npc_only=True, exclude_injured=True, distinct=True, order_by=(GameWrestlerDB.id,),
    )
    happy = incidents.daily_chance(roster)
    for w in roster:
        w.morale = 20
    assert incidents.daily_chance(roster) > happy
    assert incidents.daily_chance(roster) <= incidents.MAX_CHANCE


def test_no_more_than_two_open_at_once(db, always):
    _roster(db, "home", 8)
    for day in ("2026-04-01", "2026-04-02", "2026-04-03", "2026-04-04"):
        incidents.tick(db, _w(db), day, Feed())
    assert len(incidents.open_incidents(db, "home")) == incidents.MAX_OPEN


def test_seeded_worlds_have_the_same_trouble(always):
    def run():
        engine, session = _session(seed=1234)
        try:
            _roster(session, "home", 6)
            _wrestler(session, "rookie", "home", years=0)
            out = []
            for day in ("2026-04-01", "2026-04-02", "2026-04-03", "2026-04-04", "2026-04-05"):
                for row in incidents.tick(session, session.get(WorldDB, "w"), day, Feed()):
                    out.append((day, row.kind, row.wrestler_id, row.other_id, row.summary))
                    row.status = "handled"  # keep the room open for more
            return out
        finally:
            session.close()
            engine.dispose()

    first = run()
    assert first
    assert run() == first


def test_a_fight_costs_trust_and_morale(db, always, monkeypatch):
    _roster(db, "home", 2, morale=60)
    monkeypatch.setattr(incidents.random, "choice", lambda seq: "fight" if seq is incidents.KINDS else seq[0])
    row = incidents.roll(db, _w(db), db.get(GameFederationDB, "home"), TODAY)
    assert row.kind == "fight" and row.other_id
    rel = db.query(WrestlerRelationshipDB).one()
    assert rel.trust_level == 50 - incidents.FIGHT_TRUST_HIT
    assert rel.real_relationship == "enemies"
    assert db.get(GameWrestlerDB, row.wrestler_id).morale == 57


def test_pranks_land_on_rookies(db, always, monkeypatch):
    _roster(db, "home", 3)
    _wrestler(db, "kid", "home", years=0)
    monkeypatch.setattr(incidents.random, "choice", lambda seq: "prank" if seq is incidents.KINDS else seq[0])
    row = incidents.roll(db, _w(db), db.get(GameFederationDB, "home"), TODAY)
    assert row.kind == "prank"
    assert row.other_id == "kid"
    assert row.wrestler_id != "kid"
    assert db.get(GameWrestlerDB, "kid").morale == 70


def test_a_fine_is_a_weeks_pay(db):
    _roster(db, "home", 2, salary=3200)
    row = _incident(db)
    budget = db.get(GameFederationDB, "home").budget
    incidents.respond(db, row, "fine", TODAY)
    assert row.status == "handled" and row.response == "fine"
    assert row.fine_amount == 3200
    assert db.get(GameFederationDB, "home").budget == budget + 3200
    assert db.get(GameWrestlerDB, "home0").morale == 69
    assert db.get(GameWrestlerDB, "home1").morale == 78


def test_a_small_salary_still_pays_the_minimum_fine(db):
    _roster(db, "home", 2, salary=200)
    row = _incident(db, "no_show")
    incidents.respond(db, row, "fine", TODAY)
    assert row.fine_amount == incidents.MIN_FINE


def test_a_suspension_sits_them_out_and_they_come_back_rested(db):
    _roster(db, "home", 2)
    row = _incident(db)
    incidents.respond(db, row, "suspend", TODAY, weeks=3)
    a = db.get(GameWrestlerDB, "home0")
    assert a.is_injured and a.injury["plan"] == "suspended"
    assert a.injury_return_date == "2026-04-22" == row.suspended_until
    assert injuries.describe(a.injury) == "suspension"
    with pytest.raises(ValueError, match="suspended"):
        injuries._check_hurt(a, TODAY)
    a.condition = 40
    assert recover_injury(a, "2026-04-22")
    assert not a.is_injured and a.injury is None and a.condition == 100


def test_suspensions_run_one_to_four_weeks(db):
    _roster(db, "home", 2)
    row = _incident(db)
    with pytest.raises(incidents.IncidentError):
        incidents.respond(db, row, "suspend", TODAY, weeks=6)
    assert row.status == "open"


def test_a_storyline_takes_it_to_tv(db):
    _roster(db, "home", 2)
    row = _incident(db)
    incidents.respond(db, row, "storyline", TODAY)
    story = db.get(StorylineDB, row.storyline_id)
    assert story is not None and story.storyline_type == "feud"
    assert "Bad Blood" in story.name
    rel = db.query(WrestlerRelationshipDB).one()
    assert rel.rivalry_heat == incidents.STORYLINE_HEAT


def test_a_missed_show_cant_be_a_storyline(db):
    _roster(db, "home", 2)
    row = _incident(db, "no_show")
    assert "storyline" not in incidents.allowed(row)
    with pytest.raises(incidents.IncidentError, match="storyline"):
        incidents.respond(db, row, "storyline", TODAY)


def test_handled_once(db):
    _roster(db, "home", 2)
    row = _incident(db)
    incidents.respond(db, row, "talk", TODAY)
    with pytest.raises(incidents.IncidentError, match="already"):
        incidents.respond(db, row, "fine", TODAY)


def test_a_refusal_keeps_them_apart_until_its_settled(db):
    _roster(db, "home", 3)
    row = _incident(db, "refusal")
    with pytest.raises(incidents.IncidentError, match="refuses to work with"):
        incidents.check_booking(db, "home", ["home0", "home2", "home1"])
    incidents.check_booking(db, "home", ["home0", "home2"])
    incidents.respond(db, row, "talk", TODAY)
    incidents.check_booking(db, "home", ["home0", "home1"])


def test_left_a_week_it_is_ignored_and_the_room_notices(db, monkeypatch):
    # The day may also bring new trouble, which moves morale by itself; this is about the old one.
    monkeypatch.setattr(incidents, "roll", lambda *_: None)
    _roster(db, "home", 3)
    row = _incident(db, on="2026-03-20")
    feed = Feed()
    incidents.tick(db, _w(db), TODAY, feed)
    assert row.status == "ignored"
    assert db.get(GameWrestlerDB, "home0").morale == 77
    assert db.get(GameWrestlerDB, "home1").morale == 72
    assert db.get(GameWrestlerDB, "home2").morale == 74
    assert any("nothing done" in line[0] for line in feed.lines)


def test_someone_leaving_drops_it(db, never):
    _roster(db, "home", 3)
    row = _incident(db)
    db.get(ContractDB, "c-home1").status = "released"
    incidents.tick(db, _w(db), TODAY, Feed())
    assert row.status == "void"


@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "incidents.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions.begin() as db:
        _world(db)
        _roster(db, "home", 3)
        db.add(BackstageIncidentDB(id="inc", world_id="w", federation_id="home", kind="fight", wrestler_id="home0",
                                   other_id="home1", occurred_on=TODAY, summary="A fight.", status="open"))
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"} for n in ("home", "away")}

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
        yield client, tokens
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


def test_the_promoter_sees_and_handles_their_own(api):
    client, tokens = api
    page = client.get("/game/federations/home/incidents", headers=tokens["home"])
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["enabled"] is True
    assert [i["id"] for i in body["open"]] == ["inc"]
    assert body["open"][0]["responses"] == ["fine", "suspend", "talk", "storyline"]
    assert body["open"][0]["ignored_on"] == "2026-04-08"

    assert client.get("/game/federations/home/incidents", headers=tokens["away"]).status_code in (403, 404)
    refused = client.post("/game/incidents/inc/respond", json={"response": "talk"}, headers=tokens["away"])
    assert refused.status_code in (403, 404)

    done = client.post("/game/incidents/inc/respond", json={"response": "suspend", "weeks": 2},
                       headers=tokens["home"])
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "handled" and done.json()["suspended_until"] == "2026-04-15"
    again = client.post("/game/incidents/inc/respond", json={"response": "talk"}, headers=tokens["home"])
    assert again.status_code == 409
    assert client.post("/game/incidents/inc/respond", json={"response": "suspend", "weeks": 9},
                       headers=tokens["home"]).status_code == 422


@contextmanager
def _count_queries(session):
    statements = []
    engine = session.get_bind()

    def _before(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", _before)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", _before)


def test_quiet_tick_uses_constant_queries_regardless_of_roster_size(monkeypatch):
    monkeypatch.setattr(incidents, "BASE_CHANCE", 0.0)
    monkeypatch.setattr(incidents, "MAX_CHANCE", 0.0)

    def run_week(roster_size):
        engine, session = _session(seed=77)
        try:
            _roster(session, "home", roster_size)
            _roster(session, "away", roster_size)
            world = _w(session)
            start = date.fromisoformat(TODAY)
            with _count_queries(session) as queries:
                for offset in range(7):
                    day = (start + timedelta(days=offset)).isoformat()
                    incidents.tick(session, world, day, Feed())
            return len(queries)
        finally:
            session.close()
            engine.dispose()

    small = run_week(5)
    large = run_week(30)
    assert small == large
    assert large <= 45


def test_fight_roll_batches_relationship_lookups(monkeypatch):
    monkeypatch.setattr(incidents, "BASE_CHANCE", 1.0)
    monkeypatch.setattr(incidents, "MAX_CHANCE", 1.0)
    monkeypatch.setattr(incidents.random, "choice", lambda seq: "fight" if seq is incidents.KINDS else seq[0])

    def run_fight(roster_size):
        engine, session = _session(seed=88)
        try:
            _roster(session, "home", roster_size, morale=60)
            for i in range(1, roster_size):
                first, second = sorted(("home0", f"home{i}"))
                session.add(WrestlerRelationshipDB(
                    world_id="w", wrestler1_id=first, wrestler2_id=second,
                    trust_level=20 + (i % 40), real_relationship="enemies" if i % 4 == 0 else None,
                ))
            session.flush()
            world = _w(session)
            fed = session.get(GameFederationDB, "home")
            with _count_queries(session) as queries:
                row = incidents.roll(session, world, fed, TODAY)
            assert row is not None and row.kind == "fight" and row.other_id is not None
            rel_selects = [q for q in queries if "FROM wrestler_relationships" in q]
            assert len(rel_selects) == 2  # 1 batched lookup in _bad_blood + 1 in _relationship_or_new
            return len(queries)
        finally:
            session.close()
            engine.dispose()

    small = run_fight(5)
    large = run_fight(30)
    assert small <= 7
    assert large <= 7


def test_close_stale_batches_active_roster_checks(db):
    _roster(db, "home", 6)
    _roster(db, "away", 6)
    world = _w(db)

    # Empty open incidents returns early after a single query.
    with _count_queries(db) as empty_queries:
        assert incidents._close_stale(db, world, TODAY) == []
    assert len(empty_queries) == 1

    # Multiple open incidents across federations are checked in one batched query.
    keep_home = _incident(db, "fight", "home0", "home1", fed="home")
    void_released = _incident(db, "fight", "home2", "home3", fed="home")
    void_inactive = _incident(db, "refusal", "away0", "away1", fed="away")
    keep_away = _incident(db, "no_show", "away2", None, fed="away")

    db.get(ContractDB, "c-home3").status = "released"
    db.get(GameWrestlerDB, "away1").is_active = False
    db.flush()

    with _count_queries(db) as queries:
        closed = incidents._close_stale(db, world, TODAY)

    assert len(queries) == 2
    assert {row.id for row in closed} == {void_released.id, void_inactive.id}
    assert void_released.status == "void"
    assert void_inactive.status == "void"
    assert keep_home.status == "open"
    assert keep_away.status == "open"


def test_overview_batches_wrestler_and_contract_queries(db):
    _roster(db, "home", 25, salary=1500)
    fed = db.get(GameFederationDB, "home")

    # Empty federation emits only the open + recent queries (no empty IN clauses).
    with _count_queries(db) as empty_queries:
        empty_out = incidents.overview(db, fed, TODAY)
    assert empty_out["open"] == [] and empty_out["recent"] == []
    assert len(empty_queries) == 2

    # Open incident #1: wrestler with two active contracts (first salary should win, matching fine_for).
    db.add(ContractDB(id="c-home0-second", world_id="w", federation_id="home", wrestler_id="home0",
                      status="active", salary_weekly=9900, start_date="2026-02-01", end_date="2027-02-01"))
    open_with_multi = _incident(db, "fight", "home0", "home1", fed="home")

    # Open incident #2: wrestler with no active contract (should fall back to MIN_FINE).
    db.get(ContractDB, "c-home2").status = "released"
    open_no_contract = _incident(db, "no_show", "home2", None, fed="home")

    # 20 recent incidents to exercise the full overview window.
    for i in range(20):
        db.add(BackstageIncidentDB(
            id=f"recent-{i}", world_id="w", federation_id="home", kind="fight",
            wrestler_id=f"home{i % 20}", other_id=f"home{(i + 1) % 20}",
            occurred_on="2026-03-01", handled_on=f"2026-03-{(i % 20) + 1:02d}",
            summary=f"Recent {i}", status="handled", response="talk", outcome="Talked.",
        ))
    db.commit()
    db.expire_all()
    fed = db.get(GameFederationDB, "home")

    with _count_queries(db) as queries:
        out = incidents.overview(db, fed, TODAY)

    assert len(queries) == 4
    assert len(out["open"]) == 2
    assert len(out["recent"]) == 20

    open_by_id = {item["id"]: item for item in out["open"]}
    assert open_by_id[open_with_multi.id]["fine_preview"] == incidents.fine_for(
        db, db.get(BackstageIncidentDB, open_with_multi.id)
    )
    assert open_by_id[open_no_contract.id]["fine_preview"] == incidents.MIN_FINE

    # Calling serialize() without preloaded maps still works (fallback path for api_respond_to_incident).
    direct = incidents.serialize(db, db.get(BackstageIncidentDB, open_with_multi.id), TODAY)
    assert direct == open_by_id[open_with_multi.id]
