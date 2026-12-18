from sqlalchemy.pool import NullPool
"""The richer weekly dirt sheet and the world social feed route."""

import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import news_service
from models.db_models import Base
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, SocialMediaPostDB, UserDB, WorldDB,
    WorldNewsDB, WrestlerIntentDB,
)

DATE = "2026-04-05"


@pytest_asyncio.fixture
async def world(tmp_path, monkeypatch):
    db_path = tmp_path / "social.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    auth_sessions = async_sessionmaker(bind=auth_engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    tokens = {}
    async with sessions.begin() as db:
        users = {name: UserDB(username=name, email=f"{name}@example.test", password_hash="unused")
                 for name in ("worker", "outsider")}
        db.add_all([*users.values(), WorldDB(id="w", name="Feed", current_game_date=DATE)])
        await db.flush()
        db.add_all([
            GameFederationDB(id="home", world_id="w", name="Home Wrestling", short_name="HOME", budget=100000),
            GameFederationDB(id="away", world_id="w", name="Away Wrestling", short_name="AWAY", budget=100000),
        ])
        db.add_all([
            GameWrestlerDB(id="star", world_id="w", name="Star", popularity=90, creative_influence=85),
            GameWrestlerDB(id="foe", world_id="w", name="Foe", popularity=60),
            GameWrestlerDB(id="mine", world_id="w", name="Mine", popularity=40, is_npc=False),
            GameWrestlerDB(id="abroad", world_id="w", name="Abroad", popularity=50),
        ])
        await db.flush()
        db.add_all([
            ContractDB(world_id="w", federation_id="home", wrestler_id="star", start_date="2026-01-01",
                       end_date="2026-04-20"),
            ContractDB(world_id="w", federation_id="home", wrestler_id="foe", start_date="2026-01-01",
                       end_date="2027-01-01"),
            ContractDB(world_id="w", federation_id="home", wrestler_id="mine", start_date="2026-01-01"),
            ContractDB(world_id="w", federation_id="away", wrestler_id="abroad", start_date="2026-01-01"),
            PlayerDB(user_id=users["worker"].id, world_id="w", player_type="wrestler", wrestler_id="mine"),
            WrestlerIntentDB(world_id="w", federation_id="home", wrestler_id="foe", intent_type="title_shot",
                             source="agent", status="denied", created_date="2026-04-01",
                             resolved_date="2026-04-02"),
        ])
        posts = [
            ("p1", "star", "kayfabe", "2026-04-01", None),
            ("p2", "foe", "shoot", "2026-04-02", "star"),
            ("p3", "mine", "worked_shoot", "2026-04-03", "foe"),
            ("p4", "abroad", "kayfabe", "2026-04-04", None),
            ("p5", "mine", "personal", "2026-04-05", None),
        ]
        db.add_all([
            SocialMediaPostDB(id=pid, world_id="w", wrestler_id=wid, post_type=kind, game_date=date,
                              content=f"Post {pid}", target_wrestler_id=target, engagement_score=55,
                              controversy_level=20, popularity_impact=3)
            for pid, wid, kind, date, target in posts
        ])
        for name, user in users.items():
            tokens[name] = {"Authorization": f"Bearer {create_access_token({'sub': user.id})}"}

    async def override_db_sync():
        async with sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


# -- Dirt sheet ------------------------------------------------------------------------

async def test_dirt_sheet_covers_requests_politics_contracts_and_online_feuds(world):
    _client, _tokens, sessions = world
    async with sessions.begin() as db:
        article = await news_service.generate_weekly_dirt_sheet(db, "w", DATE)
        items = article.body.split("\n\n")
        text = article.body
        source = article.source
    assert len(items) <= news_service.MAX_DIRT_ITEMS
    assert "Foe reportedly asked HOME for a title shot this week and was turned down." in text
    assert "Star is said to have the booker's ear at HOME" in text
    assert "Star's deal with HOME is up within the month" in text
    assert "Foe's deal" not in text
    assert source == news_service.OUTLETS["dirt_sheet"]
    assert ("Foe and Star have been trading shots online all week." in text
            or "Mine and Foe have been trading shots online all week." in text)


async def test_one_dirt_sheet_per_week(world):
    _client, _tokens, sessions = world
    async with sessions.begin() as db:
        assert await news_service.generate_weekly_dirt_sheet(db, "w", DATE) is not None
    async with sessions.begin() as db:
        assert await news_service.generate_weekly_dirt_sheet(db, "w", "2026-04-08") is None
        assert await news_service.generate_weekly_dirt_sheet(db, "w", "2026-04-12") is not None
    async with sessions() as db:
        assert (await db.scalar(select(func.count()).select_from(WorldNewsDB).filter_by(category="dirt_sheet")) or 0) == 2


# -- Social feed ----------------------------------------------------------------------

def test_feed_is_newest_first_and_paged(world):
    client, tokens, _sessions = world
    first = client.get("/game/worlds/w/social?page_size=2", headers=tokens["outsider"]).json()
    assert first["total"] == 5
    assert [p["id"] for p in first["posts"]] == ["p5", "p4"]
    third = client.get("/game/worlds/w/social?page_size=2&page=3", headers=tokens["outsider"]).json()
    assert [p["id"] for p in third["posts"]] == ["p1"]
    assert client.get("/game/worlds/w/social?page_size=51", headers=tokens["outsider"]).status_code == 422


def test_feed_filters(world):
    client, tokens, _sessions = world

    def ids(query):
        response = client.get(f"/game/worlds/w/social?{query}", headers=tokens["outsider"])
        assert response.status_code == 200, response.text
        return [p["id"] for p in response.json()["posts"]]

    assert ids("federation_id=away") == ["p4"]
    assert ids("federation_id=home") == ["p5", "p3", "p2", "p1"]
    assert ids("wrestler_id=mine") == ["p5", "p3"]
    assert ids("post_type=shoot") == ["p2"]
    assert ids("federation_id=home&post_type=worked_shoot") == ["p3"]
    bad = client.get("/game/worlds/w/social?post_type=leak", headers=tokens["outsider"])
    assert bad.status_code == 422
    assert client.get("/game/worlds/nope/social", headers=tokens["outsider"]).status_code == 404


def test_only_your_own_posts_show_engagement(world):
    client, tokens, _sessions = world
    posts = client.get("/game/worlds/w/social", headers=tokens["worker"]).json()["posts"]
    own = {p["id"]: p for p in posts if p["is_own"]}
    assert set(own) == {"p5", "p3"}
    assert own["p3"]["engagement"] == {"engagement_score": 55, "controversy_level": 20, "popularity_impact": 3}
    assert own["p3"]["target_wrestler_name"] == "Foe"
    assert all(p["engagement"] is None for p in posts if not p["is_own"])

    outsider = client.get("/game/worlds/w/social", headers=tokens["outsider"]).json()["posts"]
    assert all(p["engagement"] is None and not p["is_own"] for p in outsider)
    assert client.get("/game/worlds/w/social").status_code in (401, 403)
