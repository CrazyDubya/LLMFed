"""Tests for the show booking service."""

from sqlalchemy.ext.asyncio import create_async_engine
import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import async_sessionmaker

from models.db_models import Base
from models.game_models import (
    ChampionshipDB, ContractDB, MatchDB, MatchParticipantDB, GameFederationDB, GameWrestlerDB, PPVEventDB, WorldDB,
    TagTeamDB, WrestlerStatsDB,
)
from game_service import show_service
from game_service.world_service import create_world
from game_service.show_service import (
    create_show, book_match, book_promo_segment, get_show_card,
    npc_book_card,
)


@pytest.mark.parametrize("unavailable", ["is_injured", "is_active"])
async def test_promoter_tournament_rebooks_a_draw_then_settles_cancellation(db_session, world_with_fed, monkeypatch, unavailable):
    from core_engine.match_engine import MatchResult, MatchSimulator
    from game_service.promoter_tournament_service import book_bout, create_promoter_tournament, tournament_view
    from game_service.show_simulation_service import simulate_show
    from game_service.tournament_service import TournamentFormat

    world, fed = world_with_fed
    entrants = [GameWrestlerDB(world_id=world.id, name=name) for name in ("A", "B")]
    db_session.add_all(entrants)
    await db_session.flush()
    for entrant in entrants:
        db_session.add(WrestlerStatsDB(wrestler_id=entrant.id))
        db_session.add(ContractDB(
            wrestler_id=entrant.id, world_id=world.id, federation_id=fed.id, start_date="2026-01-01",
        ))
    await db_session.flush()
    cup = await create_promoter_tournament(
        db_session, world.id, fed.id, "Cup", TournamentFormat.SINGLE_ELIMINATION, [w.id for w in entrants],
    )
    bout_id = (await tournament_view(db_session, cup))["bouts"][0]["match_id"]
    first = await create_show(db_session, world.id, fed.id, "First", game_date="2026-01-02")
    same_date = await create_show(db_session, world.id, fed.id, "Same date", game_date="2026-01-02")
    next_show = await create_show(db_session, world.id, fed.id, "Later", game_date="2026-01-03")
    await book_bout(db_session, world.id, fed.id, cup.id, bout_id, first.id)
    monkeypatch.setattr(MatchSimulator, "simulate", lambda *_: MatchResult(
        winner_id=None, finish_type="time_limit_draw", match_rating=3.0, crowd_heat=50, duration_ticks=15,
    ))
    await simulate_show(db_session, first, world, lambda *args, **kwargs: None)
    draw = await tournament_view(db_session, cup)
    assert draw["bouts"][0]["status"] == "ready"
    assert draw["bouts"][0]["last_outcome"] == "draw"
    assert not draw["is_complete"]
    with pytest.raises(ValueError, match="later show"):
        await book_bout(db_session, world.id, fed.id, cup.id, bout_id, same_date.id)

    setattr(entrants[0], unavailable, unavailable == "is_injured")
    await db_session.flush()
    await book_bout(db_session, world.id, fed.id, cup.id, bout_id, next_show.id)
    await simulate_show(db_session, next_show, world, lambda *args, **kwargs: None)
    final = await tournament_view(db_session, cup)
    assert final["is_complete"] and final["winner_id"] == entrants[1].id
    assert final["bouts"][0]["last_outcome"] == "forfeit"
    assert not (await db_session.get(MatchDB, final["bouts"][0]["match_result_id"])).is_completed


async def test_round_robin_decider_rebooks_without_retired_leader(db_session, world_with_fed, monkeypatch):
    from core_engine.match_engine import MatchResult, MatchSimulator
    from game_service.promoter_tournament_service import book_bout, create_promoter_tournament, tournament_view
    from game_service.show_simulation_service import simulate_show
    from game_service.tournament_service import TournamentFormat

    world, fed = world_with_fed
    entrants = [GameWrestlerDB(world_id=world.id, name=name) for name in ("A", "B", "C")]
    db_session.add_all(entrants)
    await db_session.flush()
    for entrant in entrants:
        db_session.add(WrestlerStatsDB(wrestler_id=entrant.id))
        db_session.add(ContractDB(
            wrestler_id=entrant.id, world_id=world.id, federation_id=fed.id, start_date="2026-01-01",
        ))
    await db_session.flush()
    a, b, c = [w.id for w in entrants]
    league = await create_promoter_tournament(db_session, world.id, fed.id, "League", TournamentFormat.ROUND_ROBIN, [a, b, c])
    league_show = await create_show(db_session, world.id, fed.id, "League night", game_date="2026-01-02")
    first = await create_show(db_session, world.id, fed.id, "First decider", game_date="2026-01-03")
    later = await create_show(db_session, world.id, fed.id, "Decider rematch", game_date="2026-01-04")
    for bout in (await tournament_view(db_session, league))["bouts"]:
        await book_bout(db_session, world.id, fed.id, league.id, bout["match_id"], league_show.id)

    wins = {frozenset((a, b)): a, frozenset((a, c)): c, frozenset((b, c)): b}

    def simulate(_, participants):
        return MatchResult(
            winner_id=wins[frozenset(p.wrestler_id for p in participants)], finish_type="pinfall",
            match_rating=3.0, crowd_heat=50, duration_ticks=15,
        )

    monkeypatch.setattr(MatchSimulator, "simulate", simulate)
    await simulate_show(db_session, league_show, world, lambda *args, **kwargs: None)
    decider = (await tournament_view(db_session, league))["bouts"][-1]
    assert decider["entrant_ids"] == [a, b, c]
    await book_bout(db_session, world.id, fed.id, league.id, decider["match_id"], first.id)
    entrants[0].is_active = False
    await db_session.flush()
    await simulate_show(db_session, first, world, lambda *args, **kwargs: None)

    reopened = (await tournament_view(db_session, league))["bouts"][-1]
    assert reopened["status"] == "ready"
    assert reopened["entrant_ids"] == [b, c]
    assert [reopened["participant_a_id"], reopened["participant_b_id"]] == [b, c]
    await book_bout(db_session, world.id, fed.id, league.id, reopened["match_id"], later.id)
    await simulate_show(db_session, later, world, lambda *args, **kwargs: None)
    result = await tournament_view(db_session, league)
    assert result["is_complete"] and result["winner_id"] == b
    assert [row["points"] for row in result["standings"]] == [3, 3, 3]


@pytest.mark.parametrize("format_name", ["single_elimination", "double_elimination"])
async def test_promoter_tournament_advances_once_across_reloaded_shows(db_session, world_with_fed, format_name, monkeypatch):
    from core_engine.match_engine import MatchResult, MatchSimulator
    from game_service.promoter_tournament_service import (
        book_bout, create_promoter_tournament, get_tournament, tournament_view,
    )
    from game_service.tournament_service import TournamentFormat
    from game_service.world_ticker import WorldTicker

    world, fed = world_with_fed
    world_id, fed_id = world.id, fed.id
    fed.is_npc = False
    entrant_ids = [f"entrant-{i}" for i in range(4 if format_name == "single_elimination" else 2)]
    for entrant_id in entrant_ids:
        db_session.add(GameWrestlerDB(id=entrant_id, world_id=world_id, name=entrant_id))
        db_session.add(WrestlerStatsDB(wrestler_id=entrant_id))
        db_session.add(ContractDB(
            wrestler_id=entrant_id, world_id=world_id, federation_id=fed_id, start_date="2026-01-01",
        ))
    await db_session.flush()
    first = await create_show(db_session, world_id, fed_id, "Opening Night", game_date="2026-01-02")
    second = await create_show(db_session, world_id, fed_id, "Final Night", game_date="2026-01-03")
    first_id, second_id = first.id, second.id
    cup = await create_promoter_tournament(db_session, world_id, fed_id, "Cup", TournamentFormat(format_name), entrant_ids)
    cup_id = cup.id
    simulate = MatchSimulator.simulate

    def decide_tournament_bout(simulator, participants):
        if all(p.wrestler_id in entrant_ids for p in participants):
            return MatchResult(
                winner_id=simulator.planned_winner_id, finish_type="pinfall",
                match_rating=3.0, crowd_heat=50, duration_ticks=15,
            )
        return simulate(simulator, participants)

    monkeypatch.setattr(MatchSimulator, "simulate", decide_tournament_bout)

    async def view(session):
        return await tournament_view(session, await get_tournament(session, world_id, fed_id, cup_id))

    async def book_ready(session, show_id):
        for bout in (await view(session))["bouts"]:
            if bout["status"] == "ready":
                await book_bout(session, world_id, fed_id, cup_id, bout["match_id"], show_id)
                attempt_id = next(b for b in (await view(session))["bouts"] if b["match_id"] == bout["match_id"])["match_result_id"]
                (await session.scalars(select(MatchDB).filter_by(id=attempt_id, world_id=world_id))).one().winner_id = bout["participant_a_id"]
                await session.flush()

    await book_ready(db_session, first_id)
    assert not (await view(db_session))["is_complete"]
    assert all(p["wins"] == 0 for p in (await view(db_session))["participants"])
    await db_session.commit()

    # Like the real API/ticker, no autoflush and a fresh session on every reload.
    sessions = async_sessionmaker(bind=db_session.bind, autoflush=False, expire_on_commit=False)
    async with sessions() as session:
        await WorldTicker(session, world_id).tick()
    async with sessions() as session:
        after_first = await view(session)
        assert not after_first["is_complete"]
        assert sum(p["wins"] for p in after_first["participants"]) == (2 if len(entrant_ids) == 4 else 1)
        assert sum(b["status"] == "ready" for b in after_first["bouts"]) == 1
        await book_ready(session, second_id)
        await session.commit()
    async with sessions() as session:
        await WorldTicker(session, world_id).tick()
    async with sessions() as session:
        final = await view(session)
        assert final["is_complete"]
        assert final["winner_id"] in entrant_ids
        assert sum(p["wins"] for p in final["participants"]) == (3 if len(entrant_ids) == 4 else 2)
        await WorldTicker(session, world_id).tick()
    async with sessions() as session:
        assert await view(session) == final


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(bind=engine, expire_on_commit=False)
    session = Session()
    yield session
    await session.close()


async def test_scheduled_show_keeps_its_card_locked_until_close(tmp_path, monkeypatch):
    from core_engine.match_engine import MatchResult, MatchSimulator
    from game_service.promoter_tournament_service import (
        book_bout, create_promoter_tournament, get_tournament, tournament_view,
    )
    from game_service.stable_service import create_stable
    from game_service.tournament_service import TournamentFormat
    from game_service.world_ticker import WorldTicker

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'show.db'}", connect_args={"timeout": 0})
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    async with sessions() as session:
        world = await create_world(session, "Show Test World", world_config={"intergender": True})
        world_id = world.id
        fed_id = (await session.execute(select(GameFederationDB.id).filter_by(world_id=world_id))).first()[0]
        entrant_ids = []
        for name in ("A", "B", "C"):
            entrant = GameWrestlerDB(world_id=world_id, name=name)
            session.add(entrant)
            await session.flush()
            entrant_ids.append(entrant.id)
            session.add_all([
                WrestlerStatsDB(wrestler_id=entrant.id),
                ContractDB(wrestler_id=entrant.id, world_id=world_id, federation_id=fed_id, start_date="2026-01-01"),
            ])
        await session.flush()
        await create_stable(session, world_id, fed_id, "The Pack", entrant_ids[0], entrant_ids)
        show = await create_show(session, world_id, fed_id, "Opening Night", game_date="2026-01-02")
        show_id = show.id
        await book_match(session, show_id, world_id, wrestler_ids=entrant_ids[:2], planned_winner_id=entrant_ids[0])
        cup = await create_promoter_tournament(
            session, world_id, fed_id, "Cup", TournamentFormat.SINGLE_ELIMINATION, entrant_ids[:2],
        )
        cup_id = cup.id
        bout_id = (await tournament_view(session, cup))["bouts"][0]["match_id"]
        await session.commit()

    monkeypatch.setattr(MatchSimulator, "simulate", lambda *_: MatchResult(
        winner_id=entrant_ids[0], finish_type="pinfall", match_rating=3.0, crowd_heat=50, duration_ticks=15,
    ))
    async with sessions() as simulation:
        ticker = WorldTicker(simulation, world_id)
        booking_blocked = False

        def _run_in_thread(coro_fn):
            import asyncio
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(lambda: asyncio.run(coro_fn())).result()

        def book_before_card_read(_conn, _cursor, statement, *_args):
            nonlocal booking_blocked
            if not booking_blocked and statement.startswith("SELECT show_segments."):
                async def _try_book():
                    async with sessions() as promoter:
                        with pytest.raises(OperationalError, match="database is locked"):
                            await book_bout(promoter, world_id, fed_id, cup_id, bout_id, show_id)
                _run_in_thread(_try_book)
                booking_blocked = True

        def book_after_mid_show_commit(_session):
            async def _do_book():
                async with sessions() as promoter:
                    await book_bout(promoter, world_id, fed_id, cup_id, bout_id, show_id)
                    await promoter.commit()
            _run_in_thread(_do_book)

        sim_conn = await simulation.connection()
        event.listen(sim_conn._proxied, "before_cursor_execute", book_before_card_read)
        event.listen(simulation.sync_session, "after_commit", book_after_mid_show_commit)
        await ticker._simulate_shows("2026-01-01", "2026-01-02")
        assert booking_blocked
        event.remove(simulation.sync_session, "after_commit", book_after_mid_show_commit)
        await simulation.commit()

    async with sessions() as promoter:
        cup = await get_tournament(promoter, world_id, fed_id, cup_id)
        assert (await tournament_view(promoter, cup))["bouts"][0]["status"] == "ready"
        with pytest.raises(ValueError, match="pending show"):
            await book_bout(promoter, world_id, fed_id, cup_id, bout_id, show_id)


async def test_tournament_booking_locks_world_before_show(db_session, world_with_fed):
    from game_service.promoter_tournament_service import book_bout, create_promoter_tournament, tournament_view
    from game_service.tournament_service import TournamentFormat

    world, fed = world_with_fed
    entrant_ids = [wrestler_id for (wrestler_id,) in await db_session.execute(select(ContractDB.wrestler_id).filter_by(world_id=world.id, federation_id=fed.id, status="active").limit(2))]
    cup = await create_promoter_tournament(
        db_session, world.id, fed.id, "Cup", TournamentFormat.SINGLE_ELIMINATION, entrant_ids,
    )
    bout_id = (await tournament_view(db_session, cup))["bouts"][0]["match_id"]
    show = await create_show(db_session, world.id, fed.id, "Opening Night", game_date="2026-01-02")
    writes = []

    def record_write(_conn, _cursor, statement, *_args):
        if statement.startswith(("UPDATE ", "INSERT ")):
            writes.append(statement.split()[:3])

    connection = await db_session.connection()
    event.listen(connection._proxied, "before_cursor_execute", record_write)
    try:
        await book_bout(db_session, world.id, fed.id, cup.id, bout_id, show.id)
    finally:
        event.remove(connection._proxied, "before_cursor_execute", record_write)

    assert writes[:3] == [["UPDATE", "worlds", "SET"], ["UPDATE", "shows", "SET"], ["INSERT", "INTO", "matches"]]


@pytest.fixture
async def world_with_fed(db_session):
    """Create a world and return (world, first_federation)."""
    world = await create_world(db_session, "Show Test World", world_config={"intergender": True})
    fed = (await db_session.scalars(select(GameFederationDB).where(GameFederationDB.world_id == world.id))).first()
    return world, fed


class TestShowCreation:
    async def test_create_show(self, db_session, world_with_fed):
        world, fed = world_with_fed
        show = await create_show(
            db_session, world.id, fed.id,
            "Monday Night", show_type="weekly",
            game_date="2026-01-05",
        )
        assert show.id is not None
        assert show.name == "Monday Night"
        assert show.show_type == "weekly"

    async def test_book_match_on_show(self, db_session, world_with_fed):
        world, fed = world_with_fed
        show = await create_show(db_session, world.id, fed.id, "Test Show", game_date="2026-01-05")

        wrestlers = list((await db_session.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world.id).limit(2))).all())

        seg = await book_match(
            db_session, show.id, world.id,
            wrestler_ids=[w.id for w in wrestlers],
            planned_winner_id=wrestlers[0].id,
        )
        await db_session.commit()

        assert seg.segment_type == "match"
        assert seg.match_id is not None
        assert seg.position == 1

        # Match and participants created
        match = await db_session.get(MatchDB, seg.match_id)
        assert match is not None
        parts = list((await db_session.scalars(select(MatchParticipantDB).where(MatchParticipantDB.match_id == match.id))).all())
        assert len(parts) == 2

    async def test_book_promo_segment(self, db_session, world_with_fed):
        world, fed = world_with_fed
        show = await create_show(db_session, world.id, fed.id, "Promo Show", game_date="2026-01-05")

        seg = await book_promo_segment(db_session, show.id, "Big promo time")
        assert seg.segment_type == "promo"
        assert seg.description == "Big promo time"

    async def test_promo_position_is_unique_per_show(self, db_session, world_with_fed):
        world, fed = world_with_fed
        show = await create_show(db_session, world.id, fed.id, "Promo Show")
        other_show = await create_show(db_session, world.id, fed.id, "Other Show")
        wrestlers = list((await db_session.scalars(select(GameWrestlerDB).filter_by(world_id=world.id).limit(2))).all())
        match = await book_match(db_session, show.id, world.id, [w.id for w in wrestlers], position=1)

        with pytest.raises(ValueError, match="Card position 1 is already taken on this show"):
            await book_promo_segment(db_session, show.id, position=1, wrestler_id=wrestlers[0].id)

        promo = await book_promo_segment(db_session, other_show.id, position=1, wrestler_id=wrestlers[0].id)
        assert promo.position == 1
        assert await get_show_card(db_session, show.id) == [match]
        assert await get_show_card(db_session, other_show.id) == [promo]

    async def test_multiple_segments_auto_position(self, db_session, world_with_fed):
        world, fed = world_with_fed
        show = await create_show(db_session, world.id, fed.id, "Multi Show", game_date="2026-01-05")

        wrestlers = list((await db_session.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world.id).limit(4))).all())

        seg1 = await book_match(db_session, show.id, world.id,
                          [wrestlers[0].id, wrestlers[1].id])
        seg2 = await book_promo_segment(db_session, show.id, "Mid-show promo")
        seg3 = await book_match(db_session, show.id, world.id,
                          [wrestlers[2].id, wrestlers[3].id])

        assert seg1.position == 1
        assert seg2.position == 2
        assert seg3.position == 3

    async def test_get_show_card(self, db_session, world_with_fed):
        world, fed = world_with_fed
        show = await create_show(db_session, world.id, fed.id, "Card Show", game_date="2026-01-05")

        wrestlers = list((await db_session.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world.id).limit(2))).all())

        await book_match(db_session, show.id, world.id, [w.id for w in wrestlers])
        await book_promo_segment(db_session, show.id, "Promo")
        await db_session.commit()

        card = await get_show_card(db_session, show.id)
        assert len(card) == 2
        assert card[0].position < card[1].position


class TestNPCBooking:
    @pytest.mark.parametrize("holder", [None, 0, 2], ids=["vacant", "holder-booked", "holder-absent"])
    async def test_npc_weekly_title_match(self, db_session, monkeypatch, holder):
        from game_service import show_service

        world = WorldDB(name="Weekly world")
        db_session.add(world)
        await db_session.flush()
        fed = GameFederationDB(world_id=world.id, name="Weekly federation", is_npc=True)
        wrestlers = [
            GameWrestlerDB(world_id=world.id, name=f"Wrestler {i}", is_injured=i == 2)
            for i in range(3)
        ]
        db_session.add_all([fed, *wrestlers])
        await db_session.flush()
        db_session.add_all(
            ContractDB(world_id=world.id, federation_id=fed.id, wrestler_id=w.id, start_date="2026-01-01")
            for w in wrestlers
        )
        champ = ChampionshipDB(
            world_id=world.id, federation_id=fed.id, name="World title",
            current_holder_id=wrestlers[holder].id if holder is not None else None,
        )
        db_session.add(champ)
        show = await create_show(db_session, world.id, fed.id, "Weekly")
        monkeypatch.setattr(show_service.random, "choices", lambda *args, **kwargs: ["count_out"])

        segment, = await npc_book_card(db_session, show)

        match = await db_session.get(MatchDB, segment.match_id)
        await db_session.refresh(match, ["participants"])
        assert {p.wrestler_id for p in match.participants} == {w.id for w in wrestlers[:2]}
        assert match.is_title_match is (holder != 2)
        assert match.championship_id == (champ.id if holder != 2 else None)
        assert match.finish_type == ("pinfall" if holder != 2 else "count_out")
        assert champ.current_holder_id == (wrestlers[holder].id if holder is not None else None)

    async def test_completed_show_rejects_booking(self, db_session, world_with_fed):
        world, fed = world_with_fed
        show = await create_show(db_session, world.id, fed.id, "Completed show")
        show.is_completed = True
        await db_session.flush()
        wrestlers = list((await db_session.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world.id).limit(2))).all())
        for book in [
            lambda: book_match(db_session, show.id, world.id, [w.id for w in wrestlers]),
            lambda: book_promo_segment(db_session, show.id),
            lambda: npc_book_card(db_session, show),
        ]:
            with pytest.raises(ValueError, match="Cannot book segments on a completed show"):
                await book()
        assert await get_show_card(db_session, show.id) == []

    @pytest.mark.parametrize("state", ["is_completed", "is_canceled"])
    async def test_closed_show_is_refused_even_with_nobody_to_book(self, db_session, state):
        # Was flaky: a federation with fewer than two available wrestlers
        # returned an empty card before the show's state was checked.
        world = WorldDB(name="Empty world")
        db_session.add(world)
        await db_session.flush()
        fed = GameFederationDB(world_id=world.id, name="Empty federation")
        db_session.add(fed)
        await db_session.flush()
        show = await create_show(db_session, world.id, fed.id, "Closed show")
        setattr(show, state, True)
        await db_session.flush()
        with pytest.raises(ValueError, match="Cannot book segments on a"):
            await npc_book_card(db_session, show)

    @pytest.mark.parametrize("roster_size", [0, 12])
    async def test_npc_booking_select_count(self, db_session, roster_size):
        world = WorldDB(name="SQL count world")
        db_session.add(world)
        await db_session.flush()
        fed = GameFederationDB(world_id=world.id, name="SQL count federation")
        db_session.add(fed)
        await db_session.flush()
        for i in range(roster_size):
            wrestler = GameWrestlerDB(world_id=world.id, name=f"Wrestler {i}", is_npc=True)
            db_session.add(wrestler)
            await db_session.flush()
            db_session.add(ContractDB(
                world_id=world.id, federation_id=fed.id, wrestler_id=wrestler.id,
                start_date="2026-01-01",
            ))
        show = await create_show(db_session, world.id, fed.id, "SQL count show")
        statements = []

        def count_selects(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)

        event.listen(db_session.get_bind(), "before_cursor_execute", count_selects)
        try:
            segments = await npc_book_card(db_session, show)
        finally:
            event.remove(db_session.get_bind(), "before_cursor_execute", count_selects)

        if roster_size:
            assert len(segments) >= 3
            assert len(statements) <= 21  # feud angle lookup, plus two when the AI springs a surprise
            assert sum("FROM shows" in sql for sql in statements) == 1
            assert sum("count(" in sql.lower() and "show_segments" in sql for sql in statements) == 1
            card = await get_show_card(db_session, show.id)
            assert [seg.position for seg in card] == list(range(1, len(card) + 1))
        else:
            assert segments == []
            assert len(statements) == 2

    @pytest.mark.parametrize("main_event", [False, True], ids=["undercard", "main-event"])
    @pytest.mark.parametrize("available_count", [4, 3], ids=["complete-pairs", "injured-partner"])
    async def test_npc_books_ppv_tag_match_only_with_both_pairs(self, db_session, main_event, available_count):
        world = WorldDB(name="PPV World")
        db_session.add(world)
        await db_session.flush()
        fed = GameFederationDB(world_id=world.id, name="PPV Federation")
        wrestlers = [
            GameWrestlerDB(world_id=world.id, name=f"Wrestler {i}", is_injured=i >= available_count)
            for i in range(4)
        ]
        db_session.add_all([fed, *wrestlers])
        await db_session.flush()
        wrestler_ids = [w.id for w in wrestlers]
        db_session.add_all(
            ContractDB(world_id=world.id, federation_id=fed.id, wrestler_id=wid, start_date="2026-01-01")
            for wid in wrestler_ids
        )
        show = await create_show(db_session, world.id, fed.id, "PPV", show_type="ppv", game_date="2026-01-05")
        tag_plan = {"match_type": "tag_team", "wrestler_ids": wrestler_ids}
        ppv = PPVEventDB(
            world_id=world.id, federation_id=fed.id, name=show.name, scheduled_date=show.game_date,
            planned_main_event=tag_plan if main_event else {},
            planned_matches=[] if main_event else [tag_plan],
        )

        segments = await npc_book_card(db_session, show, ppv_event=ppv)

        assert len(segments) == 1
        match = await db_session.get(MatchDB, segments[0].match_id)
        await db_session.refresh(match, ["participants"])
        if available_count == 4:
            assert match.match_type == "tag_team"
            assert {p.wrestler_id: p.team for p in match.participants} == dict(zip(wrestler_ids, [0, 0, 1, 1]))
        else:
            assert match.match_type == "singles"
            assert {p.wrestler_id for p in match.participants} <= set(wrestler_ids[:available_count])

    async def test_npc_weekly_tag_booking_skips_inactive_contracted_wrestler(self, db_session, monkeypatch):
        world = WorldDB(name="Tag World")
        db_session.add(world)
        await db_session.flush()
        fed = GameFederationDB(world_id=world.id, name="Tag Federation")
        wrestlers = [
            GameWrestlerDB(world_id=world.id, name=f"Wrestler {i}", is_active=i != 0)
            for i in range(4)
        ]
        db_session.add_all([fed, *wrestlers])
        await db_session.flush()
        db_session.add_all(
            ContractDB(world_id=world.id, federation_id=fed.id, wrestler_id=w.id, start_date="2026-01-01")
            for w in wrestlers
        )
        db_session.add_all(
            TagTeamDB(world_id=world.id, name=f"Team {i}", wrestler1_id=wrestlers[i].id,
                      wrestler2_id=wrestlers[i + 1].id)
            for i in (0, 2)
        )
        show = await create_show(db_session, world.id, fed.id, "Weekly")
        monkeypatch.setattr(show_service, "TAG_TEAM_BOOKING_RATE", 1.0)

        segment, = await npc_book_card(db_session, show)

        match = await db_session.get(MatchDB, segment.match_id)
        await db_session.refresh(match, ["participants"])
        assert match.match_type == "singles"
        assert all(p.wrestler_id != wrestlers[0].id for p in match.participants)

    async def test_npc_book_card_creates_matches(self, db_session, world_with_fed):
        world, fed = world_with_fed
        show = await create_show(db_session, world.id, fed.id, "NPC Show", game_date="2026-01-05")

        segments = await npc_book_card(db_session, show)
        await db_session.commit()

        assert len(segments) > 0
        # All match segments should have valid matches
        for seg in segments:
            assert seg.match_id is not None
            match = await db_session.get(MatchDB, seg.match_id)
            assert match is not None

    async def test_npc_no_duplicate_wrestlers(self, db_session, world_with_fed):
        world, fed = world_with_fed
        show = await create_show(db_session, world.id, fed.id, "Unique Show", game_date="2026-01-05")

        segments = await npc_book_card(db_session, show)
        await db_session.commit()

        # Collect all wrestler IDs across matches
        all_wrestler_ids = []
        for seg in segments:
            parts = list((await db_session.scalars(select(MatchParticipantDB).where(MatchParticipantDB.match_id == seg.match_id))).all())
            for p in parts:
                all_wrestler_ids.append(p.wrestler_id)

        # No wrestler should appear twice
        assert len(all_wrestler_ids) == len(set(all_wrestler_ids))


class TestShowSimulationCardPosition:
    """Card position assignment during show simulation."""

    @staticmethod
    async def _make_wrestlers(db_session, world, count):
        wrestlers = [GameWrestlerDB(world_id=world.id, name=f"CardPos Wrestler {i}") for i in range(count)]
        db_session.add_all(wrestlers)
        await db_session.flush()
        for wrestler in wrestlers:
            db_session.add(WrestlerStatsDB(wrestler_id=wrestler.id))
        await db_session.flush()
        return wrestlers

    @staticmethod
    def _record_card_positions(monkeypatch):
        from core_engine.match_engine import MatchSimulator

        seen = []
        orig_simulate = MatchSimulator.simulate

        def wrapped_simulate(self, participants):
            seen.append(self.card_position)
            return orig_simulate(self, participants)

        monkeypatch.setattr(MatchSimulator, "simulate", wrapped_simulate)
        return seen

    @pytest.mark.parametrize("with_promo", [False, True], ids=["match_only", "with_promo"])
    async def test_single_match_ppv_simulates_as_main_event(self, db_session, world_with_fed, monkeypatch, with_promo):
        from game_service.show_simulation_service import simulate_show

        world, fed = world_with_fed
        wrestlers = await self._make_wrestlers(db_session, world, 2)
        show = await create_show(db_session, world.id, fed.id, "Solo PPV", show_type="ppv", game_date="2026-01-10")
        if with_promo:
            await book_promo_segment(db_session, show.id, position=1, description="Main event hype")
        match_pos = 2 if with_promo else 1
        await book_match(db_session, show.id, world.id, [wrestlers[0].id, wrestlers[1].id], position=match_pos)
        await db_session.commit()

        seen = self._record_card_positions(monkeypatch)
        await simulate_show(db_session, show, world, lambda *args, **kwargs: None)

        assert seen == ["main_event"]

    async def test_single_match_weekly_remains_opener(self, db_session, world_with_fed, monkeypatch):
        from game_service.show_simulation_service import simulate_show

        world, fed = world_with_fed
        wrestlers = await self._make_wrestlers(db_session, world, 2)
        show = await create_show(db_session, world.id, fed.id, "Solo Weekly", show_type="weekly", game_date="2026-01-11")
        await book_match(db_session, show.id, world.id, [wrestlers[0].id, wrestlers[1].id], position=1)
        await db_session.commit()

        seen = self._record_card_positions(monkeypatch)
        await simulate_show(db_session, show, world, lambda *args, **kwargs: None)

        assert seen == ["opener"]

    @pytest.mark.parametrize(
        "match_count,expected",
        [
            (2, ["opener", "main_event"]),
            (3, ["opener", "semifinal", "main_event"]),
            (4, ["opener", "midcard", "semifinal", "main_event"]),
        ],
    )
    async def test_multi_match_ppv_preserves_card_positions(
        self, db_session, world_with_fed, monkeypatch, match_count, expected,
    ):
        from game_service.show_simulation_service import simulate_show

        world, fed = world_with_fed
        wrestlers = await self._make_wrestlers(db_session, world, match_count * 2)
        show = await create_show(db_session, world.id, fed.id, f"{match_count}-Match PPV", show_type="ppv", game_date="2026-01-12")
        for i in range(match_count):
            await book_match(db_session, show.id, world.id, [wrestlers[2 * i].id, wrestlers[2 * i + 1].id], position=i + 1)
        await db_session.commit()

        seen = self._record_card_positions(monkeypatch)
        await simulate_show(db_session, show, world, lambda *args, **kwargs: None)

        assert seen == expected
