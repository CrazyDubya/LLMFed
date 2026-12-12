"""Day advances as background jobs: start, progress, stop, and the locks around them."""

import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from agent_service.database import get_db_sync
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
def api(monkeypatch, sent, tmp_path):
    # A file database with a connection per session: the job's days run beside the requests.
    engine = create_engine(f"sqlite:///{tmp_path / 'game.db'}",
                           connect_args={"check_same_thread": False, "timeout": 30}, poolclass=NullPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False)
    with sessions.begin() as db:
        for uid in (HOST, GUEST, OUTSIDER):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))

    def get_db():
        with sessions() as db:
            yield db

    who = {"id": HOST}
    monkeypatch.setitem(app.dependency_overrides, get_db_sync, get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id=who["id"]))
    try:
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
            def as_user(user_id):
                who["id"] = user_id
                return client
            yield as_user, sessions
    finally:
        engine.dispose()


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


def _world(sessions, world_id):
    with sessions() as db:
        world = db.get(WorldDB, world_id)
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

    def advance(sessions, world_id):
        started.set()
        assert release.acquire(timeout=30)
        return real(sessions, world_id)

    monkeypatch.setattr(advance_routes, "_advance_one_day", advance)
    return release, started


def test_an_advance_runs_in_the_background_one_day_at_a_time(api, sent):
    as_user, sessions = api
    world_id = _solo_world(as_user)
    tick, _ = _world(sessions, world_id)

    response = as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"days": 3})
    assert response.status_code == 202, response.text
    assert response.json()["days_total"] == 3

    job = _wait(world_id)
    assert job.status == "done" and job.days_done == 3
    new_tick, new_date = _world(sessions, world_id)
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


def test_stopping_keeps_the_days_already_done(api, held_days, sent):
    as_user, sessions = api
    release, started = held_days
    world_id = _solo_world(as_user)
    tick, _ = _world(sessions, world_id)
    assert as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"days": 5}).status_code == 202
    assert started.wait(10)

    stop = as_user(HOST).post(f"/game/worlds/{world_id}/advance/stop")
    assert stop.status_code == 200 and stop.json()["stop_requested"] is True
    release.release()

    job = _wait(world_id)
    assert job.status == "stopped" and job.days_done == 1
    assert _world(sessions, world_id)[0] == tick + 1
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


def test_advance_to_the_next_ppv_stops_the_day_before_it(api):
    as_user, sessions = api
    world_id = _solo_world(as_user)
    with sessions.begin() as db:
        player = db.query(PlayerDB).filter_by(world_id=world_id, user_id=HOST).one()
        db.add(PPVEventDB(world_id=world_id, federation_id=player.federation_id,
                          name="Summer Siege", scheduled_date="2026-01-06"))
    assert _world(sessions, world_id)[1] == "2026-01-01"

    response = as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"until": "next_ppv"})
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["ppv_name"] == "Summer Siege" and body["days_total"] == 4 and body["target_date"] == "2026-01-05"

    assert _wait(world_id).status == "done"
    assert _world(sessions, world_id)[1] == "2026-01-05"
    # The PPV is tomorrow, so its card is still open and the next advance would be one day.
    again = as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"until": "next_ppv"})
    assert again.status_code == 400 and "Summer Siege is tomorrow" in again.text


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_next_ppv_advance_blocks_announcement_changes(api, held_days, method):
    as_user, sessions = api
    release, started = held_days
    world_id = _solo_world(as_user)
    with sessions.begin() as db:
        player = db.query(PlayerDB).filter_by(world_id=world_id, user_id=HOST).one()
        event = PPVEventDB(world_id=world_id, federation_id=player.federation_id,
                           name="Summer Siege", scheduled_date="2026-01-06")
        db.add(event)
        db.flush()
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
    with sessions() as db:
        event = db.get(PPVEventDB, event_id)
        assert event is not None and event.scheduled_date == "2026-01-06" and event.show_id is None
    assert (response.status_code, response.json()["message"]) == (
        409, "The world is already advancing. Wait for it to finish, or stop it.",
    )
    after = client.request(method, path, **(
        {"json": {"name": "Summer Siege", "scheduled_date": "2026-01-07"}} if method == "PATCH" else {}
    ))
    assert after.status_code == (200 if method == "PATCH" else 204), after.text


def test_advance_to_the_next_ppv_needs_one_coming_up(api):
    as_user, sessions = api
    world_id = _solo_world(as_user)
    response = as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"until": "next_ppv"})
    assert response.status_code == 400 and "no PPV coming up" in response.text
    with sessions.begin() as db:
        player = db.query(PlayerDB).filter_by(world_id=world_id, user_id=HOST).one()
        db.add(PPVEventDB(world_id=world_id, federation_id=player.federation_id,
                          name="Far Off", scheduled_date="2026-06-01"))
    response = as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"until": "next_ppv"})
    assert response.status_code == 400 and "more than 60 days away" in response.text


def test_a_failed_day_keeps_the_days_before_it(api, monkeypatch, sent):
    as_user, sessions = api
    world_id = _solo_world(as_user)
    tick, _ = _world(sessions, world_id)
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
    assert _world(sessions, world_id)[0] == tick + 1
    assert sent[-1] == ("advance", "failed", 1)
    # The world is free again.
    assert as_user(HOST).post(f"/game/worlds/{world_id}/tick").status_code == 200


def test_days_out_of_range_are_refused(api):
    as_user, sessions = api
    world_id = _solo_world(as_user)
    assert as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"days": 0}).status_code == 422
    assert as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"days": 31}).status_code == 422


def test_the_auto_scheduler_leaves_an_advancing_world_alone(api, monkeypatch):
    from game_service import auto_scheduler as auto_scheduler_module

    as_user, sessions = api
    world_id = _solo_world(as_user)
    tick, _ = _world(sessions, world_id)
    monkeypatch.setattr(auto_scheduler_module, "SessionLocal", sessions)
    scheduler = auto_scheduler_module.AutoScheduler()

    advance_jobs.start(world_id, HOST, 1, "2026-01-01")
    assert world_id not in scheduler._tick_worlds_sync()
    assert _world(sessions, world_id)[0] == tick
    advance_jobs.current(world_id).finish(advance_jobs.DONE)
    assert world_id in scheduler._tick_worlds_sync()
