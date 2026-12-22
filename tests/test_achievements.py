"""Promoter achievements, read from a promotion's real results."""

import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from game_service import achievement_service as ach
from models.game_models import (
    Base, CelebrityAppearanceDB, ChampionshipDB, ChampionshipHistoryDB, ContractDB, DebutVignetteDB,
    GameFederationDB, GameWrestlerDB, MatchDB, OwnerTargetDB, ShowDB, ShowSegmentDB, StorylineDB, WorldDB,
)


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as session:
        yield session
    await engine.dispose()


async def _seed(db, npc=False):
    db.add(WorldDB(id="w", name="W", current_game_date="2026-12-01"))
    fed = GameFederationDB(id="f", world_id="w", name="Night Fight", is_npc=npc, founded_date="2026-01-01")
    db.add(fed)
    await db.flush()
    return fed


async def _show(db, i, day, show_type="weekly", attendance=500, capacity=1000, rating=3.0, match_rating=None):
    show = ShowDB(id=f"s{i}", world_id="w", federation_id="f", name=f"Show {i}", game_date=day, show_type=show_type,
                  is_completed=True, attendance=attendance, capacity=capacity, overall_rating=rating)
    db.add(show)
    if match_rating is not None:
        m = MatchDB(id=f"m{i}", world_id="w", is_completed=True, match_rating=match_rating)
        db.add(m)
        await db.flush()
        db.add(ShowSegmentDB(show_id=show.id, match_id=m.id, position=1, segment_type="match"))
    await db.flush()
    return show


def _by_key(view):
    return {a["key"]: a for a in view["achievements"]}


async def test_a_new_promotion_has_earned_nothing_yet(db):
    fed = await _seed(db)
    view = await ach.achievements(db, fed, "2026-12-01")
    assert view["has_achievements"] and view["earned"] == 0 and view["total"] == len(ach.CATALOGUE)
    assert _by_key(view)["ten_shows"]["progress"] == [0, 10]


async def test_show_counts_and_their_dates(db):
    fed = await _seed(db)
    for i in range(12):
        await _show(db, i, f"2026-0{1 + i // 4}-{10 + i:02d}")
    a = _by_key(await ach.achievements(db, fed, "2026-12-01"))
    assert a["opening_night"]["earned"] and a["opening_night"]["earned_on"] == "2026-01-10"
    assert a["ten_shows"]["earned"] and a["ten_shows"]["earned_on"] == "2026-03-19"
    assert not a["fifty_shows"]["earned"] and a["fifty_shows"]["progress"] == [12, 50]


async def test_sellouts_streaks_and_big_houses(db):
    fed = await _seed(db)
    await _show(db, 1, "2026-02-01", attendance=1000)
    await _show(db, 2, "2026-02-08", attendance=900)
    await _show(db, 3, "2026-02-15", attendance=1000)
    await _show(db, 4, "2026-02-22", attendance=1000)
    a = _by_key(await ach.achievements(db, fed, "2026-12-01"))
    assert a["sold_out"]["earned_on"] == "2026-02-01"
    assert not a["hot_ticket"]["earned"] and a["hot_ticket"]["progress"] == [2, 3]
    await _show(db, 5, "2026-03-01", attendance=12000, capacity=12000, show_type="ppv")
    a = _by_key(await ach.achievements(db, fed, "2026-12-01"))
    assert a["hot_ticket"]["earned_on"] == "2026-03-01"
    assert a["big_house"]["earned"] and a["first_ppv"]["earned_on"] == "2026-03-01"


async def test_match_and_show_quality(db):
    fed = await _seed(db)
    await _show(db, 1, "2026-02-01", match_rating=4.2)
    await _show(db, 2, "2026-03-01", match_rating=4.8, rating=4.1)
    a = _by_key(await ach.achievements(db, fed, "2026-12-01"))
    assert a["four_stars"]["earned_on"] == "2026-02-01" and a["classic"]["earned_on"] == "2026-03-01"
    assert a["great_show"]["earned_on"] == "2026-03-01"


async def test_titles_stars_and_feuds(db):
    fed = await _seed(db)
    db.add(GameWrestlerDB(id="ace", world_id="w", name="Ace", popularity=92))
    db.add(ContractDB(world_id="w", federation_id="f", wrestler_id="ace", start_date="2026-01-01"))
    db.add(ChampionshipDB(id="t", world_id="w", federation_id="f", name="Title"))
    db.add(ChampionshipHistoryDB(championship_id="t", wrestler_id="ace", reign_start="2026-03-01"))
    db.add(StorylineDB(world_id="w", federation_id="f", name="Bad Blood", storyline_type="feud", status="resolved"))
    await db.flush()
    a = _by_key(await ach.achievements(db, fed, "2026-12-01"))
    assert a["new_champion"]["earned_on"] == "2026-03-01"
    assert a["long_reign"]["earned"] and a["long_reign"]["earned_on"] == "2026-06-09"
    assert a["star_maker"]["earned"] and a["feud_finisher"]["earned"]


async def test_reigns_from_before_the_promotion_was_founded_are_not_new_champions(db):
    fed = await _seed(db)
    db.add(ChampionshipDB(id="t", world_id="w", federation_id="f", name="Title"))
    db.add(ChampionshipHistoryDB(championship_id="t", wrestler_id="x", reign_start="2025-06-01",
                                 reign_end="2025-07-01"))
    await db.flush()
    assert not _by_key(await ach.achievements(db, fed, "2026-12-01"))["new_champion"]["earned"]


async def test_the_board_debuts_and_celebrities(db):
    fed = await _seed(db)
    db.add(OwnerTargetDB(world_id="w", federation_id="f", quarter="2026-Q1", starts_on="2026-01-01",
                         ends_on="2026-03-31", status="graded", graded_on="2026-04-01",
                         results={"targets": {"rating": {"met": True}, "fill": {"met": True}, "money": {"met": True}}}))
    db.add(DebutVignetteDB(world_id="w", federation_id="f", wrestler_id="x", started_on="2026-04-01", weeks=3,
                           status="debuted", ended_on="2026-04-22", pop_gain=9))
    show = await _show(db, 1, "2026-05-01")
    db.add(CelebrityAppearanceDB(world_id="w", federation_id="f", show_id=show.id, celebrity="mina_vale",
                                 role="involved", fee=1, status="appeared", outcome={"botched": False}))
    await db.flush()
    a = _by_key(await ach.achievements(db, fed, "2026-12-01"))
    assert a["boards_favourite"]["earned_on"] == "2026-04-01"
    assert a["big_debut"]["earned_on"] == "2026-04-22"
    assert a["star_power"]["earned_on"] == "2026-05-01"


async def test_earned_achievements_come_first_in_the_order_earned(db):
    fed = await _seed(db)
    await _show(db, 1, "2026-02-01", attendance=1000, match_rating=4.1)
    rows = (await ach.achievements(db, fed, "2026-12-01"))["achievements"]
    earned = [r["key"] for r in rows if r["earned"]]
    assert rows[:len(earned)] == [r for r in rows if r["earned"]]
    assert earned[0] == "opening_night"


async def test_ai_promotions_have_none(db):
    fed = await _seed(db, npc=True)
    view = await ach.achievements(db, fed, "2026-12-01")
    assert view["has_achievements"] is False and view["achievements"] == []


# -- route ------------------------------------------------------------------

async def test_the_promoter_reads_achievements_and_outsiders_get_nothing(tmp_path, monkeypatch):
    from agent_service.database import get_db
    from api_gateway.main import app
    from api_gateway.security import TokenData, get_current_user
    from models.game_models import UserDB

    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'ach.db'}",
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
    try:
        r = client.post("/game/new-game", json={
            "world": {"name": "Ach", "world_config": {"seed": 4}, "history_years": 0},
            "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
        assert r.status_code == 201, r.text
        fid = r.json()["federation_id"]
        ok = client.get(f"/game/federations/{fid}/achievements")
        assert ok.status_code == 200 and ok.json()["has_achievements"] is True
        who["user"] = "u-out"
        assert client.get(f"/game/federations/{fid}/achievements").status_code == 404
    finally:
        client.close()
        await engine.dispose()
