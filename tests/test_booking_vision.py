from tests.conftest import make_test_async_engine
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
"""
Tests for the Promoter Vision system.

Covers: vision generation, push tiers, PPV calendar, title pipelines,
plan adaptation (injuries, departures, hot/cold acts), and career goals.
"""

import pytest
import random
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker


from models.db_models import Base
from models.game_models import (
    WorldDB, GameFederationDB, GameWrestlerDB, WrestlerStatsDB,
    BookingVisionDB, ContractDB, ChampionshipDB, MatchDB, WrestlerPushDB, PPVEventDB,
)


@pytest.fixture
async def db_session():
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(bind=engine, expire_on_commit=False)
    session = Session()
    yield session
    await session.close()


async def _create_world(db, date="2026-01-15") -> WorldDB:
    w = WorldDB(id="world1", name="Test World", current_game_date=date, current_tick=10)
    db.add(w)
    await db.flush()
    return w


async def _create_fed(db, world_id="world1", name="TestFed", **kw) -> GameFederationDB:
    import uuid
    defaults = dict(
        id=str(uuid.uuid4())[:8],
        world_id=world_id, name=name, short_name=name[:4],
        is_npc=True, prestige=50, budget=100000, tv_deal_value=10000,
        home_region="East", style="sports", is_active=True,
        weekly_revenue=0, weekly_expenses=0, momentum=50,
        ai_personality={
            "booking_style": "entertainment",
            "risk_tolerance": 50,
            "talent_priority": "mixed",
        },
    )
    defaults.update(kw)
    f = GameFederationDB(**defaults)
    db.add(f)
    await db.flush()
    return f


async def _create_wrestler(db, world_id="world1", name="Wrestler", **kw) -> GameWrestlerDB:
    import uuid
    defaults = dict(
        id=str(uuid.uuid4())[:8], world_id=world_id, name=name,
        is_npc=True, alignment="face", popularity=50, condition=100,
        morale=50, age=28, weight_class="heavyweight",
        is_active=True, is_injured=False, win_streak=0,
    )
    defaults.update(kw)
    w = GameWrestlerDB(**defaults)
    db.add(w)
    await db.flush()
    db.add(WrestlerStatsDB(
        wrestler_id=w.id,
        power=50, speed=50, technical=50, aerial=50, brawling=50,
        submission=50, stamina=50, toughness=50, charisma=50,
        mic_skill=50, psychology=50, selling=50, injury_prone=30,
    ))
    await db.flush()
    return w


async def _create_roster(db, fed, count=10):
    """Create a roster of wrestlers signed to a federation."""
    wrestlers = []
    for i in range(count):
        w = await _create_wrestler(db, name=f"Wrestler_{i}", popularity=random.randint(20, 90))
        db.add(ContractDB(
            world_id="world1", wrestler_id=w.id, federation_id=fed.id,
            status="active", salary_weekly=1000, start_date="2026-01-01",
        ))
        wrestlers.append(w)
    await db.flush()
    return wrestlers


# =========================================================================
# Vision Generation
# =========================================================================

class TestVisionGeneration:
    async def test_vision_created_with_push_tiers(self, db_session):
        random.seed(42)
        await _create_world(db_session)
        fed = await _create_fed(db_session)
        roster = await _create_roster(db_session, fed, count=10)

        champ = ChampionshipDB(
            world_id="world1", federation_id=fed.id, name="Title",
            current_holder_id=roster[0].id, is_active=True,
        )
        db_session.add(champ)
        await db_session.flush()

        from game_service.booking_vision_service import generate_federation_vision
        vision = await generate_federation_vision(db_session, fed, roster)

        assert vision is not None
        assert vision.identity is not None
        assert vision.long_term_goal is not None
        assert vision.push_tiers is not None

        # Should have wrestlers in multiple tiers
        tiers = vision.push_tiers
        total_assigned = sum(len(v) for v in tiers.values())
        assert total_assigned == 10  # All wrestlers placed

        # Should have at least 2 main eventers
        assert len(tiers.get("main_event", [])) >= 2

    async def test_vision_creates_push_records(self, db_session):
        random.seed(42)
        await _create_world(db_session)
        fed = await _create_fed(db_session)
        roster = await _create_roster(db_session, fed, count=8)

        from game_service.booking_vision_service import generate_federation_vision
        await generate_federation_vision(db_session, fed, roster)

        push_records = list((await db_session.scalars(select(WrestlerPushDB).where(WrestlerPushDB.federation_id == fed.id))).all())
        assert len(push_records) == 8

    async def test_vision_has_title_pipeline(self, db_session):
        random.seed(42)
        await _create_world(db_session)
        fed = await _create_fed(db_session)
        roster = await _create_roster(db_session, fed, count=10)

        champ = ChampionshipDB(
            world_id="world1", federation_id=fed.id, name="World Title",
            current_holder_id=roster[0].id, is_active=True,
        )
        db_session.add(champ)
        await db_session.flush()

        from game_service.booking_vision_service import generate_federation_vision
        vision = await generate_federation_vision(db_session, fed, roster)

        assert champ.id in vision.title_pipelines
        pipeline = vision.title_pipelines[champ.id]
        assert pipeline["current_holder"] == roster[0].id
        assert len(pipeline["next_challengers"]) > 0
        assert pipeline["planned_reign_weeks"] > 0

    async def test_vision_has_planned_storylines(self, db_session):
        random.seed(42)
        await _create_world(db_session)
        fed = await _create_fed(db_session)
        roster = await _create_roster(db_session, fed, count=10)

        from game_service.booking_vision_service import generate_federation_vision
        vision = await generate_federation_vision(db_session, fed, roster)

        assert len(vision.planned_storylines) > 0
        for sl in vision.planned_storylines:
            assert len(sl["wrestler_ids"]) >= 2
            assert sl["status"] == "penciled"

    async def test_workrate_style_prioritizes_in_ring(self, db_session):
        """Workrate feds should put wrestlers with high technical/psychology on top."""
        random.seed(42)
        await _create_world(db_session)
        fed = await _create_fed(db_session, ai_personality={
            "booking_style": "workrate",
            "risk_tolerance": 50,
            "talent_priority": "mixed",
        })

        # Create a charisma monster and a ring technician
        charisma_guy = await _create_wrestler(db_session, name="Charisma", popularity=80)
        # Override stats for charisma guy
        stats = (await db_session.scalars(select(WrestlerStatsDB).where(WrestlerStatsDB.wrestler_id == charisma_guy.id))).first()
        stats.charisma = 90
        stats.mic_skill = 90
        stats.technical = 30
        stats.psychology = 30
        stats.selling = 30

        tech_guy = await _create_wrestler(db_session, name="Technician", popularity=40)
        stats2 = (await db_session.scalars(select(WrestlerStatsDB).where(WrestlerStatsDB.wrestler_id == tech_guy.id))).first()
        stats2.technical = 90
        stats2.psychology = 90
        stats2.selling = 90
        stats2.charisma = 30

        roster = [charisma_guy, tech_guy]
        for w in roster:
            db_session.add(ContractDB(
                world_id="world1", wrestler_id=w.id, federation_id=fed.id,
                status="active", salary_weekly=1000, start_date="2026-01-01",
            ))
        await db_session.flush()

        from game_service.booking_vision_service import generate_federation_vision
        vision = await generate_federation_vision(db_session, fed, roster)

        # Technician should be in main event for workrate fed
        main_eventers = vision.push_tiers.get("main_event", [])
        assert tech_guy.id in main_eventers


# =========================================================================
# PPV Calendar
# =========================================================================

class TestPPVCalendar:
    @pytest.mark.parametrize("challenger_count", [0, 1, 3])
    @pytest.mark.parametrize("holder_state", ["vacant", "held", "stale-vision", "filled-before-show"])
    async def test_plan_and_book_ppv_title_match(self, db_session, challenger_count, holder_state):
        from game_service.ppv_calendar_service import plan_ppv_card_from_vision
        from game_service.show_service import create_show, npc_book_card

        world = await _create_world(db_session)
        fed = await _create_fed(db_session)
        holder, *challengers = await _create_roster(db_session, fed, count=4)
        starts_held = holder_state in ("held", "stale-vision")
        champ = ChampionshipDB(
            world_id=world.id, federation_id=fed.id, name="World title",
            current_holder_id=holder.id if starts_held else None,
        )
        ppv = PPVEventDB(world_id=world.id, federation_id=fed.id, name="PPV", scheduled_date="2026-03-15")
        db_session.add_all([champ, ppv])
        await db_session.flush()
        challenger_ids = [w.id for w in challengers[:challenger_count]]
        vision = BookingVisionDB(title_pipelines={
            champ.id: {
                "current_holder": holder.id if holder_state == "held" else None,
                "next_challengers": challenger_ids,
            },
        })
        await plan_ppv_card_from_vision(db_session, ppv, vision)

        if holder_state == "held" and challenger_ids:
            expected_pair = [holder.id, challenger_ids[0]]
        elif not starts_held and len(challenger_ids) >= 2:
            expected_pair = challenger_ids[:2]
        else:
            assert not ppv.planned_main_event
            return
        assert ppv.planned_main_event.get("title_id") == champ.id
        assert ppv.planned_main_event["wrestler_ids"] == expected_pair
        assert ppv.planned_main_event["status"] == "penciled"

        if holder_state == "filled-before-show":
            champ.current_holder_id = holder.id
        show = await create_show(db_session, world.id, fed.id, ppv.name, show_type="ppv", game_date=ppv.scheduled_date)
        segments = await npc_book_card(db_session, show, ppv_event=ppv)

        planned_match = await db_session.get(MatchDB, segments[0].match_id)
        await db_session.refresh(planned_match, ["participants"])
        assert {p.wrestler_id for p in planned_match.participants} == set(expected_pair)
        assert planned_match.is_title_match is (holder_state != "filled-before-show")
        assert planned_match.championship_id == (None if holder_state == "filled-before-show" else champ.id)

    async def test_high_prestige_gets_more_ppvs(self, db_session):
        random.seed(42)
        await _create_world(db_session)
        big_fed = await _create_fed(db_session, name="BigFed", prestige=80)
        small_fed = await _create_fed(db_session, name="SmallFed", prestige=25)

        from game_service.ppv_calendar_service import generate_ppv_calendar
        big_ppvs = await generate_ppv_calendar(db_session, big_fed, "2026-01-01")
        small_ppvs = await generate_ppv_calendar(db_session, small_fed, "2026-01-01")

        assert len(big_ppvs) >= 8
        assert len(small_ppvs) <= 3
        assert len(big_ppvs) > len(small_ppvs)

    async def test_crown_jewel_exists(self, db_session):
        random.seed(42)
        await _create_world(db_session)
        fed = await _create_fed(db_session, prestige=60)

        from game_service.ppv_calendar_service import generate_ppv_calendar
        ppvs = await generate_ppv_calendar(db_session, fed, "2026-01-01")

        crown_jewels = [p for p in ppvs if p.is_crown_jewel]
        assert len(crown_jewels) == 1
        # Crown jewel should be the last PPV
        assert crown_jewels[0] == ppvs[-1]

    async def test_ppv_dates_are_spread_across_year(self, db_session):
        random.seed(42)
        await _create_world(db_session)
        fed = await _create_fed(db_session, prestige=70)

        from game_service.ppv_calendar_service import generate_ppv_calendar
        ppvs = await generate_ppv_calendar(db_session, fed, "2026-01-01")

        dates = [p.scheduled_date for p in ppvs]
        # Should span multiple months
        months = set(d[:7] for d in dates)
        assert len(months) >= 4  # At least 4 different months

    async def test_get_next_ppv(self, db_session):
        await _create_world(db_session)
        fed = await _create_fed(db_session)

        ppv = PPVEventDB(
            world_id="world1", federation_id=fed.id,
            name="Test PPV", theme="showcase",
            scheduled_date="2026-03-15",
        )
        db_session.add(ppv)
        await db_session.flush()

        from game_service.ppv_calendar_service import get_next_ppv
        result = await get_next_ppv(db_session, fed.id, "2026-02-01")
        assert result is not None
        assert result.id == ppv.id

        # No PPV after the date
        result2 = await get_next_ppv(db_session, fed.id, "2026-04-01")
        assert result2 is None

    def test_build_window_detection(self, db_session):
        from game_service.ppv_calendar_service import is_build_window, is_go_home_week

        assert is_build_window("2026-03-01", "2026-03-15") is True   # 2 weeks out
        assert is_build_window("2026-01-01", "2026-03-15") is False  # 10+ weeks out
        assert is_go_home_week("2026-03-14", "2026-03-15") is True   # 1 day out
        assert is_go_home_week("2026-03-01", "2026-03-15") is False  # 2 weeks out


@pytest.fixture
def calendar_client(db_session, monkeypatch):
    from fastapi.testclient import TestClient

    from agent_service.database import get_db
    from api_gateway.main import app
    from api_gateway.security import TokenData, get_current_user

    sessions = async_sessionmaker(bind=db_session.bind, expire_on_commit=False)

    async def _override_db():
        async with sessions() as s:
            yield s

    monkeypatch.setitem(app.dependency_overrides, get_db, _override_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id="owner"))
    return TestClient(app, base_url="http://localhost")


async def test_public_ppv_calendar_only_shows_upcoming_unlinked_events_with_inked_matches(db_session, calendar_client):
    from game_service.show_service import create_show

    world = await _create_world(db_session)
    fed = await _create_fed(db_session, name="Watch Federation")
    outsiders_world = WorldDB(
        id="world2", name="Another World", current_game_date=world.current_game_date,
    )
    db_session.add(outsiders_world)
    other_fed = await _create_fed(db_session, world_id="world2")
    inked = [await _create_wrestler(db_session, name=name) for name in ("Ace Iron", "Duke Storm")]
    penciled = await _create_wrestler(db_session, name="Secret Contender")
    linked = await create_show(db_session, world.id, fed.id, "Already a Show", "ppv", game_date="2026-02-08")
    db_session.add_all([
        PPVEventDB(world_id=world.id, federation_id=fed.id, name="World Summit", theme="showcase",
                   scheduled_date="2026-02-15",
                   planned_main_event={"wrestler_ids": [w.id for w in inked], "status": "ink",
                                       "match_type": "singles", "winner_id": inked[0].id},
                   planned_matches=[
                       {"wrestler_ids": [penciled.id, inked[0].id], "status": "penciled"},
                       {"wrestler_ids": [w.id for w in reversed(inked)], "status": "ink", "match_type": "cage"},
                   ]),
        PPVEventDB(world_id=world.id, federation_id=fed.id, name=linked.name,
                   scheduled_date=linked.game_date, show_id=linked.id),
        PPVEventDB(world_id=world.id, federation_id=fed.id, name="Past Event", scheduled_date="2026-01-14"),
        PPVEventDB(world_id="world2", federation_id=other_fed.id, name="Other World PPV", scheduled_date="2026-02-01"),
    ])
    await db_session.commit()

    response = calendar_client.get(f"/worlds/{world.id}/ppv-calendar")
    assert response.status_code == 200, response.text
    assert response.json()["current_game_date"] == world.current_game_date
    event, = response.json()["events"]
    assert event["name"] == "World Summit"
    assert event["theme"] == "showcase"
    assert event["federation_name"] == fed.name
    assert event["scheduled_date"] == "2026-02-15"
    assert event["announced_matches"] == [
        {"wrestler_names": ["Ace Iron", "Duke Storm"], "match_type": "singles", "is_main_event": True},
        {"wrestler_names": ["Duke Storm", "Ace Iron"], "match_type": "cage", "is_main_event": False},
    ]
    assert "Secret Contender" not in response.text
    assert "winner_id" not in response.text


async def test_npc_go_home_ink_persists_and_announces_main_event_and_undercard(db_session, calendar_client):
    from game_service.world_ticker import WorldTicker

    world = await _create_world(db_session, date="2026-01-18")
    fed = await _create_fed(db_session, name="NPC Wrestling")
    main = [await _create_wrestler(db_session, name=name) for name in ("Ace Iron", "Duke Storm")]
    undercard = [await _create_wrestler(db_session, name=name) for name in ("Jane Steel", "Tara Storm")]
    db_session.add(BookingVisionDB(world_id=world.id, federation_id=fed.id))
    db_session.add(PPVEventDB(
        world_id=world.id, federation_id=fed.id, name="Go Home PPV", scheduled_date="2026-01-25",
        planned_main_event={"status": "penciled", "wrestler_ids": [w.id for w in main]},
        planned_matches=[{"status": "penciled", "wrestler_ids": [w.id for w in undercard]}],
    ))
    await db_session.commit()

    url = f"/worlds/{world.id}/ppv-calendar"
    assert calendar_client.get(url).json()["events"][0]["announced_matches"] == []
    await WorldTicker(db_session, world.id).tick()
    db_session.expunge_all()
    matches = calendar_client.get(url).json()["events"][0]["announced_matches"]
    assert [(match["wrestler_names"], match["is_main_event"]) for match in matches] == [
        (["Ace Iron", "Duke Storm"], True), (["Jane Steel", "Tara Storm"], False),
    ]


@pytest.mark.parametrize("queued", [False, True], ids=["direct-show", "queued-show"])
async def test_promoter_can_schedule_ppv_and_book_it_as_a_show(db_session, calendar_client, queued):
    from game_service.player_action_handler import PlayerActionHandler
    from game_service.show_service import create_show
    from models.game_models import PlayerActionDB, PlayerDB, UserDB

    world = await _create_world(db_session)
    owned = await _create_fed(db_session, is_npc=False)
    rival = await _create_fed(db_session, name="Rival")
    db_session.add(UserDB(id="owner", username="owner", email="owner@example.test", password_hash="unused"))
    player = PlayerDB(user_id="owner", world_id=world.id, player_type="promoter", federation_id=owned.id)
    db_session.add(player)
    await db_session.commit()
    path = f"/worlds/{world.id}/federations/{owned.id}/ppv-calendar"
    payload = {"name": " Winter Classic ", "theme": " Showcase ", "scheduled_date": "2026-02-14"}

    forbidden = calendar_client.post(f"/worlds/{world.id}/federations/{rival.id}/ppv-calendar", json=payload)
    assert forbidden.status_code == 403
    for changes in ({"scheduled_date": world.current_game_date}, {"scheduled_date": "2026-02-30"}, {"name": " "}):
        response = calendar_client.post(path, json={**payload, **changes})
        assert response.status_code == 400, response.text
        assert "2026-02-30" not in response.text

    created = calendar_client.post(path, json=payload)
    assert created.status_code == 201, created.text
    calendar_url = f"/worlds/{world.id}/ppv-calendar"
    event, = calendar_client.get(calendar_url).json()["events"]
    assert (event["name"], event["theme"], event["announced_matches"]) == ("Winter Classic", "Showcase", [])
    if queued:
        action = PlayerActionDB(
            player_id=player.id, world_id=world.id, action_type="book_show",
            action_data={"name": event["name"], "show_type": "ppv",
                         "game_date": event["scheduled_date"], "federation_id": owned.id},
        )
        show_id = (await PlayerActionHandler(db_session, world, lambda *args: None).execute(action))["show_id"]
    else:
        show_id = (await create_show(db_session, world.id, owned.id, event["name"], "ppv", game_date=event["scheduled_date"])).id
    await db_session.commit()
    assert calendar_client.get(calendar_url).json()["events"] == []
    assert (await db_session.get(PPVEventDB, created.json()["id"])).show_id == show_id


@pytest.fixture
async def promoter_calendar(db_session):
    from models.game_models import PlayerDB, UserDB

    world = await _create_world(db_session)
    fed = await _create_fed(db_session, is_npc=False)
    db_session.add(UserDB(id="owner", username="owner", email="owner@example.test", password_hash="unused"))
    db_session.add(PlayerDB(user_id="owner", world_id=world.id, player_type="promoter", federation_id=fed.id))
    event = PPVEventDB(world_id=world.id, federation_id=fed.id, name="Winter Classic",
                       theme="showcase", scheduled_date="2026-02-14")
    db_session.add(event)
    await db_session.commit()
    return world, fed, event, f"/worlds/{world.id}/federations/{fed.id}/ppv-calendar/{event.id}"


async def test_promoter_can_edit_and_withdraw_unlinked_ppv(db_session, calendar_client, promoter_calendar):
    world, _, event, path = promoter_calendar
    calendar_path = f"/worlds/{world.id}/ppv-calendar"
    event_id = event.id
    payload = {"name": " Spring Classic ", "scheduled_date": "2026-03-14"}
    assert calendar_client.patch(path, json=payload).status_code == 200
    assert calendar_client.patch(path, json=payload).status_code == 200
    updated, = calendar_client.get(calendar_path).json()["events"]
    assert (updated["id"], updated["name"], updated["scheduled_date"], updated["theme"]) == (
        event_id, "Spring Classic", "2026-03-14", "showcase",
    )
    assert calendar_client.delete(path).status_code == 204
    assert calendar_client.get(calendar_path).json()["events"] == []
    db_session.expire_all()
    assert await db_session.get(PPVEventDB, event_id) is None


async def test_rescheduling_crown_jewel_cannot_block_next_years_calendar(db_session, calendar_client, promoter_calendar):
    from game_service.ppv_calendar_service import rollover_ppv_calendar

    _, fed, event, path = promoter_calendar
    event.is_crown_jewel = True
    await db_session.commit()
    response = calendar_client.patch(path, json={"name": event.name, "scheduled_date": "2027-02-14"})

    new_calendar = await rollover_ppv_calendar(db_session, fed, "2027-01-01")
    assert new_calendar and len(new_calendar) > 1
    assert sum(event.is_crown_jewel for event in new_calendar) == 1
    assert response.status_code == 400
    assert event.scheduled_date == "2026-02-14"


async def test_edit_ppv_uses_announcement_validation(db_session, calendar_client, promoter_calendar):
    from game_service.show_service import create_show

    world, fed, event, path = promoter_calendar
    db_session.add(PPVEventDB(world_id=world.id, federation_id=fed.id, name="Other Announcement",
                             scheduled_date="2026-03-14"))
    await create_show(db_session, world.id, fed.id, "Other Show", "ppv", game_date="2026-03-14")
    await db_session.commit()
    for name, date in ((" ", "2026-02-14"), ("Winter Classic", world.current_game_date),
                       ("Winter Classic", "2026-02-30"), ("Other Announcement", "2026-03-14"),
                       ("Other Show", "2026-03-14")):
        result = calendar_client.patch(path, json={"name": name, "scheduled_date": date})
        assert result.status_code == 400, result.text
        assert "2026-02-30" not in result.text
    await db_session.refresh(event)
    assert (event.name, event.scheduled_date) == ("Winter Classic", "2026-02-14")


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
async def test_ppv_mutations_reject_ineligible_events(db_session, calendar_client, promoter_calendar, method):
    world, fed, event, path = promoter_calendar
    rival = await _create_fed(db_session, name="Rival")
    rival_event = PPVEventDB(world_id=world.id, federation_id=rival.id, name="Rival Classic",
                            scheduled_date=event.scheduled_date)
    db_session.add(rival_event)
    await db_session.commit()
    kwargs = {"json": {"name": "New Name", "scheduled_date": "2026-03-14"}} if method == "PATCH" else {}

    rival_path = f"/worlds/{world.id}/federations/{rival.id}/ppv-calendar/{rival_event.id}"
    assert calendar_client.request(method, rival_path, **kwargs).status_code == 403
    assert calendar_client.request(method, path.replace(world.id, "other-world"), **kwargs).status_code == 403
    assert calendar_client.request(method, path.replace(event.id, rival_event.id), **kwargs).status_code == 404

    scheduled = event.scheduled_date
    event.scheduled_date = world.current_game_date
    await db_session.commit()
    result = calendar_client.request(method, path, **kwargs)
    assert (result.status_code, result.json()["message"]) == (400, "This PPV is no longer upcoming")

    event.scheduled_date = scheduled
    event.is_completed = True
    await db_session.commit()
    assert calendar_client.request(method, path, **kwargs).status_code == 400
    event.is_completed = False
    await db_session.commit()
    assert calendar_client.post(f"{path}/show").status_code == 200
    result = calendar_client.request(method, path, **kwargs)
    assert (result.status_code, result.json()["message"]) == (409, "This PPV already has a linked show card")
    await db_session.refresh(event)
    assert event.show_id and (event.name, event.scheduled_date) == ("Winter Classic", scheduled)


async def test_tick_cancels_unbooked_promoter_ppv_without_autobooking(db_session):
    from game_service.world_ticker import WorldTicker
    from models.game_models import ShowDB

    world = await _create_world(db_session)
    fed = await _create_fed(db_session, is_npc=False)
    event = PPVEventDB(world_id=world.id, federation_id=fed.id, name="Tomorrow's PPV", scheduled_date="2026-01-16")
    db_session.add(event)
    await db_session.flush()

    ticker = WorldTicker(db_session, world.id)
    await ticker.tick(days=2)

    show, = list((await db_session.scalars(select(ShowDB).filter_by(world_id=world.id, federation_id=fed.id))).all())
    assert event.show_id == show.id
    assert show.name == event.name
    assert show.show_type == "ppv"
    assert show.is_canceled and not show.is_completed
    assert not show.gate_revenue


async def test_announcement_waits_for_inflight_show_date_rollover(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor, wait
    from threading import Event

    from fastapi import HTTPException

    from api_gateway.routes.core_routes import PPVCalendarCreate, add_world_ppv
    from api_gateway.security import TokenData
    from game_service.world_ticker import WorldTicker
    from models.game_models import PlayerDB, UserDB

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'rollover.db'}", poolclass=NullPool)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    async with sessions.begin() as db:
        await _create_world(db)
        fed_id = (await _create_fed(db, is_npc=False)).id
        db.add(UserDB(id="owner", username="owner", email="owner@example.test", password_hash="unused"))
        db.add(PlayerDB(user_id="owner", world_id="world1", player_type="promoter", federation_id=fed_id))

    queried, resume = Event(), Event()
    process_ppvs = WorldTicker._create_due_promoter_ppvs

    async def pause_after_ppv_query(ticker, game_date):
        await process_ppvs(ticker, game_date)
        queried.set()
        assert resume.wait(timeout=10)

    monkeypatch.setattr(WorldTicker, "_create_due_promoter_ppvs", pause_after_ppv_query)

    async def tick():
        async with sessions() as db:
            await WorldTicker(db, "world1").tick()

    async def announce():
        async with sessions() as db:
            try:
                return await add_world_ppv(
                    "world1", fed_id, PPVCalendarCreate(name="Rollover", scheduled_date="2026-01-16"),
                    TokenData(user_id="owner"), db,
                )
            except HTTPException as exc:
                return exc.status_code, exc.detail

    import asyncio
    with ThreadPoolExecutor(max_workers=2) as threads:
        tick_result = threads.submit(asyncio.run, tick())
        try:
            assert queried.wait(timeout=10)
            announcement_result = threads.submit(asyncio.run, announce())
            wait([announcement_result], timeout=1)
        finally:
            resume.set()
        tick_result.result(timeout=10)
        assert announcement_result.result(timeout=10) == (400, "PPV date must be after the current game date")
    async with sessions() as db:
        assert (await db.get(WorldDB, "world1")).current_game_date == "2026-01-16"
        assert (await db.scalar(select(func.count()).select_from(PPVEventDB)) or 0) == 0
    await engine.dispose()


async def test_build_card_after_rollover_reuses_canceled_show(db_session, calendar_client):
    from game_service.world_ticker import WorldTicker
    from models.game_models import PlayerDB, ShowDB, UserDB

    world = await _create_world(db_session)
    fed = await _create_fed(db_session, is_npc=False)
    db_session.add(UserDB(id="owner", username="owner", email="owner@example.test", password_hash="unused"))
    db_session.add(PlayerDB(user_id="owner", world_id=world.id, player_type="promoter", federation_id=fed.id))
    event = PPVEventDB(world_id=world.id, federation_id=fed.id, name="Rollover", scheduled_date="2026-01-16")
    db_session.add(event)
    await db_session.commit()
    await WorldTicker(db_session, world.id).tick()
    canceled = await db_session.get(ShowDB, event.show_id)
    assert canceled.is_canceled

    path = f"/worlds/{world.id}/federations/{fed.id}/ppv-calendar/{event.id}/show"
    for _ in range(2):
        response = calendar_client.post(path)
        assert response.status_code == 200, response.text
        assert response.json() == {"id": canceled.id}
    assert (await db_session.scalar(select(func.count()).select_from(ShowDB).filter_by(world_id=world.id, federation_id=fed.id)) or 0) == 1


@pytest.mark.parametrize("queued_manager", [False, True])
async def test_booking_first_match_while_tick_cancels_empty_ppv(tmp_path, monkeypatch, queued_manager):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event, get_ident

    from fastapi import HTTPException
    from sqlalchemy import event as sqlalchemy_event

    from api_gateway.routes.booking_routes import api_book_match
    from api_gateway.security import TokenData
    from game_service.show_service import create_show
    from game_service.world_ticker import WorldTicker
    from models.game_models import PlayerActionDB, PlayerDB, ShowDB, ShowSegmentDB, UserDB
    from models.game_schemas import MatchBooking

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'booking-rollover.db'}", poolclass=NullPool)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    async with sessions.begin() as db:
        world = await _create_world(db)
        fed = await _create_fed(db, is_npc=False)
        db.add(UserDB(id="owner", username="owner", email="owner@example.test", password_hash="unused"))
        player = PlayerDB(user_id="owner", world_id=world.id, player_type="promoter", federation_id=fed.id)
        db.add(player)
        participants = [(await _create_wrestler(db)).id for _ in range(2)]
        show_id = (await create_show(db, world.id, fed.id, "Rollover", "ppv", game_date="2026-01-16")).id
        if queued_manager:
            db.add(PlayerActionDB(
                world_id=world.id, player_id=player.id, action_type="create_manager",
                action_data={"name": "Rollover Manager", "federation_id": fed.id},
            ))

    checked, booking_write, resume = Event(), Event(), Event()
    simulate_shows = WorldTicker._simulate_shows

    async def pause_before_tick_commit(ticker, old_date, new_date):
        from game_service import show_simulation_service, world_ticker

        async def pause_after_cancel(db, show, world, log_event):
            result = await show_simulation_service.simulate_show(db, show, world, log_event)
            checked.set()
            assert resume.wait(timeout=10)
            return result

        monkeypatch.setattr(world_ticker, "simulate_show", pause_after_cancel)
        await simulate_shows(ticker, old_date, new_date)

    monkeypatch.setattr(WorldTicker, "_simulate_shows", pause_before_tick_commit)
    booking_thread = None

    @sqlalchemy_event.listens_for(engine._proxied, "before_cursor_execute")
    def detect_booking_write(conn, cursor, statement, parameters, context, executemany):
        if get_ident() == booking_thread and (
            statement.startswith("INSERT INTO matches ") or
            statement.startswith("UPDATE worlds ") or "FOR UPDATE" in statement
        ):
            booking_write.set()

    async def tick():
        async with sessions() as db:
            await WorldTicker(db, "world1").tick()

    async def book():
        nonlocal booking_thread
        booking_thread = get_ident()
        async with sessions() as db:
            try:
                return await api_book_match(show_id, MatchBooking(participant_ids=participants), TokenData(user_id="owner"), db)
            except HTTPException as exc:
                return exc.status_code, exc.detail

    import asyncio
    with ThreadPoolExecutor(max_workers=2) as threads:
        tick_result = threads.submit(asyncio.run, tick())
        try:
            assert checked.wait(timeout=10)
            booking_result = threads.submit(asyncio.run, book())
            assert booking_write.wait(timeout=10)
        finally:
            resume.set()
        tick_result.result(timeout=10)
        assert booking_result.result(timeout=10) == (400, "Cannot book segments on a canceled show")

    async with sessions() as db:
        assert (await db.get(ShowDB, show_id)).is_canceled
        assert (await db.scalar(select(func.count()).select_from(ShowSegmentDB).filter_by(show_id=show_id)) or 0) == 0
        assert (await db.scalar(select(func.count()).select_from(MatchDB)) or 0) == 0
    await engine.dispose()


async def test_build_card_uses_calendar_venue_and_capacity(db_session, calendar_client):
    from models.game_models import PlayerDB, ShowDB, UserDB

    world = await _create_world(db_session)
    fed = await _create_fed(db_session, is_npc=False)
    db_session.add(UserDB(id="owner", username="owner", email="owner@example.test", password_hash="unused"))
    db_session.add(PlayerDB(user_id="owner", world_id=world.id, player_type="promoter", federation_id=fed.id))
    event = PPVEventDB(
        world_id=world.id, federation_id=fed.id, name="Summer Slam", scheduled_date="2026-06-01",
        venue="Summit Center", capacity=18000,
    )
    db_session.add(event)
    await db_session.commit()

    response = calendar_client.post(f"/worlds/{world.id}/federations/{fed.id}/ppv-calendar/{event.id}/show")
    assert response.status_code == 200, response.text
    show = await db_session.get(ShowDB, response.json()["id"])
    assert (show.venue, show.capacity) == ("Summit Center", 18000)


# =========================================================================
# Vision Adaptation
# =========================================================================

class TestVisionAdaptation:
    async def _setup_vision(self, db):
        await _create_world(db)
        fed = await _create_fed(db)
        roster = await _create_roster(db, fed, count=8)

        champ = ChampionshipDB(
            world_id="world1", federation_id=fed.id, name="Title",
            current_holder_id=roster[0].id, is_active=True,
        )
        db.add(champ)
        await db.flush()

        from game_service.booking_vision_service import generate_federation_vision
        vision = await generate_federation_vision(db, fed, roster)
        return fed, roster, vision, champ

    async def test_injury_removes_from_pipeline(self, db_session):
        random.seed(42)
        fed, roster, vision, champ = await self._setup_vision(db_session)

        # Injure a challenger
        challengers = vision.title_pipelines[champ.id]["next_challengers"]
        if challengers:
            injured = challengers[0]

            from game_service.booking_vision_service import adapt_vision_for_injury
            await adapt_vision_for_injury(db_session, vision, injured, 8, "2026-02-01")

            await db_session.refresh(vision)
            assert injured not in vision.title_pipelines[champ.id]["next_challengers"]
            assert len(vision.adaptation_log) > 0

    async def test_injury_strips_champion(self, db_session):
        random.seed(42)
        fed, roster, vision, champ = await self._setup_vision(db_session)

        # Set risk_tolerance low so champion gets stripped
        fed.ai_personality = {"booking_style": "entertainment", "risk_tolerance": 20, "talent_priority": "mixed"}

        champion_id = roster[0].id
        from game_service.booking_vision_service import adapt_vision_for_injury
        await adapt_vision_for_injury(db_session, vision, champion_id, 10, "2026-02-01")

        await db_session.refresh(vision)
        assert vision.title_pipelines[champ.id]["current_holder"] is None

    async def test_departure_cleans_up_vision(self, db_session):
        random.seed(42)
        fed, roster, vision, champ = await self._setup_vision(db_session)

        # Wrestler departs
        departing = roster[1].id

        from game_service.booking_vision_service import adapt_vision_for_departure
        await adapt_vision_for_departure(db_session, vision, departing, "2026-02-01")

        await db_session.refresh(vision)
        # Should be removed from all tiers
        all_in_tiers = []
        for tier_ids in vision.push_tiers.values():
            all_in_tiers.extend(tier_ids)
        assert departing not in all_in_tiers

        # Push record should be deleted
        push = (await db_session.scalars(select(WrestlerPushDB).where(WrestlerPushDB.wrestler_id == departing))).first()
        assert push is None

    async def test_hot_act_gets_promoted(self, db_session):
        random.seed(42)
        await _create_world(db_session)
        fed = await _create_fed(db_session, ai_personality={
            "booking_style": "entertainment",
            "risk_tolerance": 80,  # High risk = promotes fast
            "talent_priority": "mixed",
        })
        roster = await _create_roster(db_session, fed, count=8)

        from game_service.booking_vision_service import generate_federation_vision
        vision = await generate_federation_vision(db_session, fed, roster)

        # Find a midcarder
        midcarders = vision.push_tiers.get("midcard", [])
        if midcarders:
            hot_wrestler_id = midcarders[0]

            from game_service.booking_vision_service import adapt_vision_for_hot_act
            await adapt_vision_for_hot_act(db_session, vision, hot_wrestler_id, "2026-02-01")

            await db_session.refresh(vision)
            # Should be promoted to upper_midcard
            assert hot_wrestler_id in vision.push_tiers.get("upper_midcard", [])
            assert hot_wrestler_id not in vision.push_tiers.get("midcard", [])

    async def test_cold_act_gets_demoted(self, db_session):
        random.seed(42)
        await _create_world(db_session)
        fed = await _create_fed(db_session, ai_personality={
            "booking_style": "entertainment",
            "risk_tolerance": 80,  # High risk = demotes fast too
            "talent_priority": "mixed",
        })
        roster = await _create_roster(db_session, fed, count=8)

        from game_service.booking_vision_service import generate_federation_vision
        vision = await generate_federation_vision(db_session, fed, roster)

        # Find an upper midcarder
        upper = vision.push_tiers.get("upper_midcard", [])
        if upper:
            cold_wrestler_id = upper[0]

            from game_service.booking_vision_service import adapt_vision_for_cold_act
            await adapt_vision_for_cold_act(db_session, vision, cold_wrestler_id, "2026-02-01")

            await db_session.refresh(vision)
            assert cold_wrestler_id in vision.push_tiers.get("midcard", [])


# =========================================================================
# Push Tier Queries
# =========================================================================

class TestPushQueries:
    async def test_get_push_tier(self, db_session):
        await _create_world(db_session)
        fed = await _create_fed(db_session)
        w = await _create_wrestler(db_session, name="Main Eventer")

        db_session.add(WrestlerPushDB(
            world_id="world1", federation_id=fed.id, wrestler_id=w.id,
            push_tier="main_event", direction="established", protected=True,
        ))
        await db_session.flush()

        from game_service.booking_vision_service import get_push_tier, is_protected
        assert await get_push_tier(db_session, fed.id, w.id) == "main_event"
        assert await is_protected(db_session, fed.id, w.id) is True

    async def test_get_tier_roster(self, db_session):
        await _create_world(db_session)
        fed = await _create_fed(db_session)
        w1 = await _create_wrestler(db_session, name="ME1")
        w2 = await _create_wrestler(db_session, name="ME2")
        w3 = await _create_wrestler(db_session, name="Midcarder")

        for wid, tier in [(w1.id, "main_event"), (w2.id, "main_event"), (w3.id, "midcard")]:
            db_session.add(WrestlerPushDB(
                world_id="world1", federation_id=fed.id, wrestler_id=wid,
                push_tier=tier,
            ))
        await db_session.flush()

        from game_service.booking_vision_service import get_tier_roster
        mes = await get_tier_roster(db_session, fed.id, "main_event")
        assert len(mes) == 2
        assert w1.id in mes and w2.id in mes


# =========================================================================
# Career Goals
# =========================================================================

class TestCareerGoals:
    def test_career_goals_generated(self, db_session):
        from game_service.world_service import _generate_career_goals

        young_goals = _generate_career_goals(22)
        assert len(young_goals) == 2
        assert young_goals[0] in ["win_first_title", "prove_myself", "make_it_to_main_event"]

        prime_goals = _generate_career_goals(30)
        assert len(prime_goals) == 2

        vet_goals = _generate_career_goals(38)
        assert len(vet_goals) == 2
        assert vet_goals[0] in [
            "one_more_title_run", "mentor_next_generation", "retirement_match",
            "cement_legacy", "prove_doubters_wrong",
        ]
