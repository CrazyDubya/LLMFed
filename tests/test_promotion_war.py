"""The promotion war scoreboard: market share, ratings and weeks won."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from agent_service.database import get_db_sync
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from models.core_models import PlayerDB, UserDB, WorldDB, WorldSpectatorDB
from models.db_models import Base
from models.game_models import GameFederationDB, ShowDB

HOST, GUEST, FAN = "host", "guest", "fan"


@pytest.fixture
def world(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False)
    with sessions.begin() as db:
        for uid in (HOST, GUEST, FAN):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))
        db.add(WorldDB(id="w", name="War", current_game_date="2026-03-11", is_multiplayer=True, host_user_id=HOST))
        db.flush()
        db.add_all([
            GameFederationDB(id="a", world_id="w", name="Apex", market_share=40.0, prestige=60),
            GameFederationDB(id="b", world_id="w", name="Blaze", market_share=35.0, prestige=55),
            GameFederationDB(id="npc", world_id="w", name="Old Guard", market_share=25.0),
            GameFederationDB(id="gone", world_id="w", name="Gone", is_active=False),
        ])
        db.flush()
        db.add_all([
            PlayerDB(user_id=HOST, world_id="w", player_type="promoter", federation_id="a"),
            PlayerDB(user_id=GUEST, world_id="w", player_type="promoter", federation_id="b"),
        ])

        def show(fed, date, rating, tv=None, **extra):
            db.add(ShowDB(world_id="w", federation_id=fed, name=f"{fed} {date}", game_date=date,
                          is_completed=True, overall_rating=rating, tv_rating=tv, **extra))

        # Week of Mar 9: Blaze wins. Week of Mar 2: Apex wins. Week of Feb 23: tie between Apex and Blaze.
        show("a", "2026-03-09", 3.0, 2.0)
        show("b", "2026-03-10", 3.5, 2.5)
        show("npc", "2026-03-10", 2.0)
        show("a", "2026-03-02", 4.0, 3.0)
        show("a", "2026-03-04", 3.0)
        show("b", "2026-03-03", 3.25)
        show("a", "2026-02-24", 3.0)
        show("b", "2026-02-26", 3.0)
        show("b", "2025-01-01", 5.0)  # too long ago
        show("a", "2026-03-11", 5.0, is_canceled=True)
        db.add(ShowDB(world_id="w", federation_id="a", name="Upcoming", game_date="2026-03-14", is_completed=False))

    def get_db():
        with sessions() as db:
            yield db

    who = {"id": HOST}
    monkeypatch.setitem(app.dependency_overrides, get_db_sync, get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id=who["id"]))
    with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
        def as_user(user_id):
            who["id"] = user_id
            return client
        yield as_user, sessions
    engine.dispose()


def test_the_scoreboard_ranks_promotions_by_market_share(world):
    as_user, _ = world
    board = as_user(GUEST).get("/game/worlds/w/promotion-war").json()
    assert board["since"] == "2025-12-22" and board["weeks"] == 12
    rows = {p["federation_id"]: p for p in board["promotions"]}
    assert [p["federation_id"] for p in board["promotions"]] == ["a", "b", "npc"]
    assert (rows["a"]["shows"], rows["a"]["average_rating"], rows["a"]["weeks_won"]) == (4, 3.25, 1)
    assert (rows["b"]["shows"], rows["b"]["average_rating"], rows["b"]["weeks_won"]) == (3, 3.25, 1)
    assert rows["a"]["average_tv_rating"] == 2.5
    assert rows["a"]["best_show"]["rating"] == 4.0
    assert rows["npc"]["player_run"] is False and rows["npc"]["weeks_won"] == 0
    assert [p["is_yours"] for p in board["promotions"]] == [False, True, False]


def test_weeks_and_head_to_head(world):
    as_user, _ = world
    board = as_user(HOST).get("/game/worlds/w/promotion-war").json()
    assert [(w["week_of"], w["winner_federation_id"]) for w in board["recent_weeks"]] == [
        ("2026-03-09", "b"), ("2026-03-02", "a"), ("2026-02-23", None),
    ]
    pairs = {(h["federation_id"], h["opponent_id"]): (h["wins"], h["losses"], h["ties"]) for h in board["head_to_head"]}
    assert pairs[("a", "b")] == (1, 1, 1)
    assert pairs[("a", "npc")] == (1, 0, 0)
    assert pairs[("b", "npc")] == (1, 0, 0)


def test_a_shorter_window_and_anyone_signed_in_can_watch(world):
    as_user, sessions = world
    assert as_user(FAN).get("/game/worlds/w/promotion-war", params={"weeks": 1}).status_code == 404
    with sessions.begin() as db:
        db.add(WorldSpectatorDB(world_id="w", user_id=FAN))
    board = as_user(FAN).get("/game/worlds/w/promotion-war", params={"weeks": 1}).json()
    assert [w["week_of"] for w in board["recent_weeks"]] == ["2026-03-09"]
    assert not any(p["is_yours"] for p in board["promotions"])
    assert as_user(FAN).get("/game/worlds/w/promotion-war", params={"weeks": 0}).status_code == 422
    assert as_user(FAN).get("/game/worlds/nowhere/promotion-war").status_code == 404
