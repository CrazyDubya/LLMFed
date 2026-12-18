from tests.conftest import make_test_async_engine
from sqlalchemy.pool import NullPool
"""Career so far (route), a federation's year in review, and the booker hearing it."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import character_agent, llm_policy, memory_service
from game_service.character_prompts import build_booker_finish_prompt, build_booker_storyline_prompt
from models.db_models import Base
from models.game_models import (
    ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, ShowDB, UserDB,
    WorldDB,
)
from models.memory_models import MEMORY_TIER_MONTH, MEMORY_TIER_YEAR, WrestlerMemoryDB
from tests.test_memory_service import _match, _world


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


@pytest.fixture
def llm_off(monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)


# ---------------------------------------------------------------------------
# A federation's year in review
# ---------------------------------------------------------------------------

async def test_federation_year_in_review_from_its_own_shows(db, llm_off):
    world, fed, (a, b, c), title = await _world(db)
    await _match(db, world, "2027-03-02", a, b, a, rating=4.6)
    await _match(db, world, "2027-05-02", a, c, a, rating=3.0)
    await _match(db, world, "2028-01-15", b, c, b, rating=5.0)  # Next year: left out
    shows = list((await db.scalars(select(ShowDB).where(ShowDB.federation_id == fed.id).order_by(ShowDB.game_date))).all())
    shows[0].overall_rating, shows[1].overall_rating = 4.0, 3.0
    shows[0].name = "Spring Clash"
    db.add(ChampionshipHistoryDB(championship_id=title.id, wrestler_id=b.id, reign_start="2027-06-01"))
    await db.commit()

    rows = await memory_service.compact_federation_year(db, world.id, 2027, "2028-01-01")
    mine = next(r for r in rows if r.federation_id == fed.id)
    short = fed.short_name or fed.name
    assert mine.wrestler_id is None and mine.tier == MEMORY_TIER_YEAR
    assert mine.summary == (
        f"In 2027 {short} ran 2 shows averaging 3.5 stars; the best was Spring Clash (4.0 stars). "
        f"Titles changed hands once. {a.name} won the most matches (2). "
        f"The best match was 4.6 stars, {a.name} vs {b.name}."
    )
    assert await memory_service.compact_federation_year(db, world.id, 2027, "2028-01-02") == []
    quiet = next(r for r in rows if r.federation_id != fed.id)
    assert "didn't run a show" in quiet.summary


async def test_booker_prompts_carry_the_federation_history(db):
    world, fed, _w, _t = await _world(db)
    db.add(WrestlerMemoryDB(world_id=world.id, federation_id=fed.id, tier=MEMORY_TIER_YEAR,
                            period_start="2027-01-01", period_end="2027-12-31",
                            summary="In 2027 MWL ran 52 shows.", created_date="2028-01-01"))
    await db.commit()
    history = await memory_service.federation_history(db, fed.id)
    assert history == "In 2027 MWL ran 52 shows."
    assert "Your federation's recent years: In 2027 MWL ran 52 shows." in build_booker_finish_prompt(
        "A", "B", history=history)
    assert "Your federation's recent years:" in build_booker_storyline_prompt(
        "MWL", "hardcore", "A", "B", history=history)
    assert "recent years" not in build_booker_finish_prompt("A", "B")


async def test_booker_finish_call_sends_the_history(db, monkeypatch, fake_llm):
    world, fed, _w, _t = await _world(db)
    db.add(WrestlerMemoryDB(world_id=world.id, federation_id=fed.id, tier=MEMORY_TIER_YEAR,
                            period_start="2027-01-01", period_end="2027-12-31",
                            summary="In 2027 the title changed hands 9 times.", created_date="2028-01-01"))
    await db.commit()
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    llm_policy.set_settings(world, {"mode": "key_moments"})
    fake_llm.queue("WINNER: Ace\nFINISH: pinfall\nREASONING: Ace is the future.")
    async with llm_policy.world_scope(db, world):
        decision = await character_agent.booker_decide_finish(db, fed.id, "Ace", "Bolt")
    assert decision["decided_by"] == "llm"
    assert "In 2027 the title changed hands 9 times." in fake_llm.calls[0][-1].content


# ---------------------------------------------------------------------------
# Career so far
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def career(tmp_path, monkeypatch):
    db_path = tmp_path / "career.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    auth_sessions = async_sessionmaker(bind=auth_engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    tokens = {}
    async with sessions.begin() as db:
        users = {name: UserDB(username=name, email=f"{name}@example.test", password_hash="unused")
                 for name in ("worker", "promoter", "rival", "outsider")}
        db.add_all([*users.values(), WorldDB(id="w", name="Career", current_game_date="2028-02-10")])
        await db.flush()
        db.add_all([GameFederationDB(id="home", world_id="w", name="Home", is_npc=False),
                    GameFederationDB(id="away", world_id="w", name="Away", is_npc=False)])
        db.add_all([GameWrestlerDB(id="mine", world_id="w", name="Mine"),
                    GameWrestlerDB(id="other", world_id="w", name="Other")])
        await db.flush()
        db.add(ContractDB(world_id="w", federation_id="home", wrestler_id="mine", start_date="2027-01-01"))
        db.add_all([
            PlayerDB(user_id=users["worker"].id, world_id="w", player_type="wrestler", wrestler_id="mine"),
            PlayerDB(user_id=users["promoter"].id, world_id="w", player_type="promoter", federation_id="home"),
            PlayerDB(user_id=users["rival"].id, world_id="w", player_type="promoter", federation_id="away"),
        ])
        for tier, start, end, summary in (
            (MEMORY_TIER_YEAR, "2026-01-01", "2026-12-31", "In 2026 you went 5-5 in 10 matches."),
            (MEMORY_TIER_YEAR, "2027-01-01", "2027-12-31", "In 2027 you went 12-3 in 15 matches."),
            (MEMORY_TIER_MONTH, "2027-12-01", "2027-12-31", "In December 2027 you went 2-0 in 2 matches."),
            (MEMORY_TIER_MONTH, "2028-01-01", "2028-01-31", "In January 2028 you didn't wrestle."),
        ):
            db.add(WrestlerMemoryDB(world_id="w", wrestler_id="mine", tier=tier, period_start=start,
                                    period_end=end, summary=summary, salient={}, created_date=end))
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
        yield client, tokens
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


def test_career_so_far_newest_first(career):
    client, tokens = career
    response = client.get("/game/wrestlers/mine/career", headers=tokens["worker"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["name"] == "Mine"
    assert body["record"] == {"wins": 0, "losses": 0, "draws": 0, "matches": 0}
    assert [y["label"] for y in body["years"]] == ["2027", "2026"]
    assert [m["label"] for m in body["months"]] == ["January 2028", "December 2027"]
    assert body["years"][0]["summary"] == "In 2027 you went 12-3 in 15 matches."


def test_career_is_for_the_wrestler_and_their_promoter_only(career):
    client, tokens = career
    assert client.get("/game/wrestlers/mine/career", headers=tokens["promoter"]).status_code == 200
    assert client.get("/game/wrestlers/mine/career", headers=tokens["rival"]).status_code == 403
    assert client.get("/game/wrestlers/mine/career", headers=tokens["outsider"]).status_code == 403
    assert client.get("/game/wrestlers/other/career", headers=tokens["worker"]).status_code == 403
    assert client.get("/game/wrestlers/ghost/career", headers=tokens["worker"]).status_code == 404
    assert client.get("/game/wrestlers/mine/career").status_code == 401


async def test_career_record_counts_every_match(db):
    world, _fed, (a, b, c), _t = await _world(db)
    await _match(db, world, "2027-03-02", a, b, a)
    await _match(db, world, "2027-03-09", a, c, c)
    await _match(db, world, "2027-03-16", a, b, None, finish="draw")
    await db.commit()
    from game_service.memory_prompt import career_record
    assert await career_record(db, a.id) == {"wins": 1, "losses": 1, "draws": 1, "matches": 3}
