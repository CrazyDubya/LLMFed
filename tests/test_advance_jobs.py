"""Day advances as background jobs: start, progress, stop, and the locks around them."""

from sqlalchemy.ext.asyncio import create_async_engine
import asyncio
import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from sqlalchemy.pool import NullPool

from agent_service.database import get_db
from api_gateway import websocket_hub
from api_gateway.main import app
from api_gateway.routes import advance_routes
from api_gateway.security import TokenData, get_current_user
from game_service import advance_jobs
from models.core_models import UserDB, WorldDB
from models.db_models import Base
from models.federation_models import PPVEventDB
from models.game_models import PlayerDB

HOST, GUEST, OUTSIDER = "host", "guest", "outsider"


@pytest.fixture(autouse=True)
def fresh_jobs():
    advance_jobs.reset()
    yield
    advance_jobs.reset()


@pytest.fixture
def sent(monkeypatch):
    """What went out over the world's WebSocket, in order."""
    frames = []

    async def publish_tick(world_id, result, *, auto):
        frames.append(("tick", result["new_game_date"]))

    async def publish_advance(job):
        frames.append(("advance", job["status"], job["days_done"]))

    monkeypatch.setattr(websocket_hub, "publish_tick", publish_tick)
    monkeypatch.setattr(websocket_hub, "publish_advance", publish_advance)
    return frames


@pytest.fixture
async def api(monkeypatch, sent, tmp_path):
    # A file database with a connection per session: the job's days run beside the requests.
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'game.db'}",
                           connect_args={"check_same_thread": False, "timeout": 30}, poolclass=NullPool)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    async with sessions.begin() as db:
        for uid in (HOST, GUEST, OUTSIDER):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))

    async def _override_get_db():
        async with sessions() as db:
            yield db

    who = {"id": HOST}
    monkeypatch.setitem(app.dependency_overrides, get_db, _override_get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id=who["id"]))
    try:
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
            def as_user(user_id):
                who["id"] = user_id
                return client
            yield as_user, sessions
    finally:
        await engine.dispose()


def _solo_world(as_user):
    response = as_user(HOST).post("/game/new-game", json={
        "world": {"name": "Solo", "world_config": {"seed": 5}},
        "player": {"player_type": "promoter", "federation_name": "Solo"},
    })
    assert response.status_code == 201, response.text
    return response.json()["world_id"]


def _shared_world(as_user):
    response = as_user(HOST).post("/game/new-game", json={
        "world": {"name": "Rivals", "is_multiplayer": True, "max_players": 2, "world_config": {"seed": 5}},
        "player": {"player_type": "promoter", "federation_name": "Host Wrestling"},
    })
    world_id = response.json()["world_id"]
    code = as_user(HOST).post(f"/game/worlds/{world_id}/invites", json={}).json()["code"]
    response = as_user(GUEST).post("/game/players", json={
        "world_id": world_id, "player_type": "promoter", "federation_name": "Guest Wrestling", "invite_code": code,
    })
    assert response.status_code == 201, response.text
    return world_id


async def _world(sessions, world_id):
    async with sessions() as db:
        world = await db.get(WorldDB, world_id)
        return world.current_tick, world.current_game_date


def _wait(world_id, timeout=30):
    job = advance_jobs.current(world_id)
    assert job is not None
    assert job.finished.wait(timeout), "the advance didn't finish"
    return job


@pytest.fixture
def held_days(monkeypatch):
    """Each day waits for the test to let it go, so a job stays running."""
    release = threading.Semaphore(0)
    started = threading.Event()
    real = advance_routes._advance_one_day

    async def advance(sessions, world_id):
        started.set()
        assert await asyncio.to_thread(release.acquire, timeout=30)
        return await real(sessions, world_id)

    monkeypatch.setattr(advance_routes, "_advance_one_day", advance)
    return release, started


async def test_an_advance_runs_in_the_background_one_day_at_a_time(api, sent):
    as_user, sessions = api
    world_id = _solo_world(as_user)
    tick, _ = await _world(sessions, world_id)

    response = as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"days": 3})
    assert response.status_code == 202, response.text
    assert response.json()["days_total"] == 3

    job = _wait(world_id)
    assert job.status == "done" and job.days_done == 3
    new_tick, new_date = await _world(sessions, world_id)
    assert new_tick == tick + 3 and job.game_date == new_date == job.target_date

    status = as_user(HOST).get(f"/game/worlds/{world_id}/advance").json()
    assert status["status"] == "done" and status["days_done"] == 3
    # Each day goes out as its own tick, then the job's progress; the last word is "done".
    assert [f[0] for f in sent] == ["advance", "tick", "advance", "tick", "advance", "tick", "advance"]
    assert sent[-1] == ("advance", "done", 3)


def test_while_a_world_advances_nothing_else_moves_it(api, held_days):
    as_user, sessions = api
    release, started = held_days
    world_id = _solo_world(as_user)
    assert as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"days": 2}).status_code == 202
    assert started.wait(10)

    again = as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"days": 1})
    assert again.status_code == 409 and "already advancing" in again.text
    assert as_user(HOST).post(f"/game/worlds/{world_id}/tick").status_code == 409

    release.release()
    release.release()
    assert _wait(world_id).status == "done"
    assert as_user(HOST).post(f"/game/worlds/{world_id}/tick").status_code == 200


def test_a_ready_vote_waits_while_the_world_advances(api, held_days):
    as_user, sessions = api
    release, started = held_days
    world_id = _shared_world(as_user)
    assert as_user(HOST).put(f"/game/worlds/{world_id}/turn", json={"tick_mode": "ready"}).status_code == 200
    assert as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"days": 1}).status_code == 202
    assert started.wait(10)

    assert as_user(GUEST).post(f"/game/worlds/{world_id}/ready", json={"days": 1}).status_code == 409
    release.release()
    assert _wait(world_id).status == "done"
    assert as_user(GUEST).post(f"/game/worlds/{world_id}/ready", json={"days": 1}).status_code == 200


async def test_stopping_keeps_the_days_already_done(api, held_days, sent):
    as_user, sessions = api
    release, started = held_days
    world_id = _solo_world(as_user)
    tick, _ = await _world(sessions, world_id)
    assert as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"days": 5}).status_code == 202
    assert started.wait(10)

    stop = as_user(HOST).post(f"/game/worlds/{world_id}/advance/stop")
    assert stop.status_code == 200 and stop.json()["stop_requested"] is True
    release.release()

    job = _wait(world_id)
    assert job.status == "stopped" and job.days_done == 1
    assert (await _world(sessions, world_id))[0] == tick + 1
    assert sent[-1] == ("advance", "stopped", 1)
    assert as_user(HOST).post(f"/game/worlds/{world_id}/advance/stop").status_code == 409


def test_only_the_host_advances_a_shared_world_and_players_see_progress(api, held_days):
    as_user, sessions = api
    release, started = held_days
    world_id = _shared_world(as_user)

    assert as_user(GUEST).post(f"/game/worlds/{world_id}/advance", json={"days": 1}).status_code == 403
    assert as_user(OUTSIDER).post(f"/game/worlds/{world_id}/advance", json={"days": 1}).status_code == 404
    assert as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"days": 2}).status_code == 202
    assert started.wait(10)

    seen = as_user(GUEST).get(f"/game/worlds/{world_id}/advance")
    assert seen.status_code == 200 and seen.json()["status"] == "running"
    assert as_user(OUTSIDER).get(f"/game/worlds/{world_id}/advance").status_code == 404
    assert as_user(GUEST).post(f"/game/worlds/{world_id}/advance/stop").status_code == 403
    assert as_user(HOST).post(f"/game/worlds/{world_id}/advance/stop").status_code == 200

    release.release()
    assert _wait(world_id).status == "stopped"


async def test_advance_to_the_next_ppv_stops_the_day_before_it(api):
    as_user, sessions = api
    world_id = _solo_world(as_user)
    async with sessions.begin() as db:
        player = (await db.scalars(select(PlayerDB).filter_by(world_id=world_id, user_id=HOST))).one()
        db.add(PPVEventDB(world_id=world_id, federation_id=player.federation_id,
                          name="Summer Siege", scheduled_date="2026-01-06"))
    assert (await _world(sessions, world_id))[1] == "2026-01-01"

    response = as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"until": "next_ppv"})
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["ppv_name"] == "Summer Siege" and body["days_total"] == 4 and body["target_date"] == "2026-01-05"

    assert _wait(world_id).status == "done"
    assert (await _world(sessions, world_id))[1] == "2026-01-05"
    # The PPV is tomorrow, so its card is still open and the next advance would be one day.
    again = as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"until": "next_ppv"})
    assert again.status_code == 400 and "Summer Siege is tomorrow" in again.text


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
async def test_next_ppv_advance_blocks_announcement_changes(api, held_days, method):
    as_user, sessions = api
    release, started = held_days
    world_id = _solo_world(as_user)
    async with sessions.begin() as db:
        player = (await db.scalars(select(PlayerDB).filter_by(world_id=world_id, user_id=HOST))).one()
        event = PPVEventDB(world_id=world_id, federation_id=player.federation_id,
                           name="Summer Siege", scheduled_date="2026-01-06")
        db.add(event)
        await db.flush()
        event_id = event.id
        path = f"/worlds/{world_id}/federations/{player.federation_id}/ppv-calendar/{event_id}"

    client = as_user(HOST)
    advance = client.post(f"/game/worlds/{world_id}/advance", json={"until": "next_ppv"})
    assert advance.status_code == 202, advance.text
    assert advance.json()["target_date"] == "2026-01-05"
    data = {"json": {"name": "Summer Siege", "scheduled_date": "2026-01-03"}} if method == "PATCH" else {}
    try:
        assert started.wait(5)
        response = client.request(method, path, **data)
    finally:
        release.release(advance.json()["days_total"])
    assert _wait(world_id).status == "done"
    async with sessions() as db:
        event = await db.get(PPVEventDB, event_id)
        assert event is not None and event.scheduled_date == "2026-01-06" and event.show_id is None
    assert (response.status_code, response.json()["message"]) == (
        409, "The world is already advancing. Wait for it to finish, or stop it.",
    )
    after = client.request(method, path, **(
        {"json": {"name": "Summer Siege", "scheduled_date": "2026-01-07"}} if method == "PATCH" else {}
    ))
    assert after.status_code == (200 if method == "PATCH" else 204), after.text


async def test_advance_to_the_next_ppv_needs_one_coming_up(api):
    as_user, sessions = api
    world_id = _solo_world(as_user)
    response = as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"until": "next_ppv"})
    assert response.status_code == 400 and "no PPV coming up" in response.text
    async with sessions.begin() as db:
        player = (await db.scalars(select(PlayerDB).filter_by(world_id=world_id, user_id=HOST))).one()
        db.add(PPVEventDB(world_id=world_id, federation_id=player.federation_id,
                          name="Far Off", scheduled_date="2026-06-01"))
    response = as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"until": "next_ppv"})
    assert response.status_code == 400 and "more than 60 days away" in response.text


async def test_a_failed_day_keeps_the_days_before_it(api, monkeypatch, sent):
    as_user, sessions = api
    world_id = _solo_world(as_user)
    tick, _ = await _world(sessions, world_id)
    real = advance_routes._advance_one_day
    calls = {"n": 0}

    def advance(sessions_, world_id_):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("boom")
        return real(sessions_, world_id_)

    monkeypatch.setattr(advance_routes, "_advance_one_day", advance)
    assert as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"days": 3}).status_code == 202

    job = _wait(world_id)
    assert job.status == "failed" and job.days_done == 1
    assert job.error == "The advance stopped on day 2. The days before it were kept."
    assert "boom" not in job.error
    assert (await _world(sessions, world_id))[0] == tick + 1
    assert sent[-1] == ("advance", "failed", 1)
    # The world is free again.
    assert as_user(HOST).post(f"/game/worlds/{world_id}/tick").status_code == 200


def test_days_out_of_range_are_refused(api):
    as_user, sessions = api
    world_id = _solo_world(as_user)
    assert as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"days": 0}).status_code == 422
    assert as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"days": 31}).status_code == 422


async def test_the_auto_scheduler_leaves_an_advancing_world_alone(api, monkeypatch):
    from game_service import auto_scheduler as auto_scheduler_module

    as_user, sessions = api
    world_id = _solo_world(as_user)
    tick, _ = await _world(sessions, world_id)
    monkeypatch.setattr(auto_scheduler_module, "AsyncSessionLocal", sessions)
    scheduler = auto_scheduler_module.AutoScheduler()

    advance_jobs.start(world_id, HOST, 1, "2026-01-01")
    assert world_id not in await scheduler._tick_worlds()
    assert (await _world(sessions, world_id))[0] == tick
    advance_jobs.current(world_id).finish(advance_jobs.DONE)
    assert world_id in await scheduler._tick_worlds()


async def _add_ppv(sessions, world_id, name="Summer Siege", scheduled_date="2026-01-06"):
    async with sessions.begin() as db:
        player = (await db.scalars(select(PlayerDB).filter_by(world_id=world_id, user_id=HOST))).one()
        ppv = PPVEventDB(world_id=world_id, federation_id=player.federation_id,
                         name=name, scheduled_date=scheduled_date)
        db.add(ppv)
        await db.flush()
        return ppv.id


async def _ppv_completed(sessions, ppv_id):
    async with sessions() as db:
        return (await db.get(PPVEventDB, ppv_id)).is_completed


async def test_to_next_ppv_waits_for_inflight_tick_instead_of_overshooting_ppv(api, monkeypatch):
    """If an inline tick holds the world lock while To next PPV starts, the advance must
    re-read the post-tick date under the lock so it never runs past the day before the PPV."""
    from game_service.world_ticker import WorldTicker

    as_user, sessions = api
    world_id = _solo_world(as_user)
    ppv_id = await _add_ppv(sessions, world_id, scheduled_date="2026-01-06")
    assert (await _world(sessions, world_id))[1] == "2026-01-01"

    tick_in_lock = threading.Event()
    start_entered = threading.Event()
    allow_tick_finish = threading.Event()
    real_tick = WorldTicker.tick
    real_world_and_player = advance_routes._world_and_player
    first_call = {"done": False}

    async def slow_first_tick(self, days=1):
        if not first_call["done"]:
            first_call["done"] = True
            tick_in_lock.set()
            assert await asyncio.to_thread(allow_tick_finish.wait, 10)
        return await real_tick(self, days)

    async def track_start_entry(db, wid, user):
        result = await real_world_and_player(db, wid, user)
        start_entered.set()
        return result

    monkeypatch.setattr(WorldTicker, "tick", slow_first_tick)
    monkeypatch.setattr(advance_routes, "_world_and_player", track_start_entry)

    tick_res = {}

    def run_inline_tick():
        tick_res["response"] = as_user(HOST).post(f"/game/worlds/{world_id}/tick")

    t_tick = threading.Thread(target=run_inline_tick)
    t_tick.start()
    assert tick_in_lock.wait(10)

    advance_res = {}

    def run_advance():
        advance_res["response"] = as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"until": "next_ppv"})

    t_adv = threading.Thread(target=run_advance)
    t_adv.start()
    assert start_entered.wait(10)
    # Give _start a moment to block on the world lock (or, before the fix, claim early).
    t_adv.join(timeout=0.2)
    allow_tick_finish.set()
    t_tick.join(timeout=30)
    t_adv.join(timeout=30)

    assert tick_res["response"].status_code == 200, tick_res["response"].text
    assert advance_res["response"].status_code == 202, advance_res["response"].text
    job = _wait(world_id)
    assert job.status == "done"
    assert job.start_date == "2026-01-02"
    assert job.days_total == 3
    assert job.target_date == "2026-01-05"
    assert (await _world(sessions, world_id))[1] == "2026-01-05"
    assert await _ppv_completed(sessions, ppv_id) is False


async def test_inline_tick_rechecks_busy_under_world_lock(api, held_days, monkeypatch):
    """If an inline tick passed its pre-lock busy check before an advance claimed the world,
    it must recheck under the world lock and return 409 instead of shifting the PPV target."""
    from api_gateway.routes import world_routes

    as_user, sessions = api
    release, started = held_days
    world_id = _solo_world(as_user)
    ppv_id = await _add_ppv(sessions, world_id, scheduled_date="2026-01-06")

    real_get_world = world_routes.get_world
    injected = {"done": False}

    async def start_advance_before_lock(db, wid):
        world = await real_get_world(db, wid)
        if not injected["done"]:
            injected["done"] = True
            async with sessions() as adv_db:
                await advance_routes.api_start_advance(
                    world_id,
                    advance_routes.AdvanceRequest(until="next_ppv"),
                    TokenData(user_id=HOST),
                    adv_db,
                )
            assert await asyncio.to_thread(started.wait, 10)
        return world

    monkeypatch.setattr(world_routes, "get_world", start_advance_before_lock)

    tick_resp = as_user(HOST).post(f"/game/worlds/{world_id}/tick")
    for _ in range(4):
        release.release()
    job = _wait(world_id)

    assert tick_resp.status_code == 409, tick_resp.text
    assert job.status == "done"
    assert (await _world(sessions, world_id))[1] == "2026-01-05"
    assert await _ppv_completed(sessions, ppv_id) is False


async def test_auto_scheduler_rechecks_busy_under_world_lock(api, monkeypatch):
    """If an advance claims the world after AutoScheduler's pre-lock check, the scheduler
    must recheck under the world lock and skip ticking."""
    from game_service import auto_scheduler as auto_scheduler_module
    from game_service import turn_service

    as_user, sessions = api
    world_id = _solo_world(as_user)
    tick, _ = await _world(sessions, world_id)
    monkeypatch.setattr(auto_scheduler_module, "AsyncSessionLocal", sessions)
    scheduler = auto_scheduler_module.AutoScheduler()

    real_is_shared = turn_service.is_shared

    def claim_before_lock(world):
        if world.id == world_id and not advance_jobs.is_busy(world_id):
            advance_jobs.start(world_id, HOST, 4, "2026-01-01", until="next_ppv")
        return real_is_shared(world)

    monkeypatch.setattr(turn_service, "is_shared", claim_before_lock)

    results = await scheduler._tick_worlds()
    assert world_id not in results
    assert (await _world(sessions, world_id))[0] == tick


async def test_ready_vote_rechecks_busy_under_world_lock(api, monkeypatch):
    """If an advance claims the world after _mark_ready's pre-lock check, _mark_ready
    must recheck under the world lock and return 409 without recording a vote or ticking."""
    as_user, sessions = api
    world_id = _shared_world(as_user)
    assert as_user(HOST).put(f"/game/worlds/{world_id}/turn", json={"tick_mode": "ready"}).status_code == 200
    assert as_user(HOST).post(f"/game/worlds/{world_id}/ready", json={"days": 1}).status_code == 200
    tick, _ = await _world(sessions, world_id)

    real_is_busy = advance_jobs.is_busy
    calls = {"n": 0}

    def claim_after_first_check(wid):
        calls["n"] += 1
        busy = real_is_busy(wid)
        if wid == world_id and calls["n"] == 1:
            advance_jobs.start(world_id, HOST, 2, "2026-01-01")
        return busy

    monkeypatch.setattr(advance_jobs, "is_busy", claim_after_first_check)

    resp = as_user(GUEST).post(f"/game/worlds/{world_id}/ready", json={"days": 1})
    assert resp.status_code == 409, resp.text
    assert (await _world(sessions, world_id))[0] == tick
