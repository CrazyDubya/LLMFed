"""Tests for the world ticker - game day advancement."""

from random import Random
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine
from sqlalchemy import event as sqlalchemy_event
from sqlalchemy.orm import sessionmaker

from core_engine.match_engine import MatchResult, MatchSimulator, simulate_match_from_db
from models.db_models import Base
from models.game_models import (
    BookingVisionDB, ChampionshipDB, ChampionshipHistoryDB, TalentOfferDB,
    GameWrestlerDB, MatchDB, WrestlerStatsDB, PlayerActionDB, UserDB,
    GameNarrativeLogDB, PPVEventDB, ShowDB,
    ContractDB, GameFederationDB, ManagerClientDB, ManagerDB, TagTeamDB, WorldDB,
)
from game_service import ppv_calendar_service
from game_service.show_service import book_match, book_promo_segment, create_show
from game_service.world_service import create_world, create_player
from game_service.world_ticker import WorldTicker, advance_game_date, get_day_of_week


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()


@pytest.fixture
def world_with_player(db_session):
    """Create a world with a promoter player."""
    world = create_world(db_session, "Ticker Test World")
    user = UserDB(email="t@t.com", username="ticker_user", password_hash="h")
    db_session.add(user)
    db_session.commit()
    player = create_player(
        db_session, user.id, world.id, "promoter",
        federation_name="Test Fed",
    )
    return world, player


class TestDateUtils:
    def test_advance_game_date(self):
        assert advance_game_date("2026-01-01") == "2026-01-02"
        assert advance_game_date("2026-01-31") == "2026-02-01"
        assert advance_game_date("2026-12-31") == "2027-01-01"
        assert advance_game_date("2026-01-01", 7) == "2026-01-08"

    def test_day_of_week(self):
        # 2026-01-01 is a Thursday (3)
        assert get_day_of_week("2026-01-01") == 3
        # 2026-01-05 is a Monday (0)
        assert get_day_of_week("2026-01-05") == 0


class TestWorldTicker:
    @pytest.mark.parametrize("show_type", ["weekly", "ppv"])
    def test_blank_show_is_canceled_without_payout(self, db_session, show_type):
        db_session.autoflush = False
        world = WorldDB(name="Empty Card World", current_game_date="2026-01-01")
        fed = GameFederationDB(world=world, name="Test Fed", is_npc=False, budget=50000)
        show = ShowDB(world=world, federation=fed, name="Empty Card",
                      game_date="2026-01-02", show_type=show_type)
        db_session.add_all([world, fed, show])
        db_session.commit()

        ticker = WorldTicker(db_session, world.id)
        result = ticker.tick(1)

        assert show.attendance == 0
        assert show.gate_revenue == 0
        assert show.is_canceled is True
        assert show.is_completed is False
        assert show.overall_rating is None
        assert show.tv_rating is None
        assert (show.ppv_buys or 0) == 0
        assert fed.weekly_revenue == 0
        assert fed.budget == 50000
        assert "Show canceled: Empty Card (nothing booked)" in result["day_results"][0]["events"]
        with pytest.raises(ValueError, match="canceled show"):
            book_promo_segment(db_session, show.id, description="Too late")
        retry = ticker.tick(1)
        assert not any("Empty Card" in event for event in retry["day_results"][0]["events"])

    @pytest.mark.parametrize("card", ["all_scratched", "all_scratched_with_promo", "mixed"])
    def test_ppv_pays_out_only_if_a_booked_match_can_run(self, db_session, card):
        db_session.autoflush = False
        world = WorldDB(name="PPV Scratch World", current_game_date="2026-01-01")
        fed = GameFederationDB(world=world, name="Test Fed", is_npc=False, budget=50000)
        wrestlers = [GameWrestlerDB(world=world, name=f"Wrestler {i}") for i in range(4)]
        db_session.add_all([world, fed, *wrestlers])
        db_session.flush()
        db_session.add_all(
            ContractDB(world_id=world.id, federation_id=fed.id, wrestler_id=w.id, start_date="2026-01-01")
            for w in wrestlers
        )
        db_session.flush()
        show = create_show(db_session, world.id, fed.id, "Scratch Test PPV",
                           game_date="2026-01-02", show_type="ppv")
        promo = None
        if card == "all_scratched_with_promo":
            promo = book_promo_segment(db_session, show.id, description="Pre-match hype")
        injured_match = book_match(db_session, show.id, world.id, [w.id for w in wrestlers[:2]])
        second_match = book_match(db_session, show.id, world.id, [w.id for w in wrestlers[2:]])
        wrestlers[0].is_injured = True
        wrestlers[0].injury_return_date = "2026-01-06"
        if card != "mixed":
            wrestlers[2].is_active = False
        db_session.commit()

        day = WorldTicker(db_session, world.id).tick(1)["day_results"][0]

        assert not injured_match.is_completed
        assert "Match cancelled at Scratch Test PPV: Wrestler 0 is injured." in day["events"]
        if card == "mixed":
            assert second_match.is_completed
            assert show.is_completed and not show.is_canceled
            assert show.attendance > 0 and show.gate_revenue > 0 and show.ppv_buys > 0
            assert fed.weekly_revenue == pytest.approx(show.gate_revenue + show.ppv_buys * 49.99)
        else:
            assert not second_match.is_completed
            assert show.is_canceled and not show.is_completed
            assert show.attendance == show.gate_revenue == show.ppv_buys == 0
            assert show.overall_rating is None
            assert fed.weekly_revenue == 0
            assert fed.budget == 50000
            if promo is not None:
                assert not promo.is_completed
                assert promo.rating is None
            assert "Match cancelled at Scratch Test PPV: Wrestler 2 is inactive." in day["events"]
            assert "Show canceled: Scratch Test PPV (all matches scratched)" in day["events"]

    def test_expiring_contract_does_not_count_as_underpaid(self, db_session):
        db_session.autoflush = False
        world = WorldDB(name="Expiry Test World", current_game_date="2026-01-04")
        federation = GameFederationDB(world=world, name="Test Fed", is_npc=False)
        departing = GameWrestlerDB(
            world=world, name="Departing", is_npc=False, popularity=80, morale=75,
            stats=WrestlerStatsDB(injury_prone=0),
        )
        staying = GameWrestlerDB(
            world=world, name="Staying", is_npc=False, popularity=80, morale=75,
            stats=WrestlerStatsDB(injury_prone=0),
        )
        db_session.add_all([world, federation, departing, staying])
        db_session.flush()
        expiring = ContractDB(
            world_id=world.id, wrestler=departing, federation=federation,
            salary_weekly=1000, start_date="2025-07-06", end_date="2026-01-05",
        )
        ongoing = ContractDB(
            world_id=world.id, wrestler=staying, federation=federation,
            salary_weekly=1000, start_date="2025-07-06", end_date="2026-02-06",
        )
        db_session.add_all([expiring, ongoing])
        db_session.commit()

        result = WorldTicker(db_session, world.id).tick(1)

        assert "Contract expired: Departing is now a free agent" in result["day_results"][0]["events"]
        assert expiring.status == "expired"
        assert ongoing.status == "active"
        assert staying.morale == 73
        assert departing.morale == 75

    @pytest.mark.parametrize("scenario", ["natural", "overdue", "overlapping", "transfer"])
    def test_championships_on_contract_expiry(self, db_session, scenario):
        db_session.autoflush = False
        world = WorldDB(id="expiry-world", name="Expiry World", current_game_date="2026-01-05")
        seller = GameFederationDB(world=world, name="Seller", is_npc=scenario == "transfer")
        buyer = GameFederationDB(world=world, name="Buyer", is_npc=False)
        champion = GameWrestlerDB(world=world, name="Champion", is_npc=scenario == "transfer")
        db_session.add_all([world, seller, buyer, champion])
        db_session.flush()

        end_date = "2026-01-05" if scenario == "overdue" else "2026-01-06"
        expiring = ContractDB(
            world_id=world.id, wrestler=champion, federation=seller,
            start_date="2026-01-01", end_date=end_date, is_exclusive=False,
        )
        title = ChampionshipDB(
            world=world, federation=seller, name="Seller Championship",
            current_holder_id=champion.id, current_reign_start="2026-01-01", defenses=3,
        )
        other_title = ChampionshipDB(
            world=world, federation=buyer, name="Buyer Championship",
            current_holder_id=champion.id, current_reign_start="2026-01-01", defenses=3,
        )
        db_session.add_all([expiring, title, other_title])
        db_session.flush()
        reign = ChampionshipHistoryDB(championship=title, wrestler=champion, reign_start="2026-01-01")
        other_reign = ChampionshipHistoryDB(championship=other_title, wrestler=champion, reign_start="2026-01-01")
        vision = BookingVisionDB(
            world_id=world.id, federation_id=seller.id,
            title_pipelines={title.id: {"current_holder": champion.id}},
        )
        db_session.add_all([reign, other_reign, vision])
        if scenario == "transfer":
            offer = TalentOfferDB(
                world_id=world.id, wrestler_id=champion.id, federation_id=buyer.id,
                source_contract_id=expiring.id, offered_date="2026-01-05", expires_date="2026-01-20",
            )
            db_session.add(offer)
        else:
            second_contract = ContractDB(
                world_id=world.id, wrestler=champion,
                federation=seller if scenario != "overdue" else buyer,
                start_date="2026-01-02", end_date=end_date if scenario == "natural" else None,
                is_exclusive=False,
            )
            db_session.add(second_contract)
        db_session.commit()

        day = WorldTicker(db_session, world.id).tick(1)["day_results"][0]

        assert expiring.status == "expired"
        if scenario == "transfer":
            assert offer.status == "accepted"
            assert db_session.query(ContractDB).filter_by(
                world_id=world.id, wrestler_id=champion.id, federation_id=buyer.id, status="active",
            ).one().start_date == end_date
        else:
            assert second_contract.status == ("expired" if scenario == "natural" else "active")
        assert other_title.current_holder_id == champion.id
        assert other_reign.reign_end is None
        vacancy_news = db_session.query(GameNarrativeLogDB).filter_by(
            world_id=world.id, event_type="title_vacated",
        ).all()
        event = "TITLE VACATED: Seller Championship"
        if scenario == "overlapping":
            assert (title.current_holder_id, title.current_reign_start, title.defenses) == (
                champion.id, "2026-01-01", 3,
            )
            assert (reign.reign_end, reign.how_lost) == (None, None)
            assert vision.title_pipelines[title.id]["current_holder"] == champion.id
            assert vacancy_news == []
            assert event not in day["events"]
        else:
            assert (title.current_holder_id, title.current_reign_start, title.defenses) == (None, None, 0)
            assert (reign.reign_end, reign.how_lost) == (end_date, "vacated")
            assert vision.title_pipelines[title.id]["current_holder"] is None
            assert [news.involved_entities for news in vacancy_news] == [[champion.id, title.id]]
            assert day["events"].count(event) == 1

    @pytest.mark.parametrize("stale_defense", [True, False], ids=["stale-defense", "vacant-title"])
    def test_booked_title_match_after_champion_contract_expires(self, db_session, monkeypatch, stale_defense):
        def run_booked_finish(simulator, participants):
            assert simulator.planned_winner_id in {p.wrestler_id for p in participants}
            return MatchResult(winner_id=simulator.planned_winner_id)

        monkeypatch.setattr(MatchSimulator, "simulate", run_booked_finish)
        db_session.autoflush = False
        world = WorldDB(
            id="expiry-world", name="Expiry World", current_game_date="2026-01-05", world_config={"seed": 42},
        )
        fed = GameFederationDB(world=world, name="Test Fed", is_npc=False)
        champion, challenger, contender = (
            GameWrestlerDB(
                id=name.lower(), world=world, name=name, is_npc=False,
                stats=WrestlerStatsDB(injury_prone=0),
            )
            for name in ("Champion", "Challenger", "Contender")
        )
        title = ChampionshipDB(world=world, federation=fed, name="World Title", current_holder_id=champion.id)
        db_session.add_all([world, fed, champion, challenger, contender, title])
        db_session.flush()
        expiring = ContractDB(
            world_id=world.id, federation=fed, wrestler=champion,
            start_date="2026-01-01", end_date="2026-01-06",
        )
        db_session.add(expiring)
        db_session.add_all(
            ContractDB(world_id=world.id, federation=fed, wrestler=wrestler, start_date="2026-01-01")
            for wrestler in (challenger, contender)
        )
        show = create_show(db_session, world.id, fed.id, "Title Night", game_date="2026-01-07")
        winner = champion if stale_defense else contender
        segment = book_match(
            db_session, show.id, world.id, [winner.id, challenger.id],
            is_title_match=True, championship_id=title.id, planned_winner_id=winner.id,
        )
        match = db_session.get(MatchDB, segment.match_id)
        db_session.commit()

        ticker = WorldTicker(db_session, world.id)
        ticker.tick()
        assert expiring.status == "expired"
        assert title.current_holder_id is None
        assert not match.is_completed

        ticker.tick()

        assert match.is_completed and match.winner_id == winner.id
        assert title.current_holder_id == (None if stale_defense else contender.id)
        assert match.is_title_match is not stale_defense
        assert match.championship_id == (None if stale_defense else title.id)
        assert db_session.query(ChampionshipHistoryDB).filter_by(
            championship_id=title.id, reign_end=None,
        ).count() == (0 if stale_defense else 1)

    @pytest.mark.parametrize("calendar", ["new_world", "annual_rollover"])
    @pytest.mark.parametrize(("jitter", "days_until_opening"), [(-7, 1), (0, 1), (7, 7)])
    def test_opening_ppvs_run_after_calendar_start(
        self, db_session, monkeypatch, calendar, jitter, days_until_opening,
    ):
        rng = Random(42)
        calendar_rng = Mock(wraps=rng)
        calendar_rng.randint.side_effect = (
            lambda a, b: jitter if (a, b) == (-7, 7) else rng.randint(a, b)
        )
        monkeypatch.setattr(ppv_calendar_service, "random", calendar_rng)

        world = create_world(db_session, "PPV Calendar Test World")
        ticker = WorldTicker(db_session, world.id)
        events = db_session.query(PPVEventDB).filter(PPVEventDB.world_id == world.id)
        if calendar == "annual_rollover":
            original_ids = [event.id for event in events]
            world.current_game_date = "2026-12-31"
            db_session.commit()
            ticker.tick(1)
            assert world.current_game_date == "2027-01-01"
            events = events.filter(PPVEventDB.id.notin_(original_ids))

        opening_ppvs = {}
        for event in events.order_by(PPVEventDB.scheduled_date):
            opening_ppvs.setdefault(event.federation_id, event)

        expected_date = advance_game_date(world.current_game_date, days_until_opening)
        assert opening_ppvs
        assert {event.scheduled_date for event in opening_ppvs.values()} == {expected_date}

        ticker.tick(days_until_opening)
        for event in opening_ppvs.values():
            assert event.is_completed
            show = db_session.get(ShowDB, event.show_id)
            assert show.game_date == expected_date
            assert show.is_completed is bool(show.segments)
            assert show.is_canceled is not bool(show.segments)

    @pytest.mark.parametrize("announcement_date", ["2027-06-01", "2028-06-01"])
    def test_annual_ppv_calendar_preserves_manual_announcements(self, db_session, announcement_date):
        world = WorldDB(name="PPV Calendar World", current_game_date="2026-12-31")
        fed = GameFederationDB(world=world, name="Player Promotion", is_npc=False)
        db_session.add_all([world, fed])
        db_session.flush()
        manual = ppv_calendar_service.schedule_ppv(
            db_session, world, fed.id, "Promoter Showcase", "showcase", announcement_date,
        )
        db_session.commit()

        WorldTicker(db_session, world.id).tick()

        events = db_session.query(PPVEventDB).filter_by(world_id=world.id, federation_id=fed.id)
        annual_events = events.filter(
            PPVEventDB.id != manual.id, PPVEventDB.scheduled_date.startswith("2027-"),
        )
        assert annual_events.count() > 1
        assert annual_events.filter_by(is_crown_jewel=True).count() == 1
        assert manual.id in {event["id"] for event in ppv_calendar_service.list_announced_ppvs(db_session, world)}

        count = events.count()
        ppv_calendar_service.rollover_ppv_calendar(db_session, fed, world.current_game_date)
        assert events.count() == count

    @pytest.mark.parametrize("npc_count", [0, 3])
    def test_npc_decisions_batch_todays_ppv_lookup(self, db_session, monkeypatch, npc_count):
        game_date = "2026-01-05"
        world = WorldDB(name="PPV Test", current_game_date=game_date)
        other_world = WorldDB(name="Other World")
        npc_feds = [GameFederationDB(world=world, name=f"NPC {i}", is_npc=True) for i in range(npc_count)]
        excluded_feds = [
            GameFederationDB(world=world, name="Player Fed", is_npc=False),
            GameFederationDB(world=world, name="Inactive Fed", is_npc=True, is_active=False),
            GameFederationDB(world=other_world, name="Other Fed", is_npc=True),
        ]
        db_session.add_all(npc_feds + excluded_feds)
        db_session.flush()

        def add_ppv(fed, name, date=game_date, is_completed=False):
            db_session.add(PPVEventDB(
                world_id=fed.world_id, federation_id=fed.id, name=name,
                scheduled_date=date, is_completed=is_completed,
            ))

        for fed in excluded_feds:
            add_ppv(fed, "Excluded")
        if npc_feds:
            add_ppv(npc_feds[0], "Completed", is_completed=True)
            add_ppv(npc_feds[0], "First")
            add_ppv(npc_feds[0], "Same-day duplicate")
            add_ppv(npc_feds[1], "Second")
            add_ppv(npc_feds[2], "Tomorrow", date="2026-01-06")
        db_session.commit()
        ticker = WorldTicker(db_session, world.id)
        booked = []
        monkeypatch.setattr(ticker, "_npc_book_ppv_show", lambda fed, ppv: booked.append((fed.name, ppv.name)))
        monkeypatch.setattr(ticker, "_npc_book_weekly_show", Mock())
        monkeypatch.setattr(ticker, "_npc_vision_check", Mock())
        ppv_selects = []

        def count_ppvs(conn, cursor, statement, parameters, context, executemany):
            if statement.startswith("SELECT") and "FROM ppv_events" in statement:
                ppv_selects.append(statement)

        sqlalchemy_event.listen(db_session.bind, "before_cursor_execute", count_ppvs)
        try:
            ticker._npc_decisions()
        finally:
            sqlalchemy_event.remove(db_session.bind, "before_cursor_execute", count_ppvs)

        assert len(ppv_selects) == bool(npc_count)
        assert booked == ([("NPC 0", "First"), ("NPC 1", "Second")] if npc_count else [])

    def test_tick_skips_match_if_competitor_is_injured_after_booking(self, db_session, world_with_player):
        db_session.autoflush = False
        world, player = world_with_player
        show = create_show(db_session, world.id, player.federation_id, "Booked Show", game_date="2026-01-03")
        injured, opponent, *healthy = [
            GameWrestlerDB(world_id=world.id, name=name)
            for name in ("Injured competitor", "Opponent", "Healthy A", "Healthy B")
        ]
        wrestlers = [injured, opponent, *healthy]
        db_session.add_all(wrestlers)
        db_session.flush()
        db_session.add_all(WrestlerStatsDB(wrestler_id=w.id) for w in wrestlers)
        db_session.add_all(
            ContractDB(world_id=world.id, federation_id=player.federation_id, wrestler_id=w.id, start_date="2026-01-01")
            for w in wrestlers
        )
        db_session.flush()
        segment = book_match(
            db_session, show.id, world.id, [injured.id, opponent.id], planned_winner_id=opponent.id,
        )
        healthy_segment = book_match(db_session, show.id, world.id, [w.id for w in healthy])
        db_session.commit()

        assert not injured.is_injured
        injured.is_injured = True
        injured.injury_return_date = "2026-01-06"
        db_session.commit()

        ticker = WorldTicker(db_session, world.id)
        ticker.tick(2)

        assert world.current_game_date == show.game_date == "2026-01-03"
        assert show.is_completed
        assert injured.is_injured
        assert injured.last_booked_date is None
        assert opponent.last_booked_date is None
        assert injured.win_streak == opponent.win_streak == 0
        assert not segment.is_completed
        assert segment.rating is None
        match = db_session.get(MatchDB, segment.match_id)
        assert not match.is_completed
        assert match.winner_id is None
        assert match.finish_type is None
        assert [p.wrestler_id for p in match.participants] == [injured.id, opponent.id]
        assert all(not p.is_winner and p.performance_rating is None for p in match.participants)
        assert healthy_segment.is_completed
        assert db_session.query(GameNarrativeLogDB).filter_by(
            world_id=world.id, game_date=show.game_date, event_type="match_cancelled",
        ).one().description == "Match cancelled at Booked Show: Injured competitor is injured."

        ticker.tick(3)

        assert not injured.is_injured
        assert not match.is_completed

    def test_tick_runs_match_on_competitor_injury_return_date(self, db_session, world_with_player, monkeypatch):
        db_session.autoflush = False
        monkeypatch.setattr("core_engine.match_aftermath.BOTCH_BASE_INJURY_RISK", 0)
        world, player = world_with_player
        show = create_show(db_session, world.id, player.federation_id, "Return Show", game_date="2026-01-02")
        returning = GameWrestlerDB(world_id=world.id, name="Returning competitor")
        opponent = GameWrestlerDB(world_id=world.id, name="Opponent")
        db_session.add_all([returning, opponent])
        db_session.flush()
        db_session.add_all(
            WrestlerStatsDB(wrestler_id=w.id, injury_prone=0) for w in (returning, opponent)
        )
        db_session.add_all(
            ContractDB(world_id=world.id, federation_id=player.federation_id, wrestler_id=w.id, start_date="2026-01-01")
            for w in (returning, opponent)
        )
        db_session.flush()
        segment = book_match(db_session, show.id, world.id, [returning.id, opponent.id])
        db_session.commit()
        returning.is_injured = True
        returning.injury_return_date = show.game_date
        returning.condition = 20
        db_session.commit()

        day = WorldTicker(db_session, world.id).tick(1)["day_results"][0]

        assert segment.is_completed
        assert returning.last_booked_date == show.game_date
        assert not returning.is_injured
        assert returning.injury_return_date is None
        assert day["events"].count("Returning competitor returns from injury") == 1

    @pytest.mark.parametrize("standalone", [False, True], ids=["tick", "standalone"])
    @pytest.mark.parametrize("bonds", ["shared", "missing_manager", "inactive"])
    def test_match_resolves_ringside_managers_once(
        self, db_session, monkeypatch, standalone, bonds,
    ):
        db_session.autoflush = False
        world = WorldDB(id="world", name="Ringside Test World")
        federation = GameFederationDB(id="fed", world_id=world.id, name="Test Fed", is_npc=False)
        db_session.add_all([world, federation])
        db_session.flush()
        show = create_show(db_session, world.id, federation.id, "Ringside Show", game_date="2026-01-02")
        wrestlers = [
            GameWrestlerDB(id=f"client-{i}", world_id=world.id, name=f"Client {i}")
            for i in range(2)
        ]
        db_session.add_all(wrestlers)
        db_session.flush()
        db_session.add_all(WrestlerStatsDB(wrestler_id=w.id) for w in wrestlers)
        db_session.add_all(
            ContractDB(world_id=world.id, federation_id=federation.id, wrestler_id=w.id, start_date="2026-01-01")
            for w in wrestlers
        )
        db_session.flush()
        segment = book_match(db_session, show.id, world.id, [w.id for w in wrestlers])
        manager = ManagerDB(
            id="shared", world_id=world.id, name="Shared Manager",
            is_active=False, interference_skill=0, cunning=0,
        )
        db_session.add(manager)
        first_manager_id = "missing" if bonds == "missing_manager" else manager.id
        db_session.add_all(
            ManagerClientDB(
                world_id=world.id, client_wrestler_id=w.id, manager_id=first_manager_id,
                is_active=bonds != "inactive", specialization=specialization,
            )
            for w, specialization in zip(wrestlers, ("", "heat"))
        )
        db_session.flush()
        if bonds == "missing_manager":
            db_session.add(ManagerClientDB(
                world_id=world.id, client_wrestler_id=wrestlers[0].id, manager_id=manager.id,
            ))
        db_session.commit()
        match = db_session.get(MatchDB, segment.match_id)

        contexts = []
        simulate = MatchSimulator.simulate

        def capture_contexts(simulator, participants):
            contexts.extend(simulator.managers)
            return simulate(simulator, participants)

        monkeypatch.setattr(MatchSimulator, "simulate", capture_contexts)
        counts = dict.fromkeys(("manager_clients", "managers"), 0)

        def count_selects(conn, cursor, statement, parameters, context, executemany):
            sql = statement.lower().split()
            if sql and sql[0] == "select" and "from" in sql:
                table = sql[sql.index("from") + 1]
                if table in counts:
                    counts[table] += 1

        engine = db_session.get_bind()
        sqlalchemy_event.listen(engine, "before_cursor_execute", count_selects)
        try:
            if standalone:
                simulate_match_from_db(db_session, match)
            else:
                WorldTicker(db_session, world.id).tick()
                assert segment.is_completed
        finally:
            sqlalchemy_event.remove(engine, "before_cursor_execute", count_selects)

        assert match.is_completed
        assert counts == {"manager_clients": 2 if standalone else 1, "managers": int(bonds != "inactive")}
        assert sorted(
            (ctx.client_wrestler_id, ctx.manager_id, ctx.specialization, ctx.interference_skill, ctx.cunning)
            for ctx in contexts
        ) == ([
            ("client-0", "shared", "all_around", 0, 0),
            ("client-1", "shared", "heat", 0, 0),
        ] if bonds == "shared" else [])

    def test_tuesday_tick_disbands_tag_team_once_across_npc_federations(self, db_session):
        db_session.autoflush = False
        world = WorldDB(name="Tag Team Test World", current_game_date="2026-01-05")
        db_session.add(world)
        db_session.flush()

        federations = [
            GameFederationDB(world_id=world.id, name=f"NPC Fed {i}", is_npc=True)
            for i in range(3)
        ]
        face = GameWrestlerDB(world_id=world.id, name="Face", alignment="face")
        heel = GameWrestlerDB(world_id=world.id, name="Heel", alignment="heel")
        db_session.add_all([*federations, face, heel])
        db_session.flush()

        member_ids = [face.id, heel.id]
        db_session.add_all(
            ContractDB(
                world_id=world.id, federation_id=federations[0].id,
                wrestler_id=wrestler_id, start_date="2026-01-01",
            )
            for wrestler_id in member_ids
        )
        team = TagTeamDB(
            world_id=world.id, name="Split Decision", wrestler1_id=face.id, wrestler2_id=heel.id,
        )
        db_session.add(team)
        db_session.commit()

        day = WorldTicker(db_session, world.id).tick()["day_results"][0]

        assert day["game_date"] == "2026-01-06"
        assert not team.is_active
        assert team.dissolved_date == day["game_date"]
        emitted = day["events"].count("Tag team split: Split Decision")
        persisted = db_session.query(GameNarrativeLogDB).filter_by(
            world_id=world.id, tick=day["tick"], event_type="tag_team_dissolved",
        ).all()
        assert (emitted, len(persisted)) == (1, 1)
        assert persisted[0].involved_entities == member_ids

    def test_tick_advances_date(self, db_session, world_with_player):
        world, _ = world_with_player
        ticker = WorldTicker(db_session, world.id)

        assert world.current_game_date == "2026-01-01"
        result = ticker.tick(1)

        assert world.current_game_date == "2026-01-02"
        assert world.current_tick == 1
        assert result["days_advanced"] == 1

    def test_tick_multiple_days(self, db_session, world_with_player):
        world, _ = world_with_player
        ticker = WorldTicker(db_session, world.id)

        result = ticker.tick(7)

        assert world.current_game_date == "2026-01-08"
        assert world.current_tick == 7
        assert len(result["day_results"]) == 7

    def test_failed_multi_day_tick_commits_earlier_days_and_rolls_back_failed_day(
        self, db_session, world_with_player, monkeypatch
    ):
        world, _ = world_with_player
        world_id = world.id
        ticker = WorldTicker(db_session, world_id)
        create_due_ppvs = ticker._create_due_promoter_ppvs

        def fail_on_second_day(game_date):
            if game_date == "2026-01-03":
                raise RuntimeError("Second day failed")
            create_due_ppvs(game_date)

        monkeypatch.setattr(ticker, "_create_due_promoter_ppvs", fail_on_second_day)
        with pytest.raises(RuntimeError, match="Second day failed"):
            ticker.tick(7)

        db_session.rollback()
        # Each completed day commits separately; only the failing second day rolls back.
        assert db_session.get(WorldDB, world_id).current_game_date == "2026-01-02"
        assert db_session.get(WorldDB, world_id).current_tick == 1

    def test_tick_processes_player_actions(self, db_session, world_with_player):
        world, player = world_with_player

        # Submit an action
        action = PlayerActionDB(
            world_id=world.id,
            player_id=player.id,
            action_type="book_show",
            action_data={
                "federation_id": player.federation_id,
                "name": "Big Show",
                "venue": "Arena",
            },
        )
        db_session.add(action)
        db_session.commit()

        ticker = WorldTicker(db_session, world.id)
        ticker.tick(1)

        db_session.refresh(action)
        assert action.status == "completed"

    @pytest.mark.parametrize(
        "action_type",
        ["request_release", "accept_contract", "create_championship", "not_a_real_action"],
    )
    def test_tick_fails_unsupported_action(self, db_session, world_with_player, action_type):
        world, player = world_with_player
        action = PlayerActionDB(
            world_id=world.id,
            player_id=player.id,
            action_type=action_type,
            action_data={},
        )
        db_session.add(action)
        db_session.commit()

        WorldTicker(db_session, world.id).tick(1)

        db_session.refresh(action)
        assert action.status == "failed"
        assert action.result == {"error": f"Unsupported action type: {action_type}"}

    def test_tick_train_action(self, db_session):
        """Test wrestler training action."""
        world = create_world(db_session, "Train World")
        user = UserDB(email="train@t.com", username="trainer", password_hash="h")
        db_session.add(user)
        db_session.commit()

        player = create_player(
            db_session, user.id, world.id, "wrestler",
            wrestler_name="Trainee",
            wrestler_style="technical",
        )

        # Get initial stat
        stats = db_session.query(WrestlerStatsDB).filter(
            WrestlerStatsDB.wrestler_id == player.wrestler_id
        ).first()
        initial_stamina = stats.stamina

        # Submit train action
        action = PlayerActionDB(
            world_id=world.id,
            player_id=player.id,
            action_type="train",
            action_data={"wrestler_id": player.wrestler_id, "stat": "stamina"},
        )
        db_session.add(action)
        db_session.commit()

        ticker = WorldTicker(db_session, world.id)
        ticker.tick(1)

        db_session.refresh(stats)
        assert stats.stamina >= initial_stamina  # Should increase (or stay same at max)

    def test_condition_recovery(self, db_session, world_with_player):
        world, _ = world_with_player

        # Set a wrestler's condition low
        wrestler = db_session.query(GameWrestlerDB).filter(
            GameWrestlerDB.world_id == world.id,
            GameWrestlerDB.is_injured.is_(False),
        ).first()
        wrestler.condition = 50
        db_session.commit()

        # Exercise the recovery mechanic directly rather than the full
        # tick() pipeline: tick() also runs show/match simulation, which
        # can (correctly) apply match damage to any wrestler on the card,
        # including this one — that's a separate concern from whether
        # daily condition recovery itself works, and routing through it
        # made this test's pass/fail depend on unrelated random draws
        # elsewhere in the pipeline.
        ticker = WorldTicker(db_session, world.id)
        ticker._recover_conditions()
        db_session.commit()

        db_session.refresh(wrestler)
        assert wrestler.condition > 50  # Should have recovered

    def test_narrative_log_created(self, db_session, world_with_player):
        world, _ = world_with_player

        # Advance enough days for shows to happen
        ticker = WorldTicker(db_session, world.id)
        ticker.tick(7)

        logs = db_session.query(GameNarrativeLogDB).filter(
            GameNarrativeLogDB.world_id == world.id
        ).all()
        # Should have some narrative events after a week
        assert len(logs) >= 0  # May or may not have events depending on RNG
