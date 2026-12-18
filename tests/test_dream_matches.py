from tests.conftest import make_test_async_engine
from sqlalchemy.pool import NullPool
"""Dream matches: wrestlers from any of your worlds or checkpoints, in an exhibition that never touches canon."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import dream_match_service as dreams
from game_service import snapshot_service
from models.db_models import Base
from models.game_models import (
    DreamMatchDB, GameFederationDB, GameWrestlerDB, MatchDB, PlayerDB, UserDB, WorldDB, WrestlerRelationshipDB,
    WrestlerStatsDB,
)


async def _world(db, wid, date, *, players=("u1",), seed=None):
    db.add(WorldDB(id=wid, name=wid.title(), current_game_date=date,
                   world_config={"seed": seed} if seed is not None else {}))
    db.add(GameFederationDB(id=f"{wid}-fed", world_id=wid, name=f"{wid} Wrestling", short_name=wid.upper()))
    await db.flush()
    for user in players:
        db.add(PlayerDB(user_id=user, world_id=wid, player_type="promoter", federation_id=f"{wid}-fed"))
    await db.flush()


async def _wrestler(db, world, wid, name, level=60, **kw):
    db.add(GameWrestlerDB(id=wid, world_id=world, name=name, popularity=50, morale=70, condition=80, **kw))
    await db.flush()
    db.add(WrestlerStatsDB(wrestler_id=wid, **{k: level for k in dreams.STAT_KEYS}))
    await db.flush()


async def _setup(db, seed=None):
    for user in ("u1", "u2"):
        db.add(UserDB(id=user, username=user, email=f"{user}@example.test", password_hash="x"))
    await db.flush()
    await _world(db, "main", "2026-03-01", seed=seed)
    await _world(db, "branch", "2029-06-01", players=("u1", "u2"), seed=seed)
    await _world(db, "private", "2026-01-01", players=("u2",))
    await _wrestler(db, "main", "ace", "Ace", 55)
    await _wrestler(db, "main", "brick", "Brick", 65)
    await _wrestler(db, "main", "cole", "Cole")
    await _wrestler(db, "main", "dex", "Dex")
    await _wrestler(db, "branch", "ace2", "Ace", 85)
    await _wrestler(db, "private", "secret", "Secret")


async def _session(seed=None):
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    await _setup(session, seed)
    return engine, session


@pytest.fixture
async def db():
    engine, session = await _session()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


async def _canon(db):
    return [(w.id, w.popularity, w.morale, w.condition, w.wins if hasattr(w, "wins") else None)
            for w in await db.scalars(select(GameWrestlerDB).order_by(GameWrestlerDB.id))]


async def test_wrestlers_from_two_worlds_meet_and_nothing_changes(db):
    before = await _canon(db)
    row = await dreams.run(db, "u1", "main", "singles", [
        {"source": "world:main", "wrestler_id": "brick"},
        {"source": "world:branch", "wrestler_id": "ace2"},
    ])
    assert len(row.winner_keys) == 1 and row.winner_keys[0] in ("e1", "e2")
    assert row.spots and row.finish_type
    assert [e["name"] for e in row.entrants] == ["Brick", "Ace"]
    assert (await db.scalar(select(func.count()).select_from(MatchDB)) or 0) == 0
    assert (await db.scalar(select(func.count()).select_from(WrestlerRelationshipDB)) or 0) == 0
    assert await _canon(db) == before
    assert dreams.result_line(row).endswith("won by " + row.finish_type.replace("_", " ") + ".")


async def test_the_same_wrestler_from_two_eras_gets_a_year_each(db):
    row = await dreams.run(db, "u1", "main", "singles", [
        {"source": "world:main", "wrestler_id": "ace"},
        {"source": "world:branch", "wrestler_id": "ace2"},
    ])
    assert [e["name"] for e in row.entrants] == ["Ace (2026)", "Ace (2029)"]


async def test_a_checkpoint_brings_them_as_they_were(db):
    snap = await snapshot_service.save_snapshot(db, "main", name="Before the draft")
    (await db.get(WrestlerStatsDB, await db.scalar(select(WrestlerStatsDB.id).filter_by(wrestler_id="ace")))).power = 99
    (await db.get(GameWrestlerDB, "ace")).name = "Ace the Great"
    await db.flush()
    listing = await dreams.roster(db, "u1", f"snapshot:{snap.id}")
    assert "Before the draft" in listing["label"]
    assert "Ace" in [w["name"] for w in listing["wrestlers"]]
    row = await dreams.run(db, "u1", "main", "singles", [
        {"source": f"snapshot:{snap.id}", "wrestler_id": "ace"},
        {"source": "world:main", "wrestler_id": "ace"},
    ])
    assert {e["name"] for e in row.entrants} == {"Ace", "Ace the Great"}
    assert row.entrants[0]["snapshot_id"] == snap.id
    _row, stats = await (await dreams._open(db, "u1", f"snapshot:{snap.id}")).load(db, "ace")
    assert stats["power"] == 55


async def test_only_your_own_worlds(db):
    with pytest.raises(LookupError):
        await dreams.run(db, "u1", "main", "singles", [
            {"source": "world:main", "wrestler_id": "ace"},
            {"source": "world:private", "wrestler_id": "secret"},
        ])
    with pytest.raises(LookupError):
        await dreams.roster(db, "u1", "world:private")


async def test_formats_take_the_right_count(db):
    with pytest.raises(dreams.DreamMatchError, match="takes 4"):
        await dreams.run(db, "u1", "main", "tag_team", [
            {"source": "world:main", "wrestler_id": "ace"}, {"source": "world:main", "wrestler_id": "brick"}])
    with pytest.raises(dreams.DreamMatchError):
        await dreams.run(db, "u1", "main", "royal_rumble", [
            {"source": "world:main", "wrestler_id": "ace"}, {"source": "world:main", "wrestler_id": "brick"}])
    with pytest.raises(dreams.DreamMatchError, match="once"):
        await dreams.run(db, "u1", "main", "singles", [
            {"source": "world:main", "wrestler_id": "ace"}, {"source": "world:main", "wrestler_id": "ace"}])


async def test_a_tag_win_goes_to_the_team(db):
    row = await dreams.run(db, "u1", "main", "tag_team", [
        {"source": "world:main", "wrestler_id": "ace"}, {"source": "world:main", "wrestler_id": "brick"},
        {"source": "world:branch", "wrestler_id": "ace2"}, {"source": "world:main", "wrestler_id": "cole"},
    ])
    assert sorted(row.winner_keys) in (["e1", "e2"], ["e3", "e4"])


async def test_seeded_worlds_call_it_the_same_way():
    async def run():
        engine, session = await _session(seed=99)
        try:
            row = await dreams.run(session, "u1", "main", "singles", [
                {"source": "world:main", "wrestler_id": "brick"},
                {"source": "world:branch", "wrestler_id": "ace2"},
            ])
            return row.winner_keys, row.finish_type, [s["move"] for s in row.spots]
        finally:
            await session.close()
            await engine.dispose()

    assert await run() == await run()


def test_checkpoints_and_branches_leave_them_out():
    assert "dream_matches" not in snapshot_service._model_classes_by_table()


@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "dreams.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions.begin() as db:
        await _setup(db)
    tokens = {u: {"Authorization": f"Bearer {create_access_token({'sub': u})}"} for u in ("u1", "u2")}

    async def override_db_sync():
        async with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine, expire_on_commit=False)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


async def test_the_dream_match_routes(api):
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
    async with sessions() as db:
        assert (await db.scalar(select(func.count()).select_from(DreamMatchDB)) or 0) == 1
        assert (await db.scalar(select(func.count()).select_from(MatchDB)) or 0) == 0
