from tests.conftest import make_test_async_engine
from sqlalchemy.pool import NullPool
"""Live show night: segment by segment on the same seed, audibles between segments, and following along."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from core_engine import match_engine
from game_service import intent_service, llm_policy, live_show_service as live, pickem_service, rng, show_service
from game_service.show_simulation_service import simulate_show
from game_service.world_service import create_world
from models import ids
from models.game_models import (
    Base, GameFederationDB, GameNarrativeLogDB, GameWrestlerDB, MatchDB, PickemPickDB, PlayerDB, ShowDB, UserDB,
    WorldNewsDB, WorldSpectatorDB,
)

SEED = 21


def _quiet(*_args, **_kwargs):
    return None


async def _engine():
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    return engine


@pytest.fixture
async def db():
    engine = await _engine()
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


async def _world(db):
    world = await create_world(db, "Live", world_config={"seed": SEED, "intergender": True})
    await db.flush()
    feds = list((await db.scalars(select(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.name))).all())
    fed = None
    for f in feds:
        if len(await intent_service.roster(db, world.id, f.id)) >= 7:
            fed = f
            break
    other = next(f for f in feds if f.id != fed.id)
    roster = sorted(await intent_service.roster(db, world.id, fed.id), key=lambda w: w.name)
    return world, fed, other, roster


async def _book(db, world, fed, roster, *, matches=2, promo=True, date=None):
    """A card booked under the seed, so two copies of the world book the same ids."""
    with rng.seeded(SEED, f"test:book:{date}:{matches}:{promo}", world_id=world.id):
        show = await show_service.create_show(db, world.id, fed.id, "Fight Night",
                                        game_date=date or world.current_game_date)
        for i in range(matches):
            pair = roster[2 * i:2 * i + 2]
            await show_service.book_match(db, show.id, world.id, [w.id for w in pair], planned_winner_id=pair[0].id)
        if promo:
            await show_service.book_promo_segment(db, show.id, "I'm the best there is.", wrestler_id=roster[6].id,
                                            world_id=world.id, game_date=show.game_date)
        await db.flush()
    return show


async def _results(db, show):
    rows = []
    for seg in await live.sim.card_segments(db, show):
        if seg.match_id:
            m = await db.get(MatchDB, seg.match_id)
            rows.append((ids.stable_key(m.winner_id) if m.winner_id else None, m.match_rating, m.duration_minutes))
        else:
            rows.append((seg.segment_type, seg.rating))
    return rows, show.overall_rating, show.attendance


async def test_live_night_without_audibles_matches_the_show_run_whole():
    engine_a, engine_b = await _engine(), await _engine()
    try:
        a = async_sessionmaker(bind=engine_a, expire_on_commit=False)()
        b = async_sessionmaker(bind=engine_b, expire_on_commit=False)()
        wa, fa, _, ra = await _world(a)
        wb, fb, _, rb = await _world(b)
        sa, sb = await _book(a, wa, fa, ra), await _book(b, wb, fb, rb)
        await simulate_show(a, sa, wa, _quiet)
        await a.flush()

        view = await live.start(b, wb, sb)
        assert view["status"] == "live" and view["segments"][0]["status"] == "next"
        steps = 0
        while view["status"] == "live":
            view = await live.step(b, wb, sb, _quiet)
            steps += 1
        assert steps == len(await live.sim.card_segments(b, sb))
        assert view["status"] == "finished" and view["overall_rating"] is not None
        assert await _results(a, sa) == await _results(b, sb)
    finally:
        await engine_a.dispose()
        await engine_b.dispose()


async def test_ticker_finishes_a_live_show_left_halfway(db):
    w, fed, _, roster = await _world(db)
    show = await _book(db, w, fed, roster)
    await live.start(db, w, show)
    await live.step(db, w, show, _quiet)
    await simulate_show(db, show, w, _quiet)
    await db.flush()
    assert show.is_completed
    assert all(s.is_completed for s in await live.sim.card_segments(db, show) if s.match_id)
    assert (await live.view(db, show))["status"] == "finished"


@pytest.mark.parametrize("scratch", [False, True])
async def test_live_ppv_only_applies_opening_promo_turn_when_a_match_runs(db, scratch):
    world, fed, _, roster = await _world(db)
    speaker, wrestler, opponent = roster[:3]
    speaker.alignment = "face"
    show = await show_service.create_show(db, world.id, fed.id, "Turn Night", show_type="ppv")
    promo = await show_service.book_promo_segment(
        db, show.id, wrestler_id=speaker.id, turn_wrestler_id=speaker.id, turn_alignment="heel",
    )
    await show_service.book_match(db, show.id, world.id, [wrestler.id, opponent.id])
    wrestler.is_injured = scratch
    await db.commit()

    await live.start(db, world, show)
    view = await live.step(db, world, show, _quiet)
    assert view["segments"][0]["rating"] is not None
    assert speaker.alignment == "face"
    await db.commit()
    view = await live.step(db, world, show, _quiet)
    assert view["status"] == ("canceled" if scratch else "finished")
    assert promo.is_completed is not scratch
    assert (promo.promo_turn_result is None) is scratch
    assert speaker.alignment == ("face" if scratch else "heel")
    assert (await db.scalar(select(func.count()).select_from(WorldNewsDB).filter_by(world_id=world.id, category="alignment_turn")) or 0) == (0 if scratch else 1)
    if scratch:
        assert show.attendance == show.gate_revenue == show.ppv_buys == 0


@pytest.mark.parametrize("last_match_scratches", [False, True])
async def test_live_ppv_ignores_removed_scratches_when_finishing(db, last_match_scratches):
    world, fed, _, roster = await _world(db)
    show = await show_service.create_show(db, world.id, fed.id, "Scratch Night", show_type="ppv")
    removed = await show_service.book_match(db, show.id, world.id, [w.id for w in roster[:2]])
    remaining = await show_service.book_match(
        db, show.id, world.id, [w.id for w in roster[2:4]], planned_winner_id=roster[2].id,
    )
    fan = UserDB(username="fan", email="fan@example.test", password_hash="x")
    db.add(fan)
    await db.flush()
    pick = PickemPickDB(
        world_id=world.id, show_id=show.id, match_id=remaining.match_id,
        wrestler_id=roster[2].id, user_id=fan.id,
    )
    db.add(pick)
    roster[0].is_injured = True
    roster[2].is_injured = last_match_scratches
    await db.commit()

    await live.start(db, world, show)
    assert (await live.step(db, world, show, _quiet))["status"] == "live"
    assert not (await db.get(MatchDB, removed.match_id)).is_completed
    assert await show_service.remove_segment(db, show.id, removed.id)
    await db.commit()
    view = await live.step(db, world, show, _quiet)

    if last_match_scratches:
        assert view["status"] == "canceled"
        assert show.attendance == show.gate_revenue == show.ppv_buys == 0
        assert pick.result == "void"
    else:
        assert view["status"] == "finished"
        assert show.gate_revenue > 0 and show.ppv_buys > 0
        assert pick.result in ("right", "wrong")


@pytest.mark.parametrize("finish_live", [False, True])
async def test_live_ppv_settles_aired_promo_after_the_last_match_is_removed(db, finish_live):
    world, fed, _, roster = await _world(db)
    speaker = roster[0]
    speaker.alignment = "face"
    show = await show_service.create_show(db, world.id, fed.id, "Promo Night", show_type="ppv")
    promo = await show_service.book_promo_segment(
        db, show.id, wrestler_id=speaker.id, turn_wrestler_id=speaker.id, turn_alignment="heel",
    )
    match = await show_service.book_match(db, show.id, world.id, [w.id for w in roster[1:3]])
    await db.commit()

    await live.start(db, world, show)
    view = await live.step(db, world, show, _quiet)
    rating = view["segments"][0]["rating"]
    assert rating is not None and speaker.alignment == "face"
    assert await show_service.remove_segment(db, show.id, match.id)
    await db.commit()

    if finish_live:
        view = await live.step(db, world, show, _quiet)
    else:
        await simulate_show(db, show, world, _quiet)
        view = await live.view(db, show)
    assert view["status"] == "finished"
    assert promo.is_completed and promo.rating == rating
    assert view["segments"][0]["rating"] == rating
    assert promo.promo_turn_result is not None and speaker.alignment == "heel"
    assert (await db.scalar(select(func.count()).select_from(WorldNewsDB).filter_by(world_id=world.id, category="alignment_turn")) or 0) == 1


async def test_live_ppv_applies_opposite_promo_turns_in_order_after_last_match_removed(db):
    world, fed, _, roster = await _world(db)
    speaker = roster[0]
    speaker.alignment = "face"
    show = await show_service.create_show(db, world.id, fed.id, "Double Turn Night", show_type="ppv")
    opening = await show_service.book_promo_segment(
        db, show.id, wrestler_id=speaker.id, turn_wrestler_id=speaker.id, turn_alignment="heel",
    )
    match = await show_service.book_match(db, show.id, world.id, [w.id for w in roster[1:3]])
    speaker.alignment = "heel"
    closing = await show_service.book_promo_segment(
        db, show.id, wrestler_id=speaker.id, turn_wrestler_id=speaker.id, turn_alignment="face",
    )
    speaker.alignment = "face"
    await db.commit()

    await live.start(db, world, show)
    view = await live.step(db, world, show, _quiet)
    assert view["status"] == "live" and speaker.alignment == "face"
    assert await show_service.remove_segment(db, show.id, match.id)
    await db.commit()
    view = await live.step(db, world, show, _quiet)

    assert view["status"] == "finished"
    assert speaker.alignment == "face"
    assert opening.promo_turn_result and closing.promo_turn_result
    turns = list((await db.execute(select(GameNarrativeLogDB.event_type).where(GameNarrativeLogDB.world_id == world.id, GameNarrativeLogDB.event_type.in_(("heel_turn", "face_turn"))).order_by(GameNarrativeLogDB.id))).all())
    assert [event_type for (event_type,) in turns] == ["heel_turn", "face_turn"]


async def test_live_ppv_applies_no_promo_turns_if_a_replacement_match_scratches(db):
    world, fed, _, roster = await _world(db)
    speakers = roster[:2]
    for speaker in speakers:
        speaker.alignment = "face"
    popularity = [speaker.popularity for speaker in speakers]
    show = await show_service.create_show(db, world.id, fed.id, "Replacement Night", show_type="ppv")
    opening = await show_service.book_promo_segment(
        db, show.id, wrestler_id=speakers[0].id, turn_wrestler_id=speakers[0].id, turn_alignment="heel",
    )
    match = await show_service.book_match(db, show.id, world.id, [w.id for w in roster[2:4]])
    followup = await show_service.book_promo_segment(
        db, show.id, wrestler_id=speakers[1].id, turn_wrestler_id=speakers[1].id, turn_alignment="heel",
    )
    await show_service.book_promo_segment(db, show.id)
    await db.commit()

    await live.start(db, world, show)
    assert (await live.step(db, world, show, _quiet))["status"] == "live"
    assert await show_service.remove_segment(db, show.id, match.id)
    await db.commit()
    assert (await live.step(db, world, show, _quiet))["status"] == "live"
    await show_service.book_match(db, show.id, world.id, [w.id for w in roster[4:6]])
    roster[4].is_injured = True
    await db.commit()

    assert (await live.step(db, world, show, _quiet))["status"] == "live"
    assert (await live.step(db, world, show, _quiet))["status"] == "canceled"
    assert show.attendance == show.gate_revenue == show.ppv_buys == 0
    assert [speaker.alignment for speaker in speakers] == ["face", "face"]
    assert [speaker.popularity for speaker in speakers] == popularity
    assert opening.promo_turn_result is None and followup.promo_turn_result is None
    assert not (await db.scalar(select(func.count()).select_from(GameNarrativeLogDB).filter_by(world_id=world.id, event_type="heel_turn")) or 0)


async def test_live_ppv_applies_opening_promo_turn_before_match_aftermath(db, monkeypatch):
    world, fed, _, roster = await _world(db)
    speaker, opponent = roster[:2]
    speaker.alignment = "face"
    speaker.alignment_momentum = 0
    show = await show_service.create_show(db, world.id, fed.id, "Opening Turn", show_type="ppv")
    await show_service.book_promo_segment(
        db, show.id, wrestler_id=speaker.id, turn_wrestler_id=speaker.id, turn_alignment="heel",
    )
    await show_service.book_match(db, show.id, world.id, [speaker.id, opponent.id], planned_winner_id=speaker.id)
    await db.commit()
    alignments_at_bell = []
    simulate_match = match_engine.simulate_match_from_db

    def record_alignment(*args, **kwargs):
        alignments_at_bell.append(speaker.alignment)
        return simulate_match(*args, **kwargs)

    monkeypatch.setattr(match_engine, "simulate_match_from_db", record_alignment)
    await live.start(db, world, show)
    assert (await live.step(db, world, show, _quiet))["status"] == "live"
    assert speaker.alignment == "face"
    assert (await live.step(db, world, show, _quiet))["status"] == "finished"

    assert alignments_at_bell == ["heel"]
    assert speaker.alignment == "heel"
    assert speaker.alignment_momentum != 0


async def test_live_ppv_cannot_remove_aired_promo_after_a_match_runs(db):
    world, fed, _, roster = await _world(db)
    speaker = roster[0]
    speaker.alignment = "face"
    show = await show_service.create_show(db, world.id, fed.id, "Late Turn", show_type="ppv")
    await show_service.book_match(db, show.id, world.id, [w.id for w in roster[1:3]])
    promo = await show_service.book_promo_segment(
        db, show.id, wrestler_id=speaker.id, turn_wrestler_id=speaker.id, turn_alignment="heel",
    )
    await show_service.book_promo_segment(db, show.id)
    await db.commit()

    await live.start(db, world, show)
    assert (await live.step(db, world, show, _quiet))["status"] == "live"
    assert (await live.step(db, world, show, _quiet))["status"] == "live"
    await db.commit()

    with pytest.raises(ValueError, match="Cannot remove a completed segment"):
        await show_service.remove_segment(db, show.id, promo.id)
    assert promo.is_completed and promo.rating is not None
    assert promo.promo_turn_result and speaker.alignment == "heel"


async def test_live_ppv_cannot_remove_unscratched_match_after_turns_are_released(db, monkeypatch):
    world, fed, _, roster = await _world(db)
    speaker = roster[0]
    speaker.alignment = "face"
    show = await show_service.create_show(db, world.id, fed.id, "Incomplete Match", show_type="ppv")
    await show_service.book_promo_segment(
        db, show.id, wrestler_id=speaker.id, turn_wrestler_id=speaker.id, turn_alignment="heel",
    )
    match = await show_service.book_match(db, show.id, world.id, [w.id for w in roster[1:3]])
    await show_service.book_match(db, show.id, world.id, [w.id for w in roster[3:5]])
    await db.commit()

    def fail_match(*args, **kwargs):
        raise RuntimeError("Match did not finish")

    monkeypatch.setattr(match_engine, "simulate_match_from_db", fail_match)
    await live.start(db, world, show)
    assert (await live.step(db, world, show, _quiet))["status"] == "live"
    assert (await live.step(db, world, show, _quiet))["status"] == "live"
    await db.commit()

    assert not match.is_completed and not match.match.is_completed
    assert speaker.alignment == "heel"
    with pytest.raises(ValueError, match="Cannot remove a match that has already run"):
        await show_service.remove_segment(db, show.id, match.id)


async def test_going_live_needs_show_day_and_a_card(db):
    w, fed, _, roster = await _world(db)
    future = await _book(db, w, fed, roster, date="2099-01-01")
    with pytest.raises(live.LiveShowError, match="go live on the night"):
        await live.start(db, w, future)
    empty = await show_service.create_show(db, w.id, fed.id, "Empty", game_date=w.current_game_date)
    with pytest.raises(live.LiveShowError, match="Book at least one"):
        await live.start(db, w, empty)
    show = await _book(db, w, fed, roster)
    await live.start(db, w, show)
    with pytest.raises(live.LiveShowError, match="already live"):
        await live.start(db, w, show)


async def test_cut_short_holds_the_rating_in_a_band(db):
    w, fed, _, roster = await _world(db)
    show = await _book(db, w, fed, roster, matches=1, promo=False)
    await live.start(db, w, show)
    view = await live.call_audible(db, w, show, "cut_short")
    assert view["segments"][0]["audible"] == "Kept it short" and view["audibles_left"] == 2
    await live.step(db, w, show, _quiet)
    match = await db.get(MatchDB, (await live.sim.card_segments(db, show))[0].match_id)
    assert 2.0 <= match.match_rating <= 3.5


async def test_change_finish_moves_the_planned_winner_and_costs_morale(db):
    w, fed, _, roster = await _world(db)
    show = await _book(db, w, fed, roster, matches=1, promo=False)
    a, b = roster[0], roster[1]
    a.morale = 60
    await db.flush()
    await live.start(db, w, show)
    with pytest.raises(live.LiveShowError, match="already the planned finish"):
        await live.call_audible(db, w, show, "change_finish", wrestler_id=a.id)
    await live.call_audible(db, w, show, "change_finish", wrestler_id=b.id)
    match = await db.get(MatchDB, (await live.sim.card_segments(db, show))[0].match_id)
    assert match.winner_id == b.id and a.morale == 60 - live.CHANGE_FINISH_MORALE
    with pytest.raises(live.LiveShowError, match="already called an audible"):
        await live.call_audible(db, w, show, "cut_short")


async def test_run_in_comes_from_the_roster_and_costs_a_fee(db):
    w, fed, other, roster = await _world(db)
    show = await _book(db, w, fed, roster, matches=1, promo=False)
    a, b, helper = roster[0], roster[1], roster[5]
    fed.budget = 10000
    outsider = (await intent_service.roster(db, w.id, other.id))[0]
    await db.flush()
    await live.start(db, w, show)
    with pytest.raises(live.LiveShowError, match="isn't in this match"):
        await live.call_audible(db, w, show, "run_in", wrestler_id=a.id, for_wrestler_id=b.id)
    with pytest.raises(live.LiveShowError, match="your own roster"):
        await live.call_audible(db, w, show, "run_in", wrestler_id=outsider.id, for_wrestler_id=b.id)
    await live.call_audible(db, w, show, "run_in", wrestler_id=helper.id, for_wrestler_id=b.id)
    assert fed.budget == 10000 - live.RUN_IN_FEE
    match = await db.get(MatchDB, (await live.sim.card_segments(db, show))[0].match_id)
    assert match.winner_id == b.id
    log = live.narrative_logger(db, w)
    await live.step(db, w, show, log)
    await db.flush()
    assert "ran in" in (match.finish_description or "")
    assert (await db.scalar(select(func.count()).select_from(GameNarrativeLogDB).filter_by(world_id=w.id, event_type="run_in")) or 0) == 1


async def test_run_in_needs_the_money(db):
    w, fed, _, roster = await _world(db)
    show = await _book(db, w, fed, roster, matches=1, promo=False)
    fed.budget = 100
    await db.flush()
    await live.start(db, w, show)
    with pytest.raises(live.LiveShowError, match="budget can't cover"):
        await live.call_audible(db, w, show, "run_in", wrestler_id=roster[5].id, for_wrestler_id=roster[1].id)


async def test_three_audibles_a_show(db):
    w, fed, _, roster = await _world(db)
    show = await _book(db, w, fed, roster, matches=3, promo=False)
    await live.start(db, w, show)
    for _ in range(3):
        await live.call_audible(db, w, show, "cut_short")
        await live.step(db, w, show, _quiet)
    assert show.is_completed  # three matches, three steps


async def test_audible_needs_a_match_next(db):
    w, fed, _, roster = await _world(db)
    show = await show_service.create_show(db, w.id, fed.id, "Talk Show", game_date=w.current_game_date)
    await show_service.book_promo_segment(db, show.id, "Words.", wrestler_id=roster[0].id,
                                    world_id=w.id, game_date=show.game_date)
    await db.flush()
    await live.start(db, w, show)
    with pytest.raises(live.LiveShowError, match="isn't one"):
        await live.call_audible(db, w, show, "cut_short")


async def test_view_hides_unplayed_finishes_and_takes_reactions(db):
    w, fed, _, roster = await _world(db)
    show = await _book(db, w, fed, roster, matches=2, promo=False)
    view = await live.start(db, w, show)
    assert "winner" not in view["segments"][0] and view["segments"][0]["title"].count(" vs ") == 1
    first = view["segments"][0]["segment_id"]
    with pytest.raises(live.LiveShowError, match="once a segment has run"):
        await live.react(db, show, "u1", first, "cheer")
    view = await live.step(db, w, show, _quiet)
    assert view["segments"][0]["status"] == "done" and "winner" in view["segments"][0]
    assert "winner" not in view["segments"][1]
    await live.react(db, show, "u1", first, "cheer")
    view = await live.react(db, show, "u1", first, "fire")
    assert view["segments"][0]["reactions"] == {"cheer": 0, "fire": 1}
    assert view["segments"][0]["your_reaction"] == "fire"


async def test_going_live_closes_pickem(db):
    w, fed, _, roster = await _world(db)
    show = await _book(db, w, fed, roster, matches=1, promo=False)
    match_id = (await live.sim.card_segments(db, show))[0].match_id
    db.add(UserDB(id="u-fan", username="fan", email="fan@example.test", password_hash="x"))
    await db.flush()
    await pickem_service.make_pick(db, w.id, "u-fan", show.id, match_id, roster[0].id)
    await live.start(db, w, show)
    with pytest.raises(pickem_service.PickemError, match="closed"):
        await pickem_service.make_pick(db, w.id, "u-fan", show.id, match_id, roster[1].id)
    assert (await pickem_service.card(db, w.id, show.id, "u-fan"))["status"] == "live"


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "live.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        w, fed, other, roster = await _world(db)
        for uid in ("u-boss", "u-rival", "u-fan", "u-out"):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
        await db.flush()
        db.add(PlayerDB(user_id="u-boss", world_id=w.id, player_type="promoter", federation_id=fed.id))
        db.add(PlayerDB(user_id="u-rival", world_id=w.id, player_type="promoter", federation_id=other.id))
        db.add(WorldSpectatorDB(world_id=w.id, user_id="u-fan"))
        show = await _book(db, w, fed, roster, matches=1, promo=False)
        ids_ = {"world": w.id, "show": show.id, "b": roster[1].id}
        await db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"}
              for n in ("boss", "rival", "fan", "out")}

    async def override_db_sync():
        async with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine, expire_on_commit=False)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, ids_, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


async def test_routes_round_trip(api):
    client, tokens, ids_, sessions = api
    base = f"/game/worlds/{ids_['world']}/live"
    show = f"{base}/{ids_['show']}"

    tonight = client.get(base, headers=tokens["boss"]).json()["shows"]
    assert [s["status"] for s in tonight if s["show_id"] == ids_["show"]] == ["not_started"]
    assert all(s["show_id"] != ids_["show"] for s in client.get(base, headers=tokens["rival"]).json()["shows"])
    assert client.get(show, headers=tokens["rival"]).status_code == 404
    assert client.get(base, headers=tokens["out"]).status_code == 404

    assert client.post(f"{show}/start", headers=tokens["rival"]).status_code == 403
    r = client.post(f"{show}/start", headers=tokens["boss"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "live" and r.json()["you_run_it"] is True

    fan_view = client.get(show, headers=tokens["fan"])
    assert fan_view.status_code == 200 and fan_view.json()["you_run_it"] is False
    assert client.post(f"{show}/audible", headers=tokens["fan"], json={"kind": "cut_short"}).status_code == 403
    r = client.post(f"{show}/audible", headers=tokens["boss"],
                    json={"kind": "change_finish", "wrestler_id": ids_["b"]})
    assert r.status_code == 200, r.text
    assert client.post(f"{show}/audible", headers=tokens["boss"], json={"kind": "cut_short"}).status_code == 409

    r = client.post(f"{show}/next", headers=tokens["boss"])
    assert r.status_code == 200 and r.json()["status"] == "finished"
    seg = r.json()["segments"][0]["segment_id"]
    r = client.post(f"{show}/react", headers=tokens["fan"], json={"segment_id": seg, "reaction": "fire"})
    assert r.status_code == 200 and r.json()["segments"][0]["reactions"] == {"fire": 1}
    assert client.post(f"{show}/next", headers=tokens["boss"]).status_code == 409
    async with sessions() as db:
        assert (await db.get(ShowDB, ids_["show"])).is_completed
        assert (await db.scalar(select(func.count()).select_from(GameWrestlerDB)) or 0) > 0


@pytest.mark.parametrize("settings,server_enabled,spent,expected", [
    pytest.param({"mode": "off"}, True, 0, False, id="world-off"),
    pytest.param({"mode": "full"}, False, 0, False, id="server-off"),
    pytest.param({"mode": "full", "daily_budget_usd": 0}, True, 0, False, id="zero-budget"),
    pytest.param({"mode": "full", "daily_budget_usd": 0.01}, True, 0.01, False, id="spent-budget"),
    pytest.param({"mode": "full", "overrides": {f: False for f in llm_policy.FEATURES}},
                 True, 0, False, id="disabled-features"),
    pytest.param({"mode": "key_moments"}, True, 0, True, id="key-moments"),
    pytest.param({"mode": "full"}, True, 0, True, id="full"),
    pytest.param({"mode": "full", "daily_budget_usd": 0.01}, True, 0, True, id="budget-during-show"),
    pytest.param({"mode": "full", "overrides": {f: f == "match_narrative" for f in llm_policy.FEATURES}},
                 True, 0, True, id="narrative-only"),
])
async def test_live_next_applies_world_policy_and_records_usage(
    api, monkeypatch, fake_llm, settings, server_enabled, spent, expected,
):
    from models.core_models import WorldDB, WorldStateDB

    client, tokens, ids_, sessions = api
    async with sessions() as db:
        llm_policy.set_settings(await db.get(WorldDB, ids_["world"]), settings)
        if spent:
            db.add(WorldStateDB(world_id=ids_["world"], key=llm_policy.USAGE_KEY, value={
                llm_policy._today(): {"calls": 1, "cost_usd": spent,
                                      "by_feature": {"promo": {"calls": 1, "cost_usd": spent}}},
            }))
        await db.commit()
    monkeypatch.setenv("LLMFED_USE_LLM", "1" if server_enabled else "0")
    fake_llm.cost_per_call = 0.01
    before = len(fake_llm.calls)
    path = f"/game/worlds/{ids_['world']}/live/{ids_['show']}"
    response = client.post(f"{path}/start", headers=tokens["boss"])
    assert response.status_code == 200, response.text
    assert len(fake_llm.calls) == before
    response = client.post(f"{path}/next", headers=tokens["boss"])
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "finished"
    calls = len(fake_llm.calls) - before
    assert bool(calls) is expected
    if expected and (settings.get("daily_budget_usd") == 0.01 or settings.get("overrides")):
        assert calls == 1
    assert client.post(f"{path}/next", headers=tokens["boss"]).status_code == 409
    assert len(fake_llm.calls) - before == calls
    assert llm_policy.current_world_id() is None
    async with sessions() as db:
        world = await db.get(WorldDB, ids_["world"])
        today = (await llm_policy.usage_report(db, world))["today"]
        assert today["calls"] == calls + int(bool(spent))
        assert today["cost_usd"] == pytest.approx(spent + 0.01 * calls)
        assert sum(v["calls"] for v in today["by_feature"].values()) == today["calls"]
        if expected:
            assert today["by_feature"]["match_narrative"]["calls"] == 1
        if settings["mode"] == "key_moments":
            assert "character_agency" not in today["by_feature"]
