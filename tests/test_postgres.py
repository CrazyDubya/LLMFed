"""The game on Postgres, which is what Docker uses. SQLite forgives things Postgres refuses.

Runs only when ``LLMFED_TEST_POSTGRES_URL`` names an empty scratch database, such as
``postgresql+psycopg2://postgres:postgres@localhost:5432/scratch``. CI gives it one.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db_sync
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service import day_health
from game_service.world_service import create_new_game
from game_service.world_ticker import WorldTicker
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchEventDB, PickemPickDB, ShowDB, UserDB, WorldStateDB,
    WrestlerFollowDB,
)

URL = os.getenv("LLMFED_TEST_POSTGRES_URL", "")
ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not URL, reason="set LLMFED_TEST_POSTGRES_URL to run the game on Postgres")


@pytest.fixture(scope="module")
def game():
    """Three weeks of a promoter's world in a database made by the migrations."""
    engine = create_engine(URL)
    with engine.connect() as conn:
        tables = conn.execute(text("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")).scalar()
    if tables:
        pytest.fail("LLMFED_TEST_POSTGRES_URL has to name an empty database")
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, check=True,
                   env={**os.environ, "DATABASE_URL": URL.replace("+psycopg2", "+asyncpg")})
    sessions = sessionmaker(bind=engine, autoflush=False)
    with sessions() as db:
        db.add(UserDB(id="owner", username="owner", email="owner@example.test", password_hash="unused"))
        db.commit()
        world_id = create_new_game(
            db, "owner", {"name": "On Postgres", "world_config": {"seed": 5}},
            {"player_type": "promoter", "federation_name": "Mine"}).world_id
        mine = db.query(GameFederationDB).filter_by(world_id=world_id, is_npc=False).one()
        mine.locker_culture = "family"
        free = db.query(GameWrestlerDB).filter(
            GameWrestlerDB.world_id == world_id, GameWrestlerDB.is_active.is_(True),
            GameWrestlerDB.id.notin_(db.query(ContractDB.wrestler_id))).limit(4).all()
        for w in free:
            db.add(ContractDB(world_id=world_id, wrestler_id=w.id, federation_id=mine.id, salary_weekly=1000,
                              start_date="2026-01-01", status="active"))
        db.add(WrestlerFollowDB(user_id="owner", world_id=world_id, wrestler_id=free[0].id))
        db.commit()
        for _ in range(3):
            WorldTicker(db, world_id).tick(7)
            db.expunge_all()
    yield sessions, world_id
    engine.dispose()


def test_every_step_of_the_day_runs(game):
    sessions, world_id = game
    with sessions() as db:
        problems = db.query(WorldStateDB).filter_by(world_id=world_id, key=day_health.STATE_KEY).first()
        assert problems is None, problems.value
        assert db.query(MatchDB).filter_by(world_id=world_id).count() > 10


def test_a_crowd_reaction_fits_however_long_it_is(game):
    sessions, _ = game
    with sessions() as db:
        event = db.query(MatchEventDB).first()
        event.crowd_reaction = "x" * 200
        db.flush()
        db.rollback()


@pytest.mark.parametrize("page", [
    "timelines", "dream-matches", "pickem", "narrative", "free-agents", "wrestlers", "federations",
])
def test_pages_open(game, monkeypatch, page):
    sessions, world_id = game

    def get_db():
        with sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id="owner"))
    with sessions.begin() as db:  # an open pick on a show that has run, for the pick'em page to score
        if page == "pickem":
            show = db.query(ShowDB).filter_by(world_id=world_id, is_completed=True).first()
            match = db.query(MatchDB).filter_by(world_id=world_id).first()
            db.add(PickemPickDB(world_id=world_id, user_id="owner", show_id=show.id, match_id=match.id,
                                wrestler_id=match.winner_id or db.query(GameWrestlerDB.id).first()[0]))
    client = TestClient(app, base_url="http://localhost")
    response = client.get(f"/game/worlds/{world_id}/{page}")
    assert response.status_code == 200, f"{page}: {response.text}"
