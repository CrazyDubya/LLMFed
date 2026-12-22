"""Division rankings and number-one contenders."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import rankings_service
from models.game_models import (
    Base, ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB,
    ShowSegmentDB, UserDB, WorldDB,
)

TODAY = "2026-06-01"


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


async def _bout(db, i, day, winner, loser, rating, draw=False):
    show = ShowDB(id=f"s{i}", world_id="w", federation_id="f", name=f"Show {i}", game_date=day, is_completed=True)
    match = MatchDB(id=f"m{i}", world_id="w", winner_id=None if draw else winner, match_rating=rating,
                    is_completed=True)
    db.add_all([show, match])
    await db.flush()
    db.add(ShowSegmentDB(show_id=show.id, match_id=match.id, position=1, segment_type="match"))
    db.add_all([MatchParticipantDB(match_id=match.id, wrestler_id=winner, role="competitor", is_winner=not draw),
                MatchParticipantDB(match_id=match.id, wrestler_id=loser, role="competitor", is_winner=False)])


async def _seed(db, config=None):
    db.add(WorldDB(id="w", name="W", current_game_date=TODAY, world_config=config or {}))
    db.add(GameFederationDB(id="f", world_id="w", name="Fed", short_name="F", is_npc=True))
    people = [("ace", "Ace", "male", 50), ("brute", "Brute", "male", 50), ("cole", "Cole", "male", 90),
              ("dax", "Dax", "male", 40), ("eve", "Eve", "female", 60), ("faye", "Faye", "female", 55),
              ("river", "River", "non_binary", 50), ("gone", "Gone", "male", 99)]
    for wid, name, gender, pop in people:
        db.add(GameWrestlerDB(id=wid, world_id="w", name=name, gender=gender, popularity=pop))
        if wid != "gone":
            db.add(ContractDB(world_id="w", federation_id="f", wrestler_id=wid, start_date="2026-01-01"))
    await db.flush()
    bouts = [
        ("2026-05-25", "ace", "brute", 4.0),   # recent, good
        ("2026-05-18", "ace", "dax", 3.0),
        ("2026-04-20", "brute", "dax", 5.0),   # 31-60 days
        ("2026-03-15", "dax", "brute", 2.0),   # 61-90 days
        ("2026-01-10", "dax", "ace", 5.0),     # outside the window
        ("2026-05-28", "eve", "faye", 3.5),
        ("2026-05-20", "river", "ace", 2.5),
        ("2026-05-21", "gone", "brute", 5.0),  # not on the roster
    ]
    for i, (day, winner, loser, rating) in enumerate(bouts):
        await _bout(db, i, day, winner, loser, rating)
    db.add(ChampionshipDB(id="t-world", world_id="w", federation_id="f", name="World Title", prestige=90,
                          division="men", current_holder_id="cole"))
    db.add(ChampionshipDB(id="t-women", world_id="w", federation_id="f", name="Women's Title", prestige=80,
                          division="women", current_holder_id=None))
    db.add(ChampionshipDB(id="t-tag", world_id="w", federation_id="f", name="Tag Titles", is_tag_team=True))
    await db.flush()
    return await db.get(GameFederationDB, "f")


def _division(view, key):
    return next(d for d in view["divisions"] if d["division"] == key)


@pytest.mark.asyncio
async def test_points_weigh_results_quality_and_recency(db):
    fed = await _seed(db)
    view = await rankings_service.rankings(db, fed, TODAY)
    men = _division(view, "men")
    names = [r["name"] for r in men["ranked"]]
    # Ace: 3*(0.5+0.8)*1 + 3*(0.5+0.6)*1 + 0 = 7.2, +5 pop = 12.2
    # Brute: 3*(1.5)*0.75 = 3.375, +5 = 8.4 (rounded) ; Dax: 3*(0.9)*0.5 = 1.35 + 4 = 5.3 ; River 3*1.0 + 5 = 8.0
    assert names == ["Ace", "Brute", "River", "Dax"]
    ace = men["ranked"][0]
    assert ace["score"] == 12.2 and (ace["wins"], ace["losses"], ace["draws"]) == (2, 1, 0)
    assert ace["rank"] == 1 and ace["avg_rating"] == round((4.0 + 3.0 + 2.5) / 3, 2)
    assert "Gone" not in repr(view)  # only the promotion's roster is ranked


@pytest.mark.asyncio
async def test_champions_sit_above_the_list_and_are_not_ranked(db):
    fed = await _seed(db)
    view = await rankings_service.rankings(db, fed, TODAY)
    men = _division(view, "men")
    assert men["champions"] == [{"wrestler_id": "cole", "name": "Cole", "championship_id": "t-world",
                                 "title": "World Title"}]
    assert "cole" not in {r["wrestler_id"] for r in men["ranked"]}


@pytest.mark.asyncio
async def test_non_binary_wrestlers_appear_on_both_lists_unless_intergender(db):
    fed = await _seed(db)
    view = await rankings_service.rankings(db, fed, TODAY)
    assert "river" in {r["wrestler_id"] for r in _division(view, "men")["ranked"]}
    assert "river" in {r["wrestler_id"] for r in _division(view, "women")["ranked"]}
    assert [d["division"] for d in view["divisions"]] == ["men", "women"]


@pytest.mark.asyncio
async def test_intergender_worlds_have_one_open_list(db):
    fed = await _seed(db, {"intergender": True})
    view = await rankings_service.rankings(db, fed, TODAY)
    assert [d["division"] for d in view["divisions"]] == ["open"]
    names = {r["name"] for r in view["divisions"][0]["ranked"]}
    assert {"Eve", "Faye", "Ace", "River"} <= names


@pytest.mark.asyncio
async def test_each_singles_title_gets_a_contender_the_division_fits(db):
    fed = await _seed(db)
    view = await rankings_service.rankings(db, fed, TODAY)
    by_title = {c["championship_id"]: c for c in view["contenders"]}
    assert set(by_title) == {"t-world", "t-women"}  # tag titles are not singles titles
    assert by_title["t-world"]["contender"] == "Ace" and by_title["t-world"]["champion"] == "Cole"
    assert by_title["t-women"]["contender"] == "Eve"  # a non-binary wrestler doesn't fit a women's title
    assert await rankings_service.number_one_contender(db, fed, "t-world", TODAY) == "ace"


@pytest.mark.asyncio
async def test_injured_wrestlers_are_ranked_but_cannot_be_contenders(db):
    fed = await _seed(db)
    (await db.get(GameWrestlerDB, "ace")).is_injured = True
    await db.flush()
    view = await rankings_service.rankings(db, fed, TODAY)
    assert _division(view, "men")["ranked"][0]["injured"] is True
    world = next(c for c in view["contenders"] if c["championship_id"] == "t-world")
    assert world["contender"] == "Brute"


@pytest.mark.asyncio
async def test_movement_compares_with_a_week_ago(db):
    fed = await _seed(db)
    view = await rankings_service.rankings(db, fed, TODAY)
    men = {r["name"]: r for r in _division(view, "men")["ranked"]}
    # A week ago (May 25) Ace's May 25 win counted already and River's win too; Brute stayed second.
    assert men["Ace"]["movement"] == 0 and men["Ace"]["new"] is False
    women = {r["name"]: r for r in _division(view, "women")["ranked"]}
    assert women["Eve"]["new"] is True and women["Eve"]["movement"] is None  # Eve's first match was May 28


@pytest.mark.asyncio
async def test_wrestlers_without_matches_in_the_window_are_left_out(db):
    fed = await _seed(db)
    view = await rankings_service.rankings(db, fed, "2026-12-31")
    assert all(d["ranked"] == [] for d in view["divisions"])
    assert all(c["contender_id"] is None for c in view["contenders"])


@pytest.mark.asyncio
async def test_draws_count_one_point(db):
    fed = await _seed(db)
    await _bout(db, 99, "2026-05-30", "faye", "eve", 5.0, draw=True)
    await db.flush()
    women = _division(await rankings_service.rankings(db, fed, TODAY), "women")
    faye = next(r for r in women["ranked"] if r["name"] == "Faye")
    assert faye["draws"] == 1 and faye["losses"] == 1


@pytest.mark.asyncio
async def test_rankings_leave_out_anything_backstage(db):
    fed = await _seed(db)
    text = repr(await rankings_service.rankings(db, fed, TODAY))
    for word in ("salary", "morale", "contract", "merch"):
        assert word not in text


# -- route ------------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "rankings.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path}",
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
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"} for n in ("host", "out")}

    async def override_db():
        async with sessions() as s:
            yield s

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens
    finally:
        client.close()
        await engine.dispose()


def test_players_read_rankings_and_outsiders_get_nothing(api):
    client, tokens = api
    r = client.post("/game/new-game", headers=tokens["host"], json={
        "world": {"name": "Ranks", "world_config": {"seed": 4}, "history_years": 0},
        "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
    assert r.status_code == 201, r.text
    fed_id = r.json()["federation_id"]
    ok = client.get(f"/game/federations/{fed_id}/rankings", headers=tokens["host"])
    assert ok.status_code == 200, ok.text
    assert ok.json()["federation_id"] == fed_id and ok.json()["divisions"]
    assert client.get(f"/game/federations/{fed_id}/rankings", headers=tokens["out"]).status_code == 404
    assert client.get("/game/federations/nope/rankings", headers=tokens["host"]).status_code == 404
