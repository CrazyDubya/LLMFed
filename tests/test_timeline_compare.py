"""Comparing two timelines of the same world."""

from tests.conftest import make_test_async_engine
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker


from agent_service.database import get_db
from api_gateway.routes.timeline_routes import router
from api_gateway.security import TokenData, get_current_user
from game_service.snapshot_service import create_snapshot, restore_snapshot
from game_service.timeline_service import (
    MATCHED_BY_LINEAGE, MATCHED_BY_NAME, compare_worlds, related_timelines, split_date,
)
from game_service.world_service import create_world
from game_service.world_ticker import WorldTicker
from models.game_models import (
    Base, ChampionshipDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB,
    PlayerDB, ShowDB, ShowSegmentDB, UserDB, WorldDB,
)


@pytest.fixture
async def db(monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    await session.close()
    await engine.dispose()


@pytest.fixture
async def timelines(db):
    """An original world, a replay of it and an alternate, all run 12 days past the split."""
    world = await create_world(db, "Original", world_config={"seed": 77})
    await WorldTicker(db, world.id).tick(8)
    data = (await create_snapshot(db, world.id))["data"]
    split = (await db.get(WorldDB, world.id)).current_game_date
    replay = (await restore_snapshot(db, data, branch_name="Replay"))["world_id"]
    alternate = (await restore_snapshot(db, data, branch_name="Alternate", seed_mode="alternate",
                                 seed=12345))["world_id"]
    for wid in (world.id, replay, alternate):
        await WorldTicker(db, wid).tick(12)
    return {"original": world.id, "replay": replay, "alternate": alternate, "split": split}


@pytest.fixture
def rematch_card(db):
    async def make_card(name, winners):
        world = WorldDB(name=name)
        federation = GameFederationDB(world=world, name="Test Wrestling")
        wrestlers = [GameWrestlerDB(world=world, name=wrestler_name) for wrestler_name in ("Ace", "Blaze")]
        show = ShowDB(world=world, federation=federation, name="Rematch Night",
                      game_date="2026-01-01", is_completed=True)
        db.add(world)
        await db.flush()
        for position, winner in enumerate(winners):
            match = MatchDB(world_id=world.id, winner_id=wrestlers[winner].id, is_completed=True)
            match.participants = [
                MatchParticipantDB(wrestler_id=wrestler.id, is_winner=index == winner)
                for index, wrestler in enumerate(wrestlers)
            ]
            db.add(ShowSegmentDB(show=show, position=position, segment_type="match", match=match, is_completed=True))
        await db.flush()
        return world.id
    return make_card


async def test_identical_rematch_cards_with_split_wins_do_not_diverge(db, rematch_card):
    a = await rematch_card("Original", (0, 1))
    b = await rematch_card("Replay", (0, 1))

    assert (await compare_worlds(db, a, b))["first_divergence"] is None


async def test_rematch_winners_are_compared_in_card_order(db, rematch_card):
    a = await rematch_card("Original", (0, 1))
    b = await rematch_card("Alternate", (1, 0))

    assert (await compare_worlds(db, a, b))["first_divergence"] == {
        "date": "2026-01-01", "show": "Rematch Night", "kind": "winner",
        "a": "Ace beat Blaze", "b": "Blaze beat Ace",
    }


async def test_a_removed_rematch_bout_diverges_in_either_direction(db, rematch_card):
    a = await rematch_card("Original", (0, 0))
    b = await rematch_card("Alternate", (0,))

    assert (await compare_worlds(db, a, b))["first_divergence"] == {
        "date": "2026-01-01", "show": "Rematch Night", "kind": "card", "a": "Ace beat Blaze", "b": None,
    }
    assert (await compare_worlds(db, b, a))["first_divergence"] == {
        "date": "2026-01-01", "show": "Rematch Night", "kind": "card", "a": None, "b": "Ace beat Blaze",
    }


async def test_a_removed_opening_rematch_bout_is_a_card_difference(db, rematch_card):
    a = await rematch_card("Original", (0, 1))
    b = await rematch_card("Alternate", (1,))

    assert (await compare_worlds(db, a, b))["first_divergence"] == {
        "date": "2026-01-01", "show": "Rematch Night", "kind": "card", "a": "Ace beat Blaze", "b": None,
    }


async def test_a_replayed_branch_matches_its_original(db, timelines):
    result = await compare_worlds(db, timelines["original"], timelines["replay"])

    assert result["matched_by"] == MATCHED_BY_LINEAGE
    assert result["origin_world_id"] == timelines["original"]
    assert result["split_date"] == timelines["split"]
    assert result["warnings"] == []
    assert result["first_divergence"] is None
    assert result["records"] == []
    assert result["big_moments"] == {"only_in_a": [], "only_in_b": []}
    titles = (await db.scalar(select(func.count()).select_from(ChampionshipDB).filter_by(world_id=timelines["original"], is_active=True)) or 0)
    assert len(result["champions"]) == titles
    assert all(c["same"] for c in result["champions"])
    assert result["most_popular"]["a"] == result["most_popular"]["b"]
    assert len(result["most_popular"]["a"]) == 10
    assert result["title_changes"]["a"] == result["title_changes"]["b"]
    assert all(f["a"] == f["b"] for f in result["federations"])
    assert "Every champion is the same in both." in result["recap"]
    assert "Every match since the split has gone the same way." in result["recap"]


async def test_an_alternate_branch_shows_where_it_went_differently(db, timelines):
    result = await compare_worlds(db, timelines["replay"], timelines["alternate"])

    assert result["matched_by"] == MATCHED_BY_LINEAGE
    assert result["split_date"] == timelines["split"]
    first = result["first_divergence"]
    assert first is not None and first["date"] >= timelines["split"]
    assert first["kind"] in ("winner", "card") and first["a"] != first["b"]
    assert result["records"]
    row = result["records"][0]
    assert row["a"] != row["b"]
    assert f"First different result: {first['date']}" in result["recap"]
    assert all(f["a"] and f["b"] for f in result["federations"])


async def test_a_branch_of_a_branch_splits_from_its_parent_on_its_own_date(db, timelines):
    data = (await create_snapshot(db, timelines["replay"]))["data"]
    later = (await db.get(WorldDB, timelines["replay"])).current_game_date
    child = (await restore_snapshot(db, data, branch_name="Child"))["world_id"]
    db.expire_all()

    assert split_date(await db.get(WorldDB, timelines["replay"]), await db.get(WorldDB, child)) == later
    assert split_date(await db.get(WorldDB, child), await db.get(WorldDB, timelines["original"])) == timelines["split"]
    assert split_date(await db.get(WorldDB, child), await db.get(WorldDB, timelines["alternate"])) == timelines["split"]
    result = await compare_worlds(db, child, timelines["original"])
    assert result["matched_by"] == MATCHED_BY_LINEAGE
    assert all(c["same"] for c in result["champions"])


async def test_worlds_with_no_link_are_matched_by_name_and_say_so(db):
    one = await create_world(db, "One", world_config={"seed": 5})
    two = await create_world(db, "Two", world_config={"seed": 5})
    for world in (one, two):
        await WorldTicker(db, world.id).tick(5)

    result = await compare_worlds(db, one.id, two.id)
    assert result["matched_by"] == MATCHED_BY_NAME
    assert result["origin_world_id"] is None
    assert result["split_date"] is None
    assert "matched by name" in result["warnings"][0]
    assert all(c["same"] for c in result["champions"])
    assert "Note: These worlds have no recorded link" in result["recap"]


async def test_a_world_cannot_be_compared_with_itself(db, timelines):
    with pytest.raises(ValueError):
        await compare_worlds(db, timelines["original"], timelines["original"])


def _client(db, user_id):
    app = FastAPI()
    app.include_router(router)
    sessions = async_sessionmaker(bind=db.bind, expire_on_commit=False)

    async def _override_db():
        async with sessions() as s:
            yield s

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: TokenData(user_id=user_id)
    return TestClient(app, base_url="http://localhost")


async def _user(db, name, *world_ids):
    user = UserDB(username=name, email=f"{name}@example.test", password_hash="unused")
    db.add(user)
    await db.flush()
    for wid in world_ids:
        db.add(PlayerDB(user_id=user.id, world_id=wid, player_type="promoter"))
    await db.commit()
    return user.id


async def test_only_a_player_in_both_worlds_can_compare_them(db, timelines):
    both = await _user(db, "both", timelines["original"], timelines["alternate"])
    one = await _user(db, "one", timelines["original"])
    path = f"/game/worlds/{timelines['original']}/compare/{timelines['alternate']}"

    with _client(db, one) as client:
        assert client.get(path).status_code == 404
        reverse = f"/game/worlds/{timelines['alternate']}/compare/{timelines['original']}"
        assert client.get(reverse).status_code == 404
    with _client(db, both) as client:
        response = client.get(path)
        assert response.status_code == 200, response.text
        assert response.json()["recap"].startswith("How the timelines split: Original and Alternate")
        same = client.get(f"/game/worlds/{timelines['original']}/compare/{timelines['original']}")
        assert same.status_code == 400


async def test_the_timeline_list_puts_related_worlds_first(db, timelines):
    stranger = await create_world(db, "Somewhere else", world_config={"seed": 9})
    user = await _user(db, "lister", timelines["original"], timelines["replay"], stranger.id)

    rows = await related_timelines(db, user, timelines["original"])
    assert [r["name"] for r in rows] == ["Replay", "Somewhere else"]
    assert rows[0]["related"] and rows[0]["split_date"] == timelines["split"]
    assert not rows[1]["related"] and rows[1]["split_date"] is None
    with _client(db, user) as client:
        response = client.get(f"/game/worlds/{timelines['replay']}/timelines")
        assert response.status_code == 200
        assert [r["name"] for r in response.json()] == ["Original", "Somewhere else"]
    with _client(db, await _user(db, "outsider", stranger.id)) as client:
        assert client.get(f"/game/worlds/{timelines['original']}/timelines").status_code == 404
