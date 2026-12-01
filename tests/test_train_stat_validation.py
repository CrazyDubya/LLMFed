"""Train actions may only raise the twelve player-visible wrestler stats."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service.player_action_handler import PlayerActionHandler
from game_service.world_ticker import WorldTicker
from models.db_models import Base
from models.game_models import GameWrestlerDB, PlayerActionDB, PlayerDB, UserDB, WorldDB, WrestlerStatsDB

VISIBLE_STATS = ["power", "speed", "technical", "aerial", "brawling", "submission", "stamina", "toughness",
                 "charisma", "mic_skill", "psychology", "selling"]
INVALID_STATS = ["id", "wrestler_id", "updated_at", "injury_prone", "backstage_politics",
                 "loyalty", "work_ethic", "conditioning_level", "nope", ["power"], 7]


@pytest.fixture
def train_db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'train.db'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False)
    with sessions.begin() as db:
        db.add_all([
            UserDB(id="bob", username="bob", email="bob@example.test", password_hash="unused"),
            WorldDB(id="w", name="w", current_game_date="2026-01-05"),
            GameWrestlerDB(id="wr", world_id="w", name="Bob", condition=100),
            WrestlerStatsDB(wrestler_id="wr"),
        ])
        # Neighbouring stats rows make an id bump collide, as in any real roster.
        for n in range(3):
            db.add_all([GameWrestlerDB(id=f"other-{n}", world_id="w", name=f"Other {n}"),
                        WrestlerStatsDB(wrestler_id=f"other-{n}")])
        db.flush()
        db.add(PlayerDB(id="p", user_id="bob", world_id="w", player_type="wrestler", wrestler_id="wr"))
    yield sessions
    engine.dispose()


def _train(stat):
    return PlayerActionDB(world_id="w", player_id="p", action_type="train",
                          action_data={"wrestler_id": "wr", "stat": stat})


@pytest.mark.parametrize("stat", INVALID_STATS)
def test_validate_rejects_untrainable_stat(train_db, stat):
    with train_db() as db:
        handler = PlayerActionHandler(db, db.get(WorldDB, "w"), lambda *a: None)
        with pytest.raises(ValueError, match="^Invalid trainable stat$"):
            handler.validate(_train(stat))
        with pytest.raises(ValueError, match="^Invalid trainable stat$"):
            handler._action_train({"wrestler_id": "wr", "stat": stat})


@pytest.mark.parametrize("stat", VISIBLE_STATS)
def test_every_trainable_stat_trains(train_db, stat):
    with train_db() as db:
        handler = PlayerActionHandler(db, db.get(WorldDB, "w"), lambda *a: None)
        result = handler.execute(_train(stat))
        assert result["stat"] == stat
        stats = db.query(WrestlerStatsDB).filter_by(wrestler_id="wr").one()
        assert getattr(stats, stat) == result["new"] > result["old"]


def test_stat_defaults_to_stamina(train_db):
    with train_db() as db:
        handler = PlayerActionHandler(db, db.get(WorldDB, "w"), lambda *a: None)
        action = PlayerActionDB(world_id="w", player_id="p", action_type="train", action_data={"wrestler_id": "wr"})
        assert handler.execute(action)["stat"] == "stamina"


@pytest.mark.parametrize("stat", ["id", "injury_prone"])
def test_queued_untrainable_stat_fails_without_bricking_tick(train_db, stat):
    with train_db.begin() as db:
        db.add(_train(stat))
    for _ in range(2):
        with train_db() as db:
            WorldTicker(db, "w").tick(1)
    with train_db() as db:
        action = db.query(PlayerActionDB).one()
        stats = db.query(WrestlerStatsDB).filter_by(wrestler_id="wr").one()
        assert (action.status, action.result) == ("failed", {"error": "Invalid trainable stat"})
        assert (stats.id, stats.injury_prone) == (1, 30)
        assert db.get(WorldDB, "w").current_game_date == "2026-01-07"


@pytest_asyncio.fixture
async def client(train_db, tmp_path, monkeypatch):
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'train.db'}")
    auth_sessions = async_sessionmaker(bind=auth_engine)

    def override_db_sync():
        with train_db() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    headers = {"Authorization": f"Bearer {create_access_token({'sub': 'bob'})}"}
    with TestClient(app, base_url="http://localhost") as test_client:
        yield test_client, headers
    await auth_engine.dispose()


@pytest.mark.parametrize("stat", ["id", "injury_prone", ["power"]])
def test_submit_rejects_untrainable_stat(client, train_db, stat):
    test_client, headers = client
    response = test_client.post("/game/worlds/w/actions", headers=headers, json={
        "action_type": "train", "action_data": {"wrestler_id": "wr", "stat": stat},
    })
    assert response.status_code == 400
    assert response.json()["message"] == "Invalid trainable stat"
    with train_db() as db:
        assert db.query(PlayerActionDB).count() == 0


def test_submit_accepts_trainable_stat(client):
    test_client, headers = client
    response = test_client.post("/game/worlds/w/actions", headers=headers, json={
        "action_type": "train", "action_data": {"wrestler_id": "wr", "stat": "mic_skill"},
    })
    assert response.status_code == 202
