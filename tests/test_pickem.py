from tests.conftest import make_test_async_engine
from sqlalchemy.pool import NullPool
"""Pick'em: calling match winners on upcoming shows, scoring them once the show runs, and the leaderboard."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import intent_service, pickem_service as pickem, show_service
from game_service.show_simulation_service import simulate_show
from game_service.world_service import create_world
from models.game_models import (
    Base, GameFederationDB, MatchDB, MatchParticipantDB, PickemPickDB, PlayerDB, ShowDB, UserDB,
    WorldSpectatorDB,
)


def _quiet(*_args, **_kwargs):
    return None


async def _seed(db):
    world = await create_world(db, "Picks", world_config={"seed": 11, "intergender": True})
    await db.flush()
    feds = list((await db.scalars(select(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id))).all())
    home = await anext(f for f in feds if len(await intent_service.roster(db, world.id, f.id)) >= 6)
    away = next(f for f in feds if f.id != home.id)
    for uid in ("u-booker", "u-rival", "u-fan", "u-out", "u-other"):
        db.add(UserDB(id=uid, username=uid, display_name=uid.removeprefix("u-").title(),
                      email=f"{uid}@example.test", password_hash="x"))
    await db.flush()
    db.add(PlayerDB(user_id="u-booker", world_id=world.id, player_type="promoter", federation_id=home.id))
    db.add(PlayerDB(user_id="u-rival", world_id=world.id, player_type="promoter", federation_id=away.id))
    db.add(PlayerDB(user_id="u-other", world_id=world.id, player_type="promoter", federation_id=feds[-1].id))
    db.add(WorldSpectatorDB(world_id=world.id, user_id="u-fan"))
    await db.flush()
    roster = await intent_service.roster(db, world.id, home.id)
    return world, home, roster


async def _show(db, world, fed, roster, *, matches=1, tag=False, name="Weekly TV"):
    show = await show_service.create_show(db, world.id, fed.id, name, game_date=world.current_game_date)
    segs = []
    for i in range(matches):
        if tag:
            ids = [w.id for w in roster[:4]]
            segs.append(await show_service.book_match(db, show.id, world.id, ids, match_type="tag_team",
                                                planned_winner_id=ids[0]))
        else:
            pair = roster[2 * i:2 * i + 2]
            segs.append(await show_service.book_match(db, show.id, world.id, [w.id for w in pair],
                                                planned_winner_id=pair[0].id))
    await db.flush()
    return show, [await db.get(MatchDB, s.match_id) for s in segs]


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
async def world(db):
    return await _seed(db)


async def test_pick_and_change_before_the_show(db, world):
    w, fed, roster = world
    show, (match,) = await _show(db, w, fed, roster)
    a, b = roster[0], roster[1]
    pick = await pickem.make_pick(db, w.id, "u-rival", show.id, match.id, a.id)
    assert pick.result is None
    await pickem.make_pick(db, w.id, "u-rival", show.id, match.id, b.id)
    picks = list((await db.scalars(select(PickemPickDB).filter_by(user_id="u-rival"))).all())
    assert len(picks) == 1 and picks[0].wrestler_id == b.id


async def test_card_hides_the_planned_finish_and_others_calls(db, world):
    w, fed, roster = world
    show, (match,) = await _show(db, w, fed, roster)
    assert match.winner_id  # the booker's planned finish is stored on the match
    await pickem.make_pick(db, w.id, "u-rival", show.id, match.id, roster[0].id)
    fan_card = await pickem.card(db, w.id, show.id, "u-fan")
    row = fan_card["matches"][0]
    assert row["open"] is True and row["your_pick"] is None
    flat = [x for side in row["sides"] for x in side]
    assert all(x["won"] is None and x["picks"] is None for x in flat)
    assert "winner_id" not in str(fan_card)
    rival_row = (await pickem.card(db, w.id, show.id, "u-rival"))["matches"][0]
    assert sum(x["picks"] for side in rival_row["sides"] for x in side) == 1


async def test_booker_cannot_pick_their_own_show(db, world):
    w, fed, roster = world
    show, (match,) = await _show(db, w, fed, roster)
    with pytest.raises(pickem.PickemError, match="You book this show"):
        await pickem.make_pick(db, w.id, "u-booker", show.id, match.id, roster[0].id)
    assert (await pickem.card(db, w.id, show.id, "u-booker"))["you_book_it"] is True


async def test_pick_must_be_someone_in_the_match(db, world):
    w, fed, roster = world
    show, (match,) = await _show(db, w, fed, roster)
    with pytest.raises(pickem.PickemError, match="isn't in this match"):
        await pickem.make_pick(db, w.id, "u-rival", show.id, match.id, roster[5].id)
    with pytest.raises(pickem.PickemError, match="not found"):
        await pickem.make_pick(db, w.id, "u-rival", "nope", match.id, roster[0].id)


async def test_underdog_is_marked_by_popularity(db, world):
    w, fed, roster = world
    show, (match,) = await _show(db, w, fed, roster)
    roster[0].popularity, roster[1].popularity = 80, 40
    await db.flush()
    assert (await pickem.make_pick(db, w.id, "u-rival", show.id, match.id, roster[1].id)).underdog is True
    assert (await pickem.make_pick(db, w.id, "u-fan", show.id, match.id, roster[0].id)).underdog is False


async def test_tag_match_has_two_sides(db, world):
    w, fed, roster = world
    show, (match,) = await _show(db, w, fed, roster, tag=True)
    row = (await pickem.card(db, w.id, show.id, "u-rival"))["matches"][0]
    assert [len(side) for side in row["sides"]] == [2, 2]


async def test_show_scores_picks_when_it_runs(db, world):
    w, fed, roster = world
    show, (match,) = await _show(db, w, fed, roster)
    a, b = roster[0], roster[1]
    a.popularity, b.popularity = 30, 70
    await db.flush()
    await pickem.make_pick(db, w.id, "u-rival", show.id, match.id, a.id)
    await pickem.make_pick(db, w.id, "u-fan", show.id, match.id, b.id)
    await simulate_show(db, show, w, _quiet)
    await db.flush()
    winners = {p.wrestler_id for p in match.participants if p.is_winner}
    assert winners
    rival = (await db.scalars(select(PickemPickDB).filter_by(user_id="u-rival"))).one()
    fan = (await db.scalars(select(PickemPickDB).filter_by(user_id="u-fan"))).one()
    if a.id in winners:
        assert (rival.result, rival.points, fan.result, fan.points) == ("right", 2, "wrong", 0)
    else:
        assert (rival.result, rival.points, fan.result, fan.points) == ("wrong", 0, "right", 1)
    with pytest.raises(pickem.PickemError, match="closed"):
        await pickem.make_pick(db, w.id, "u-other", show.id, match.id, a.id)
    row = (await pickem.card(db, w.id, show.id, "u-fan"))["matches"][0]
    assert {x["wrestler_id"] for side in row["sides"] for x in side if x["won"]} == winners


async def test_called_off_show_voids_picks(db, world):
    w, fed, roster = world
    show, (match,) = await _show(db, w, fed, roster)
    await pickem.make_pick(db, w.id, "u-rival", show.id, match.id, roster[0].id)
    show.is_canceled = True
    await db.flush()
    board = await pickem.leaderboard(db, w.id, "u-rival")
    assert board["players"] == 0 and board["you"] is None
    assert (await db.scalars(select(PickemPickDB))).one().result == "void"


async def test_settle_is_idempotent_and_skips_open_shows(db, world):
    w, fed, roster = world
    show, (match,) = await _show(db, w, fed, roster)
    await pickem.make_pick(db, w.id, "u-rival", show.id, match.id, roster[0].id)
    assert await pickem.settle_show(db, show) == 0
    await simulate_show(db, show, w, _quiet)
    await db.flush()
    assert await pickem.settle_show(db, show) == 0  # already scored when the show ran


async def test_leaderboard_orders_by_points_then_right_calls(db, world):
    w, fed, roster = world
    show, matches = await _show(db, w, fed, roster, matches=3)
    for m in matches:
        await db.refresh(m, ["participants"])
        winner = m.winner_id
        loser = next(p.wrestler_id for p in m.participants if p.wrestler_id != winner)
        await pickem.make_pick(db, w.id, "u-rival", show.id, m.id, winner)
        await pickem.make_pick(db, w.id, "u-fan", show.id, m.id, loser)
    show.is_completed = True
    for m in matches:
        m.is_completed = True
        for p in m.participants:
            p.is_winner = p.wrestler_id == m.winner_id
    await db.flush()
    board = await pickem.leaderboard(db, w.id, "u-fan")
    names = [r["name"] for r in board["leaders"]]
    assert names == ["Rival", "Fan"]
    assert board["leaders"][0]["right"] == 3 and board["leaders"][0]["accuracy"] == 1.0
    assert board["you"]["rank"] == 2 and board["you"]["is_you"] is True


async def test_clear_pick_and_upcoming(db, world):
    w, fed, roster = world
    show, matches = await _show(db, w, fed, roster, matches=2)
    await pickem.make_pick(db, w.id, "u-rival", show.id, matches[0].id, roster[0].id)
    up = await pickem.upcoming(db, w.id, "u-rival")
    entry = next(u for u in up if u["show_id"] == show.id)
    assert entry["matches"] == 2 and entry["picked"] == 1 and entry["you_book_it"] is False
    assert await pickem.clear_pick(db, w.id, "u-rival", show.id, matches[0].id) is True
    assert await pickem.clear_pick(db, w.id, "u-rival", show.id, matches[0].id) is False


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "pickem.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        w, fed, roster = await _seed(db)
        show, (match,) = await _show(db, w, fed, roster)
        ids = {"world": w.id, "show": show.id, "match": match.id, "a": roster[0].id, "b": roster[1].id}
        await db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"}
              for n in ("booker", "rival", "fan", "out")}

    async def override_db_sync():
        async with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine, expire_on_commit=False)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, ids, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


async def test_routes_round_trip(api):
    client, tokens, ids, sessions = api
    base = f"/game/worlds/{ids['world']}/pickem"
    path = f"{base}/shows/{ids['show']}/matches/{ids['match']}"

    home = client.get(base, headers=tokens["fan"])
    assert home.status_code == 200, home.text
    assert any(u["show_id"] == ids["show"] for u in home.json()["upcoming"])

    r = client.put(path, headers=tokens["fan"], json={"wrestler_id": ids["a"]})
    assert r.status_code == 200, r.text
    assert r.json()["matches"][0]["your_pick"]["wrestler_id"] == ids["a"]
    r = client.put(path, headers=tokens["rival"], json={"wrestler_id": ids["b"]})
    assert r.status_code == 200

    assert client.put(path, headers=tokens["booker"], json={"wrestler_id": ids["a"]}).status_code == 409
    assert client.put(path, headers=tokens["out"], json={"wrestler_id": ids["a"]}).status_code == 404
    assert client.get(base, headers=tokens["out"]).status_code == 404
    assert client.get(f"{base}/shows/nope", headers=tokens["fan"]).status_code == 404

    assert client.delete(path, headers=tokens["fan"]).status_code == 204
    assert client.delete(path, headers=tokens["fan"]).status_code == 204

    async with sessions() as db:
        show = await db.get(ShowDB, ids["show"])
        await db.refresh(show, ["world"])
        await simulate_show(db, show, show.world, _quiet)
        await db.commit()
        decided = (await db.scalar(select(func.count()).select_from(MatchParticipantDB).filter_by(match_id=ids["match"], is_winner=True)) or 0) > 0
    board = client.get(base, headers=tokens["rival"]).json()
    if not decided:  # a draw or no contest voids every pick on the match
        assert board["players"] == 0
        return
    assert board["players"] == 1 and board["leaders"][0]["name"] == "Rival"
    assert board["leaders"][0]["right"] + board["leaders"][0]["wrong"] == 1

