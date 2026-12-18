from tests.conftest import make_test_async_engine
from sqlalchemy.pool import NullPool
"""Seasons: award nominees and votes, the year-end announcement, challenges and trophies."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import intent_service, season_service as season, show_service
from game_service.show_simulation_service import simulate_show
from game_service.world_service import create_world
from game_service.world_ticker import WorldTicker
from models.game_models import (
    Base, GameFederationDB, GameNarrativeLogDB, PlayerDB, SeasonAwardDB, SeasonChallengeDB,
    ShowDB, UserDB, WorldSpectatorDB,
)


def _quiet(*_args, **_kwargs):
    return None


async def _seed(db):
    world = await create_world(db, "Seasons", world_config={"seed": 21, "intergender": True})
    await db.flush()
    feds = list((await db.scalars(select(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id))).all())
    home = await anext(f for f in feds if len(await intent_service.roster(db, world.id, f.id)) >= 6)
    for uid in ("u-booker", "u-fan", "u-friend", "u-out"):
        db.add(UserDB(id=uid, username=uid, display_name=uid.removeprefix("u-").title(),
                      email=f"{uid}@example.test", password_hash="x"))
    await db.flush()
    db.add(PlayerDB(user_id="u-booker", world_id=world.id, player_type="promoter", federation_id=home.id))
    db.add(WorldSpectatorDB(world_id=world.id, user_id="u-fan"))
    db.add(WorldSpectatorDB(world_id=world.id, user_id="u-friend"))
    await db.flush()
    return world, home, await intent_service.roster(db, world.id, home.id)


async def _run_show(db, world, fed, roster, *, matches=3, name="Weekly TV"):
    show = await show_service.create_show(db, world.id, fed.id, name, game_date=world.current_game_date)
    for i in range(matches):
        pair = roster[2 * i:2 * i + 2]
        await show_service.book_match(db, show.id, world.id, [w.id for w in pair], planned_winner_id=pair[0].id)
    await db.flush()
    await simulate_show(db, show, world, _quiet)
    await db.flush()
    return show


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


async def test_nominees_come_from_the_years_work_and_naming_is_idempotent(db, world):
    w, fed, roster = world
    await _run_show(db, w, fed, roster)
    made = await season.nominate(db, w, w.current_game_date)
    cats = {a.category for a in made}
    assert {"wrestler", "match", "show", "promotion"} <= cats
    match_award = next(a for a in made if a.category == "match")
    assert 1 <= len(match_award.nominees) <= season.NOMINEES
    assert all(" vs " in n["label"] for n in match_award.nominees)
    assert await season.nominate(db, w, w.current_game_date) == []


async def test_writers_and_fans_decide_when_nobody_votes(db, world):
    w, fed, roster = world
    await _run_show(db, w, fed, roster)
    await season.nominate(db, w, w.current_game_date)
    done = await season.announce(db, w, w.current_game_date)
    assert done and all(a.status == "awarded" and a.winner_label for a in done)
    for a in done:
        assert all(row["people"] == 0 for row in a.tally.values())
    lines = season.award_lines(done)
    assert lines[0].startswith("Wrestler of the Year: ")


async def test_the_people_can_swing_an_award(db, world):
    w, fed, roster = world
    await _run_show(db, w, fed, roster)
    (award,) = [a for a in await season.nominate(db, w, w.current_game_date) if a.category == "match"]
    assert len(award.nominees) >= 2
    underdog = award.nominees[-1]["id"]
    for uid in ("u-booker", "u-fan", "u-friend"):
        await season.vote(db, w, uid, award.id, underdog)
    await season.vote(db, w, "u-fan", award.id, underdog)  # changing or repeating a vote doesn't count twice
    t = await season.tally(db, w, award)
    assert t[underdog]["votes"] == 3 and t[underdog]["people"] == 15
    await season.announce(db, w, w.current_game_date)
    assert award.winner_id == underdog
    with pytest.raises(season.SeasonError, match="closed"):
        await season.vote(db, w, "u-fan", award.id, underdog)


async def test_a_vote_must_name_a_nominee(db, world):
    w, fed, roster = world
    await _run_show(db, w, fed, roster)
    award = (await season.nominate(db, w, w.current_game_date))[0]
    with pytest.raises(season.SeasonError, match="Nominee not found"):
        await season.vote(db, w, "u-fan", award.id, "someone-else")
    with pytest.raises(season.SeasonError, match="Award not found"):
        await season.vote(db, w, "u-fan", "nope", "x")


async def test_challenges_count_from_the_day_they_are_picked(db, world):
    w, fed, roster = world
    old = await _run_show(db, w, fed, roster, name="Before")
    old.overall_rating = 4.5
    year = season.year_of(w.current_game_date)
    old.game_date = f"{year}-01-02"
    w.current_game_date = f"{year}-01-05"
    ch = await season.pick_challenge(db, w, fed.id, "four_star_show")
    assert await season.check_challenges(db, w, w.current_game_date) == []  # a great show before the pick doesn't count
    new = await _run_show(db, w, fed, roster, name="After")
    new.overall_rating = 4.2
    logged = []
    met = await season.check_challenges(db, w, w.current_game_date, lambda *a: logged.append(a))
    assert met == [ch] and ch.status == "completed" and ch.progress == 1
    assert logged and logged[0][0] == "season_trophy"


async def test_three_challenges_a_year_and_no_repeats(db, world):
    w, fed, _roster = world
    await season.pick_challenge(db, w, fed.id, "ten_shows")
    with pytest.raises(season.SeasonError, match="already"):
        await season.pick_challenge(db, w, fed.id, "ten_shows")
    await season.pick_challenge(db, w, fed.id, "sellout")
    await season.pick_challenge(db, w, fed.id, "grow_budget")
    with pytest.raises(season.SeasonError, match="3 challenges a year"):
        await season.pick_challenge(db, w, fed.id, "hot_feud")
    with pytest.raises(season.SeasonError, match="Challenge not found"):
        await season.pick_challenge(db, w, fed.id, "win_everything")


async def test_budget_growth_and_open_challenges_are_missed_on_dec_31(db, world):
    w, fed, _roster = world
    grow = await season.pick_challenge(db, w, fed.id, "grow_budget")
    shows = await season.pick_challenge(db, w, fed.id, "ten_shows")
    fed.budget = (fed.budget or 0) + 60000
    met = await season.check_challenges(db, w, w.current_game_date)
    assert met == [grow] and grow.progress >= 50000
    year = season.year_of(w.current_game_date)
    await season.check_challenges(db, w, f"{year}-12-31")
    assert shows.status == "missed"
    with pytest.raises(season.SeasonError, match="open challenge"):
        await season.drop_challenge(db, w, fed.id, shows.id)


async def test_view_shows_calendar_tally_only_after_and_trophies(db, world):
    w, fed, roster = world
    await _run_show(db, w, fed, roster)
    await season.nominate(db, w, w.current_game_date)
    v = await season.view(db, w, "u-fan", None)
    assert any(r["label"] == "Hall of Fame induction" for r in v["calendar"])
    assert v["awards"] and all(a["tally"] is None and a["voting_open"] for a in v["awards"])
    assert v["challenges"] is None
    await season.announce(db, w, w.current_game_date)
    await season.pick_challenge(db, w, fed.id, "grow_budget")
    fed.budget = (fed.budget or 0) + 99999
    await season.check_challenges(db, w, w.current_game_date)
    mine = await season.view(db, w, "u-booker", fed.id)
    assert all(a["tally"] for a in mine["awards"])
    assert any(t["title"] == "Grow the budget by $50,000" for t in mine["trophies"])
    assert mine["challenges"]["picks_left"] == 2
    assert mine["past_years"] and mine["past_years"][0]["winners"]


async def test_ticker_names_nominees_on_dec_1_and_announces_on_dec_31(db, world):
    w, fed, roster = world
    await _run_show(db, w, fed, roster)
    year = season.year_of(w.current_game_date)
    w.current_game_date = f"{year}-11-30"
    await db.commit()
    await WorldTicker(db, w.id).tick(1)
    assert (await db.scalar(select(func.count()).select_from(SeasonAwardDB).filter_by(world_id=w.id, year=year, status="nominated")) or 0) > 0
    assert (await db.scalar(select(func.count()).select_from(GameNarrativeLogDB).filter_by(world_id=w.id, event_type="award_nominees")) or 0) == 1
    w.current_game_date = f"{year}-12-30"
    await db.commit()
    result = await WorldTicker(db, w.id).tick(1)
    events = [e for day in result["day_results"] for e in day["events"]]
    assert any(e.startswith("AWARD: Wrestler of the Year: ") for e in events)
    assert any(e.startswith("AWARD: Match of the Year: ") for e in events)
    assert (await db.scalar(select(func.count()).select_from(SeasonAwardDB).filter_by(world_id=w.id, year=year, status="nominated")) or 0) == 0


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "seasons.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        w, fed, roster = await _seed(db)
        await _run_show(db, w, fed, roster)
        await season.nominate(db, w, w.current_game_date)
        ids = {"world": w.id, "fed": fed.id}
        await db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"}
              for n in ("booker", "fan", "out")}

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
    base = f"/game/worlds/{ids['world']}/season"

    r = client.get(base, headers=tokens["fan"])
    assert r.status_code == 200, r.text
    award = r.json()["awards"][0]
    assert client.get(base, headers=tokens["out"]).status_code == 404

    nominee = award["nominees"][0]["id"]
    r = client.put(f"{base}/awards/{award['award_id']}/vote", headers=tokens["fan"], json={"nominee_id": nominee})
    assert r.status_code == 200, r.text
    assert r.json()["awards"][0]["your_vote"] == nominee
    assert client.put(f"{base}/awards/{award['award_id']}/vote", headers=tokens["fan"],
                      json={"nominee_id": "nobody"}).status_code == 404
    assert client.put(f"{base}/awards/{award['award_id']}/vote", headers=tokens["out"],
                      json={"nominee_id": nominee}).status_code == 404

    assert client.post(f"{base}/challenges", headers=tokens["fan"], json={"key": "sellout"}).status_code == 403
    r = client.post(f"{base}/challenges", headers=tokens["booker"], json={"key": "sellout"})
    assert r.status_code == 200, r.text
    mine = r.json()["challenges"]["mine"]
    assert [c["key"] for c in mine] == ["sellout"]
    assert client.post(f"{base}/challenges", headers=tokens["booker"], json={"key": "sellout"}).status_code == 409
    assert client.delete(f"{base}/challenges/{mine[0]['challenge_id']}", headers=tokens["booker"]).status_code == 204
    async with sessions() as db:
        assert (await db.scalar(select(func.count()).select_from(SeasonChallengeDB)) or 0) == 0
        assert (await db.scalar(select(func.count()).select_from(ShowDB)) or 0) >= 1
