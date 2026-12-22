"""Stakes matches: loser leaves town, career against career, hair against hair."""

from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from core_engine import match_aftermath
from game_service import injuries, show_page_service, stakes_service
from game_service.wrestler_lifecycle_service import recover_injury
from models.db_models import Base
from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB, GameNarrativeLogDB, GameWrestlerDB,
    MatchDB, MatchParticipantDB, PlayerDB, ShowDB, ShowSegmentDB, UserDB, WorldDB, WrestlerStatsDB,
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


async def _seed(db, n=2):
    db.add(WorldDB(id="w", name="W", current_game_date=TODAY))
    db.add(GameFederationDB(id="f", world_id="w", name="Fed"))
    names = ["ace", "brute", "cole"]
    for wid in names:
        db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title(), popularity=50, morale=70, condition=80))
        db.add(ContractDB(world_id="w", federation_id="f", wrestler_id=wid, start_date="2026-01-01"))
    show = ShowDB(id="s", world_id="w", federation_id="f", name="Brawl", game_date=TODAY)
    match = MatchDB(id="m", world_id="w", match_type="singles")
    db.add_all([show, match])
    await db.flush()
    db.add(ShowSegmentDB(show_id="s", match_id="m", position=1, segment_type="match"))
    for i, wid in enumerate(names[:n]):
        db.add(MatchParticipantDB(match_id="m", wrestler_id=wid, role="competitor", team=i))
    await db.flush()
    return match


async def _finish(db, match, winner="ace"):
    match.is_completed = True
    match.winner_id = winner
    for p in (await db.scalars(select(MatchParticipantDB).filter_by(match_id=match.id))).all():
        p.is_winner = p.wrestler_id == winner
    await db.flush()
    await match_aftermath.process_match_aftermath(db, match, TODAY)


@pytest.mark.asyncio
async def test_stakes_name_the_stipulation_and_live_on_the_match(db):
    match = await _seed(db)
    await stakes_service.attach(db, match, "hair")
    assert match.stipulation == "Hair vs Hair"
    assert stakes_service.stakes_of(match) == {"kind": "hair", "label": "Hair vs Hair"}


@pytest.mark.asyncio
async def test_a_booked_stipulation_is_kept(db):
    match = await _seed(db)
    match.stipulation = "Steel Cage"
    await stakes_service.attach(db, match, "career")
    assert match.stipulation == "Steel Cage"


@pytest.mark.asyncio
@pytest.mark.parametrize("problem,setup", [
    ("one-on-one", lambda db, m: db.add(MatchParticipantDB(match_id="m", wrestler_id="cole", role="competitor"))),
    ("already happened", lambda db, m: setattr(m, "is_completed", True)),
    ("Stakes can be", None),
])
async def test_stakes_need_a_one_on_one_match_that_hasnt_happened(db, problem, setup):
    match = await _seed(db)
    if setup:
        setup(db, match)
        await db.flush()
    with pytest.raises(stakes_service.StakesError, match=problem):
        await stakes_service.attach(db, match, "career" if setup else "mask")


@pytest.mark.asyncio
async def test_a_match_carries_one_set_of_stakes(db):
    match = await _seed(db)
    await stakes_service.attach(db, match, "hair")
    with pytest.raises(stakes_service.StakesError, match="already has stakes"):
        await stakes_service.attach(db, match, "career")


@pytest.mark.asyncio
async def test_a_players_wrestler_can_only_put_their_hair_on_the_line(db):
    match = await _seed(db)
    db.add(UserDB(id="u", username="u", email="u@example.test", password_hash="x"))
    db.add(PlayerDB(user_id="u", world_id="w", player_type="wrestler", wrestler_id="brute"))
    await db.flush()
    for kind in ("career", "loser_leaves_town"):
        with pytest.raises(stakes_service.StakesError, match="player's wrestler"):
            await stakes_service.attach(db, match, kind)
    assert await stakes_service.attach(db, match, "hair")


@pytest.mark.asyncio
async def test_loser_leaves_town_for_thirty_days_and_drops_their_title(db):
    match = await _seed(db)
    db.add(ChampionshipDB(id="t", world_id="w", federation_id="f", name="TV Title", current_holder_id="brute",
                          current_reign_start="2026-03-01"))
    db.add(ChampionshipHistoryDB(championship_id="t", wrestler_id="brute", reign_start="2026-03-01"))
    await stakes_service.attach(db, match, "loser_leaves_town")
    await _finish(db, match)
    brute = await db.get(GameWrestlerDB, "brute")
    assert brute.is_injured and brute.injury_return_date == "2026-07-01"
    assert brute.injury["plan"] == "left_town" and injuries.describe(brute.injury) == "out of town"
    assert (await db.get(ChampionshipDB, "t")).current_holder_id is None
    result = stakes_service.stakes_of(match)["result"]
    assert "leave town until 2026-07-01" in result and "Vacated: TV Title" in result
    log = (await db.scalars(select(GameNarrativeLogDB).filter_by(event_type="stakes_match"))).one()
    assert log.description == result
    with pytest.raises(ValueError, match="out of town"):
        injuries.rush_back(db, await db.get(WorldDB, "w"), brute, lambda *a: None)


@pytest.mark.asyncio
async def test_back_in_town_comes_with_a_pop_and_full_condition(db):
    match = await _seed(db)
    await stakes_service.attach(db, match, "loser_leaves_town")
    await _finish(db, match)
    brute = await db.get(GameWrestlerDB, "brute")
    before = brute.popularity
    assert recover_injury(brute, "2026-07-01")
    assert not brute.is_injured and brute.injury is None
    assert brute.popularity == before + stakes_service.RETURN_POP and brute.condition == 100


@pytest.mark.asyncio
async def test_career_against_career_retires_the_loser(db):
    match = await _seed(db)
    await stakes_service.attach(db, match, "career")
    await _finish(db, match, winner="brute")
    ace = await db.get(GameWrestlerDB, "ace")
    assert ace.is_active is False and ace.retirement_date == TODAY and ace.career_phase == "retired"
    contract = (await db.scalars(select(ContractDB).filter_by(wrestler_id="ace"))).one()
    assert contract.status == "terminated"
    assert "ended Ace's career" in stakes_service.stakes_of(match)["result"]


@pytest.mark.asyncio
async def test_hair_against_hair_costs_the_loser_and_lifts_the_winner(db):
    match = await _seed(db)
    await stakes_service.attach(db, match, "hair")
    ace, brute = await db.get(GameWrestlerDB, "ace"), await db.get(GameWrestlerDB, "brute")
    pop_a, pop_b, morale_b = ace.popularity, brute.popularity, brute.morale
    await _finish(db, match)
    assert brute.is_active and not brute.is_injured
    # The ordinary win/loss swing still happens; the stakes add to it.
    assert stakes_service.stakes_of(match)["loser_id"] == "brute"
    assert brute.morale <= morale_b + stakes_service.HAIR_LOSER_MORALE + 10
    assert ace.popularity > pop_a and brute.popularity < pop_b
    assert "shaved bald" in stakes_service.stakes_of(match)["result"]


@pytest.mark.asyncio
async def test_stakes_settle_once_and_a_draw_settles_nothing(db):
    match = await _seed(db)
    await stakes_service.attach(db, match, "hair")
    match.is_completed = True
    await match_aftermath.process_match_aftermath(db, match, TODAY)  # no winner: a draw
    assert "result" not in stakes_service.stakes_of(match)
    await _finish(db, match)
    first = stakes_service.stakes_of(match)["result"]
    pop = (await db.get(GameWrestlerDB, "brute")).popularity
    p = (await db.scalars(select(MatchParticipantDB).filter_by(match_id="m"))).all()
    assert await stakes_service.settle(db, match, [x for x in p if x.is_winner], [x for x in p if not x.is_winner],
                                       TODAY) is None
    assert (
        stakes_service.stakes_of(match)["result"] == first
        and (await db.get(GameWrestlerDB, "brute")).popularity == pop
    )


@pytest.mark.asyncio
async def test_the_show_page_shows_the_stakes_and_what_they_did(db):
    match = await _seed(db)
    await stakes_service.attach(db, match, "loser_leaves_town")
    page = await show_page_service.show_page(db, await db.get(ShowDB, "s"))
    row = next(r for r in page["segments"] if r["type"] == "match")
    assert row["stakes"] == "Loser Leaves Town" and "stakes_result" not in row
    await _finish(db, match)
    (await db.get(ShowDB, "s")).is_completed = True
    await db.flush()
    page = await show_page_service.show_page(db, await db.get(ShowDB, "s"))
    row = next(r for r in page["segments"] if r["type"] == "match")
    assert "leave town" in row["stakes_result"]


# -- booking route ----------------------------------------------------------

@pytest_asyncio.fixture
async def client(tmp_path, monkeypatch):
    db_path = tmp_path / "stakes.db"
    async_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=NullPool,
    )
    sessions = async_sessionmaker(async_engine, expire_on_commit=False)
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with sessions.begin() as s:
        world = WorldDB(name="Stakes", current_game_date="2026-01-04")
        user = UserDB(username="promoter", email="p@example.test", password_hash="x")
        s.add_all([world, user])
        await s.flush()
        fed = GameFederationDB(world_id=world.id, name="Fed")
        wrestlers = [GameWrestlerDB(world_id=world.id, name=f"W{i}") for i in range(3)]
        s.add_all([fed, *wrestlers])
        await s.flush()
        s.add_all(WrestlerStatsDB(wrestler_id=w.id) for w in wrestlers)
        # Booked wrestlers work for the promotion, as a real card needs.
        s.add_all(ContractDB(world_id=world.id, federation_id=fed.id, wrestler_id=w.id, start_date="2026-01-01")
                  for w in wrestlers)
        show = ShowDB(world_id=world.id, federation_id=fed.id, name="Show", game_date="2026-01-05")
        s.add_all([show, PlayerDB(user_id=user.id, world_id=world.id, player_type="promoter", federation_id=fed.id)])
        await s.flush()
        ids = SimpleNamespace(show=show.id, wrestlers=[w.id for w in wrestlers])
        token = create_access_token({"sub": user.id})

    async def override_db():
        async with sessions() as s:
            yield s

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    c = TestClient(app, base_url="http://localhost", headers={"Authorization": f"Bearer {token}"},
                   raise_server_exceptions=False)
    try:
        yield c, sessions, ids
    finally:
        c.close()
        await async_engine.dispose()


@pytest.mark.asyncio
async def test_booking_a_match_with_stakes(client):
    c, sessions, ids = client
    r = c.post(f"/game/shows/{ids.show}/matches",
               json={"participant_ids": ids.wrestlers[:2], "stakes": "loser_leaves_town"})
    assert r.status_code == 201, r.text
    async with sessions() as s:
        match = await s.get(MatchDB, r.json()["match_id"])
        assert match.notes["stakes"]["kind"] == "loser_leaves_town" and match.stipulation == "Loser Leaves Town"


@pytest.mark.asyncio
async def test_bad_stakes_book_nothing(client):
    c, sessions, ids = client
    r = c.post(f"/game/shows/{ids.show}/matches",
               json={"participant_ids": ids.wrestlers, "match_type": "triple_threat", "stakes": "career"})
    assert r.status_code == 400 and "one-on-one" in r.text
    assert c.post(f"/game/shows/{ids.show}/matches",
                  json={"participant_ids": ids.wrestlers[:2], "stakes": "mask"}).status_code == 422
    async with sessions() as s:
        assert await s.scalar(select(func.count()).select_from(MatchDB)) == 0
