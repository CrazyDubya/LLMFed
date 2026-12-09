"""Tests for the fan service — dynamic audience simulation."""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, null
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db_sync
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service.fan_service import (
    FanArchetype,
    FanSegment,
    FanBase,
    create_initial_fan_base,
    process_show_impact,
    predict_attendance,
)
from game_service.show_service import book_promo_segment, create_show
from game_service.show_simulation_service import simulate_show
from game_service.world_service import create_player
from models.db_models import Base
from models.game_models import GameFederationDB, ShowDB, UserDB, WorldDB


@pytest.fixture
def audience_game(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'audience.db'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False)

    def override_db():
        with sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id="spectator", role="admin"))
    try:
        with sessions() as db, TestClient(app, base_url="http://localhost") as client:
            world = WorldDB(id="world", name="Audience World", current_game_date="2026-01-01")
            legacy_world = WorldDB(id="legacy-world", name="Legacy World")
            user = UserDB(id="owner", username="owner", email="owner@example.test", password_hash="unused")
            db.add_all([world, legacy_world, user])
            db.commit()
            promoter = create_player(db, user.id, world.id, "promoter")
            fed = db.get(GameFederationDB, promoter.federation_id)
            yield db, client, world, fed
    finally:
        engine.dispose()


def test_audience_reports_seed_and_persisted_show_changes(audience_game):
    db, client, world, fed = audience_game
    url = f"/game/worlds/{world.id}/federations/{fed.id}/audience"
    seeded = client.get(url)
    assert seeded.status_code == 200
    current = seeded.json()["current"]
    assert current["total_population"] == 3000
    assert current["total_merch_revenue"] == 0
    assert set(current["segments"]) == {kind.value for kind in FanArchetype}
    assert all(40 <= seg["satisfaction"] <= 60 for seg in current["segments"].values())
    assert seeded.json()["shows"] == []
    assert seeded.json()["next_cursor"] is None

    old = create_show(db, world.id, fed.id, "Old Show", game_date="2026-01-01")
    old.is_completed = True
    show = create_show(db, world.id, fed.id, "New Show", game_date="2026-01-02")
    book_promo_segment(db, show.id, "Opening promo")
    canceled = create_show(db, world.id, fed.id, "Canceled Show", game_date="2026-01-03")
    create_show(db, world.id, fed.id, "Future Show", game_date="2026-01-04")
    fed.fan_base_snapshot = {
        **fed.fan_base_snapshot,
        "segments": {
            name: {**seg, "satisfaction": 10.0}
            for name, seg in fed.fan_base_snapshot["segments"].items()
        },
    }
    db.commit()
    simulate_show(db, show, world, lambda *args, **kwargs: None)
    simulate_show(db, canceled, world, lambda *args, **kwargs: None)
    db.commit()

    response = client.get(url)
    assert response.status_code == 200
    audience = response.json()
    latest, legacy = audience["shows"]
    assert latest["id"] == show.id
    assert legacy == {
        "id": old.id, "name": "Old Show", "game_date": "2026-01-01", "audience_impact": None,
    }
    impact = latest["audience_impact"]
    assert impact["merch_revenue"] == audience["current"]["total_merch_revenue"] > 0
    assert client.get(f"{url}/current").json() == audience["current"]
    assert set(impact["segments"]) == set(current["segments"])
    for name, change in impact["segments"].items():
        after = audience["current"]["segments"][name]
        assert change["population_delta"] == after["population"] - current["segments"][name]["population"] < 0
        assert change["satisfaction_delta"] == pytest.approx(after["satisfaction"] - 10.0)


def test_audience_no_data_and_world_scope(audience_game):
    db, client, world, fed = audience_game
    legacy = GameFederationDB(id="legacy", world_id="legacy-world", name="Old Promotion")
    db.add(legacy)
    db.commit()
    show = create_show(db, legacy.world_id, legacy.id, "Legacy Show", game_date="2026-01-01")
    show.is_completed = True
    db.commit()

    response = client.get("/game/worlds/legacy-world/federations/legacy/audience")
    assert response.status_code == 200
    assert response.json() == {
        "current": None,
        "shows": [{"id": show.id, "name": "Legacy Show", "game_date": "2026-01-01", "audience_impact": None}],
        "next_cursor": None,
    }
    assert client.get("/game/worlds/legacy-world/federations/legacy/audience/current").json() is None
    assert client.get(f"/game/worlds/legacy-world/federations/{fed.id}/audience").status_code == 404
    assert client.get(f"/game/worlds/{world.id}/federations/legacy/audience").status_code == 404


def test_audience_pages_keep_date_creation_and_id_order(audience_game, monkeypatch):
    db, client, world, fed = audience_game
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id="owner"))
    url = f"/game/worlds/{world.id}/federations/{fed.id}/audience"
    newest_date, older_date = "2026-01-02", "2026-01-01"
    newest_created, older_created = datetime(2026, 1, 2), datetime(2026, 1, 1)

    def add_show(id, date=newest_date, created=newest_created, completed=True):
        db.add(ShowDB(
            id=id, name=id, world_id=world.id, federation_id=fed.id,
            game_date=date, created_at=created, is_completed=completed,
        ))

    for i in range(21):
        add_show(f"tie-{i:02d}")
    add_show("earlier-created", created=older_created)
    add_show("legacy-null-b", created=null())
    add_show("legacy-null-a", created=null())
    add_show("earlier-date", date=older_date)
    add_show("pending", completed=False)
    db.commit()

    first = client.get(url).json()
    expected_first = [f"tie-{i:02d}" for i in range(20, 0, -1)]
    assert [show["id"] for show in first["shows"]] == expected_first
    assert first["next_cursor"] == expected_first[-1]
    assert first["current"] == client.get(f"{url}/current").json()

    # Completing a newer show between requests must not shift the older page.
    add_show("new-show", date="2026-01-03")
    db.commit()
    ids = []
    cursor = first["next_cursor"]
    while cursor:
        response = client.get(url, params={"limit": 1, "cursor": cursor})
        assert response.status_code == 200
        page = response.json()
        assert page["current"] == first["current"]
        assert len(page["shows"]) == 1
        ids.append(page["shows"][0]["id"])
        cursor = page["next_cursor"]
    assert ids == ["tie-00", "earlier-created", "legacy-null-b", "legacy-null-a", "earlier-date"]

    for invalid in ("", "missing", "pending"):
        response = client.get(url, params={"cursor": invalid})
        assert response.status_code == 400
        assert response.json()["message"] == "Invalid audience history cursor"
    assert client.get(url, params={"limit": 0}).status_code == 422
    assert client.get(url, params={"limit": 101}).status_code == 422


def test_outsider_cannot_read_audience_pages_or_current(audience_game, monkeypatch):
    db, client, world, fed = audience_game
    url = f"/game/worlds/{world.id}/federations/{fed.id}/audience"
    db.add_all(
        ShowDB(
            id=f"completed-{i}", name="Completed Show", world_id=world.id,
            federation_id=fed.id, game_date="2026-01-01", is_completed=True,
        )
        for i in range(2)
    )
    db.commit()
    cursor = client.get(url, params={"limit": 1}).json()["next_cursor"]
    assert cursor

    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id="outsider"))
    for path, params in (
        (url, {}),
        (url, {"cursor": cursor}),
        (url, {"cursor": "missing"}),
        (f"{url}/current", {}),
    ):
        response = client.get(path, params=params)
        assert response.status_code == 404
        assert response.json()["message"] == "World not found"


class TestFanSegment:
    def test_defaults(self):
        seg = FanSegment(archetype=FanArchetype.CASUAL, population=1000)
        assert seg.population == 1000
        assert seg.satisfaction == 50.0
        assert seg.effective_population == 500.0  # 1000 * 50/100

    def test_effective_population_scales(self):
        seg = FanSegment(archetype=FanArchetype.HARDCORE, population=1000, satisfaction=80)
        assert seg.effective_population == 800.0

    def test_to_dict(self):
        seg = FanSegment(archetype=FanArchetype.SMARK, population=500)
        d = seg.to_dict()
        assert d["archetype"] == "smark"
        assert d["population"] == 500


class TestFanBase:
    def test_total_population(self):
        fb = FanBase(federation_id="f1")
        fb.segments[FanArchetype.CASUAL] = FanSegment(
            archetype=FanArchetype.CASUAL, population=1000
        )
        fb.segments[FanArchetype.HARDCORE] = FanSegment(
            archetype=FanArchetype.HARDCORE, population=500
        )
        assert fb.total_population == 1500

    def test_overall_satisfaction_weighted(self):
        fb = FanBase(federation_id="f1")
        fb.segments[FanArchetype.CASUAL] = FanSegment(
            archetype=FanArchetype.CASUAL, population=1000, satisfaction=80
        )
        fb.segments[FanArchetype.HARDCORE] = FanSegment(
            archetype=FanArchetype.HARDCORE, population=1000, satisfaction=40
        )
        # Weighted average: (80*1000 + 40*1000) / 2000 = 60
        assert fb.overall_satisfaction == 60.0

    def test_to_dict(self):
        fb = create_initial_fan_base("f1", "small")
        d = fb.to_dict()
        assert d["federation_id"] == "f1"
        assert d["total_population"] > 0
        assert "segments" in d
        assert "casual" in d["segments"]


class TestCreateInitialFanBase:
    def test_creates_all_archetypes(self):
        fb = create_initial_fan_base("f1")
        assert len(fb.segments) == 5
        assert FanArchetype.CASUAL in fb.segments
        assert FanArchetype.HARDCORE in fb.segments
        assert FanArchetype.FAMILY in fb.segments
        assert FanArchetype.SMARK in fb.segments
        assert FanArchetype.LAPSED in fb.segments

    def test_size_affects_population(self):
        small = create_initial_fan_base("f1", "small")
        large = create_initial_fan_base("f2", "large")
        assert large.total_population > small.total_population

    def test_casual_is_largest_segment(self):
        fb = create_initial_fan_base("f1")
        casual_pop = fb.segments[FanArchetype.CASUAL].population
        for archetype, seg in fb.segments.items():
            if archetype != FanArchetype.CASUAL:
                assert casual_pop >= seg.population


class TestProcessShowImpact:
    def test_great_show_increases_satisfaction(self):
        fb = create_initial_fan_base("f1")
        initial_sat = fb.overall_satisfaction
        process_show_impact(fb, {
            "match_quality": 4.5,
            "storyline_quality": 85,
            "star_power": 90,
            "spectacle": 80,
            "surprise": 70,
        })
        assert fb.overall_satisfaction > initial_sat

    def test_bad_show_decreases_satisfaction(self):
        fb = create_initial_fan_base("f1")
        # Set initial satisfaction high
        for seg in fb.segments.values():
            seg.satisfaction = 80.0
        initial_sat = fb.overall_satisfaction
        process_show_impact(fb, {
            "match_quality": 1.0,
            "storyline_quality": 15,
            "star_power": 20,
            "spectacle": 10,
            "surprise": 5,
        })
        assert fb.overall_satisfaction < initial_sat

    def test_returns_merch_revenue(self):
        fb = create_initial_fan_base("f1")
        result = process_show_impact(fb, {
            "match_quality": 3.0,
            "storyline_quality": 50,
            "star_power": 50,
            "spectacle": 50,
            "surprise": 50,
        })
        assert result["merch_revenue_this_show"] >= 0
        assert fb.total_merch_revenue > 0

    def test_shows_processed_increments(self):
        fb = create_initial_fan_base("f1")
        process_show_impact(fb, {"match_quality": 3.0})
        process_show_impact(fb, {"match_quality": 3.0})
        assert fb.shows_processed == 2

    def test_churn_on_low_satisfaction(self):
        fb = create_initial_fan_base("f1")
        # Tank satisfaction
        for seg in fb.segments.values():
            seg.satisfaction = 10.0
            seg.loyalty = 10.0
        initial_pop = fb.total_population
        process_show_impact(fb, {
            "match_quality": 0.5,
            "storyline_quality": 5,
            "star_power": 10,
            "spectacle": 5,
            "surprise": 5,
        })
        assert fb.total_population < initial_pop


class TestPredictAttendance:
    def test_weekly_show(self):
        fb = create_initial_fan_base("f1")
        result = predict_attendance(fb, 5000, "weekly", 50)
        assert 0 < result["predicted_attendance"] <= 5000
        assert result["venue_capacity"] == 5000

    def test_ppv_higher_than_weekly(self):
        fb = create_initial_fan_base("f1")
        weekly = predict_attendance(fb, 10000, "weekly", 50)
        ppv = predict_attendance(fb, 10000, "ppv", 50)
        assert ppv["predicted_attendance"] > weekly["predicted_attendance"]

    def test_sellout_detection(self):
        fb = create_initial_fan_base("f1", "national")
        for seg in fb.segments.values():
            seg.satisfaction = 95
            seg.buzz = 90
        result = predict_attendance(fb, 100, "ppv", 95)
        assert result["is_sellout"] is True

    def test_minimum_attendance(self):
        fb = FanBase(federation_id="f1")
        fb.segments[FanArchetype.LAPSED] = FanSegment(
            archetype=FanArchetype.LAPSED, population=10, satisfaction=5
        )
        result = predict_attendance(fb, 1000, "weekly", 10)
        assert result["predicted_attendance"] >= 100  # 10% of capacity min
