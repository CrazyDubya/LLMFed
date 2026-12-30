"""Dream matches: wrestlers from any of your worlds or checkpoints, in an exhibition that never touches canon."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import dream_match_service as dreams
from game_service import snapshot_service
from models.core_models import SnapshotDB
from models.db_models import Base
from models.game_models import (
    DreamMatchDB, GameFederationDB, GameWrestlerDB, MatchDB, PlayerDB, UserDB, WorldDB, WrestlerRelationshipDB,
    WrestlerStatsDB,
)


def _world(db, wid, date, *, players=("u1",), seed=None):
    db.add(WorldDB(id=wid, name=wid.title(), current_game_date=date,
                   world_config={"seed": seed} if seed is not None else {}))
    db.add(GameFederationDB(id=f"{wid}-fed", world_id=wid, name=f"{wid} Wrestling", short_name=wid.upper()))
    db.flush()
    for user in players:
        db.add(PlayerDB(user_id=user, world_id=wid, player_type="promoter", federation_id=f"{wid}-fed"))
    db.flush()


def _wrestler(db, world, wid, name, level=60, **kw):
    db.add(GameWrestlerDB(id=wid, world_id=world, name=name, popularity=50, morale=70, condition=80, **kw))
    db.flush()
    db.add(WrestlerStatsDB(wrestler_id=wid, **{k: level for k in dreams.STAT_KEYS}))
    db.flush()


def _setup(db, seed=None):
    for user in ("u1", "u2"):
        db.add(UserDB(id=user, username=user, email=f"{user}@example.test", password_hash="x"))
    db.flush()
    _world(db, "main", "2026-03-01", seed=seed)
    _world(db, "branch", "2029-06-01", players=("u1", "u2"), seed=seed)
    _world(db, "private", "2026-01-01", players=("u2",))
    _wrestler(db, "main", "ace", "Ace", 55)
    _wrestler(db, "main", "brick", "Brick", 65)
    _wrestler(db, "main", "cole", "Cole")
    _wrestler(db, "main", "dex", "Dex")
    _wrestler(db, "branch", "ace2", "Ace", 85)
    _wrestler(db, "private", "secret", "Secret")


def _session(seed=None):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    _setup(session, seed)
    return engine, session


@pytest.fixture
def db():
    engine, session = _session()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _canon(db):
    return [(w.id, w.popularity, w.morale, w.condition, w.wins if hasattr(w, "wins") else None)
            for w in db.query(GameWrestlerDB).order_by(GameWrestlerDB.id)]


def test_wrestlers_from_two_worlds_meet_and_nothing_changes(db):
    before = _canon(db)
    row = dreams.run(db, "u1", "main", "singles", [
        {"source": "world:main", "wrestler_id": "brick"},
        {"source": "world:branch", "wrestler_id": "ace2"},
    ])
    assert len(row.winner_keys) == 1 and row.winner_keys[0] in ("e1", "e2")
    assert row.spots and row.finish_type
    assert [e["name"] for e in row.entrants] == ["Brick", "Ace"]
    assert db.query(MatchDB).count() == 0
    assert db.query(WrestlerRelationshipDB).count() == 0
    assert _canon(db) == before
    assert dreams.result_line(row).endswith("won by " + row.finish_type.replace("_", " ") + ".")


def test_the_same_wrestler_from_two_eras_gets_a_year_each(db):
    row = dreams.run(db, "u1", "main", "singles", [
        {"source": "world:main", "wrestler_id": "ace"},
        {"source": "world:branch", "wrestler_id": "ace2"},
    ])
    assert [e["name"] for e in row.entrants] == ["Ace (2026)", "Ace (2029)"]


def test_a_checkpoint_brings_them_as_they_were(db):
    snap = snapshot_service.save_snapshot(db, "main", name="Before the draft")
    db.get(WrestlerStatsDB, db.query(WrestlerStatsDB.id).filter_by(wrestler_id="ace").scalar()).power = 99
    db.get(GameWrestlerDB, "ace").name = "Ace the Great"
    db.flush()
    listing = dreams.roster(db, "u1", f"snapshot:{snap.id}")
    assert "Before the draft" in listing["label"]
    assert "Ace" in [w["name"] for w in listing["wrestlers"]]
    row = dreams.run(db, "u1", "main", "singles", [
        {"source": f"snapshot:{snap.id}", "wrestler_id": "ace"},
        {"source": "world:main", "wrestler_id": "ace"},
    ])
    assert {e["name"] for e in row.entrants} == {"Ace", "Ace the Great"}
    assert row.entrants[0]["snapshot_id"] == snap.id
    _row, stats = dreams._open(db, "u1", f"snapshot:{snap.id}").load(db, "ace")
    assert stats["power"] == 55


def test_only_your_own_worlds(db):
    with pytest.raises(LookupError):
        dreams.run(db, "u1", "main", "singles", [
            {"source": "world:main", "wrestler_id": "ace"},
            {"source": "world:private", "wrestler_id": "secret"},
        ])
    with pytest.raises(LookupError):
        dreams.roster(db, "u1", "world:private")


def test_formats_take_the_right_count(db):
    with pytest.raises(dreams.DreamMatchError, match="takes 4"):
        dreams.run(db, "u1", "main", "tag_team", [
            {"source": "world:main", "wrestler_id": "ace"}, {"source": "world:main", "wrestler_id": "brick"}])
    with pytest.raises(dreams.DreamMatchError):
        dreams.run(db, "u1", "main", "royal_rumble", [
            {"source": "world:main", "wrestler_id": "ace"}, {"source": "world:main", "wrestler_id": "brick"}])
    with pytest.raises(dreams.DreamMatchError, match="once"):
        dreams.run(db, "u1", "main", "singles", [
            {"source": "world:main", "wrestler_id": "ace"}, {"source": "world:main", "wrestler_id": "ace"}])


def test_a_tag_win_goes_to_the_team(db):
    row = dreams.run(db, "u1", "main", "tag_team", [
        {"source": "world:main", "wrestler_id": "ace"}, {"source": "world:main", "wrestler_id": "brick"},
        {"source": "world:branch", "wrestler_id": "ace2"}, {"source": "world:main", "wrestler_id": "cole"},
    ])
    assert sorted(row.winner_keys) in (["e1", "e2"], ["e3", "e4"])


def test_seeded_worlds_call_it_the_same_way():
    def run():
        engine, session = _session(seed=99)
        try:
            row = dreams.run(session, "u1", "main", "singles", [
                {"source": "world:main", "wrestler_id": "brick"},
                {"source": "world:branch", "wrestler_id": "ace2"},
            ])
            return row.winner_keys, row.finish_type, [s["move"] for s in row.spots]
        finally:
            session.close()
            engine.dispose()

    assert run() == run()


def test_checkpoints_and_branches_leave_them_out():
    assert "dream_matches" not in snapshot_service._model_classes_by_table()


def test_checkpoint_wrestler_index_shape_and_deferred_loading(tmp_path):
    db_path = tmp_path / "indexed.db"
    engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    try:
        with Session() as db:
            _setup(db, seed=99)
            snap = snapshot_service.save_snapshot(db, "main", name="Indexed")
            snap_id = snap.id
            assert isinstance(snap.wrestler_index, dict)
            assert set(snap.wrestler_index.keys()) == {"wrestlers", "stats"}
            assert set(snap.wrestler_index["wrestlers"].keys()) == {"ace", "brick", "cole", "dex"}
            for w in snap.wrestler_index["wrestlers"].values():
                assert set(w.keys()) <= set(snapshot_service.WRESTLER_INDEX_FIELDS)
                assert "morale" not in w and "world_id" not in w
            assert set(snap.wrestler_index["stats"].keys()) == {"ace", "brick", "cole", "dex"}
            for st in snap.wrestler_index["stats"].values():
                assert set(st.keys()) == set(dreams.STAT_KEYS)

        executed_sql = []

        def _capture_sql(_conn, _cursor, statement, _parameters, _context, _executemany):
            executed_sql.append(statement)

        event.listen(engine, "before_cursor_execute", _capture_sql)
        try:
            # Roster and run on indexed checkpoint never load world_snapshots.data
            with Session() as db:
                listing = dreams.roster(db, "u1", f"snapshot:{snap_id}")
                assert [w["id"] for w in listing["wrestlers"]] == ["ace", "brick", "cole", "dex"]
                row = dreams.run(db, "u1", "main", "singles", [
                    {"source": f"snapshot:{snap_id}", "wrestler_id": "ace"},
                    {"source": f"snapshot:{snap_id}", "wrestler_id": "brick"},
                ])
                assert row.spots and row.winner_keys
            assert not any("world_snapshots.data" in sql for sql in executed_sql)

            # Listing/metadata queries defer both data and wrestler_index
            executed_sql.clear()
            with Session() as db:
                dreams.sources(db, "u1", "main")
                snapshot_service.list_snapshots(db, ["main"])
                snapshot_service.get_snapshot(db, snap_id, include_data=False)
            assert not any("world_snapshots.data" in sql for sql in executed_sql)
            assert not any("world_snapshots.wrestler_index" in sql for sql in executed_sql)

            # Unauthorized access fails before touching snapshot.data
            executed_sql.clear()
            with Session() as db:
                with pytest.raises(LookupError):
                    dreams.roster(db, "u2", f"snapshot:{snap_id}")
            assert not any("world_snapshots.data" in sql for sql in executed_sql)
        finally:
            event.remove(engine, "before_cursor_execute", _capture_sql)

        # Even if SnapshotDB.data is corrupt, indexed reads succeed without touching data
        with Session() as db:
            row = db.get(SnapshotDB, snap_id)
            row.data = b"not-gzip"
            db.commit()
        with Session() as db:
            listing = dreams.roster(db, "u1", f"snapshot:{snap_id}")
            assert [w["id"] for w in listing["wrestlers"]] == ["ace", "brick", "cole", "dex"]
    finally:
        engine.dispose()


def test_checkpoint_indexed_matches_legacy_fallback_and_errors(tmp_path):
    db_path = tmp_path / "parity.db"
    engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    try:
        with Session() as db:
            _setup(db, seed=99)
            # Add a wrestler without stats to verify missing-stats error parity
            db.add(GameWrestlerDB(id="nostats", world_id="main", name="NoStats"))
            db.flush()
            snap = snapshot_service.save_snapshot(db, "main", name="Era 1")
            snap_id = snap.id

        def _exercise():
            with Session() as db:
                listing = dreams.roster(db, "u1", f"snapshot:{snap_id}")
                match = dreams.run(db, "u1", "main", "singles", [
                    {"source": f"snapshot:{snap_id}", "wrestler_id": "brick"},
                    {"source": f"snapshot:{snap_id}", "wrestler_id": "ace"},
                ])
                with pytest.raises(dreams.DreamMatchError, match="isn't in"):
                    dreams._open(db, "u1", f"snapshot:{snap_id}").load(db, "missing")
                with pytest.raises(dreams.DreamMatchError, match="has no ring stats"):
                    dreams._open(db, "u1", f"snapshot:{snap_id}").load(db, "nostats")
                result = (
                    listing,
                    match.entrants,
                    match.winner_keys,
                    match.finish_type,
                    match.match_rating,
                    [s["move"] for s in match.spots],
                )
                db.rollback()
                return result

        indexed_result = _exercise()

        # Simulate a legacy pre-migration checkpoint with NULL wrestler_index
        with Session() as db:
            db.get(SnapshotDB, snap_id).wrestler_index = None
            db.commit()

        legacy_result = _exercise()
        assert indexed_result == legacy_result

        # Legacy fallback must not mutate wrestler_index on the row
        with Session() as db:
            assert db.get(SnapshotDB, snap_id).wrestler_index is None
            # Corrupt data on legacy fallback raises DreamMatchError
            db.get(SnapshotDB, snap_id).data = b"corrupt-bytes"
            db.commit()
        with Session() as db:
            with pytest.raises(dreams.DreamMatchError, match="couldn't be read"):
                dreams.roster(db, "u1", f"snapshot:{snap_id}")
    finally:
        engine.dispose()


@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "dreams.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions.begin() as db:
        _setup(db)
    tokens = {u: {"Authorization": f"Bearer {create_access_token({'sub': u})}"} for u in ("u1", "u2")}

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


def test_the_dream_match_routes(api):
    client, tokens, sessions = api
    page = client.get("/game/worlds/main/dream-matches", headers=tokens["u1"])
    assert page.status_code == 200, page.text
    body = page.json()
    assert [s["world_id"] for s in body["sources"]] == ["main", "branch"]
    assert body["sources"][0]["this_world"] is True
    assert {f["key"] for f in body["formats"]} >= {"singles", "tag_team"}

    roster = client.get("/game/worlds/main/dream-matches/roster", params={"source": "world:branch"},
                        headers=tokens["u1"])
    assert roster.status_code == 200 and [w["name"] for w in roster.json()["wrestlers"]] == ["Ace"]
    assert client.get("/game/worlds/main/dream-matches/roster", params={"source": "world:private"},
                      headers=tokens["u1"]).status_code == 403

    ran = client.post("/game/worlds/main/dream-matches", headers=tokens["u1"], json={
        "match_type": "singles",
        "entrants": [{"source": "world:main", "wrestler_id": "ace"}, {"source": "world:branch", "wrestler_id": "ace2"}],
    })
    assert ran.status_code == 200, ran.text
    dream = ran.json()
    assert dream["spots"] and dream["result"]

    again = client.get("/game/worlds/main/dream-matches", headers=tokens["u1"]).json()
    assert [h["id"] for h in again["history"]] == [dream["id"]]
    assert "spots" not in again["history"][0]
    assert client.get(f"/game/worlds/main/dream-matches/{dream['id']}", headers=tokens["u1"]).status_code == 200

    # Someone else in a world they share doesn't see it, and an outsider gets nowhere.
    assert client.get(f"/game/worlds/branch/dream-matches/{dream['id']}", headers=tokens["u2"]).status_code == 404
    assert client.get("/game/worlds/main/dream-matches", headers=tokens["u2"]).status_code == 404
    bad = client.post("/game/worlds/main/dream-matches", headers=tokens["u1"], json={"match_type": "singles",
                      "entrants": [{"source": "world:main", "wrestler_id": "ace"}]})
    assert bad.status_code == 400
    with sessions() as db:
        assert db.query(DreamMatchDB).count() == 1
        assert db.query(MatchDB).count() == 0
