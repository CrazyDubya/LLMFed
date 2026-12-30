"""HTTP regression tests for show booking."""

import random
import re
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from core_engine import match_engine, tag_match_simulator
from game_service.wrestler_lifecycle_service import retire_wrestler
from models.db_models import Base
from models.game_models import (
    ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, MatchType,
    PlayerDB, PromoDB, ShowDB, ShowSegmentDB, UserDB, WorldDB, WorldNewsDB, WorldSpectatorDB,
    WrestlerHistoryDB, WrestlerStatsDB,
)


@pytest_asyncio.fixture
async def booking_client(tmp_path, monkeypatch):
    db_path = tmp_path / "booking.db"
    engine = create_engine(f"sqlite:///{db_path}")
    async_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    async_sessions = async_sessionmaker(bind=async_engine)
    Base.metadata.create_all(engine)
    with sessions.begin() as db:
        world = WorldDB(name="Booking World", current_game_date="2026-01-04")
        other_world = WorldDB(name="Other World")
        user = UserDB(username="promoter", email="promoter@example.test", password_hash="unused")
        db.add_all([world, other_world, user])
        db.flush()
        federation = GameFederationDB(world_id=world.id, name="Booking Federation", is_npc=False)
        wrestlers = [GameWrestlerDB(world_id=world.id, name=f"Wrestler {i}", condition=70) for i in range(5)]
        outsider = GameWrestlerDB(world_id=other_world.id, name="Outsider")
        db.add_all([federation, *wrestlers, outsider])
        db.flush()
        db.add_all(WrestlerStatsDB(wrestler_id=wrestler.id) for wrestler in wrestlers)
        db.add_all(
            ContractDB(world_id=world.id, federation_id=federation.id, wrestler_id=wrestler.id,
                       salary_weekly=0.0, start_date="2026-01-01")
            for wrestler in wrestlers
        )
        show = ShowDB(world_id=world.id, federation_id=federation.id, name="Booking Show", game_date="2026-01-05")
        db.add_all([show, PlayerDB(user_id=user.id, world_id=world.id, player_type="promoter",
                                   federation_id=federation.id)])
        db.flush()
        show_id = show.id
        world_id = world.id
        federation_id = federation.id
        roster_ids = [wrestler.id for wrestler in wrestlers]
        outsider_id = outsider.id
        token = create_access_token({"sub": user.id})

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with async_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", headers={"Authorization": f"Bearer {token}"},
                        raise_server_exceptions=False)
    try:
        yield SimpleNamespace(client=client, sessions=sessions, show_id=show_id, world_id=world_id,
                              federation_id=federation_id,
                              roster_ids=roster_ids, wrestler_ids=roster_ids[:2], bench_id=roster_ids[2],
                              outsider_id=outsider_id)
    finally:
        client.close()
        await async_engine.dispose()
        engine.dispose()


def test_reuse_show_preset_with_empty_slots(booking_client):
    b = booking_client
    source = f"/game/shows/{b.show_id}"
    assert b.client.post(f"{source}/promos", params={"wrestler_id": b.bench_id}).status_code == 201
    match_data = {
        "participant_ids": b.wrestler_ids, "match_type": "cage",
        "stipulation": "No DQ", "planned_winner_id": b.wrestler_ids[0],
        "planned_duration_minutes": 25,
    }
    assert b.client.post(f"{source}/matches", json=match_data).status_code == 201
    saved = b.client.post(f"{source}/preset")
    assert saved.status_code == 201, saved.text
    preset = saved.json()
    assert preset == {
        "id": preset["id"], "name": "Booking Show", "show_type": "weekly",
        "venue": None, "region": None, "capacity": 5000,
        "slots": [
            {"segment_type": "promo", "position": 1, "planned_duration_minutes": 10, "match_type": None},
            {"segment_type": "match", "position": 2, "planned_duration_minutes": 25, "match_type": "cage"},
        ],
    }
    presets = f"/game/federations/{b.federation_id}/show-presets"
    assert b.client.get(presets).json() == [preset]

    shows = f"/game/federations/{b.federation_id}/shows"
    data = {"name": preset["name"], "preset_id": preset["id"], "game_date": "2026-01-03"}
    assert b.client.post(shows, json=data).status_code == 400
    data["game_date"] = "2026-01-12"
    created = b.client.post(shows, json=data)
    assert created.status_code == 201, created.text
    assert created.json()["game_date"] == data["game_date"]
    assert created.json()["venue"] is None
    new_show = f'/game/shows/{created.json()["id"]}'
    slots = b.client.get(f"{new_show}/card").json()["segments"]
    assert [seg["position"] for seg in slots] == [1, 2]
    assert [seg["slot"] for seg in slots] == [{"match_type": None}, {"match_type": "cage"}]
    assert all(not seg["participants"] and not seg["match_id"] and not seg["promo_speaker"] for seg in slots)
    with b.sessions() as db:
        assert db.query(ShowDB).count() == 2
        assert db.query(MatchDB).count() == db.query(PromoDB).count() == 1

    assert b.client.delete(f'{presets}/{preset["id"]}').status_code == 204
    assert b.client.get(presets).json() == []
    assert b.client.post(shows, json=data).status_code == 404
    assert b.client.post(f"{new_show}/matches", json={
        "participant_ids": [b.roster_ids[0], b.outsider_id], "slot_id": slots[1]["id"],
    }).status_code == 400
    fill_match = {"participant_ids": b.wrestler_ids, "slot_id": slots[1]["id"]}
    assert b.client.post(f"{new_show}/matches", json=fill_match).status_code == 201
    assert b.client.post(f"{new_show}/matches", json=fill_match).status_code == 400
    assert b.client.post(f"{new_show}/promos", params={
        "wrestler_id": b.bench_id, "slot_id": slots[0]["id"],
    }).status_code == 201
    filled = b.client.get(f"{new_show}/card").json()["segments"]
    assert [(seg["id"], seg["slot"]) for seg in filled] == [(seg["id"], None) for seg in slots]
    assert filled[1]["planned_duration_minutes"] == 25
    with b.sessions() as db:
        match = db.get(MatchDB, filled[1]["match_id"])
        assert (match.match_type, match.stipulation, match.winner_id, match.championship_id) == (
            "cage", None, None, None,
        )


def test_book_regular_show_in_a_market_and_save_it_in_a_preset(booking_client):
    b = booking_client
    fed_url = f"/game/federations/{b.federation_id}"
    with b.sessions.begin() as db:
        fed = db.get(GameFederationDB, b.federation_id)
        fed.home_region = "Northeast"
        fed.regional_strength = {"Midwest": 75}

    venues = b.client.get(f"{fed_url}/venues")
    assert venues.status_code == 200, venues.text
    markets = {market["region"]: market for market in venues.json()}
    assert markets["Northeast"]["is_home_region"]
    assert markets["Northeast"]["regional_strength"] == 50
    assert not markets["Midwest"]["is_home_region"]
    assert markets["Midwest"]["regional_strength"] == 75
    club, arena, stadium = markets["Midwest"]["tiers"]
    assert "Davis Arena" in club["venues"]
    assert [room["min_capacity"] for room in (club, arena, stadium)] == [1, 1501, 15001]
    assert 0 < club["venue_cost"] < arena["venue_cost"] < stadium["venue_cost"]

    def book(**kwargs):
        return b.client.post(f"{fed_url}/shows", json={"name": "Tour", "game_date": "2026-01-12", **kwargs})

    created = book(region="Midwest", venue="Davis Arena", capacity=1500)
    assert created.status_code == 201, created.text
    show = created.json()
    assert show["region"] == "Midwest"
    assert show["venue_cost"] == club["venue_cost"]
    listing = b.client.get(f"/worlds/{b.world_id}/shows")
    assert listing.status_code == 200, listing.text
    listed = next(item for item in listing.json() if item["id"] == show["id"])
    assert (listed["region"], listed["venue_cost"]) == ("Midwest", club["venue_cost"])
    preset = b.client.post(f"/game/shows/{show['id']}/preset").json()
    assert preset["region"] == "Midwest"
    assert book(preset_id=preset["id"], capacity=1501).json()["venue_cost"] == arena["venue_cost"]
    assert book(preset_id=preset["id"], region=None).json()["region"] is None

    for legacy in (book(venue="Custom Hall"), book(region="Midwest", show_type="ppv")):
        assert legacy.status_code == 201, legacy.text
        assert legacy.json()["region"] is legacy.json()["venue_cost"] is None
    assert book(venue="Custom Hall").json()["venue"] == "Custom Hall"
    rejected = book(region="<invalid market>")
    assert rejected.status_code == 400
    assert rejected.json()["message"] == "Invalid show region"


@pytest.mark.parametrize("show_type, region, booked", [
    ("weekly", "Midwest", True),
    ("special", "Midwest", False),
    ("ppv", "Midwest", True),
    ("weekly", None, True),
])
def test_only_completed_regular_market_shows_charge_and_grow(booking_client, monkeypatch, show_type, region, booked):
    from game_service import show_simulation_service, viewership_service
    from game_service.world_ticker import WorldTicker

    b = booking_client
    monkeypatch.setattr(viewership_service.random, "uniform", lambda *_: 0)
    with b.sessions.begin() as db:
        fed = db.get(GameFederationDB, b.federation_id)
        fed.regional_strength = {"Midwest": 99.9, "Northeast": 30}
    created = b.client.post(f"/game/federations/{b.federation_id}/shows", json={
        "name": "Tour", "game_date": "2026-01-12", "show_type": show_type, "region": region,
    }).json()
    if booked:
        promo = b.client.post(
            f"/game/shows/{created['id']}/promos", params={"wrestler_id": b.wrestler_ids[0]},
        )
        assert promo.status_code == 201, promo.text

    for _ in range(2):  # A completed or canceled show cannot settle twice.
        with b.sessions.begin() as db:
            show = db.get(ShowDB, created["id"])
            world = db.get(WorldDB, b.world_id)
            show_simulation_service.simulate_show(db, show, world, lambda *args, **kwargs: None)
    with b.sessions() as db:
        show = db.get(ShowDB, created["id"])
        fed = db.get(GameFederationDB, b.federation_id)
        ppv_revenue = (show.ppv_buys or 0) * 49.99
        has_market_economics = booked and show_type != "ppv" and region is not None
        cost = created["venue_cost"] if has_market_economics else 0
        assert show.is_completed is booked
        assert show.is_canceled is not booked
        assert fed.weekly_revenue == pytest.approx(show.gate_revenue + ppv_revenue - cost)
        assert fed.regional_strength == {"Midwest": 100 if has_market_economics else 99.9, "Northeast": 30}
        from game_service.world_ticker import STAGING_PRESTIGE, STAGING_SHARE
        staging = (show.gate_revenue or 0) * (STAGING_SHARE + STAGING_PRESTIGE * (fed.prestige / 100) ** 2)
        expected_budget = fed.budget + fed.tv_deal_value + fed.weekly_revenue - staging
        ticker = WorldTicker(db, b.world_id)
        ticker.world.current_game_date = "2026-01-18"  # Sunday settlement.
        ticker._economy_tick()
        assert fed.budget == pytest.approx(expected_budget)
        assert fed.weekly_revenue == 0


def test_show_presets_are_scoped_to_the_promoters_federation(booking_client):
    b = booking_client
    with b.sessions.begin() as db:
        other_fed = GameFederationDB(world_id=b.world_id, name="Rival Federation")
        db.add(other_fed)
        db.flush()
        rival_show = ShowDB(world_id=b.world_id, federation_id=other_fed.id, name="Rival", game_date="2026-01-06")
        db.add(rival_show)
        db.flush()
        rival_fed_id, rival_show_id = other_fed.id, rival_show.id
        another_world = WorldDB(name="Promoter's Other World")
        db.add(another_world)
        db.flush()
        another_fed = GameFederationDB(world_id=another_world.id, name="Promoter's Other Federation")
        db.add(another_fed)
        db.flush()
        user = db.query(UserDB).one()
        db.add(PlayerDB(user_id=user.id, world_id=another_world.id, player_type="promoter",
                        federation_id=another_fed.id))
        another_fed_id = another_fed.id

    saved = b.client.post(f"/game/shows/{b.show_id}/preset")
    assert saved.status_code == 201, saved.text
    preset_id = saved.json()["id"]
    assert b.client.post(f"/game/shows/{rival_show_id}/preset").status_code == 403
    assert b.client.get(f"/game/federations/{rival_fed_id}/show-presets").status_code == 403
    assert b.client.get(f"/game/federations/{rival_fed_id}/venues").status_code == 403
    assert b.client.delete(f"/game/federations/{rival_fed_id}/show-presets/{preset_id}").status_code == 403
    another = f"/game/federations/{another_fed_id}"
    assert b.client.get(f"{another}/show-presets").json() == []
    assert b.client.delete(f"{another}/show-presets/{preset_id}").status_code == 404
    assert b.client.post(f"{another}/shows", json={
        "name": "Wrong Federation", "game_date": "2026-01-12", "preset_id": preset_id,
    }).status_code == 404


def test_slots_alone_do_not_run_or_pay_out_a_show(booking_client):
    from game_service.show_simulation_service import simulate_show

    b = booking_client
    source = f"/game/shows/{b.show_id}"
    assert b.client.post(f"{source}/promos", params={"wrestler_id": b.bench_id}).status_code == 201
    preset_id = b.client.post(f"{source}/preset").json()["id"]
    created = b.client.post(f"/game/federations/{b.federation_id}/shows", json={
        "name": "Empty Show", "game_date": "2026-01-12", "preset_id": preset_id,
    })
    assert created.status_code == 201, created.text
    with b.sessions.begin() as db:
        show = db.get(ShowDB, created.json()["id"])
        simulate_show(db, show, db.get(WorldDB, b.world_id), lambda *_: None)
        assert show.is_canceled and not show.is_completed
        assert show.gate_revenue == 0
        assert len(show.segments) == 1 and not show.segments[0].is_completed


@pytest.fixture
def match_slot(booking_client):
    b = booking_client
    with b.sessions.begin() as db:
        slot = ShowSegmentDB(show_id=b.show_id, position=2, segment_type="match",
                             slot={"match_type": "singles"})
        db.add_all([slot, ShowSegmentDB(show_id=b.show_id, position=1, segment_type="promo")])
        db.flush()
        return slot.id


def test_slot_fill_rejects_a_show_that_the_tick_completed(
    booking_client, match_slot, monkeypatch,
):
    from game_service import show_service
    from game_service.world_ticker import WorldTicker

    b = booking_client
    lock_world = show_service.lock_world_for_tick

    # Complete the show in a separate transaction before booking takes the lock.
    def finish_show_before_booking_lock(db, world_id):
        with b.sessions() as ticking:
            WorldTicker(ticking, world_id).tick()
        return lock_world(db, world_id)

    monkeypatch.setattr(
        show_service, "lock_world_for_tick", finish_show_before_booking_lock,
    )
    response = b.client.post(f"/game/shows/{b.show_id}/matches", json={
        "participant_ids": b.wrestler_ids, "slot_id": match_slot,
    })
    assert response.status_code == 400, response.text
    assert response.json()["message"] == "Cannot book segments on a completed show"
    with b.sessions() as db:
        assert db.get(ShowDB, b.show_id).is_completed
        assert db.get(ShowSegmentDB, match_slot).slot == {"match_type": "singles"}
        assert not db.query(MatchDB).count()


def test_tick_cannot_read_card_until_concurrent_slot_fill_commits(booking_client, match_slot):
    from game_service.show_service import book_match
    from game_service.world_ticker import WorldTicker

    b = booking_client
    with b.sessions.begin() as booking:
        segment = book_match(booking, b.show_id, b.world_id, b.wrestler_ids, slot_id=match_slot)
        match_id = segment.match_id
        with b.sessions() as ticking:
            connection = ticking.connection()
            connection.execute(text("PRAGMA busy_timeout = 0"))
            statements = []

            @event.listens_for(connection, "before_cursor_execute")
            def capture_statement(conn, cursor, statement, parameters, context, executemany):
                statements.append(statement)

            with pytest.raises(OperationalError, match="database is locked"):
                WorldTicker(ticking, b.world_id)._simulate_shows("2026-01-04", "2026-01-05")
            assert not any("FROM show_segments" in statement for statement in statements)
            ticking.rollback()

    with b.sessions.begin() as ticking:
        WorldTicker(ticking, b.world_id)._simulate_shows("2026-01-04", "2026-01-05")
        assert ticking.get(MatchDB, match_id).is_completed


@pytest.mark.parametrize(
    "scope", ["other-world", "other-federation", "inactive", "missing", "valid", "none"],
)
@pytest.mark.parametrize("via_http", [False, True], ids=["service", "http"])
def test_championship_booking_scope(booking_client, scope, via_http):
    from game_service.show_service import book_match

    b = booking_client
    with b.sessions() as db:
        show = db.get(ShowDB, b.show_id)
        title_id = None
        if scope == "missing":
            title_id = "missing-title"
        elif scope != "none":
            world_id, federation_id = show.world_id, show.federation_id
            if scope == "other-world":
                world_id = db.query(WorldDB).filter(WorldDB.id != show.world_id).first().id
            if scope == "other-federation":
                fed = GameFederationDB(world_id=world_id, name="Other Federation")
                db.add(fed)
                db.flush()
                federation_id = fed.id
            title = ChampionshipDB(world_id=world_id, federation_id=federation_id,
                                   name="Test Title", is_active=scope != "inactive")
            db.add(title)
            db.commit()
            title_id = title.id

    valid = scope == "valid"
    message = (
        "A championship is required for a title match" if scope == "none"
        else "Championship must be active and belong to the show's world and federation"
    )
    if via_http:
        response = b.client.post(f"/game/shows/{b.show_id}/matches", json={
            "participant_ids": b.wrestler_ids, "is_title_match": True, "championship_id": title_id,
        })
        assert response.status_code == (201 if valid else 400), response.text
        if not valid:
            assert response.json()["message"] == message
    else:
        with b.sessions() as db:
            if valid:
                book_match(db, b.show_id, b.world_id, b.wrestler_ids,
                           is_title_match=True, championship_id=title_id)
                db.commit()
            else:
                with pytest.raises(ValueError, match=message):
                    book_match(db, b.show_id, b.world_id, b.wrestler_ids,
                               is_title_match=True, championship_id=title_id)
    with b.sessions() as db:
        assert db.query(MatchDB).count() == int(valid)
        assert db.query(ShowSegmentDB).count() == int(valid)


@pytest.mark.parametrize("championship_fields", [{}, {"championship_id": ""}], ids=["omitted", "empty"])
def test_title_match_requires_championship(booking_client, championship_fields):
    b = booking_client
    response = b.client.post(f"/game/shows/{b.show_id}/matches", json={
        "participant_ids": b.wrestler_ids, "is_title_match": True, **championship_fields,
    })

    assert response.status_code == 400, response.text
    assert response.json()["message"] == "A championship is required for a title match"
    with b.sessions() as db:
        assert db.query(MatchDB).count() == 0
        assert db.query(ShowSegmentDB).count() == 0


@pytest.mark.parametrize(
    "match_type, duration, expected",
    [("singles", 30, 30), ("cage", 15, 15), ("singles", None, 15), ("cage", None, 20)],
    ids=["requested-30", "requested-15-for-cage", "singles-default", "cage-default"],
)
def test_book_match_duration(booking_client, match_type, duration, expected):
    client, show_id, wrestler_ids = booking_client.client, booking_client.show_id, booking_client.wrestler_ids
    payload = {"participant_ids": wrestler_ids, "match_type": match_type}
    if duration is not None:
        payload["planned_duration_minutes"] = duration

    response = client.post(f"/game/shows/{show_id}/matches", json=payload)
    assert response.status_code == 201, response.text
    segment = response.json()
    assert segment["planned_duration_minutes"] == expected

    card = client.get(f"/game/shows/{show_id}/card")
    assert card.status_code == 200, card.text
    assert card.json()["segments"] == [segment]


def test_federation_show_booking_order_prioritizes_today_before_the_limit(booking_client):
    b = booking_client
    shows_url = f"/game/federations/{b.federation_id}/shows"
    today = date(2026, 1, 4)
    with b.sessions.begin() as db:
        db.add_all(
            ShowDB(world_id=b.world_id, federation_id=b.federation_id, name=f"Later {days}",
                   game_date=(today + timedelta(days=days)).isoformat())
            for days in range(2, 22)
        )
        db.add_all([
            ShowDB(world_id=b.world_id, federation_id=b.federation_id, name="Overdue", game_date="2026-01-02"),
            ShowDB(world_id=b.world_id, federation_id=b.federation_id, name="Completed", game_date="2026-01-03",
                   is_completed=True),
            ShowDB(world_id=b.world_id, federation_id=b.federation_id, name="Earlier booking on same day",
                   game_date=today.isoformat()),
        ])
    response = b.client.post(shows_url, json={"name": "Today's show", "game_date": today.isoformat()})
    assert response.status_code == 201, response.text
    created = response.json()

    default = b.client.get(shows_url)
    assert default.status_code == 200, default.text
    assert [show["name"] for show in default.json()] == [f"Later {days}" for days in range(21, 1, -1)]

    booking = b.client.get(shows_url, params={"order": "booking"})
    assert booking.status_code == 200, booking.text
    assert len(booking.json()) == 20
    assert booking.json()[0]["id"] == created["id"]
    assert [show["name"] for show in booking.json()[1:]] == [
        "Earlier booking on same day", "Booking Show", *(f"Later {days}" for days in range(2, 19)),
    ]

    with_history = b.client.get(shows_url, params={"order": "booking", "limit": 25})
    assert with_history.status_code == 200, with_history.text
    assert [show["name"] for show in with_history.json()[-2:]] == ["Completed", "Overdue"]


def test_tick_skips_title_match_after_booked_entrant_retires(booking_client):
    b = booking_client
    retired_id, opponent_id = b.wrestler_ids
    with b.sessions.begin() as db:
        db.get(WorldDB, b.world_id).current_game_date = "2026-01-05"
        title = ChampionshipDB(world_id=b.world_id, federation_id=b.federation_id, name="Vacant Title")
        db.add(title)
        db.flush()
        title_id = title.id

    show = b.client.post(f"/game/federations/{b.federation_id}/shows", json={
        "name": "Title Show", "game_date": "2026-01-07",
    })
    assert show.status_code == 201, show.text
    show_id = show.json()["id"]
    booked = b.client.post(f"/game/shows/{show_id}/matches", json={
        "participant_ids": b.wrestler_ids,
        "planned_winner_id": retired_id,
        "is_title_match": True,
        "championship_id": title_id,
    })
    assert booked.status_code == 201, booked.text
    match_id = booked.json()["match_id"]

    with b.sessions.begin() as db:
        retire_wrestler(db, db.get(GameWrestlerDB, retired_id), "2026-01-06")
        opponent = db.get(GameWrestlerDB, opponent_id)
        assert opponent.is_active and not opponent.is_injured

    rng_state = random.getstate()
    try:
        random.seed(123)
        tick = b.client.post(f"/game/worlds/{b.world_id}/tick", params={"days": 2})
    finally:
        random.setstate(rng_state)
    assert tick.status_code == 200, tick.text
    assert tick.json()["current_game_date"] == "2026-01-07"

    response = b.client.get(f"/game/matches/{match_id}")
    assert response.status_code == 200, response.text
    result = response.json()
    assert not result["is_completed"], result
    assert result["winner_id"] is result["finish_type"] is None

    card = b.client.get(f"/game/shows/{show_id}/card")
    assert card.status_code == 200, card.text
    assert card.json()["show"]["is_completed"]
    segment, = card.json()["segments"]
    assert not segment["is_completed"]
    assert segment["rating"] is None
    with b.sessions() as db:
        title = db.get(ChampionshipDB, title_id)
        assert title.current_holder_id is None
        assert title.history == []
        match = db.get(MatchDB, match_id)
        assert all(not p.is_winner and p.performance_rating is None for p in match.participants)


def test_tick_runs_show_booked_for_current_game_date(booking_client):
    b = booking_client
    shows_url = f"/game/federations/{b.federation_id}/shows"
    response = b.client.post(shows_url, json={"name": "Same-day show", "game_date": "2026-01-04"})
    assert response.status_code == 201, response.text
    show = response.json()
    assert not show["is_completed"]
    card_url = f"/game/shows/{show['id']}/card"

    with b.sessions.begin() as db:
        title = ChampionshipDB(world_id=b.world_id, federation_id=b.federation_id, name="Vacant Title")
        db.add(title)
        db.flush()
        title_id = title.id
    match = b.client.post(f"/game/shows/{show['id']}/matches", json={
        "participant_ids": b.wrestler_ids, "is_title_match": True, "championship_id": title_id,
    })
    assert match.status_code == 201, match.text

    future = b.client.post(shows_url, json={"name": "Future show", "game_date": "2026-01-06"})
    assert future.status_code == 201, future.text
    future_id = future.json()["id"]
    for show_id in (b.show_id, future_id):
        promo = b.client.post(f"/game/shows/{show_id}/promos", params={"wrestler_id": b.wrestler_ids[0]})
        assert promo.status_code == 201, promo.text

    tick = b.client.post(f"/game/worlds/{b.world_id}/tick")
    assert tick.status_code == 200, tick.text
    card = b.client.get(card_url).json()
    assert card["show"]["is_completed"]
    assert card["show"]["game_date"] == "2026-01-04"
    assert card["segments"][0]["is_completed"]
    with b.sessions() as db:
        title = db.get(ChampionshipDB, title_id)
        assert [reign.reign_start for reign in title.history] == [show["game_date"]]
        histories = db.query(WrestlerHistoryDB).filter(
            WrestlerHistoryDB.wrestler_id.in_(b.wrestler_ids),
            WrestlerHistoryDB.event_type.in_(("match_win", "match_loss")),
        ).all()
        assert sorted((entry.event_type, entry.game_date) for entry in histories) == [
            ("match_loss", show["game_date"]), ("match_win", show["game_date"]),
        ]
    assert b.client.get(f"/game/shows/{b.show_id}/card").json()["show"]["is_completed"]
    assert not b.client.get(f"/game/shows/{future_id}/card").json()["show"]["is_completed"]

    next_tick = b.client.post(f"/game/worlds/{b.world_id}/tick")
    assert next_tick.status_code == 200, next_tick.text
    events = next_tick.json()["events_today"]
    assert not any(event.startswith("Show completed: Booking Show (") for event in events)
    assert b.client.get(f"/game/shows/{future_id}/card").json()["show"]["is_completed"]


@pytest.mark.parametrize(
    "game_date, message",
    [
        ("2026-01-03", "Show date 2026-01-03 cannot be before the current game date (2026-01-04)"),
        ("2025-12-31", "Show date 2025-12-31 cannot be before the current game date (2026-01-04)"),
        ("2026-02-30", "Invalid show date: expected a valid YYYY-MM-DD date"),
        ("2026-02-29", "Invalid show date: expected a valid YYYY-MM-DD date"),
        ("2026-1-05", "Invalid show date: expected a valid YYYY-MM-DD date"),
        ("2026-W02-1", "Invalid show date: expected a valid YYYY-MM-DD date"),
        ("2026-01-05\nINFO forged", "Invalid show date: expected a valid YYYY-MM-DD date"),
        ("not-a-date", "Invalid show date: expected a valid YYYY-MM-DD date"),
        ("", "Invalid show date: expected a valid YYYY-MM-DD date"),
    ],
    ids=[
        "yesterday", "prior-year", "feb-30", "non-leap-feb-29",
        "non-canonical-month", "iso-week", "newline-injection", "malformed", "empty",
    ],
)
@pytest.mark.parametrize("via_http", [False, True], ids=["service", "http"])
def test_create_show_rejects_past_and_invalid_dates(booking_client, game_date, message, via_http):
    from game_service.show_service import create_show

    b = booking_client
    if via_http:
        response = b.client.post(
            f"/game/federations/{b.federation_id}/shows",
            json={"name": "Bad Date Show", "game_date": game_date},
        )
        assert response.status_code == 400, response.text
        assert response.json()["message"] == message
    else:
        with b.sessions() as db:
            with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
                create_show(db, b.world_id, b.federation_id, "Bad Date Show", game_date=game_date)

    with b.sessions() as db:
        assert db.query(ShowDB).count() == 1


def test_create_show_accepts_leap_day(booking_client):
    b = booking_client
    response = b.client.post(
        f"/game/federations/{b.federation_id}/shows",
        json={"name": "Leap Day Special", "game_date": "2028-02-29"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["game_date"] == "2028-02-29"


@pytest.mark.parametrize("game_date", ["not-a-date", "2026-02-30", "2026-01-03"])
def test_queued_show_rejects_past_and_invalid_dates(booking_client, game_date):
    b = booking_client
    direct = b.client.post(
        f"/game/federations/{b.federation_id}/shows",
        json={"name": "Bad Date Show", "game_date": game_date},
    )
    assert direct.status_code == 400, direct.text

    world_url = f"/game/worlds/{b.world_id}"
    queued = b.client.post(f"{world_url}/actions", json={
        "action_type": "book_show",
        "action_data": {"federation_id": b.federation_id, "name": "Bad Date Show", "game_date": game_date},
    })
    assert queued.status_code == 202, queued.text
    tick = b.client.post(f"{world_url}/tick")
    assert tick.status_code == 200, tick.text

    actions = b.client.get(f"{world_url}/actions")
    assert actions.status_code == 200, actions.text
    action, = actions.json()
    assert action["status"] == "failed"
    assert action["result"] == {"error": direct.json()["message"]}
    with b.sessions() as db:
        assert db.query(ShowDB).filter_by(federation_id=b.federation_id, name="Bad Date Show").count() == 0


@pytest.mark.parametrize("invalid_fields", [
    {"capacity": -100},
    {"capacity": 100001},
    {"capacity": 100.5},
    {"name": ""},
    {"name": "x" * 101},
    {"show_type": "not-a-show-type"},
    {"venue": "x" * 101},
], ids=[
    "negative-capacity", "excessive-capacity", "fractional-capacity",
    "empty-name", "long-name", "invalid-show-type", "long-venue",
])
def test_queued_show_rejects_invalid_booking_fields(booking_client, invalid_fields):
    b = booking_client
    payload = {"name": "Invalid Show", "game_date": "2026-01-10", **invalid_fields}
    direct = b.client.post(f"/game/federations/{b.federation_id}/shows", json=payload)
    assert direct.status_code == 422, direct.text

    world_url = f"/game/worlds/{b.world_id}"
    queued = b.client.post(f"{world_url}/actions", json={
        "action_type": "book_show",
        "action_data": {"federation_id": b.federation_id, **payload},
    })
    assert queued.status_code == 202, queued.text
    tick = b.client.post(f"{world_url}/tick")
    assert tick.status_code == 200, tick.text

    actions = b.client.get(f"{world_url}/actions")
    assert actions.status_code == 200, actions.text
    action, = actions.json()
    assert action["status"] == "failed", action
    assert action["result"] == {"error": "Invalid show booking fields"}
    with b.sessions() as db:
        assert db.query(ShowDB).filter_by(federation_id=b.federation_id, name=payload["name"]).count() == 0


@pytest.mark.parametrize("date_fields, expected_date", [
    ({"game_date": "2026-01-04"}, "2026-01-04"),
    ({}, "2026-01-05"),
], ids=["outgoing-day", "default-incoming-day"])
def test_tick_cancels_valid_queued_show_with_nothing_booked(booking_client, date_fields, expected_date):
    b = booking_client
    world_url = f"/game/worlds/{b.world_id}"
    queued = b.client.post(f"{world_url}/actions", json={
        "action_type": "book_show",
        "action_data": {"federation_id": b.federation_id, "name": "Queued Show", **date_fields},
    })
    assert queued.status_code == 202, queued.text
    tick = b.client.post(f"{world_url}/tick")
    assert tick.status_code == 200, tick.text

    actions = b.client.get(f"{world_url}/actions")
    assert actions.status_code == 200, actions.text
    action, = actions.json()
    assert action["status"] == "completed"
    with b.sessions() as db:
        show = db.get(ShowDB, action["result"]["show_id"])
        assert show.game_date == expected_date
        assert (show.show_type, show.venue, show.capacity) == ("weekly", "Local Arena", 5000)
        assert not show.is_completed
        assert show.is_canceled


def test_queued_show_accepts_default_name_and_valid_capacity(booking_client):
    b = booking_client
    world_url = f"/game/worlds/{b.world_id}"
    queued = b.client.post(f"{world_url}/actions", json={
        "action_type": "book_show",
        "action_data": {"federation_id": b.federation_id, "capacity": "100", "venue": None},
    })
    assert queued.status_code == 202, queued.text
    tick = b.client.post(f"{world_url}/tick")
    assert tick.status_code == 200, tick.text

    actions = b.client.get(f"{world_url}/actions")
    assert actions.status_code == 200, actions.text
    action, = actions.json()
    assert action["status"] == "completed", action
    with b.sessions() as db:
        show = db.get(ShowDB, action["result"]["show_id"])
        assert (show.name, show.capacity, show.venue) == ("Live Event", 100, None)


def test_queued_show_saves_market_and_venue_cost(booking_client):
    b = booking_client
    world_url = f"/game/worlds/{b.world_id}"
    queued = b.client.post(f"{world_url}/actions", json={
        "action_type": "book_show",
        "action_data": {"federation_id": b.federation_id, "region": "Midwest", "capacity": 1200},
    })
    assert queued.status_code == 202, queued.text
    assert b.client.post(f"{world_url}/tick").status_code == 200
    action, = b.client.get(f"{world_url}/actions").json()
    assert action["status"] == "completed", action
    with b.sessions() as db:
        show = db.get(ShowDB, action["result"]["show_id"])
        assert (show.region, show.venue_cost) == ("Midwest", 1500)


@pytest.mark.parametrize(
    "case, message",
    [
        ("nonexistent", "Wrestlers not found in this world: missing-a, missing-b"),
        ("other-world", "Wrestlers not found in this world"),
        ("duplicate", "Match participants must be distinct"),
        ("outside-winner", "Planned winner must be a match participant"),
    ],
    ids=["nonexistent", "other-world", "duplicate", "outside-winner"],
)
def test_book_match_rejects_invalid_participants(booking_client, case, message):
    b = booking_client
    first, second = b.wrestler_ids
    payload = {
        "nonexistent": {"participant_ids": ["missing-a", "missing-b"]},
        "other-world": {"participant_ids": [first, b.outsider_id]},
        "duplicate": {"participant_ids": [first, first]},
        "outside-winner": {"participant_ids": [first, second], "planned_winner_id": b.bench_id},
    }[case]

    response = b.client.post(f"/game/shows/{b.show_id}/matches", json=payload)
    assert response.status_code == 400, response.text
    assert response.json()["message"].startswith(message)

    card = b.client.get(f"/game/shows/{b.show_id}/card")
    assert card.status_code == 200, card.text
    assert card.json()["segments"] == []
    with b.sessions() as db:
        assert db.query(MatchDB).count() == 0
        assert db.query(MatchParticipantDB).count() == 0


def test_book_match_rejects_inactive_participant(booking_client):
    b = booking_client
    with b.sessions.begin() as db:
        db.get(GameWrestlerDB, b.wrestler_ids[0]).is_active = False

    response = b.client.post(f"/game/shows/{b.show_id}/matches", json={"participant_ids": b.wrestler_ids})

    assert response.status_code == 400, response.text
    assert response.json()["message"] == "Match participants must be active"
    with b.sessions() as db:
        assert db.query(MatchDB).count() == 0
        assert db.query(ShowSegmentDB).count() == 0


@pytest.mark.parametrize("legacy_booking", [False, True], ids=["new-booking", "legacy-booking"])
def test_tag_match_simulates_both_pairs(booking_client, monkeypatch, legacy_booking):
    b = booking_client
    wrestlers = b.roster_ids[:4]
    response = b.client.post(f"/game/shows/{b.show_id}/matches", json={
        "match_type": "tag_team",
        "participant_ids": wrestlers,
    })
    assert response.status_code == 201, response.text
    match_id = response.json()["match_id"]
    if legacy_booking:
        with b.sessions.begin() as db:
            for participant in db.get(MatchDB, match_id).participants:
                participant.team = wrestlers.index(participant.wrestler_id)

    rng = random.Random(0)
    monkeypatch.setattr(match_engine, "random", rng)
    monkeypatch.setattr(tag_match_simulator, "random", rng)
    tick = b.client.post(f"/game/worlds/{b.world_id}/tick")
    assert tick.status_code == 200, tick.text

    replay = b.client.get(f"/game/matches/{match_id}/play-by-play")
    assert replay.status_code == 200, replay.text
    actors = {wid for spot in replay.json()["spots"] for wid in (spot["attacker"], spot["defender"]) if wid}
    assert actors == set(wrestlers), f"Expected 4 competitors in play-by-play, got {len(actors)}"

    with b.sessions() as db:
        teams = {p.wrestler_id: p.team for p in db.get(MatchDB, match_id).participants}
    assert teams == dict(zip(wrestlers, [0, 0, 1, 1]))


def test_tag_match_result_credits_both_partners(booking_client, monkeypatch):
    b = booking_client
    wrestlers = b.roster_ids[:4]
    response = b.client.post(f"/game/shows/{b.show_id}/matches", json={
        "match_type": "tag_team",
        "participant_ids": wrestlers,
        "planned_winner_id": wrestlers[1],
    })
    assert response.status_code == 201, response.text
    rng = random.Random(0)
    monkeypatch.setattr(match_engine, "random", rng)
    monkeypatch.setattr(tag_match_simulator, "random", rng)
    tick = b.client.post(f"/game/worlds/{b.world_id}/tick")
    assert tick.status_code == 200, tick.text

    with b.sessions() as db:
        match = db.get(MatchDB, response.json()["match_id"])
        assert match.is_completed
        winning_team = next(p.team for p in match.participants if p.wrestler_id == match.winner_id)
        expected = {p.wrestler_id: p.team == winning_team for p in match.participants}
    assert sorted(expected.values()) == [False, False, True, True]

    for wrestler_id, won in expected.items():
        record = b.client.get(f"/game/wrestlers/{wrestler_id}").json()["win_loss"]
        assert record == {"wins": int(won), "losses": int(not won), "draws": 0}, wrestler_id
        performance = b.client.get(f"/game/analytics/world/{b.world_id}/wrestler/{wrestler_id}").json()
        assert (performance["wins"], performance["losses"]) == (int(won), int(not won)), wrestler_id
        assert performance["recent_matches"][0]["result"] == ("win" if won else "loss")
    leaderboard = b.client.get(f"/game/analytics/world/{b.world_id}/leaderboard").json()
    assert {row["wrestler_id"]: row["wins"] for row in leaderboard} == {w: int(won) for w, won in expected.items()}


def test_api_startup_credits_stored_tag_partner_wins(booking_client, monkeypatch):
    b = booking_client
    pinner, partner, *losers = b.roster_ids[:4]
    with b.sessions.begin() as db:
        match = MatchDB(world_id=b.world_id, match_type="tag_team", is_completed=True, winner_id=pinner)
        db.add(match)
        db.flush()
        db.add_all(MatchParticipantDB(match_id=match.id, wrestler_id=w, team=i // 2, is_winner=w == pinner)
                   for i, w in enumerate([pinner, partner, *losers]))
    monkeypatch.setattr("agent_service.database.SessionLocal", b.sessions)

    for _ in range(2):
        with TestClient(app, base_url="http://localhost"):
            pass

    records = [b.client.get(f"/game/wrestlers/{w}").json()["win_loss"]["wins"] for w in b.roster_ids[:4]]
    assert records == [1, 1, 0, 0]


@pytest.mark.parametrize("count", [2, 3, 5])
def test_book_tag_match_rejects_unsupported_counts(booking_client, count):
    b = booking_client
    response = b.client.post(f"/game/shows/{b.show_id}/matches", json={
        "match_type": "tag_team",
        "participant_ids": b.roster_ids[:count],
    })
    assert response.status_code == 400, response.text
    assert response.json()["message"] == "Tag team matches require exactly four wrestlers"
    with b.sessions() as db:
        assert db.query(MatchDB).count() == 0


@pytest.mark.parametrize(
    "match_type, count, status",
    [
        ("singles", 1, 422), ("singles", 2, 201), ("singles", 3, 400),
        ("triple_threat", 2, 400), ("triple_threat", 3, 201), ("triple_threat", 4, 400),
        ("fatal_four_way", 3, 400), ("fatal_four_way", 4, 201), ("fatal_four_way", 5, 400),
        ("cage", 2, 201), ("ladder", 3, 201), ("tables", 2, 201),
        ("hell_in_a_cell", 2, 201), ("iron_man", 2, 201),
        ("battle_royal", 5, 201), ("royal_rumble", 5, 201),
    ],
)
def test_book_match_enforces_standard_format_counts(booking_client, match_type, count, status):
    b = booking_client
    participant_ids = b.roster_ids[:count]
    response = b.client.post(f"/game/shows/{b.show_id}/matches", json={
        "match_type": match_type,
        "participant_ids": participant_ids,
    })
    assert response.status_code == status, response.text
    with b.sessions() as db:
        matches = db.query(MatchDB).all()
        if status == 201:
            match, = matches
            assert match.match_type == match_type
            assert {p.wrestler_id for p in match.participants} == set(participant_ids)
        else:
            assert matches == []


@pytest.mark.parametrize("bad_format", ["singels", "custom", ""])
@pytest.mark.parametrize("via_http", [False, True], ids=["service", "http"])
def test_book_match_rejects_unknown_format(booking_client, bad_format, via_http):
    from game_service.show_service import book_match

    b = booking_client
    participant_ids = b.roster_ids[:3]
    valid_formats = [mt.value for mt in MatchType]

    if via_http:
        response = b.client.post(f"/game/shows/{b.show_id}/matches", json={
            "match_type": bad_format,
            "participant_ids": participant_ids,
        })
        assert response.status_code == 422, response.text
        errors = response.json()["details"]["validation_errors"]
        assert any(err["field"] == "body.match_type" for err in errors)
        msg = next(err["message"] for err in errors if err["field"] == "body.match_type")
    else:
        with b.sessions() as db:
            with pytest.raises(ValueError) as exc_info:
                book_match(db, b.show_id, b.world_id, participant_ids, match_type=bad_format)
        msg = str(exc_info.value)

    for fmt in valid_formats:
        assert fmt in msg
    if bad_format:
        assert bad_format not in msg

    with b.sessions() as db:
        assert db.query(MatchDB).count() == 0
        assert db.query(ShowSegmentDB).count() == 0


@pytest.mark.parametrize("promo_type", ["worked_shoot", None], ids=["requested-type", "default-type"])
def test_book_promo(booking_client, promo_type):
    b = booking_client
    params = {"wrestler_id": b.wrestler_ids[0]}
    if promo_type is not None:
        params["promo_type"] = promo_type

    response = b.client.post(f"/game/shows/{b.show_id}/promos", params=params)
    assert response.status_code == 201, response.json()["message"]
    segment = response.json()

    with b.sessions() as db:
        show = db.get(ShowDB, b.show_id)
        stored_segment = db.get(ShowSegmentDB, segment["id"])
        promo = db.get(PromoDB, stored_segment.promo_id)
        assert segment["description"] == "Promo segment"
        assert segment["description"] != show.world_id
        assert promo.promo_type == (promo_type or "in_ring")
        assert promo.world_id == show.world_id
        assert promo.game_date == show.game_date


@pytest.mark.parametrize(
    "speaker, target, message",
    [
        ("missing", None, "Wrestler not found in this world"),
        ("outsider", None, "Wrestler not found in this world"),
        ("local", "missing", "Wrestler not found in this world"),
        ("local", "outsider", "Wrestler not found in this world"),
        ("local", "local", "Promo speaker and target must be different wrestlers"),
        ("empty", "local", "A promo target requires a speaker"),
    ],
    ids=["missing-speaker", "foreign-speaker", "missing-target", "foreign-target", "self-target", "target-alone"],
)
def test_book_promo_rejects_invalid_wrestlers(booking_client, speaker, target, message):
    b = booking_client
    ids = {"local": b.wrestler_ids[0], "outsider": b.outsider_id, "missing": "nonexistent-id", "empty": ""}
    params = {"wrestler_id": ids[speaker]}
    if target is not None:
        params["target_wrestler_id"] = ids[target]

    response = b.client.post(f"/game/shows/{b.show_id}/promos", params=params)
    assert response.status_code == 400, response.text
    assert response.json()["message"] == message
    with b.sessions() as db:
        assert db.query(PromoDB).count() == 0
        assert db.query(ShowSegmentDB).count() == 0


@pytest.mark.parametrize("alignment, role", [("heel", 0), ("face", 1)])
def test_booked_promo_turn_runs_once_and_makes_news(booking_client, alignment, role):
    from game_service.show_simulation_service import simulate_show

    b = booking_client
    wrestler_id = b.wrestler_ids[role]
    before = "face" if alignment == "heel" else "heel"
    with b.sessions.begin() as db:
        wrestler = db.get(GameWrestlerDB, wrestler_id)
        wrestler.alignment = before
        wrestler.alignment_momentum = 8
        wrestler.popularity = 50
        db.add(ContractDB(world_id=b.world_id, federation_id=b.federation_id, wrestler_id=wrestler_id,
                          start_date="2026-01-01"))

    path = f"/game/shows/{b.show_id}"
    booked = b.client.post(f"{path}/promos", params={
        "wrestler_id": b.wrestler_ids[0], "target_wrestler_id": b.wrestler_ids[1],
        "turn_wrestler_id": wrestler_id, "turn_alignment": alignment,
    })
    assert booked.status_code == 201, booked.text
    segment = booked.json()
    assert segment["promo_turn_alignment"] == alignment
    assert segment["promo_turn_wrestler_id"] == wrestler_id
    assert segment["promo_turn_result"] is None

    with b.sessions.begin() as db:
        db.autoflush = False
        show = db.get(ShowDB, b.show_id)
        world = db.get(WorldDB, b.world_id)
        assert db.get(GameWrestlerDB, wrestler_id).alignment == before
        simulate_show(db, show, world, lambda *args, **kwargs: None)
        db.flush()
        simulate_show(db, show, world, lambda *args, **kwargs: None)
        wrestler = db.get(GameWrestlerDB, wrestler_id)
        assert (wrestler.alignment, wrestler.alignment_momentum, wrestler.popularity) == (alignment, 0, 55)
        assert db.query(WrestlerHistoryDB).filter_by(
            wrestler_id=wrestler_id, event_type=f"{alignment}_turn",
        ).count() == 1
        news = db.query(WorldNewsDB).filter_by(world_id=b.world_id, category="alignment_turn").one()
        headline = news.headline

    assert b.client.get(f"{path}/card").json()["segments"][0]["promo_turn_result"] == headline


@pytest.mark.parametrize("match_scratched", [False, True])
def test_ppv_promo_turn_runs_before_match_only_if_the_ppv_goes_ahead(booking_client, monkeypatch, match_scratched):
    from game_service.show_simulation_service import simulate_show

    b = booking_client
    wrestler_id, opponent_id = b.wrestler_ids
    with b.sessions.begin() as db:
        db.get(ShowDB, b.show_id).show_type = "ppv"
        db.get(GameWrestlerDB, wrestler_id).alignment = "face"
        db.add(ContractDB(world_id=b.world_id, federation_id=b.federation_id, wrestler_id=wrestler_id,
                          start_date="2026-01-01"))

    path = f"/game/shows/{b.show_id}"
    booked = b.client.post(f"{path}/promos", params={
        "wrestler_id": wrestler_id, "turn_wrestler_id": wrestler_id, "turn_alignment": "heel",
    })
    assert booked.status_code == 201, booked.text
    match = b.client.post(f"{path}/matches", json={"participant_ids": b.wrestler_ids})
    assert match.status_code == 201, match.text

    alignments_at_bell = []
    simulate_match = match_engine.simulate_match_from_db

    def record_alignment(db, *args, **kwargs):
        alignments_at_bell.append(db.get(GameWrestlerDB, wrestler_id).alignment)
        return simulate_match(db, *args, **kwargs)

    monkeypatch.setattr(match_engine, "simulate_match_from_db", record_alignment)
    with b.sessions.begin() as db:
        db.autoflush = False
        show = db.get(ShowDB, b.show_id)
        opponent = db.get(GameWrestlerDB, opponent_id)
        opponent.is_injured = match_scratched
        simulate_show(db, show, db.get(WorldDB, b.world_id), lambda *args, **kwargs: None)
        promo = db.get(ShowSegmentDB, booked.json()["id"])
        assert show.is_canceled == match_scratched
        assert promo.is_completed != match_scratched
        assert (promo.promo_turn_result is None) == match_scratched
        assert alignments_at_bell == ([] if match_scratched else ["heel"])
        if match_scratched:
            assert db.get(GameWrestlerDB, wrestler_id).alignment == "face"
            db.flush()
            assert not db.query(WrestlerHistoryDB).filter_by(wrestler_id=wrestler_id, event_type="heel_turn").count()


@pytest.mark.parametrize("case, message", [
    ("player", "Booked promo turns are for NPC wrestlers only"),
    ("same", "Wrestler already has that alignment"),
    ("outside-promo", "Turn wrestler must be the promo speaker or target"),
    ("foreign", "Wrestler not found in this world"),
    ("invalid", "Turn alignment must be face or heel"),
    ("incomplete", "A booked promo turn requires a wrestler and an alignment"),
    ("uncontracted", "Turn wrestler must be on this federation's roster"),
])
def test_booked_promo_turn_rejects_invalid_booking(booking_client, case, message):
    b = booking_client
    speaker = b.outsider_id if case == "foreign" else b.wrestler_ids[0]
    with b.sessions.begin() as db:
        wrestler = db.get(GameWrestlerDB, b.wrestler_ids[0])
        wrestler.alignment = "face"
        wrestler.is_npc = case != "player"
        if case == "uncontracted":
            db.query(ContractDB).filter_by(wrestler_id=wrestler.id).delete()
    params = {
        "wrestler_id": speaker,
        "turn_wrestler_id": b.bench_id if case == "outside-promo" else speaker,
        "turn_alignment": {"same": "face", "invalid": "invalid-value"}.get(case, "heel"),
    }
    if case == "incomplete":
        del params["turn_wrestler_id"]
    response = b.client.post(f"/game/shows/{b.show_id}/promos", params=params)
    assert response.status_code == 400, response.text
    assert response.json()["message"] == message
    with b.sessions() as db:
        assert db.query(PromoDB).count() == db.query(ShowSegmentDB).count() == 0


def test_booked_promo_turn_does_not_run_if_wrestler_becomes_player_controlled(booking_client):
    from game_service.show_simulation_service import simulate_show

    b = booking_client
    wrestler_id = b.wrestler_ids[0]
    with b.sessions.begin() as db:
        db.add(ContractDB(world_id=b.world_id, federation_id=b.federation_id, wrestler_id=wrestler_id,
                          start_date="2026-01-01"))
    path = f"/game/shows/{b.show_id}"
    booked = b.client.post(f"{path}/promos", params={
        "wrestler_id": wrestler_id, "turn_wrestler_id": wrestler_id, "turn_alignment": "heel",
    })
    assert booked.status_code == 201, booked.text

    with b.sessions.begin() as db:
        wrestler = db.get(GameWrestlerDB, wrestler_id)
        wrestler.is_npc = False
        db.flush()
        simulate_show(db, db.get(ShowDB, b.show_id), db.get(WorldDB, b.world_id), lambda *args, **kwargs: None)
        assert wrestler.alignment == "face"
        assert db.query(WorldNewsDB).filter_by(category="alignment_turn").count() == 0

    segment = b.client.get(f"{path}/card").json()["segments"][0]
    assert segment["is_completed"] and segment["promo_turn_result"] is None


@pytest.mark.parametrize(
    "booking", ["targeted", "solo", "foreign-target", "foreign-speaker", "foreign-promo", "unlinked"],
)
def test_card_lists_booked_promo_people(booking_client, booking):
    b = booking_client
    show_path = f"/game/shows/{b.show_id}"
    speaker_id, target_id = b.wrestler_ids
    expected_speaker = {"wrestler_id": speaker_id, "name": "Wrestler 0"}
    expected_target = {"wrestler_id": target_id, "name": "Wrestler 1"} if booking == "targeted" else None

    if booking in ("targeted", "solo"):
        params = {"wrestler_id": speaker_id}
        if booking == "targeted":
            params["target_wrestler_id"] = target_id
        response = b.client.post(f"{show_path}/promos", params=params)
        assert response.status_code == 201, response.text
        assert response.json()["promo_speaker"] == expected_speaker
        assert response.json()["promo_target"] == expected_target
    else:
        with b.sessions.begin() as db:
            segment = ShowSegmentDB(show_id=b.show_id, position=1, segment_type="promo")
            if booking != "unlinked":
                segment.promo = PromoDB(
                    world_id=db.get(GameWrestlerDB, b.outsider_id).world_id
                    if booking == "foreign-promo" else b.world_id,
                    wrestler_id=b.outsider_id if booking == "foreign-speaker" else speaker_id,
                    target_wrestler_id=b.outsider_id if booking == "foreign-target" else target_id,
                    content="Promo segment",
                )
            db.add(segment)
        if booking != "foreign-target":
            expected_speaker = None

    card = b.client.get(f"{show_path}/card")
    assert card.status_code == 200, card.text
    segment, = card.json()["segments"]
    for response in (
        card,
        b.client.patch(f"{show_path}/card/order", json={"segment_order": [segment["id"]]}),
    ):
        assert response.status_code == 200, response.text
        segment, = response.json()["segments"]
        assert segment["promo_speaker"] == expected_speaker
        assert segment["promo_target"] == expected_target
        assert segment["participants"] == []


def test_match_booking_rejects_taken_card_position(booking_client):
    b = booking_client
    matches_url = f"/game/shows/{b.show_id}/matches"
    payload = {"participant_ids": b.wrestler_ids}

    first = b.client.post(matches_url, json={**payload, "segment_position": 1})
    assert first.status_code == 201, first.text
    assert first.json()["position"] == 1

    duplicate = b.client.post(matches_url, json={**payload, "segment_position": 1})
    assert duplicate.status_code == 400, duplicate.text
    assert duplicate.json()["message"] == "Card position 1 is already taken on this show"
    card_url = f"/game/shows/{b.show_id}/card"
    card = b.client.get(card_url)
    assert card.status_code == 200, card.text
    assert card.json()["segments"] == [first.json()]

    free = b.client.post(matches_url, json={**payload, "segment_position": 3})
    assert free.status_code == 201, free.text
    assert free.json()["position"] == 3

    auto = b.client.post(matches_url, json=payload)
    assert auto.status_code == 201, auto.text
    assert auto.json()["position"] == 4
    card = b.client.get(card_url)
    assert card.status_code == 200, card.text
    assert card.json()["segments"] == [first.json(), free.json(), auto.json()]

    with b.sessions() as db:
        assert db.query(MatchDB).count() == 3
        assert db.query(MatchParticipantDB).count() == 6


@pytest.mark.parametrize("kind", ["matches", "promos"])
def test_booking_rejects_completed_show(booking_client, kind):
    b = booking_client
    with b.sessions.begin() as db:
        db.get(ShowDB, b.show_id).is_completed = True

    kwargs = ({"json": {"participant_ids": b.wrestler_ids}} if kind == "matches"
              else {"params": {"wrestler_id": b.wrestler_ids[0]}})
    response = b.client.post(f"/game/shows/{b.show_id}/{kind}", **kwargs)
    assert response.status_code == 400, response.text
    assert response.json()["message"] == "Cannot book segments on a completed show"

    with b.sessions() as db:
        for model in (ShowSegmentDB, MatchDB, MatchParticipantDB, PromoDB):
            assert db.query(model).count() == 0


def test_reorder_card_rejects_completed_show(booking_client):
    b = booking_client
    with b.sessions.begin() as db:
        db.get(ShowDB, b.show_id).is_completed = True
        segments = [ShowSegmentDB(show_id=b.show_id, position=i, segment_type="promo") for i in (1, 2)]
        db.add_all(segments)
        db.flush()
        first, second = [s.id for s in segments]

    card_url = f"/game/shows/{b.show_id}/card"
    response = b.client.patch(f"{card_url}/order", json={"segment_order": [second, first]})
    assert response.status_code == 400, response.text
    assert response.json()["message"] == "Cannot reorder segments on a completed show"

    card = b.client.get(card_url)
    assert card.status_code == 200, card.text
    assert [(s["id"], s["position"]) for s in card.json()["segments"]] == [(first, 1), (second, 2)]


def _book_removal_test_segment(b, kind, show_id=None, wrestlers=None):
    url = f"/game/shows/{show_id or b.show_id}/{kind}"
    if kind == "matches":
        response = b.client.post(url, json={"participant_ids": wrestlers or b.wrestler_ids})
    else:
        response = b.client.post(url, params={"wrestler_id": b.wrestler_ids[0]})
    assert response.status_code == 201, response.text
    segment = response.json()
    if kind == "promos":
        with b.sessions() as db:
            segment["promo_id"] = db.get(ShowSegmentDB, segment["id"]).promo_id
            assert db.get(PromoDB, segment["promo_id"]) is not None
    return segment


def test_remove_match_then_tick_runs_only_remaining_bout(booking_client):
    b = booking_client
    removed = _book_removal_test_segment(b, "matches")
    remaining = _book_removal_test_segment(b, "matches", wrestlers=b.roster_ids[2:4])
    url = f"/game/shows/{b.show_id}"

    response = b.client.delete(f"{url}/segments/{removed['id']}")
    assert response.status_code == 204, response.text
    assert response.content == b""
    card = b.client.get(f"{url}/card").json()
    assert [(s["id"], s["position"]) for s in card["segments"]] == [(remaining["id"], remaining["position"])]

    tick = b.client.post(f"/game/worlds/{b.world_id}/tick")
    assert tick.status_code == 200, tick.text
    with b.sessions() as db:
        assert db.get(ShowDB, b.show_id).is_completed
        assert db.get(ShowSegmentDB, remaining["id"]).is_completed
        assert db.get(MatchDB, remaining["match_id"]).is_completed
        assert db.get(ShowSegmentDB, removed["id"]) is None
        assert db.get(MatchDB, removed["match_id"]) is None
        assert db.query(MatchParticipantDB).filter_by(match_id=removed["match_id"]).count() == 0
        assert all(db.get(GameWrestlerDB, w).win_streak == 0 for w in b.wrestler_ids)


def test_remove_promo_leaves_other_show_and_preserves_empty_show_cancellation(booking_client):
    b = booking_client
    removed = _book_removal_test_segment(b, "promos")
    with b.sessions.begin() as db:
        other_show = ShowDB(world_id=b.world_id, federation_id=b.federation_id,
                            name="Other Show", game_date="2026-01-06")
        db.add(other_show)
        db.flush()
        other_show_id = other_show.id
        db.get(GameFederationDB, b.federation_id).weekly_revenue = 123
    other = _book_removal_test_segment(b, "promos", other_show_id)

    response = b.client.delete(f"/game/shows/{b.show_id}/segments/{removed['id']}")
    assert response.status_code == 204, response.text
    with b.sessions() as db:
        assert not db.get(ShowDB, b.show_id).is_canceled
        assert db.get(ShowSegmentDB, removed["id"]) is None
        assert db.get(PromoDB, removed["promo_id"]) is None
        assert db.get(ShowSegmentDB, other["id"]).position == 1
        assert db.get(PromoDB, other["promo_id"]) is not None

    tick = b.client.post(f"/game/worlds/{b.world_id}/tick")
    assert tick.status_code == 200, tick.text
    with b.sessions() as db:
        show = db.get(ShowDB, b.show_id)
        assert show.is_canceled and not show.is_completed
        assert show.attendance == show.gate_revenue == 0
        assert db.get(GameFederationDB, b.federation_id).weekly_revenue == 123


@pytest.mark.parametrize("scope", ["other-show", "other-world"])
def test_remove_segment_rejects_segment_on_another_card(booking_client, scope):
    b = booking_client
    with b.sessions.begin() as db:
        fed = db.get(GameFederationDB, b.federation_id)
        if scope == "other-world":
            world = db.query(WorldDB).filter_by(name="Other World").one()
            fed = GameFederationDB(world_id=world.id, name="Other Federation")
            db.add(fed)
            db.flush()
        other_show = ShowDB(world_id=fed.world_id, federation_id=fed.id,
                            name="Other Show", game_date="2026-01-06")
        db.add(other_show)
        db.flush()
        segment = ShowSegmentDB(show_id=other_show.id, position=1, segment_type="promo")
        db.add(segment)
        db.flush()
        segment_id = segment.id

    response = b.client.delete(f"/game/shows/{b.show_id}/segments/{segment_id}")
    assert response.status_code == 404, response.text
    assert response.json()["message"] == "Segment not found on this show"
    with b.sessions() as db:
        assert db.get(ShowSegmentDB, segment_id) is not None


def test_remove_segment_requires_show_owner(booking_client):
    b = booking_client
    segment = _book_removal_test_segment(b, "matches")
    with b.sessions.begin() as db:
        outsider = UserDB(username="spectator", email="spectator@example.test", password_hash="unused")
        db.add(outsider)
        db.flush()
        token = create_access_token({"sub": outsider.id})

    response = b.client.delete(f"/game/shows/{b.show_id}/segments/{segment['id']}",
                               headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403, response.text
    with b.sessions() as db:
        assert db.get(ShowSegmentDB, segment["id"]) is not None
        assert db.get(MatchDB, segment["match_id"]) is not None


@pytest.mark.parametrize("status", ["completed", "canceled"])
def test_remove_segment_rejects_closed_show(booking_client, status):
    b = booking_client
    segment = _book_removal_test_segment(b, "promos")
    with b.sessions.begin() as db:
        setattr(db.get(ShowDB, b.show_id), f"is_{status}", True)

    response = b.client.delete(f"/game/shows/{b.show_id}/segments/{segment['id']}")
    assert response.status_code == 400, response.text
    assert response.json()["message"] == f"Cannot remove segments on a {status} show"
    with b.sessions() as db:
        assert db.get(ShowSegmentDB, segment["id"]) is not None
        assert db.get(PromoDB, segment["promo_id"]) is not None


@pytest.mark.parametrize(("kind", "completed_row"), [
    ("matches", ShowSegmentDB),
    ("matches", MatchDB),
    ("promos", ShowSegmentDB),
])
def test_remove_segment_rejects_completed_booking_on_pending_show(booking_client, kind, completed_row):
    b = booking_client
    segment = _book_removal_test_segment(b, kind)
    with b.sessions.begin() as db:
        completed_id = segment["id"] if completed_row is ShowSegmentDB else segment["match_id"]
        db.get(completed_row, completed_id).is_completed = True

    response = b.client.delete(f"/game/shows/{b.show_id}/segments/{segment['id']}")
    assert response.status_code == 400, response.text
    assert response.json()["message"] == "Cannot remove a completed segment"
    with b.sessions() as db:
        assert not db.get(ShowDB, b.show_id).is_completed
        assert db.get(ShowSegmentDB, segment["id"]) is not None
        if kind == "matches":
            assert db.get(MatchDB, segment["match_id"]) is not None
        else:
            assert db.get(PromoDB, segment["promo_id"]) is not None


@pytest.mark.parametrize("case", ["subset", "empty", "duplicate", "extra", "unknown", "other-show"])
def test_reorder_card_rejects_incomplete_permutation(booking_client, case):
    b = booking_client
    with b.sessions.begin() as db:
        show = db.get(ShowDB, b.show_id)
        other = ShowDB(world_id=show.world_id, federation_id=show.federation_id,
                       name="Other Show", game_date=show.game_date)
        db.add(other)
        db.flush()
        segments = [ShowSegmentDB(show_id=b.show_id, position=i, segment_type="promo") for i in (1, 2)]
        outsider = ShowSegmentDB(show_id=other.id, position=1, segment_type="promo")
        db.add_all([*segments, outsider])
        db.flush()
        first, second = [s.id for s in segments]
        outsider_id = outsider.id
    order = {
        "subset": [second], "empty": [], "duplicate": [first, first],
        "extra": [second, first, "missing"], "unknown": [second, "missing"],
        "other-show": [second, outsider_id],
    }[case]

    response = b.client.patch(f"/game/shows/{b.show_id}/card/order", json={"segment_order": order})
    assert response.status_code == 400, response.text
    assert response.json()["message"] == "Segment order must contain every show segment exactly once"
    with b.sessions() as db:
        assert [(s.id, s.position) for s in db.query(ShowSegmentDB).filter_by(show_id=b.show_id)
                .order_by(ShowSegmentDB.position)] == [(first, 1), (second, 2)]
        assert db.get(ShowSegmentDB, outsider_id).position == 1


@pytest.mark.parametrize("count", [0, 2])
def test_reorder_card_full_permutation(booking_client, count):
    b = booking_client
    with b.sessions.begin() as db:
        segments = [ShowSegmentDB(show_id=b.show_id, position=i + 1, segment_type="promo")
                    for i in range(count)]
        db.add_all(segments)
        db.flush()
        order = [s.id for s in reversed(segments)]

    response = b.client.patch(f"/game/shows/{b.show_id}/card/order", json={"segment_order": order})
    assert response.status_code == 200, response.text
    expected = list(zip(order, range(1, count + 1)))
    assert [(s["id"], s["position"]) for s in response.json()["segments"]] == expected
    with b.sessions() as db:
        assert [(s.id, s.position) for s in db.query(ShowSegmentDB).filter_by(show_id=b.show_id)
                .order_by(ShowSegmentDB.position)] == expected


@pytest.mark.parametrize(
    "match_type, count, teams",
    [("singles", 2, [None, None]), ("tag_team", 4, [0, 0, 1, 1])],
    ids=["singles", "tag-team"],
)
def test_booked_match_lists_participants(booking_client, match_type, count, teams):
    b = booking_client
    booked_ids = list(reversed(b.roster_ids[:count]))
    response = b.client.post(f"/game/shows/{b.show_id}/matches",
                             json={"participant_ids": booked_ids, "match_type": match_type})
    assert response.status_code == 201, response.text
    segment = response.json()
    with b.sessions() as db:
        names = {w.id: w.name for w in db.query(GameWrestlerDB)}
    expected = [{"wrestler_id": wid, "name": names[wid], "role": "competitor", "team": team}
                for wid, team in zip(booked_ids, teams)]
    assert segment["participants"] == expected

    card = b.client.get(f"/game/shows/{b.show_id}/card")
    assert card.status_code == 200, card.text
    assert card.json()["segments"] == [segment]

    match = b.client.get(f"/game/matches/{segment['match_id']}")
    assert match.status_code == 200, match.text
    assert match.json()["participants"] == expected


@pytest.mark.parametrize("is_completed, teams", [(False, [0, 0, 1, 1]), (True, [0, 1, 2, 3])],
                         ids=["unplayed", "completed"])
def test_legacy_tag_booking_lists_booked_teams(booking_client, is_completed, teams):
    b = booking_client
    response = b.client.post(f"/game/shows/{b.show_id}/matches",
                             json={"participant_ids": b.roster_ids[:4], "match_type": "tag_team"})
    assert response.status_code == 201, response.text
    match_id = response.json()["match_id"]
    with b.sessions() as db:
        rows = db.query(MatchParticipantDB).filter_by(match_id=match_id).order_by(MatchParticipantDB.id)
        for position, row in enumerate(rows):
            row.team = position
        db.get(MatchDB, match_id).is_completed = is_completed
        db.commit()

    card = b.client.get(f"/game/shows/{b.show_id}/card").json()
    assert [p["team"] for p in card["segments"][0]["participants"]] == teams
    match = b.client.get(f"/game/matches/{match_id}").json()
    assert [p["team"] for p in match["participants"]] == teams


def test_promo_segment_has_no_participants(booking_client):
    b = booking_client
    response = b.client.post(f"/game/shows/{b.show_id}/promos", params={"wrestler_id": b.bench_id})
    assert response.status_code == 201, response.text
    assert response.json()["participants"] == []


def _played_singles(b):
    response = b.client.post(f"/game/shows/{b.show_id}/matches", json={"participant_ids": b.roster_ids[:2]})
    assert response.status_code == 201, response.text
    match_id = response.json()["match_id"]
    tick = b.client.post(f"/game/worlds/{b.world_id}/tick")
    assert tick.status_code == 200, tick.text
    return match_id


def test_play_by_play_carries_the_booth_call(booking_client, monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    b = booking_client
    match_id = _played_singles(b)

    full = b.client.get(f"/game/matches/{match_id}/play-by-play")
    assert full.status_code == 200, full.text
    body = full.json()
    assert [spot["index"] for spot in body["spots"]] == list(range(len(body["spots"])))
    commentary = body["commentary"]
    assert commentary["source"] == "template"
    assert {"pbp", "color"} <= set(commentary["team"])
    assert commentary["lines"] and commentary["recap"]
    assert all(0 <= line["spot_index"] < len(body["spots"]) for line in commentary["lines"])

    highlights = b.client.get(f"/game/matches/{match_id}/play-by-play?highlights_only=true").json()
    assert highlights["commentary"] == commentary
    for spot in highlights["spots"]:
        assert body["spots"][spot["index"]]["tick"] == spot["tick"]
    with b.sessions() as db:
        assert db.get(MatchDB, match_id).commentary == commentary


def test_viewing_a_match_never_calls_the_llm(booking_client, monkeypatch, fake_llm):
    from game_service import llm_policy
    from models.game_models import WorldDB

    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    b = booking_client
    match_id = _played_singles(b)
    with b.sessions.begin() as db:
        llm_policy.set_settings(db.get(WorldDB, b.world_id), {"mode": "full"})
    monkeypatch.setenv("LLMFED_USE_LLM", "1")

    response = b.client.get(f"/game/matches/{match_id}/play-by-play")
    assert response.status_code == 200, response.text
    assert response.json()["commentary"]["source"] == "template"
    assert fake_llm.calls == []


def test_play_by_play_still_answers_when_the_booth_fails(booking_client, monkeypatch):
    from game_service import commentary_service

    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    b = booking_client
    match_id = _played_singles(b)

    def broken(*_args, **_kwargs):
        raise RuntimeError("booth down")

    monkeypatch.setattr(commentary_service, "build_commentary", broken)
    response = b.client.get(f"/game/matches/{match_id}/play-by-play")
    assert response.status_code == 200, response.text
    assert response.json()["commentary"] is None and response.json()["spots"]


def test_show_listings_count_booked_segments_but_not_empty_slots(booking_client):
    """An empty card is cancelled on its day, so the listings say how much is booked."""
    b = booking_client
    with b.sessions.begin() as db:
        empty = ShowDB(world_id=b.world_id, federation_id=b.federation_id, name="Only Slots", game_date="2026-01-06")
        db.add(empty)
        db.flush()
        db.add(ShowSegmentDB(show_id=empty.id, position=1, segment_type="match", slot={"match_type": "singles"}))
        empty_id = empty.id
    booked = b.client.post(f"/game/shows/{b.show_id}/matches", json={"participant_ids": b.wrestler_ids})
    assert booked.status_code == 201, booked.text

    federation = b.client.get(f"/game/federations/{b.federation_id}/shows", params={"order": "booking"})
    assert federation.status_code == 200, federation.text
    counts = {show["id"]: show["booked_segments"] for show in federation.json()}
    assert counts == {b.show_id: 1, empty_id: 0}

    world = b.client.get(f"/worlds/{b.world_id}/shows")
    assert world.status_code == 200, world.text
    assert {show["id"]: show["booked_segments"] for show in world.json()} == counts


def test_spectator_can_page_booked_cards_without_empty_slots_or_other_worlds(booking_client):
    b = booking_client
    with b.sessions.begin() as db:
        spectator = UserDB(username="spectator", email="spectator@example.test", password_hash="unused", role="viewer")
        other_world = WorldDB(name="Unwatched World")
        db.add_all([spectator, other_world])
        db.flush()
        headers = {"Authorization": f"Bearer {create_access_token({'sub': spectator.id})}"}
        db.add(WorldSpectatorDB(world_id=b.world_id, user_id=spectator.id))
        other_fed = GameFederationDB(world_id=other_world.id, name="Unwatched Federation")
        db.add(other_fed)
        db.flush()
        shows = [
            ShowDB(world_id=b.world_id, federation_id=b.federation_id, name="Preset Only", game_date="2026-02-01"),
            ShowDB(world_id=b.world_id, federation_id=b.federation_id, name="Canceled", game_date="2026-03-01",
                   is_canceled=True),
            ShowDB(world_id=other_world.id, federation_id=other_fed.id, name="Other Card", game_date="2026-04-01"),
        ]
        db.add_all(shows)
        db.flush()
        db.add(ShowSegmentDB(show_id=shows[0].id, position=1, segment_type="match", slot={"match_type": "singles"}))
        for show in shows[1:]:
            db.add(ShowSegmentDB(show_id=show.id, position=1, segment_type="promo"))

    booked = b.client.post(f"/game/shows/{b.show_id}/matches", json={"participant_ids": b.wrestler_ids})
    assert booked.status_code == 201, booked.text
    listing = f"/worlds/{b.world_id}/shows"
    params = {"status": "upcoming", "booked_only": True, "include_counts": True, "limit": 1}
    page = b.client.get(listing, headers=headers, params=params)
    assert page.status_code == 200, page.text
    assert [show["id"] for show in page.json()["shows"]] == [b.show_id]
    assert page.json()["counts"]["upcoming"] == 1
    assert b.client.get(listing, headers=headers, params={**params, "offset": 1}).json()["shows"] == []

    card = b.client.get(f"/game/shows/{b.show_id}/card", headers=headers)
    assert card.status_code == 200, card.text
    assert card.json()["segments"][0]["segment_type"] == "match"


def test_patch_match_segment_updates_in_place_and_preserves_position(booking_client):
    b = booking_client
    with b.sessions.begin() as db:
        belt = ChampionshipDB(
            world_id=b.world_id, federation_id=b.federation_id, name="World Title",
            current_holder_id=b.roster_ids[0], is_active=True,
        )
        db.add(belt)
        db.flush()
        belt_id = belt.id

    base = f"/game/shows/{b.show_id}"
    p1 = b.client.post(f"{base}/promos", params={"wrestler_id": b.roster_ids[4]})
    m1 = b.client.post(f"{base}/matches", json={
        "participant_ids": b.roster_ids[:2], "match_type": "singles", "stipulation": "No DQ",
    })
    p2 = b.client.post(f"{base}/promos", params={"wrestler_id": b.roster_ids[3]})
    assert p1.status_code == m1.status_code == p2.status_code == 201
    seg_id = m1.json()["id"]

    updated = b.client.patch(f"{base}/segments/{seg_id}", json={
        "participant_ids": [b.roster_ids[0], b.roster_ids[2]],
        "match_type": "cage",
        "stipulation": "Steel Cage",
        "is_title_match": True,
        "championship_id": belt_id,
        "planned_winner_id": b.roster_ids[2],
        "planned_finish": "submission",
    })
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["id"] == seg_id
    assert body["position"] == 2
    assert [p["wrestler_id"] for p in body["participants"]] == [b.roster_ids[0], b.roster_ids[2]]
    assert body["match_type"] == "cage"
    assert body["stipulation"] == "Steel Cage"
    assert body["is_title_match"] is True
    assert body["championship_id"] == belt_id
    assert body["planned_winner_id"] == b.roster_ids[2]
    assert body["planned_finish"] == "submission"

    card = b.client.get(f"{base}/card").json()["segments"]
    assert [s["id"] for s in card] == [p1.json()["id"], seg_id, p2.json()["id"]]
    assert [s["position"] for s in card] == [1, 2, 3]


def test_patch_promo_and_angle_segments_in_place_with_surprise_privacy(booking_client):
    from game_service import surprise_service

    b = booking_client
    with b.sessions.begin() as db:
        for wid in b.roster_ids:
            db.add(ContractDB(
                world_id=b.world_id, federation_id=b.federation_id, wrestler_id=wid,
                salary_weekly=1000, start_date="2026-01-01", end_date="2027-01-01",
            ))
        w0 = db.get(GameWrestlerDB, b.roster_ids[0])
        w0.alignment = "face"
        w0.last_booked_date = None  # eligible for debut surprise
        viewer = UserDB(username="fan", email="fan@example.test", password_hash="unused", role="viewer")
        db.add(viewer)
        db.flush()
        db.add(WorldSpectatorDB(world_id=b.world_id, user_id=viewer.id))
        viewer_headers = {"Authorization": f"Bearer {create_access_token({'sub': viewer.id})}"}

    base = f"/game/shows/{b.show_id}"
    promo = b.client.post(f"{base}/promos", params={"wrestler_id": b.roster_ids[1]})
    angle = b.client.post(f"{base}/angles", json={
        "kind": "backstage", "wrestler_id": b.roster_ids[0], "target_wrestler_id": b.roster_ids[2],
    })
    assert promo.status_code == angle.status_code == 201

    patched_promo = b.client.patch(f"{base}/segments/{promo.json()['id']}", json={
        "wrestler_id": b.roster_ids[0],
        "target_wrestler_id": b.roster_ids[1],
        "turn_wrestler_id": b.roster_ids[0],
        "turn_alignment": "heel",
    })
    assert patched_promo.status_code == 200, patched_promo.text
    assert patched_promo.json()["promo_speaker"]["wrestler_id"] == b.roster_ids[0]
    assert patched_promo.json()["promo_target"]["wrestler_id"] == b.roster_ids[1]
    assert patched_promo.json()["promo_turn_alignment"] == "heel"

    patched_angle = b.client.patch(f"{base}/segments/{angle.json()['id']}", json={
        "angle_kind": "attack",
        "wrestler_id": b.roster_ids[0],
        "target_wrestler_id": b.roster_ids[3],
        "surprise": True,
    })
    assert patched_angle.status_code == 200, patched_angle.text
    assert patched_angle.json()["segment_type"] == "angle"
    assert patched_angle.json()["angle_kind"] == "attack"
    assert patched_angle.json()["surprise_type"] == "debut"
    assert patched_angle.json()["promo_target"]["wrestler_id"] == b.roster_ids[3]

    # Public viewer cannot see the surprise cast on GET /card.
    public_card = b.client.get(f"{base}/card", headers=viewer_headers)
    assert public_card.status_code == 200
    public_angle = next(s for s in public_card.json()["segments"] if s["id"] == angle.json()["id"])
    assert public_angle["description"] == surprise_service.HIDDEN_DESCRIPTION
    assert public_angle["promo_speaker"] is None
    assert public_angle["surprise_type"] is None
    assert public_angle["partners"] is None and public_angle["against"] is None and public_angle["ends"] is None


def test_patch_segment_rejects_completed_or_canceled_show_and_completed_segment(booking_client):
    b = booking_client
    base = f"/game/shows/{b.show_id}"
    m1 = b.client.post(f"{base}/matches", json={"participant_ids": b.roster_ids[:2]})
    assert m1.status_code == 201
    seg_id = m1.json()["id"]

    with b.sessions.begin() as db:
        db.get(ShowSegmentDB, seg_id).is_completed = True
    res = b.client.patch(f"{base}/segments/{seg_id}", json={"stipulation": "No DQ"})
    assert res.status_code == 400
    assert "completed" in res.text.lower()

    with b.sessions.begin() as db:
        db.get(ShowSegmentDB, seg_id).is_completed = False
        db.get(ShowDB, b.show_id).is_canceled = True
    res = b.client.patch(f"{base}/segments/{seg_id}", json={"stipulation": "No DQ"})
    assert res.status_code == 400
    assert "canceled" in res.text.lower()

    with b.sessions.begin() as db:
        show = db.get(ShowDB, b.show_id)
        show.is_canceled = False
        show.is_completed = True
    res = b.client.patch(f"{base}/segments/{seg_id}", json={"stipulation": "No DQ"})
    assert res.status_code == 400
    assert "completed" in res.text.lower()


def test_patch_segment_enforces_ownership_and_joint_show_half_card(booking_client):
    from models.game_models import PromoterDealDB

    b = booking_client
    with b.sessions.begin() as db:
        guest_fed = GameFederationDB(world_id=b.world_id, name="Guest Fed")
        guest_user = UserDB(username="guest", email="guest@example.test", password_hash="unused")
        outsider_user = UserDB(username="other", email="other@example.test", password_hash="unused")
        db.add_all([guest_fed, guest_user, outsider_user])
        db.flush()
        db.add(PlayerDB(user_id=guest_user.id, world_id=b.world_id, player_type="promoter", federation_id=guest_fed.id))
        db.query(ContractDB).filter(ContractDB.wrestler_id.in_(b.roster_ids[2:4])).update({"federation_id": guest_fed.id})
        db.add(PromoterDealDB(
            world_id=b.world_id, proposer_federation_id=b.federation_id, partner_federation_id=guest_fed.id,
            kind="supershow", status="active", show_id=b.show_id,
            proposed_on="2026-01-04", respond_by="2026-01-11",
            terms={
                "host_federation_id": b.federation_id,
                "guest_federation_id": guest_fed.id,
                "segments_each": 2,
                "guest_share": 50,
            },
        ))
        guest_fed_id = guest_fed.id
        guest_headers = {"Authorization": f"Bearer {create_access_token({'sub': guest_user.id})}"}
        outsider_headers = {"Authorization": f"Bearer {create_access_token({'sub': outsider_user.id})}"}

    base = f"/game/shows/{b.show_id}"
    host_seg = b.client.post(f"{base}/matches", json={"participant_ids": b.roster_ids[:2]})
    guest_seg = b.client.post(f"{base}/matches", json={"participant_ids": b.roster_ids[2:4]}, headers=guest_headers)
    assert host_seg.status_code == guest_seg.status_code == 201

    # Outsider gets 403
    assert b.client.patch(f"{base}/segments/{host_seg.json()['id']}", json={"stipulation": "No DQ"},
                          headers=outsider_headers).status_code == 403
    # Guest cannot edit host's segment
    assert b.client.patch(f"{base}/segments/{host_seg.json()['id']}", json={"stipulation": "No DQ"},
                          headers=guest_headers).status_code == 403
    # Host cannot edit guest's segment
    assert b.client.patch(f"{base}/segments/{guest_seg.json()['id']}", json={"stipulation": "No DQ"}).status_code == 403

    # Guest can edit their own segment and booked_by_federation_id is preserved
    ok = b.client.patch(f"{base}/segments/{guest_seg.json()['id']}", json={"stipulation": "Tables"},
                        headers=guest_headers)
    assert ok.status_code == 200, ok.text
    assert ok.json()["stipulation"] == "Tables"
    assert ok.json()["booked_by_federation_id"] == guest_fed_id


def test_patch_match_revalidates_fulfilled_wrestler_request(booking_client):
    from game_service import intent_service
    from models.game_models import WrestlerIntentDB

    b = booking_client
    base = f"/game/shows/{b.show_id}"
    m1 = b.client.post(f"{base}/matches", json={"participant_ids": [b.roster_ids[0], b.roster_ids[1]]})
    assert m1.status_code == 201
    seg_id = m1.json()["id"]

    with b.sessions.begin() as db:
        intent = WrestlerIntentDB(
            id="req-edit", world_id=b.world_id, federation_id=b.federation_id,
            wrestler_id=b.roster_ids[0], intent_type="match_request",
            target_wrestler_id=b.roster_ids[1], source="agent",
            status="granted", created_date="2026-01-03", resolved_date="2026-01-03",
        )
        db.add(intent)
        db.flush()
        intent_service.mark_fulfilled(db, intent, "2026-01-04", show_id=b.show_id, segment_id=seg_id)

    # Editing stipulation while keeping both wrestlers keeps the intent fulfilled.
    keep = b.client.patch(f"{base}/segments/{seg_id}", json={"stipulation": "No DQ"})
    assert keep.status_code == 200
    with b.sessions() as db:
        intent = db.get(WrestlerIntentDB, "req-edit")
        assert intent.status == "fulfilled"
        assert intent.payload["segment_id"] == seg_id

    # Replacing the requester reopens the intent to granted with no orphaned link.
    swap = b.client.patch(f"{base}/segments/{seg_id}", json={"participant_ids": [b.roster_ids[2], b.roster_ids[3]]})
    assert swap.status_code == 200
    with b.sessions() as db:
        intent = db.get(WrestlerIntentDB, "req-edit")
        assert intent.status == "granted"
        assert "segment_id" not in (intent.payload or {})
        assert "show_id" not in (intent.payload or {})


def test_get_match_redacts_planned_outcome_until_completed(booking_client):
    b = booking_client
    planned_winner_id, opponent_id = b.wrestler_ids
    with b.sessions.begin() as db:
        rival = UserDB(username="rival", email="rival@example.test", password_hash="unused")
        db.add(rival)
        db.flush()
        db.add(WorldSpectatorDB(world_id=b.world_id, user_id=rival.id))
        rival_headers = {"Authorization": f"Bearer {create_access_token({'sub': rival.id})}"}

    booked = b.client.post(f"/game/shows/{b.show_id}/matches", json={
        "participant_ids": [planned_winner_id, opponent_id],
        "match_type": "singles",
        "stipulation": "No DQ",
        "planned_winner_id": planned_winner_id,
        "planned_finish": "submission",
    })
    assert booked.status_code == 201, booked.text
    match_id = booked.json()["match_id"]

    rival_response = b.client.get(f"/game/matches/{match_id}", headers=rival_headers)
    assert rival_response.status_code == 200, rival_response.text
    rival_data = rival_response.json()
    assert rival_data["is_completed"] is False
    assert rival_data["winner_id"] is None
    assert rival_data["finish_type"] is None
    assert rival_data["finish_description"] is None
    assert rival_data["match_type"] == "singles"
    assert rival_data["stipulation"] == "No DQ"
    assert [p["wrestler_id"] for p in rival_data["participants"]] == [planned_winner_id, opponent_id]

    booker_response = b.client.get(f"/game/matches/{match_id}")
    assert booker_response.status_code == 200, booker_response.text
    booker_data = booker_response.json()
    assert booker_data["is_completed"] is False
    assert booker_data["winner_id"] == planned_winner_id
    assert booker_data["finish_type"] == "submission"
    assert booker_data["match_type"] == "singles"
    assert booker_data["stipulation"] == "No DQ"
    assert [p["wrestler_id"] for p in booker_data["participants"]] == [planned_winner_id, opponent_id]

    with b.sessions() as db:
        match = db.get(MatchDB, match_id)
        assert match.is_completed is False
        assert match.winner_id == planned_winner_id
        assert match.finish_type == "submission"

    tick = b.client.post(f"/game/worlds/{b.world_id}/tick")
    assert tick.status_code == 200, tick.text

    with b.sessions() as db:
        completed_match = db.get(MatchDB, match_id)
        assert completed_match.is_completed is True
        expected_winner_id = completed_match.winner_id
        expected_finish_type = completed_match.finish_type
        expected_finish_description = completed_match.finish_description

    completed = b.client.get(f"/game/matches/{match_id}", headers=rival_headers)
    assert completed.status_code == 200, completed.text
    result = completed.json()
    assert result["is_completed"] is True
    assert result["winner_id"] == expected_winner_id
    assert result["finish_type"] == expected_finish_type
    assert result["finish_description"] == expected_finish_description
    if expected_winner_id is None:
        with b.sessions.begin() as db:
            completed_match = db.get(MatchDB, match_id)
            completed_match.winner_id = planned_winner_id
            completed_match.finish_type = "submission"
            completed_match.finish_description = "Won by submission"
        decisive = b.client.get(f"/game/matches/{match_id}", headers=rival_headers)
        assert decisive.status_code == 200, decisive.text
        decisive_result = decisive.json()
        assert decisive_result["winner_id"] == planned_winner_id
        assert decisive_result["finish_type"] == "submission"
        assert decisive_result["finish_description"] == "Won by submission"
    else:
        assert result["winner_id"] in {planned_winner_id, opponent_id}
        assert result["finish_type"] is not None
        assert result["finish_description"]


@pytest.mark.parametrize("kind", ["career", "loser_leaves_town"])
def test_patch_protects_players_from_retained_stakes(booking_client, kind):
    b = booking_client
    base = f"/game/shows/{b.show_id}"
    with b.sessions.begin() as db:
        user = UserDB(username="player", email="player@example.test", password_hash="unused")
        db.add(user)
        db.flush()
        db.add(PlayerDB(user_id=user.id, world_id=b.world_id, player_type="wrestler", wrestler_id=b.bench_id))
    booked = b.client.post(f"{base}/matches", json={"participant_ids": b.wrestler_ids, "stakes": kind})
    assert booked.status_code == 201, booked.text
    seg = booked.json()["id"]
    response = b.client.patch(f"{base}/segments/{seg}", json={"participant_ids": [b.wrestler_ids[0], b.bench_id]})
    assert response.status_code == 400 and "player's wrestler" in response.text, response.text
    with b.sessions() as db:
        match = db.get(ShowSegmentDB, seg).match
        assert {p.wrestler_id for p in match.participants} == set(b.wrestler_ids)
        assert match.notes["stakes"]["kind"] == kind


def test_patch_preserves_group_cast_and_enforces_roster(booking_client):
    b = booking_client
    base = f"/game/shows/{b.show_id}"
    lead, target, partner, rival, unsigned = b.roster_ids
    with b.sessions.begin() as db:
        db.query(ContractDB).filter_by(wrestler_id=unsigned).delete()
    angle = b.client.post(f"{base}/angles", json={
        "kind": "attack", "wrestler_id": lead, "target_wrestler_id": target,
        "partners": [partner], "against": [rival], "description": "Four-way brawl",
    })
    assert angle.status_code == 201, angle.text
    assert angle.json()["partners"] == [partner] and angle.json()["against"] == [rival]
    seg = angle.json()["id"]
    patched = b.client.patch(f"{base}/segments/{seg}", json={"planned_duration_minutes": 8})
    assert patched.status_code == 200, patched.text
    with b.sessions() as db:
        saved = db.get(ShowSegmentDB, seg)
        assert saved.angle["partners"] == [partner] and saved.angle["against"] == [rival]
        assert saved.description == "Four-way brawl"
    promo = b.client.post(f"{base}/promos", params={"wrestler_id": lead})
    match = b.client.post(f"{base}/matches", json={"participant_ids": [lead, target]})
    for original, update in [(angle, {"against": [unsigned]}), (promo, {"wrestler_id": unsigned}),
                             (match, {"participant_ids": [lead, unsigned]})]:
        assert original.status_code == 201, original.text
        response = b.client.patch(f"{base}/segments/{original.json()['id']}", json=update)
        assert response.status_code == 400 and "active contract" in response.text, response.text
