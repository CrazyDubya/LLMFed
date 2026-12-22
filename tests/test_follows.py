"""Follow wrestlers: the list, the daily check and its alerts, and who may follow."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from game_service import follow_service as fs
from game_service import notification_service, snapshot_service
from models.game_models import (
    Base, ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB,
    NotificationDB, ShowDB, ShowSegmentDB, UserDB, WorldDB, WrestlerFollowDB,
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


async def _seed(db):
    db.add(UserDB(id="u", username="u", email="u@example.test", password_hash="x"))
    db.add(WorldDB(id="w", name="W", current_game_date="2026-03-01"))
    db.add_all([GameFederationDB(id="f", world_id="w", name="Night Fight"),
                GameFederationDB(id="g", world_id="w", name="Day Brawl")])
    db.add(GameWrestlerDB(id="a", world_id="w", name="Ace Storm", popularity=70))
    db.add(GameWrestlerDB(id="b", world_id="w", name="Bea Bolt"))
    db.add(ContractDB(id="c1", world_id="w", wrestler_id="a", federation_id="f", start_date="2026-01-01",
                      end_date="2026-12-31"))
    db.add(ChampionshipDB(id="t", world_id="w", federation_id="f", name="World Title"))
    await db.flush()
    return await db.get(WorldDB, "w")


async def _alerts(db):
    rows = (await db.scalars(
        select(NotificationDB)
        .filter_by(user_id="u", kind="follow")
        .order_by(NotificationDB.created_at, NotificationDB.id)
    )).all()
    return [(n.title, n.body) for n in rows]


async def test_following_records_where_the_wrestler_stands(db):
    await _seed(db)
    row = await fs.follow(db, "u", await db.get(GameWrestlerDB, "a"))
    assert row.last_state == {"federation_id": "f", "contract_ends": "2026-12-31", "titles": [],
                              "injured": False, "active": True}
    assert (await fs.follow(db, "u", await db.get(GameWrestlerDB, "a"))).id == row.id
    assert await fs.is_following(db, "u", "a") and not await fs.is_following(db, "u", "b")
    assert await fs.unfollow(db, "u", "a") and not await fs.is_following(db, "u", "a")


async def test_a_person_follows_at_most_twenty_five_per_world(db):
    await _seed(db)
    for i in range(fs.LIMIT):
        db.add(GameWrestlerDB(id=f"x{i}", world_id="w", name=f"X {i}"))
    await db.flush()
    for i in range(fs.LIMIT):
        await fs.follow(db, "u", await db.get(GameWrestlerDB, f"x{i}"))
    with pytest.raises(fs.FollowError):
        await fs.follow(db, "u", await db.get(GameWrestlerDB, "a"))


async def test_the_daily_check_alerts_once_per_change(db):
    world = await _seed(db)
    await fs.follow(db, "u", await db.get(GameWrestlerDB, "a"))
    assert await fs.tick(db, world, "2026-03-02") == 0
    (await db.get(ChampionshipDB, "t")).current_holder_id = "a"
    (await db.get(GameWrestlerDB, "a")).is_injured = True
    await db.flush()
    assert await fs.tick(db, world, "2026-03-03") == 1
    assert await _alerts(db) == [("Ace Storm won the World Title.", "Ace Storm is hurt.")]
    assert await fs.tick(db, world, "2026-03-04") == 0


async def test_moves_title_losses_recovery_and_retirement(db):
    world = await _seed(db)
    (await db.get(ChampionshipDB, "t")).current_holder_id = "a"
    (await db.get(GameWrestlerDB, "a")).is_injured = True
    await db.flush()
    await fs.follow(db, "u", await db.get(GameWrestlerDB, "a"))
    (await db.get(ChampionshipDB, "t")).current_holder_id = None
    (await db.get(GameWrestlerDB, "a")).is_injured = False
    (await db.get(ContractDB, "c1")).status = "released"
    db.add(ContractDB(world_id="w", wrestler_id="a", federation_id="g", start_date="2026-03-02"))
    await db.flush()
    await fs.tick(db, world, "2026-03-03")
    (await db.get(GameWrestlerDB, "a")).is_active = False
    await db.flush()
    await fs.tick(db, world, "2026-03-04")
    assert await _alerts(db) == [
        ("Ace Storm signed with Day Brawl.", "Ace Storm lost the World Title. Ace Storm is cleared to wrestle again."),
        ("Ace Storm has retired.", ""),
    ]


async def test_a_free_agent_is_named_as_one(db):
    world = await _seed(db)
    await fs.follow(db, "u", await db.get(GameWrestlerDB, "a"))
    (await db.get(ContractDB, "c1")).status = "expired"
    await db.flush()
    await fs.tick(db, world, "2026-03-02")
    assert await _alerts(db) == [("Ace Storm is a free agent.", "")]


async def test_switching_the_kind_off_stops_alerts_but_keeps_the_list_current(db):
    world = await _seed(db)
    await notification_service.set_prefs(db, "u", {"follow": False})
    row = await fs.follow(db, "u", await db.get(GameWrestlerDB, "a"))
    (await db.get(GameWrestlerDB, "a")).is_injured = True
    await db.flush()
    assert await fs.tick(db, world, "2026-03-02") == 0
    assert row.last_state["injured"] is True


async def test_the_list_shows_last_match_and_hides_books_from_outsiders(db):
    await _seed(db)
    db.add(ShowDB(id="s", world_id="w", federation_id="f", name="Show 1", game_date="2026-02-01", is_completed=True))
    db.add(MatchDB(id="m", world_id="w", is_completed=True, match_rating=3.75))
    await db.flush()
    db.add(ShowSegmentDB(show_id="s", match_id="m", position=1, segment_type="match"))
    db.add_all([MatchParticipantDB(match_id="m", wrestler_id="a", is_winner=False),
                MatchParticipantDB(match_id="m", wrestler_id="b", is_winner=True)])
    (await db.get(ChampionshipDB, "t")).current_holder_id = "a"
    await db.flush()
    await fs.follow(db, "u", await db.get(GameWrestlerDB, "a"))
    await fs.follow(db, "u", await db.get(GameWrestlerDB, "b"))
    view = await fs.view(db, "u", "w")
    ace, bea = view["following"]
    assert ace["promotion"] == "Night Fight" and ace["titles"] == ["World Title"]
    assert ace["contract_ends"] is None
    assert ace["last_match"] == {"date": "2026-02-01", "show": "Show 1", "show_id": "s", "result": "lost",
                                 "rating": 3.75}
    assert bea["last_match"]["result"] == "won" and bea["promotion"] is None
    assert (await fs.view(db, "u", "w", lambda fid: fid == "f"))["following"][0]["contract_ends"] == "2026-12-31"


def test_checkpoints_do_not_copy_follows():
    assert "wrestler_follows" not in snapshot_service._model_classes_by_table()


# -- routes -----------------------------------------------------------------

async def test_players_follow_and_outsiders_get_nothing(tmp_path, monkeypatch):
    from agent_service.database import get_db
    from api_gateway.main import app
    from api_gateway.security import TokenData, get_current_user

    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'fol.db'}",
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
            "world": {"name": "Fol", "world_config": {"seed": 4}, "history_years": 0},
            "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
        assert r.status_code == 201, r.text
        wid = r.json()["world_id"]
        async with sessions() as s:
            wrestler = (await db_first_wrestler(s, wid)).id
        assert client.put(f"/game/wrestlers/{wrestler}/follow").json() == {"wrestler_id": wrestler, "following": True}
        assert client.get(f"/game/wrestlers/{wrestler}/follow").json()["following"] is True
        listing = client.get(f"/game/worlds/{wid}/follows")
        assert listing.status_code == 200 and [x["wrestler_id"] for x in listing.json()["following"]] == [wrestler]
        who["user"] = "u-out"
        assert client.put(f"/game/wrestlers/{wrestler}/follow").status_code == 404
        assert client.get(f"/game/worlds/{wid}/follows").status_code == 404
        who["user"] = "u-host"
        assert client.delete(f"/game/wrestlers/{wrestler}/follow").json()["following"] is False
        async with sessions() as s:
            assert (await s.scalar(select(func.count()).select_from(WrestlerFollowDB))) == 0
    finally:
        client.close()
        await engine.dispose()


async def db_first_wrestler(s, wid):
    return (await s.scalars(select(GameWrestlerDB).filter_by(world_id=wid).limit(1))).first()
