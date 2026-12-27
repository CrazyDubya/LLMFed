"""Stakes matches: loser leaves town, career against career, hair against hair."""

from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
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


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _seed(db, n=2):
    db.add(WorldDB(id="w", name="W", current_game_date=TODAY))
    db.add(GameFederationDB(id="f", world_id="w", name="Fed"))
    names = ["ace", "brute", "cole"]
    for wid in names:
        db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title(), popularity=50, morale=70, condition=80))
        db.add(ContractDB(world_id="w", federation_id="f", wrestler_id=wid, start_date="2026-01-01"))
    show = ShowDB(id="s", world_id="w", federation_id="f", name="Brawl", game_date=TODAY)
    match = MatchDB(id="m", world_id="w", match_type="singles")
    db.add_all([show, match])
    db.flush()
    db.add(ShowSegmentDB(show_id="s", match_id="m", position=1, segment_type="match"))
    for i, wid in enumerate(names[:n]):
        db.add(MatchParticipantDB(match_id="m", wrestler_id=wid, role="competitor", team=i))
    db.flush()
    return match


def _finish(db, match, winner="ace"):
    match.is_completed = True
    match.winner_id = winner
    for p in db.query(MatchParticipantDB).filter_by(match_id=match.id):
        p.is_winner = p.wrestler_id == winner
    db.flush()
    match_aftermath.process_match_aftermath(db, match, TODAY)


def test_stakes_name_the_stipulation_and_live_on_the_match(db):
    match = _seed(db)
    stakes_service.attach(db, match, "hair")
    assert match.stipulation == "Hair vs Hair"
    assert stakes_service.stakes_of(match) == {"kind": "hair", "label": "Hair vs Hair"}


def test_a_booked_stipulation_is_kept(db):
    match = _seed(db)
    match.stipulation = "Steel Cage"
    stakes_service.attach(db, match, "career")
    assert match.stipulation == "Steel Cage"


@pytest.mark.parametrize("problem,setup", [
    ("one-on-one", lambda db, m: db.add(MatchParticipantDB(match_id="m", wrestler_id="cole", role="competitor"))),
    ("already happened", lambda db, m: setattr(m, "is_completed", True)),
    ("Stakes can be", None),
])
def test_stakes_need_a_one_on_one_match_that_hasnt_happened(db, problem, setup):
    match = _seed(db)
    if setup:
        setup(db, match)
        db.flush()
    with pytest.raises(stakes_service.StakesError, match=problem):
        stakes_service.attach(db, match, "career" if setup else "mask")


def test_a_match_carries_one_set_of_stakes(db):
    match = _seed(db)
    stakes_service.attach(db, match, "hair")
    with pytest.raises(stakes_service.StakesError, match="already has stakes"):
        stakes_service.attach(db, match, "career")


def test_a_players_wrestler_can_only_put_their_hair_on_the_line(db):
    match = _seed(db)
    db.add(UserDB(id="u", username="u", email="u@example.test", password_hash="x"))
    db.add(PlayerDB(user_id="u", world_id="w", player_type="wrestler", wrestler_id="brute"))
    db.flush()
    for kind in ("career", "loser_leaves_town"):
        with pytest.raises(stakes_service.StakesError, match="player's wrestler"):
            stakes_service.attach(db, match, kind)
    assert stakes_service.attach(db, match, "hair")


def test_loser_leaves_town_for_thirty_days_and_drops_their_title(db):
    match = _seed(db)
    db.add(ChampionshipDB(id="t", world_id="w", federation_id="f", name="TV Title", current_holder_id="brute",
                          current_reign_start="2026-03-01"))
    db.add(ChampionshipHistoryDB(championship_id="t", wrestler_id="brute", reign_start="2026-03-01"))
    stakes_service.attach(db, match, "loser_leaves_town")
    _finish(db, match)
    brute = db.get(GameWrestlerDB, "brute")
    assert brute.is_injured and brute.injury_return_date == "2026-07-01"
    assert brute.injury["plan"] == "left_town" and injuries.describe(brute.injury) == "out of town"
    assert db.get(ChampionshipDB, "t").current_holder_id is None
    result = stakes_service.stakes_of(match)["result"]
    assert "leave town until 2026-07-01" in result and "Vacated: TV Title" in result
    log = db.query(GameNarrativeLogDB).filter_by(event_type="stakes_match").one()
    assert log.description == result
    with pytest.raises(ValueError, match="out of town"):
        injuries.rush_back(db, db.get(WorldDB, "w"), brute, lambda *a: None)


def test_leaving_town_only_vacates_the_hosting_promotions_titles(db):
    match = _seed(db)
    db.add(GameFederationDB(id="g", world_id="w", name="Other Fed"))
    db.add_all([
        ChampionshipDB(id="t", world_id="w", federation_id="f", name="TV Title", current_holder_id="brute",
                       current_reign_start="2026-03-01"),
        ChampionshipDB(id="u", world_id="w", federation_id="g", name="Other Belt", current_holder_id="brute",
                       current_reign_start="2026-03-01"),
    ])
    db.add_all([ChampionshipHistoryDB(championship_id="t", wrestler_id="brute", reign_start="2026-03-01"),
                ChampionshipHistoryDB(championship_id="u", wrestler_id="brute", reign_start="2026-03-01")])
    stakes_service.attach(db, match, "loser_leaves_town")
    _finish(db, match)
    assert db.get(ChampionshipDB, "t").current_holder_id is None
    assert db.get(ChampionshipDB, "u").current_holder_id == "brute"
    assert db.query(ChampionshipHistoryDB).filter_by(championship_id="u", reign_end=None).count() == 1
    assert "Other Belt" not in stakes_service.stakes_of(match)["result"]


def test_back_in_town_comes_with_a_pop_and_full_condition(db):
    match = _seed(db)
    stakes_service.attach(db, match, "loser_leaves_town")
    _finish(db, match)
    brute = db.get(GameWrestlerDB, "brute")
    before = brute.popularity
    assert recover_injury(brute, "2026-07-01")
    assert not brute.is_injured and brute.injury is None
    assert brute.popularity == before + stakes_service.RETURN_POP and brute.condition == 100


def test_career_against_career_retires_the_loser(db):
    match = _seed(db)
    stakes_service.attach(db, match, "career")
    _finish(db, match, winner="brute")
    ace = db.get(GameWrestlerDB, "ace")
    assert ace.is_active is False and ace.retirement_date == TODAY and ace.career_phase == "retired"
    contract = db.query(ContractDB).filter_by(wrestler_id="ace").one()
    assert contract.status == "terminated"
    assert "ended Ace's career" in stakes_service.stakes_of(match)["result"]


def test_hair_against_hair_costs_the_loser_and_lifts_the_winner(db):
    match = _seed(db)
    stakes_service.attach(db, match, "hair")
    ace, brute = db.get(GameWrestlerDB, "ace"), db.get(GameWrestlerDB, "brute")
    pop_a, pop_b, morale_b = ace.popularity, brute.popularity, brute.morale
    _finish(db, match)
    assert brute.is_active and not brute.is_injured
    # The ordinary win/loss swing still happens; the stakes add to it.
    assert stakes_service.stakes_of(match)["loser_id"] == "brute"
    assert brute.morale <= morale_b + stakes_service.HAIR_LOSER_MORALE + 10
    assert ace.popularity > pop_a and brute.popularity < pop_b
    assert "shaved bald" in stakes_service.stakes_of(match)["result"]


def test_stakes_settle_once_and_a_draw_settles_nothing(db):
    match = _seed(db)
    stakes_service.attach(db, match, "hair")
    match.is_completed = True
    match_aftermath.process_match_aftermath(db, match, TODAY)  # no winner: a draw
    assert "result" not in stakes_service.stakes_of(match)
    _finish(db, match)
    first = stakes_service.stakes_of(match)["result"]
    pop = db.get(GameWrestlerDB, "brute").popularity
    p = db.query(MatchParticipantDB).filter_by(match_id="m")
    assert stakes_service.settle(db, match, [x for x in p if x.is_winner], [x for x in p if not x.is_winner],
                                 TODAY) is None
    assert stakes_service.stakes_of(match)["result"] == first and db.get(GameWrestlerDB, "brute").popularity == pop


def test_the_show_page_shows_the_stakes_and_what_they_did(db):
    match = _seed(db)
    stakes_service.attach(db, match, "loser_leaves_town")
    page = show_page_service.show_page(db, db.get(ShowDB, "s"))
    row = next(r for r in page["segments"] if r["type"] == "match")
    assert row["stakes"] == "Loser Leaves Town" and "stakes_result" not in row
    _finish(db, match)
    db.get(ShowDB, "s").is_completed = True
    db.flush()
    row = next(r for r in show_page_service.show_page(db, db.get(ShowDB, "s"))["segments"] if r["type"] == "match")
    assert "leave town" in row["stakes_result"]


# -- booking route ----------------------------------------------------------

@pytest_asyncio.fixture
async def client(tmp_path, monkeypatch):
    db_path = tmp_path / "stakes.db"
    engine = create_engine(f"sqlite:///{db_path}")
    async_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions.begin() as s:
        world = WorldDB(name="Stakes", current_game_date="2026-01-04")
        user = UserDB(username="promoter", email="p@example.test", password_hash="x")
        s.add_all([world, user])
        s.flush()
        fed = GameFederationDB(world_id=world.id, name="Fed")
        wrestlers = [GameWrestlerDB(world_id=world.id, name=f"W{i}") for i in range(3)]
        s.add_all([fed, *wrestlers])
        s.flush()
        s.add_all(WrestlerStatsDB(wrestler_id=w.id) for w in wrestlers)
        # Booked wrestlers work for the promotion, as a real card needs.
        s.add_all(ContractDB(world_id=world.id, federation_id=fed.id, wrestler_id=w.id, start_date="2026-01-01")
                  for w in wrestlers)
        show = ShowDB(world_id=world.id, federation_id=fed.id, name="Show", game_date="2026-01-05")
        s.add_all([show, PlayerDB(user_id=user.id, world_id=world.id, player_type="promoter", federation_id=fed.id)])
        s.flush()
        ids = SimpleNamespace(show=show.id, wrestlers=[w.id for w in wrestlers])
        token = create_access_token({"sub": user.id})

    def override_db_sync():
        with sessions() as s:
            yield s

    async def override_db():
        async with async_sessionmaker(bind=async_engine)() as s:
            yield s

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    c = TestClient(app, base_url="http://localhost", headers={"Authorization": f"Bearer {token}"},
                   raise_server_exceptions=False)
    try:
        yield c, sessions, ids
    finally:
        c.close()
        await async_engine.dispose()
        engine.dispose()


def test_booking_a_match_with_stakes(client):
    c, sessions, ids = client
    r = c.post(f"/game/shows/{ids.show}/matches",
               json={"participant_ids": ids.wrestlers[:2], "stakes": "loser_leaves_town"})
    assert r.status_code == 201, r.text
    with sessions() as s:
        match = s.get(MatchDB, r.json()["match_id"])
        assert match.notes["stakes"]["kind"] == "loser_leaves_town" and match.stipulation == "Loser Leaves Town"


def test_bad_stakes_book_nothing(client):
    c, sessions, ids = client
    r = c.post(f"/game/shows/{ids.show}/matches",
               json={"participant_ids": ids.wrestlers, "match_type": "triple_threat", "stakes": "career"})
    assert r.status_code == 400 and "one-on-one" in r.text
    assert c.post(f"/game/shows/{ids.show}/matches",
                  json={"participant_ids": ids.wrestlers[:2], "stakes": "mask"}).status_code == 422
    with sessions() as s:
        assert s.query(MatchDB).count() == 0
