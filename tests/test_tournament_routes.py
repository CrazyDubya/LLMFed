from tests.conftest import make_test_async_engine
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from models.db_models import Base
from game_service.promoter_tournament_service import settle_bout
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, PlayerDB, ShowDB, WorldDB
from models.tournament_models import TournamentBoutBookingDB


BASE = "/game/worlds/world/federations/fed/tournaments"


@pytest.fixture
async def tournament_client(monkeypatch):
    engine = make_test_async_engine()
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions.begin() as db:
        db.add_all([
            WorldDB(id="world", name="World"), WorldDB(id="away", name="Away"),
            GameFederationDB(id="fed", world_id="world", name="Fed"),
            GameFederationDB(id="rival", world_id="world", name="Rival"),
            PlayerDB(user_id="owner", world_id="world", federation_id="fed", player_type="promoter"),
            PlayerDB(user_id="other", world_id="world", federation_id="rival", player_type="promoter"),
            GameWrestlerDB(id="a", world_id="world", name="A"),
            GameWrestlerDB(id="b", world_id="world", name="B"),
            GameWrestlerDB(id="away-wrestler", world_id="away", name="Away Wrestler"),
            ContractDB(world_id="world", federation_id="fed", wrestler_id="a", start_date="2026-01-01"),
            ContractDB(world_id="world", federation_id="fed", wrestler_id="b", start_date="2026-01-01"),
            ShowDB(id="home-show", world_id="world", federation_id="fed", name="Home", game_date="2026-01-02"),
            ShowDB(id="rival-show", world_id="world", federation_id="rival", name="Rival", game_date="2026-01-02"),
        ])
        for wrestler_id in "cdefg":
            db.add(GameWrestlerDB(id=wrestler_id, world_id="world", name=wrestler_id.upper()))
            db.add(ContractDB(world_id="world", federation_id="fed", wrestler_id=wrestler_id, start_date="2026-01-01"))

    async def override_db():
        async with sessions() as db:
            yield db

    user = TokenData(user_id="owner")
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: user)
    yield TestClient(app, base_url="http://localhost"), user, sessions
    await engine.dispose()


def test_tournament_routes_scope_seeding_reads_and_show_bookings(tournament_client):
    client, user, _ = tournament_client
    payload = {"name": "Cup", "format": "double_elimination", "wrestler_ids": ["a", "b"]}

    user.user_id = "other"
    assert client.post(BASE, json=payload).status_code == 403
    user.user_id = "owner"
    assert client.post(BASE, json={**payload, "wrestler_ids": ["a", "away-wrestler"]}).status_code == 400
    assert client.post(BASE, json={**payload, "wrestler_ids": ["a", "a"]}).status_code == 400
    created = client.post(BASE, json=payload)
    assert created.status_code == 201, created.text
    cup = created.json()
    detail = f"{BASE}/{cup['tournament_id']}"
    bout = next(b for b in cup["bouts"] if b["status"] == "ready")
    booking = f"{detail}/bouts/{bout['match_id']}/book"
    assert [p["wrestler_id"] for p in cup["participants"]] == ["a", "b"]

    user.user_id = "other"
    assert client.get(detail).json() == cup
    assert client.get(BASE).json()[0]["tournament_id"] == cup["tournament_id"]
    assert client.get(detail.replace("/world/", "/away/")).status_code == 404
    assert client.post(booking, json={"show_id": "home-show"}).status_code == 403
    user.user_id = "owner"
    assert client.post(booking, json={"show_id": "rival-show"}).status_code == 400
    booked = client.post(booking, json={"show_id": "home-show"})
    assert booked.status_code == 201, booked.text
    saved = next(b for b in booked.json()["bouts"] if b["match_id"] == bout["match_id"])
    assert saved["status"] == "booked" and saved["winner_id"] is None
    assert client.get("/game/shows/home-show/card").json()["segments"][0]["match_id"] == saved["match_result_id"]
    assert client.post(booking, json={"show_id": "home-show"}).status_code == 400


def test_removing_a_tournament_bout_reopens_it_for_booking(tournament_client):
    client, _, _ = tournament_client
    created = client.post(BASE, json={"name": "Cup", "format": "single_elimination", "wrestler_ids": ["a", "b"]})
    assert created.status_code == 201, created.text
    cup = created.json()
    detail = f"{BASE}/{cup['tournament_id']}"
    bout_id = cup["bouts"][0]["match_id"]
    booking = f"{detail}/bouts/{bout_id}/book"
    booked = client.post(booking, json={"show_id": "home-show"})
    assert booked.status_code == 201, booked.text
    segment = client.get("/game/shows/home-show/card").json()["segments"][0]

    removed = client.delete(f"/game/shows/home-show/segments/{segment['id']}")
    assert removed.status_code == 204, removed.text
    reopened = client.get(detail).json()["bouts"][0]
    assert reopened["status"] == "ready"
    assert "match_result_id" not in reopened

    rebooked = client.post(booking, json={"show_id": "home-show"})
    assert rebooked.status_code == 201, rebooked.text
    assert rebooked.json()["bouts"][0]["match_result_id"] != segment["match_id"]


def test_round_robin_schedules_one_bout_per_pair_and_caps_entrants(tournament_client):
    client, _, _ = tournament_client
    payload = {"name": "League", "format": "round_robin", "wrestler_ids": list("abcdefg")}
    rejected = client.post(BASE, json=payload)
    assert rejected.status_code == 400
    assert rejected.json()["message"] == "Round-robin tournaments are limited to 6 entrants"
    assert client.get(BASE).json() == []

    created = client.post(BASE, json={**payload, "wrestler_ids": list("abcdef")})
    assert created.status_code == 201, created.text
    league = created.json()
    pairs = {frozenset((bout["participant_a_id"], bout["participant_b_id"])) for bout in league["bouts"]}
    assert len(league["bouts"]) == len(pairs) == 15
    assert all(bout["status"] == "ready" for bout in league["bouts"])
    assert [row["points"] for row in league["standings"]] == [0] * 6


@pytest.mark.parametrize(("results", "expected", "tied"), [
    (["b", "a", "a", "c", "b", None], "b", ""),
    (["a", None, None], "a", ""),
    (["a", "c", "b"], None, "abc"),
    ([None, "a", "a", "b", "b", None], None, "ab"),
])
async def test_round_robin_standings_and_decider(tournament_client, results, expected, tied):
    client, _, sessions = tournament_client
    entrants = "abc" if len(results) == 3 else "abcd"
    created = client.post(BASE, json={"name": "League", "format": "round_robin", "wrestler_ids": list(entrants)})
    assert created.status_code == 201, created.text
    league = created.json()
    detail = f"{BASE}/{league['tournament_id']}"
    pairs = {
        "".join(sorted((bout["participant_a_id"], bout["participant_b_id"]))): bout
        for bout in league["bouts"]
    }

    async def run_bout(bout, winner):
        booked = client.post(f"{detail}/bouts/{bout['match_id']}/book", json={"show_id": "home-show"})
        assert booked.status_code == 201, booked.text
        match_id = next(b["match_result_id"] for b in booked.json()["bouts"] if b["match_id"] == bout["match_id"])
        async with sessions.begin() as db:
            match = await db.get(MatchDB, match_id)
            match.is_completed = True
            match.winner_id = winner
            await settle_bout(db, await db.get(ShowDB, "home-show"), await db.get(TournamentBoutBookingDB, match_id), match)

    for pair, winner in zip(sorted(pairs), results):
        await run_bout(pairs[pair], winner)

    league = client.get(detail).json()
    assert league["winner_id"] == expected
    assert league["is_complete"] is (not tied)
    standings = league["standings"]
    assert sum(row["points"] for row in standings) == sum(3 if winner else 2 for winner in results)
    assert sum(row["draws"] for row in standings) == 2 * results.count(None)
    if not tied:
        assert standings[0]["wrestler_id"] == expected
        assert len(league["bouts"]) == len(results)
        return

    decider, = [bout for bout in league["bouts"] if bout["stage"] == "decider"]
    assert sorted(decider["entrant_ids"]) == list(tied)
    assert decider["status"] == "ready"
    await run_bout(decider, tied[-1])
    finished = client.get(detail).json()
    assert finished["is_complete"] and finished["winner_id"] == tied[-1]
    assert finished["standings"][0]["wrestler_id"] == tied[-1]
    assert {row["wrestler_id"]: row["points"] for row in finished["standings"]} == {
        row["wrestler_id"]: row["points"] for row in standings
    }
