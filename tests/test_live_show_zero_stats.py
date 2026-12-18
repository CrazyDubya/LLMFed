"""Live-show penalties preserve valid zero stats and only default missing values."""

from sqlalchemy.ext.asyncio import create_async_engine
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from game_service import intent_service, llm_policy, live_show_service as live, show_service
from game_service.world_service import create_world
from models.game_models import Base, GameFederationDB, MatchDB


@pytest.fixture
async def live_match():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    try:
        with llm_policy.offline():
            async with async_sessionmaker(bind=engine, expire_on_commit=False)() as db:
                world = await create_world(db, "Audible penalties", world_config={"seed": 21})
                await db.flush()
                feds = list((await db.scalars(select(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.name))).all())
                fed = await anext(f for f in feds if len(await intent_service.roster(db, world.id, f.id)) >= 3)
                roster = sorted(await intent_service.roster(db, world.id, fed.id), key=lambda w: w.name)
                show = await show_service.create_show(db, world.id, fed.id, "Fight Night", game_date=world.current_game_date)
                await show_service.book_match(db, show.id, world.id, [w.id for w in roster[:2]],
                                        planned_winner_id=roster[0].id)
                fed.budget = 10000
                await db.flush()
                await live.start(db, world, show)
                yield db, world, fed, show, roster
    finally:
        await engine.dispose()


@pytest.mark.parametrize("morale,expected", [(0, 0), (3, 0), (60, 52), (None, 42)])
async def test_changing_finish_never_raises_morale_from_zero(live_match, morale, expected):
    db, world, _, show, roster = live_match
    old_winner, new_winner = roster[:2]
    old_winner.morale = morale
    await db.flush()

    await live.call_audible(db, world, show, "change_finish", wrestler_id=new_winner.id)
    match = await db.get(MatchDB, (await live.sim.card_segments(db, show))[0].match_id)
    assert match.winner_id == new_winner.id
    await db.commit()
    await db.refresh(old_winner)
    assert old_winner.morale == expected


@pytest.mark.parametrize("condition,expected", [(0, 0), (2, 0), (60, 57), (None, 97)])
async def test_run_in_never_heals_zero_condition(live_match, condition, expected):
    db, world, fed, show, roster = live_match
    beneficiary, helper = roster[1:3]
    helper.condition = condition
    await db.flush()
    await live.call_audible(db, world, show, "run_in", wrestler_id=helper.id, for_wrestler_id=beneficiary.id)
    events = []

    result = await live.step(db, world, show, lambda event, *_args, **_kwargs: events.append(event))
    assert result["status"] == "finished"
    assert "run_in" in events
    assert fed.budget == 10000 - live.RUN_IN_FEE
    await db.commit()
    await db.refresh(helper)
    assert helper.condition == expected
