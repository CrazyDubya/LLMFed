"""World search across wrestlers, promotions, titles, shows, storylines and stables."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from game_service import search_service
from models.game_models import (
    Base, ChampionshipDB, GameFederationDB, GameWrestlerDB, ShowDB, StableDB, StorylineDB, WorldDB,
)


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


async def _seed(db):
    db.add_all([WorldDB(id="w", name="W"), WorldDB(id="other", name="Other")])
    db.add(GameFederationDB(id="f", world_id="w", name="Night Fight Wrestling", short_name="NFW"))
    db.add_all([
        GameWrestlerDB(id="a", world_id="w", name="Ace Storm", hometown="Reno, NV", real_name="Secret Name"),
        GameWrestlerDB(id="b", world_id="w", name="Thunderstorm Jones"),
        GameWrestlerDB(id="c", world_id="w", name="Storm", is_active=False),
        GameWrestlerDB(id="d", world_id="other", name="Storm Elsewhere"),
        GameWrestlerDB(id="e", world_id="w", name="100% Pure"),
    ])
    db.add(ChampionshipDB(id="t", world_id="w", federation_id="f", name="Storm Cup"))
    db.add(ShowDB(id="s", world_id="w", federation_id="f", name="Storm Warning", game_date="2026-06-01"))
    db.add(StorylineDB(id="sl", world_id="w", federation_id="f", name="Eye of the Storm", storyline_type="feud"))
    db.add(StableDB(id="st", world_id="w", federation_id="f", name="Storm Front"))
    await db.flush()


@pytest.mark.asyncio
async def test_search_finds_every_kind_in_this_world_only(db):
    await _seed(db)
    res = await search_service.search(db, "w", "storm")
    kinds = [r["kind"] for r in res["results"]]
    assert {"wrestler", "title", "show", "storyline", "stable"} <= set(kinds)
    labels = [r["label"] for r in res["results"]]
    assert "Storm Elsewhere" not in labels


@pytest.mark.asyncio
async def test_names_that_start_with_the_query_come_first(db):
    await _seed(db)
    wrestlers = [r for r in (await search_service.search(db, "w", "storm"))["results"] if r["kind"] == "wrestler"]
    assert [w["label"] for w in wrestlers] == ["Storm", "Ace Storm", "Thunderstorm Jones"]
    assert wrestlers[0]["detail"] == "retired" and wrestlers[1]["detail"] == "Reno, NV"
    assert wrestlers[1]["path"] == "/wrestlers/a"


@pytest.mark.asyncio
async def test_promotions_match_their_short_name_too(db):
    await _seed(db)
    res = (await search_service.search(db, "w", "nfw"))["results"]
    assert res == [{"kind": "promotion", "id": "f", "label": "Night Fight Wrestling", "detail": "NFW", "path": None}]


@pytest.mark.asyncio
async def test_paths_open_the_right_pages(db):
    await _seed(db)
    by_kind = {r["kind"]: r for r in (await search_service.search(db, "w", "storm"))["results"]}
    assert by_kind["title"]["path"] == "/titles/t" and by_kind["title"]["detail"] == "Night Fight Wrestling"
    assert by_kind["show"]["path"] == "/show/s/page" and by_kind["show"]["detail"] == "2026-06-01, upcoming"
    assert by_kind["storyline"]["path"] == "/feuds/sl"


@pytest.mark.asyncio
async def test_real_names_are_not_searched(db):
    await _seed(db)
    assert (await search_service.search(db, "w", "secret"))["results"] == []


@pytest.mark.asyncio
async def test_wildcards_are_taken_literally(db):
    await _seed(db)
    assert [r["label"] for r in (await search_service.search(db, "w", "0%"))["results"]] == ["100% Pure"]
    assert (await search_service.search(db, "w", "__"))["results"] == []


@pytest.mark.asyncio
async def test_each_kind_returns_at_most_eight(db):
    await _seed(db)
    db.add_all(GameWrestlerDB(world_id="w", name=f"Storm Trooper {i}") for i in range(12))
    await db.flush()
    wrestlers = [r for r in (await search_service.search(db, "w", "storm"))["results"] if r["kind"] == "wrestler"]
    assert len(wrestlers) == search_service.PER_KIND


@pytest.mark.asyncio
@pytest.mark.parametrize("q", ["", "s", " s "])
async def test_short_queries_return_nothing_with_a_hint(db, q):
    await _seed(db)
    res = await search_service.search(db, "w", q)
    assert res["results"] == [] and res["hint"] == "Type at least 2 letters."


@pytest.mark.asyncio
async def test_long_queries_are_refused(db):
    await _seed(db)
    with pytest.raises(search_service.SearchError):
        await search_service.search(db, "w", "x" * 61)


@pytest.mark.asyncio
async def test_stables_match_their_short_name(db):
    await _seed(db)
    db.add(StableDB(world_id="w", federation_id="f", name="New World Order", short_name="nWo"))
    await db.flush()
    assert [r["label"] for r in (await search_service.search(db, "w", "nwo"))["results"]] == ["New World Order"]


@pytest.mark.asyncio
async def test_extra_spaces_are_ignored(db):
    await _seed(db)
    assert (await search_service.search(db, "w", "  ace   storm "))["query"] == "ace storm"


# -- route ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_players_search_and_outsiders_get_nothing(tmp_path, monkeypatch):
    from agent_service.database import get_db
    from api_gateway.main import app
    from api_gateway.security import TokenData, get_current_user
    from models.game_models import UserDB

    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'search.db'}",
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=NullPool,
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with sessions() as s:
        for uid in ("u-host", "u-out"):
            s.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
        await s.commit()
    who = {"user": "u-host"}

    async def override_db():
        async with sessions() as s:
            yield s

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user,
                        lambda: TokenData(user_id=who["user"], username=who["user"], role="player"))
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    r = client.post("/game/new-game", json={
        "world": {"name": "Search", "world_config": {"seed": 4}, "history_years": 0},
        "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
    assert r.status_code == 201, r.text
    wid = r.json()["world_id"]
    ok = client.get(f"/game/worlds/{wid}/search", params={"q": "night"})
    assert ok.status_code == 200, ok.text
    assert any(x["kind"] == "promotion" and x["label"] == "Night Fight" for x in ok.json()["results"])
    assert client.get(f"/game/worlds/{wid}/search", params={"q": "n"}).json()["results"] == []
    assert client.get(f"/game/worlds/{wid}/search", params={"q": "x" * 61}).status_code == 422
    who["user"] = "u-out"
    assert client.get(f"/game/worlds/{wid}/search", params={"q": "night"}).status_code == 404
    client.close()
    await engine.dispose()
