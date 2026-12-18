from tests.conftest import make_test_async_engine
from sqlalchemy.pool import NullPool
"""Play your own match: a wrestler player calls five beats of their next match, and the show uses them."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import intent_service, live_show_service, show_service
from game_service import play_match_service as play
from game_service import show_simulation_service as sim
from game_service.world_service import create_world
from models.game_models import (
    Base, GameFederationDB, GameNarrativeLogDB, MatchDB, PlayedMatchDB, PlayerDB, UserDB, WrestlerStatsDB,
)


async def _seed(db, seed=17):
    world = await create_world(db, "Play", world_config={"seed": seed, "intergender": True})
    await db.flush()
    feds = list((await db.scalars(select(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id))).all())
    home = await anext(f for f in feds if len(await intent_service.roster(db, world.id, f.id)) >= 4)
    roster = await intent_service.roster(db, world.id, home.id)
    star, foe = roster[0], roster[1]
    for uid in ("u-star", "u-other", "u-out"):
        db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
    await db.flush()
    db.add(PlayerDB(user_id="u-star", world_id=world.id, player_type="wrestler", wrestler_id=star.id))
    db.add(PlayerDB(user_id="u-other", world_id=world.id, player_type="wrestler", wrestler_id=roster[2].id))
    show = await show_service.create_show(db, world.id, home.id, "Friday Fight", game_date=world.current_game_date)
    seg = await show_service.book_match(db, show.id, world.id, [star.id, foe.id])
    await db.flush()
    match = await db.get(MatchDB, seg.match_id)
    return world, home, show, match, star, foe


@pytest.fixture
async def db():
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


async def _stats(db, wrestler, **values):
    row = (await db.scalars(select(WrestlerStatsDB).filter_by(wrestler_id=wrestler.id))).first()
    for k, v in values.items():
        setattr(row, k, v)
    await db.flush()


async def test_the_next_match_shows_the_first_beat_with_odds(db):
    world, _fed, show, match, star, foe = await _seed(db)
    await _stats(db, star, technical=90)
    await _stats(db, foe, technical=40)
    v = await play.view(db, world, star.id)
    assert v["match"]["id"] == match.id and v["match"]["show"] == "Friday Fight"
    assert v["match"]["opponents"] == [foe.name]
    assert v["next"]["key"] == "opening" and not v["done"] and v["beats"] == []
    calls = {c["key"]: c for c in v["next"]["calls"]}
    assert calls["lock_up"]["chance"] == 90  # capped
    assert calls["feel_out"]["chance"] is None  # a safe call isn't rolled


async def test_five_calls_and_no_take_backs(db):
    world, _fed, _show, match, star, foe = await _seed(db)
    with pytest.raises(ValueError, match="isn't a call"):
        await play.call(db, world, star.id, match.id, "kick_out")
    with pytest.raises(ValueError, match="isn't yours"):
        await play.call(db, world, foe.id, "nope", "lock_up")
    for key in ("feel_out", "sell", "rally", "grab_rope", "finisher"):
        row = await play.call(db, world, star.id, match.id, key)
    assert [b["call"] for b in row.beats] == ["feel_out", "sell", "rally", "grab_rope", "finisher"]
    assert row.beats[0]["success"] is None and row.beats[0]["edge"] == 0
    assert row.beats[3]["edge"] == -1  # a foot on the rope always costs a little
    assert row.edge == sum(b["edge"] for b in row.beats) and row.crowd == sum(b["crowd"] for b in row.beats)
    v = await play.view(db, world, star.id)
    assert v["done"] and v["next"] is None and len(v["beats"]) == 5
    assert v["momentum"] == play.momentum_boost(row.edge)
    with pytest.raises(ValueError, match="every beat"):
        await play.call(db, world, star.id, match.id, "finisher")


async def test_the_finisher_call_names_the_wrestlers_finisher(db):
    world, _fed, _show, match, star, _foe = await _seed(db)
    star.finisher_name = "Doomsday Drop"
    for key in ("feel_out", "sell", "rally", "grab_rope"):
        await play.call(db, world, star.id, match.id, key)
    labels = [c["label"] for c in (await play.view(db, world, star.id))["next"]["calls"]]
    assert "Go for Doomsday Drop" in labels


async def test_the_same_calls_replay_the_same_way():
    async def run():
        engine = make_test_async_engine()
        async with engine.begin() as _conn:
            await _conn.run_sync(Base.metadata.create_all)
        session = async_sessionmaker(bind=engine, expire_on_commit=False)()
        world, _fed, _show, match, star, _foe = await _seed(session, seed=99)
        for key in ("brawl", "fight_back", "high_risk", "kick_out", "counter"):
            row = await play.call(session, world, star.id, match.id, key)
        out = [(b["success"], b["edge"], b["crowd"]) for b in row.beats]
        await session.close()
        await engine.dispose()
        return out

    assert await run() == await run()


def test_edge_and_crowd_are_capped():
    assert play.momentum_boost(20) == 30 and play.momentum_boost(-20) == -30 and play.momentum_boost(2) == 6
    assert play.rating_swing(30) == 0.5 and play.rating_swing(-30) == -0.3 and play.rating_swing(2) == 0.1


async def test_the_show_uses_the_calls_once(db):
    world, _fed, show, match, star, _foe = await _seed(db)
    for key in ("feel_out", "sell", "rally"):
        await play.call(db, world, star.id, match.id, key)
    row = (await db.scalars(select(PlayedMatchDB))).one()
    assert await play.boosts(db, match) == {star.id: play.momentum_boost(row.edge)}
    result = await sim.simulate_show(db, show, world, live_show_service.narrative_logger(db, world))
    await db.flush()
    assert row.used and await play.boosts(db, match) == {}
    assert any("called their own match (3 of 5 beats" in e for e in result.get("events", []))
    assert (await db.scalar(select(func.count()).select_from(GameNarrativeLogDB).filter_by(event_type="called_match")) or 0) == 1
    assert (await play.view(db, world, star.id))["match"] is None  # nothing left to play


async def test_a_rating_moves_with_the_crowd(db):
    world, _fed, _show, match, star, _foe = await _seed(db)
    for key in ("feel_out", "sell"):
        await play.call(db, world, star.id, match.id, key)
    row = (await db.scalars(select(PlayedMatchDB))).one()
    rating, lines = await play.settle(db, match, 3.0)
    assert rating == round(3.0 + play.rating_swing(row.crowd), 2)
    assert lines[0][1] == star.id and row.used


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    monkeypatch.setenv("LLMFED_NOTIFY", "off")
    monkeypatch.setenv("LLMFED_LEAGUE_CLOCK", "off")
    db_path = tmp_path / "play.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        w, _fed, _show, match, star, _foe = await _seed(db)
        ids = {"world": w.id, "star": star.id, "match": match.id}
        await db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"}
              for n in ("star", "other", "out")}

    async def override_db_sync():
        async with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine, expire_on_commit=False)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, ids
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


def test_routes_are_the_wrestlers_own(api):
    client, tokens, ids = api
    url = f"/game/worlds/{ids['world']}/career/{ids['star']}/match"
    for who in ("other", "out"):
        assert client.get(url, headers=tokens[who]).status_code == 404
        assert client.post(url, headers=tokens[who], json={"match_id": ids["match"], "call": "lock_up"}).status_code == 404
    r = client.get(url, headers=tokens["star"])
    assert r.status_code == 200 and r.json()["next"]["key"] == "opening"
    r = client.post(url, headers=tokens["star"], json={"match_id": ids["match"], "call": "feel_out"})
    assert r.status_code == 200, r.text
    assert r.json()["beats"][0]["call"] == "feel_out" and r.json()["next"]["key"] == "heat"
    r = client.post(url, headers=tokens["star"], json={"match_id": ids["match"], "call": "feel_out"})
    assert r.status_code == 409 and "isn't a call" in r.text
