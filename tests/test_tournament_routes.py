import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from agent_service.database import get_db_sync
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from models.db_models import Base
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, ShowDB, WorldDB


BASE = "/game/worlds/world/federations/fed/tournaments"


@pytest.fixture
def tournament_client(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    sessions = sessionmaker(bind=engine, autoflush=False)
    Base.metadata.create_all(engine)
    with sessions.begin() as db:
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

    def override_db():
        with sessions() as db:
            yield db

    user = TokenData(user_id="owner")
    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: user)
    yield TestClient(app, base_url="http://localhost"), user
    engine.dispose()


def test_tournament_routes_scope_seeding_reads_and_show_bookings(tournament_client):
    client, user = tournament_client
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
    client, _ = tournament_client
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
