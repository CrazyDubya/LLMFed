"""Live show night: segment by segment on the same seed, audibles between segments, and following along."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from core_engine import match_engine
from game_service import intent_service, llm_policy, live_show_service as live, pickem_service, rng, show_service
from game_service.show_simulation_service import simulate_show
from game_service.world_service import create_world
from models import ids
from models.game_models import (
    Base, ContractDB, GameFederationDB, GameNarrativeLogDB, GameWrestlerDB, MatchDB, PickemPickDB, PlayerDB, ShowDB, UserDB,
    WorldNewsDB, WorldSpectatorDB,
)

SEED = 21


def _quiet(*_args, **_kwargs):
    return None


def _engine():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return engine


@pytest.fixture
def db():
    engine = _engine()
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _world(db):
    world = create_world(db, "Live", world_config={"seed": SEED, "intergender": True})
    db.flush()
    feds = db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.name).all()
    fed = next(f for f in feds if len(intent_service.roster(db, world.id, f.id)) >= 7)
    other = next(f for f in feds if f.id != fed.id)
    roster = sorted(intent_service.roster(db, world.id, fed.id), key=lambda w: w.name)
    return world, fed, other, roster


def _book(db, world, fed, roster, *, matches=2, promo=True, date=None):
    """A card booked under the seed, so two copies of the world book the same ids."""
    with rng.seeded(SEED, f"test:book:{date}:{matches}:{promo}", world_id=world.id):
        show = show_service.create_show(db, world.id, fed.id, "Fight Night",
                                        game_date=date or world.current_game_date)
        for i in range(matches):
            pair = roster[2 * i:2 * i + 2]
            show_service.book_match(db, show.id, world.id, [w.id for w in pair], planned_winner_id=pair[0].id)
        if promo:
            show_service.book_promo_segment(db, show.id, "I'm the best there is.", wrestler_id=roster[6].id,
                                            world_id=world.id, game_date=show.game_date)
        db.flush()
    return show


def _results(db, show):
    rows = []
    for seg in live.sim.card_segments(db, show):
        if seg.match_id:
            m = db.get(MatchDB, seg.match_id)
            rows.append((ids.stable_key(m.winner_id) if m.winner_id else None, m.match_rating, m.duration_minutes))
        else:
            rows.append((seg.segment_type, seg.rating))
    return rows, show.overall_rating, show.attendance


def test_live_night_without_audibles_matches_the_show_run_whole():
    engine_a, engine_b = _engine(), _engine()
    try:
        a = sessionmaker(bind=engine_a)()
        b = sessionmaker(bind=engine_b)()
        wa, fa, _, ra = _world(a)
        wb, fb, _, rb = _world(b)
        sa, sb = _book(a, wa, fa, ra), _book(b, wb, fb, rb)
        simulate_show(a, sa, wa, _quiet)
        a.flush()

        view = live.start(b, wb, sb)
        assert view["status"] == "live" and view["segments"][0]["status"] == "next"
        steps = 0
        while view["status"] == "live":
            view = live.step(b, wb, sb, _quiet)
            steps += 1
        assert steps == len(live.sim.card_segments(b, sb))
        assert view["status"] == "finished" and view["overall_rating"] is not None
        assert _results(a, sa) == _results(b, sb)
    finally:
        engine_a.dispose()
        engine_b.dispose()


def test_ticker_finishes_a_live_show_left_halfway(db):
    w, fed, _, roster = _world(db)
    show = _book(db, w, fed, roster)
    live.start(db, w, show)
    live.step(db, w, show, _quiet)
    simulate_show(db, show, w, _quiet)
    db.flush()
    assert show.is_completed
    assert all(s.is_completed for s in live.sim.card_segments(db, show) if s.match_id)
    assert live.view(db, show)["status"] == "finished"


@pytest.mark.parametrize("scratch", [False, True])
def test_live_ppv_only_applies_opening_promo_turn_when_a_match_runs(db, scratch):
    world, fed, _, roster = _world(db)
    speaker, wrestler, opponent = roster[:3]
    speaker.alignment = "face"
    show = show_service.create_show(db, world.id, fed.id, "Turn Night", show_type="ppv")
    promo = show_service.book_promo_segment(
        db, show.id, wrestler_id=speaker.id, turn_wrestler_id=speaker.id, turn_alignment="heel",
    )
    show_service.book_match(db, show.id, world.id, [wrestler.id, opponent.id])
    wrestler.is_injured = scratch
    db.commit()

    live.start(db, world, show)
    view = live.step(db, world, show, _quiet)
    assert view["segments"][0]["rating"] is not None
    assert speaker.alignment == "face"
    db.commit()
    view = live.step(db, world, show, _quiet)
    assert view["status"] == ("canceled" if scratch else "finished")
    assert promo.is_completed is not scratch
    assert (promo.promo_turn_result is None) is scratch
    assert speaker.alignment == ("face" if scratch else "heel")
    assert db.query(WorldNewsDB).filter_by(world_id=world.id, category="alignment_turn").count() == (0 if scratch else 1)
    if scratch:
        assert show.attendance == show.gate_revenue == show.ppv_buys == 0


@pytest.mark.parametrize("last_match_scratches", [False, True])
def test_live_ppv_ignores_removed_scratches_when_finishing(db, last_match_scratches):
    world, fed, _, roster = _world(db)
    show = show_service.create_show(db, world.id, fed.id, "Scratch Night", show_type="ppv")
    removed = show_service.book_match(db, show.id, world.id, [w.id for w in roster[:2]])
    remaining = show_service.book_match(
        db, show.id, world.id, [w.id for w in roster[2:4]], planned_winner_id=roster[2].id,
    )
    fan = UserDB(username="fan", email="fan@example.test", password_hash="x")
    db.add(fan)
    db.flush()
    pick = PickemPickDB(
        world_id=world.id, show_id=show.id, match_id=remaining.match_id,
        wrestler_id=roster[2].id, user_id=fan.id,
    )
    db.add(pick)
    roster[0].is_injured = True
    roster[2].is_injured = last_match_scratches
    db.commit()

    live.start(db, world, show)
    assert live.step(db, world, show, _quiet)["status"] == "live"
    assert not removed.match.is_completed
    assert show_service.remove_segment(db, show.id, removed.id)
    db.commit()
    view = live.step(db, world, show, _quiet)

    if last_match_scratches:
        assert view["status"] == "canceled"
        assert show.attendance == show.gate_revenue == show.ppv_buys == 0
        assert pick.result == "void"
    else:
        assert view["status"] == "finished"
        assert show.gate_revenue > 0 and show.ppv_buys > 0
        assert pick.result in ("right", "wrong")


@pytest.mark.parametrize("finish_live", [False, True])
def test_live_ppv_settles_aired_promo_after_the_last_match_is_removed(db, finish_live):
    world, fed, _, roster = _world(db)
    speaker = roster[0]
    speaker.alignment = "face"
    show = show_service.create_show(db, world.id, fed.id, "Promo Night", show_type="ppv")
    promo = show_service.book_promo_segment(
        db, show.id, wrestler_id=speaker.id, turn_wrestler_id=speaker.id, turn_alignment="heel",
    )
    match = show_service.book_match(db, show.id, world.id, [w.id for w in roster[1:3]])
    db.commit()

    live.start(db, world, show)
    view = live.step(db, world, show, _quiet)
    rating = view["segments"][0]["rating"]
    assert rating is not None and speaker.alignment == "face"
    assert show_service.remove_segment(db, show.id, match.id)
    db.commit()

    if finish_live:
        view = live.step(db, world, show, _quiet)
    else:
        simulate_show(db, show, world, _quiet)
        view = live.view(db, show)
    assert view["status"] == "finished"
    assert promo.is_completed and promo.rating == rating
    assert view["segments"][0]["rating"] == rating
    assert promo.promo_turn_result is not None and speaker.alignment == "heel"
    assert db.query(WorldNewsDB).filter_by(world_id=world.id, category="alignment_turn").count() == 1


def test_live_ppv_applies_opposite_promo_turns_in_order_after_last_match_removed(db):
    world, fed, _, roster = _world(db)
    speaker = roster[0]
    speaker.alignment = "face"
    show = show_service.create_show(db, world.id, fed.id, "Double Turn Night", show_type="ppv")
    opening = show_service.book_promo_segment(
        db, show.id, wrestler_id=speaker.id, turn_wrestler_id=speaker.id, turn_alignment="heel",
    )
    match = show_service.book_match(db, show.id, world.id, [w.id for w in roster[1:3]])
    speaker.alignment = "heel"
    closing = show_service.book_promo_segment(
        db, show.id, wrestler_id=speaker.id, turn_wrestler_id=speaker.id, turn_alignment="face",
    )
    speaker.alignment = "face"
    db.commit()

    live.start(db, world, show)
    view = live.step(db, world, show, _quiet)
    assert view["status"] == "live" and speaker.alignment == "face"
    assert show_service.remove_segment(db, show.id, match.id)
    db.commit()
    view = live.step(db, world, show, _quiet)

    assert view["status"] == "finished"
    assert speaker.alignment == "face"
    assert opening.promo_turn_result and closing.promo_turn_result
    turns = db.query(GameNarrativeLogDB.event_type).filter(
        GameNarrativeLogDB.world_id == world.id,
        GameNarrativeLogDB.event_type.in_(("heel_turn", "face_turn")),
    ).order_by(GameNarrativeLogDB.id).all()
    assert [event_type for (event_type,) in turns] == ["heel_turn", "face_turn"]


def test_live_ppv_applies_no_promo_turns_if_a_replacement_match_scratches(db):
    world, fed, _, roster = _world(db)
    speakers = roster[:2]
    for speaker in speakers:
        speaker.alignment = "face"
    popularity = [speaker.popularity for speaker in speakers]
    show = show_service.create_show(db, world.id, fed.id, "Replacement Night", show_type="ppv")
    opening = show_service.book_promo_segment(
        db, show.id, wrestler_id=speakers[0].id, turn_wrestler_id=speakers[0].id, turn_alignment="heel",
    )
    match = show_service.book_match(db, show.id, world.id, [w.id for w in roster[2:4]])
    followup = show_service.book_promo_segment(
        db, show.id, wrestler_id=speakers[1].id, turn_wrestler_id=speakers[1].id, turn_alignment="heel",
    )
    show_service.book_promo_segment(db, show.id)
    db.commit()

    live.start(db, world, show)
    assert live.step(db, world, show, _quiet)["status"] == "live"
    assert show_service.remove_segment(db, show.id, match.id)
    db.commit()
    assert live.step(db, world, show, _quiet)["status"] == "live"
    show_service.book_match(db, show.id, world.id, [w.id for w in roster[4:6]])
    roster[4].is_injured = True
    db.commit()

    assert live.step(db, world, show, _quiet)["status"] == "live"
    assert live.step(db, world, show, _quiet)["status"] == "canceled"
    assert show.attendance == show.gate_revenue == show.ppv_buys == 0
    assert [speaker.alignment for speaker in speakers] == ["face", "face"]
    assert [speaker.popularity for speaker in speakers] == popularity
    assert opening.promo_turn_result is None and followup.promo_turn_result is None
    assert not db.query(GameNarrativeLogDB).filter_by(world_id=world.id, event_type="heel_turn").count()


def test_live_ppv_applies_opening_promo_turn_before_match_aftermath(db, monkeypatch):
    world, fed, _, roster = _world(db)
    speaker, opponent = roster[:2]
    speaker.alignment = "face"
    speaker.alignment_momentum = 0
    show = show_service.create_show(db, world.id, fed.id, "Opening Turn", show_type="ppv")
    show_service.book_promo_segment(
        db, show.id, wrestler_id=speaker.id, turn_wrestler_id=speaker.id, turn_alignment="heel",
    )
    bout = show_service.book_match(
        db, show.id, world.id, [speaker.id, opponent.id], planned_winner_id=speaker.id)
    db.commit()
    alignments_at_bell = []
    simulate_match = match_engine.simulate_match_from_db

    def record_alignment(*args, **kwargs):
        alignments_at_bell.append(speaker.alignment)
        return simulate_match(*args, **kwargs)

    monkeypatch.setattr(match_engine, "simulate_match_from_db", record_alignment)
    live.start(db, world, show)
    assert live.step(db, world, show, _quiet)["status"] == "live"
    assert speaker.alignment == "face"
    assert live.step(db, world, show, _quiet)["status"] == "finished"

    assert alignments_at_bell == ["heel"]
    assert speaker.alignment == "heel"
    # The turn resets momentum and the match then moves it, except in a time limit draw, which moves nobody's.
    assert (speaker.alignment_momentum == 0) == (db.get(MatchDB, bout.match_id).finish_type == "time_limit_draw")


def test_live_ppv_cannot_remove_aired_promo_after_a_match_runs(db):
    world, fed, _, roster = _world(db)
    speaker = roster[0]
    speaker.alignment = "face"
    show = show_service.create_show(db, world.id, fed.id, "Late Turn", show_type="ppv")
    show_service.book_match(db, show.id, world.id, [w.id for w in roster[1:3]])
    promo = show_service.book_promo_segment(
        db, show.id, wrestler_id=speaker.id, turn_wrestler_id=speaker.id, turn_alignment="heel",
    )
    show_service.book_promo_segment(db, show.id)
    db.commit()

    live.start(db, world, show)
    assert live.step(db, world, show, _quiet)["status"] == "live"
    assert live.step(db, world, show, _quiet)["status"] == "live"
    db.commit()

    with pytest.raises(ValueError, match="Cannot remove a completed segment"):
        show_service.remove_segment(db, show.id, promo.id)
    assert promo.is_completed and promo.rating is not None
    assert promo.promo_turn_result and speaker.alignment == "heel"


def test_live_ppv_cannot_remove_unscratched_match_after_turns_are_released(db, monkeypatch):
    world, fed, _, roster = _world(db)
    speaker = roster[0]
    speaker.alignment = "face"
    show = show_service.create_show(db, world.id, fed.id, "Incomplete Match", show_type="ppv")
    show_service.book_promo_segment(
        db, show.id, wrestler_id=speaker.id, turn_wrestler_id=speaker.id, turn_alignment="heel",
    )
    match = show_service.book_match(db, show.id, world.id, [w.id for w in roster[1:3]])
    show_service.book_match(db, show.id, world.id, [w.id for w in roster[3:5]])
    db.commit()

    def fail_match(*args, **kwargs):
        raise RuntimeError("Match did not finish")

    monkeypatch.setattr(match_engine, "simulate_match_from_db", fail_match)
    live.start(db, world, show)
    assert live.step(db, world, show, _quiet)["status"] == "live"
    assert live.step(db, world, show, _quiet)["status"] == "live"
    db.commit()

    assert not match.is_completed and not match.match.is_completed
    assert speaker.alignment == "heel"
    with pytest.raises(ValueError, match="Cannot remove a match that has already run"):
        show_service.remove_segment(db, show.id, match.id)


def test_going_live_needs_show_day_and_a_card(db):
    w, fed, _, roster = _world(db)
    future = _book(db, w, fed, roster, date="2099-01-01")
    with pytest.raises(live.LiveShowError, match="go live on the night"):
        live.start(db, w, future)
    empty = show_service.create_show(db, w.id, fed.id, "Empty", game_date=w.current_game_date)
    with pytest.raises(live.LiveShowError, match="Book at least one"):
        live.start(db, w, empty)
    show = _book(db, w, fed, roster)
    live.start(db, w, show)
    with pytest.raises(live.LiveShowError, match="already live"):
        live.start(db, w, show)


def test_cut_short_holds_the_rating_in_a_band(db):
    w, fed, _, roster = _world(db)
    show = _book(db, w, fed, roster, matches=1, promo=False)
    live.start(db, w, show)
    view = live.call_audible(db, w, show, "cut_short")
    assert view["segments"][0]["audible"] == "Kept it short" and view["audibles_left"] == 2
    live.step(db, w, show, _quiet)
    match = db.get(MatchDB, live.sim.card_segments(db, show)[0].match_id)
    assert 2.0 <= match.match_rating <= 3.5


def test_change_finish_moves_the_planned_winner_and_costs_morale(db):
    w, fed, _, roster = _world(db)
    show = _book(db, w, fed, roster, matches=1, promo=False)
    a, b = roster[0], roster[1]
    a.morale = 60
    db.flush()
    live.start(db, w, show)
    with pytest.raises(live.LiveShowError, match="already the planned finish"):
        live.call_audible(db, w, show, "change_finish", wrestler_id=a.id)
    live.call_audible(db, w, show, "change_finish", wrestler_id=b.id)
    match = db.get(MatchDB, live.sim.card_segments(db, show)[0].match_id)
    assert match.winner_id == b.id and a.morale == 60 - live.CHANGE_FINISH_MORALE
    with pytest.raises(live.LiveShowError, match="already called an audible"):
        live.call_audible(db, w, show, "cut_short")


def test_run_in_comes_from_the_roster_and_costs_a_fee(db):
    w, fed, other, roster = _world(db)
    show = _book(db, w, fed, roster, matches=1, promo=False)
    a, b, helper = roster[0], roster[1], roster[5]
    fed.budget = 10000
    outsider = intent_service.roster(db, w.id, other.id)[0]
    db.flush()
    live.start(db, w, show)
    with pytest.raises(live.LiveShowError, match="isn't in this match"):
        live.call_audible(db, w, show, "run_in", wrestler_id=a.id, for_wrestler_id=b.id)
    with pytest.raises(live.LiveShowError, match="your own roster"):
        live.call_audible(db, w, show, "run_in", wrestler_id=outsider.id, for_wrestler_id=b.id)
    live.call_audible(db, w, show, "run_in", wrestler_id=helper.id, for_wrestler_id=b.id)
    assert fed.budget == 10000 - live.RUN_IN_FEE
    match = db.get(MatchDB, live.sim.card_segments(db, show)[0].match_id)
    assert match.winner_id == b.id
    log = live.narrative_logger(db, w)
    live.step(db, w, show, log)
    db.flush()
    assert "ran in" in (match.finish_description or "")
    assert db.query(GameNarrativeLogDB).filter_by(world_id=w.id, event_type="run_in").count() == 1


@pytest.mark.parametrize("status", ["expired", "terminated"])
def test_run_in_bench_only_lists_wrestlers_with_active_contracts(db, status):
    world, fed, _, roster = _world(db)
    show = _book(db, world, fed, roster, matches=1, promo=False)
    contract = db.query(ContractDB).filter_by(federation_id=fed.id, wrestler_id=roster[2].id, status="active").one()
    contract.status = status
    db.flush()

    live.start(db, world, show)
    assert live.bench(db, show) == [{"wrestler_id": w.id, "name": w.name} for w in roster[3:]]


@pytest.mark.parametrize("status", ["expired", "terminated"])
def test_run_in_audible_rejects_inactive_contracts(db, status):
    world, fed, _, roster = _world(db)
    show = _book(db, world, fed, roster, matches=1, promo=False)
    contract = db.query(ContractDB).filter_by(federation_id=fed.id, wrestler_id=roster[2].id, status="active").one()
    contract.status = status
    fed.budget = 10000
    db.flush()

    live.start(db, world, show)
    with pytest.raises(live.LiveShowError, match="your own roster"):
        live.call_audible(db, world, show, "run_in", wrestler_id=roster[2].id, for_wrestler_id=roster[1].id)
    assert fed.budget == 10000


def test_live_show_title_groups_booked_handicap_teams(db):
    world, fed, _, roster = _world(db)
    solo, partner_a, partner_b = roster[:3]
    show = show_service.create_show(db, world.id, fed.id, "Handicap Night")
    show_service.book_match(db, show.id, world.id, [solo.id, partner_a.id, partner_b.id], match_type="handicap")

    view = live.start(db, world, show)
    assert view["segments"][0]["title"] == f"{solo.name} vs {partner_a.name} & {partner_b.name}"


def test_run_in_needs_the_money(db):
    w, fed, _, roster = _world(db)
    show = _book(db, w, fed, roster, matches=1, promo=False)
    fed.budget = 100
    db.flush()
    live.start(db, w, show)
    with pytest.raises(live.LiveShowError, match="budget can't cover"):
        live.call_audible(db, w, show, "run_in", wrestler_id=roster[5].id, for_wrestler_id=roster[1].id)


def test_three_audibles_a_show(db):
    w, fed, _, roster = _world(db)
    show = _book(db, w, fed, roster, matches=3, promo=False)
    live.start(db, w, show)
    for _ in range(3):
        live.call_audible(db, w, show, "cut_short")
        live.step(db, w, show, _quiet)
    assert show.is_completed  # three matches, three steps


def test_audible_needs_a_match_next(db):
    w, fed, _, roster = _world(db)
    show = show_service.create_show(db, w.id, fed.id, "Talk Show", game_date=w.current_game_date)
    show_service.book_promo_segment(db, show.id, "Words.", wrestler_id=roster[0].id,
                                    world_id=w.id, game_date=show.game_date)
    db.flush()
    live.start(db, w, show)
    with pytest.raises(live.LiveShowError, match="isn't one"):
        live.call_audible(db, w, show, "cut_short")


def test_view_hides_unplayed_finishes_and_takes_reactions(db):
    w, fed, _, roster = _world(db)
    show = _book(db, w, fed, roster, matches=2, promo=False)
    view = live.start(db, w, show)
    assert "winner" not in view["segments"][0] and view["segments"][0]["title"].count(" vs ") == 1
    first = view["segments"][0]["segment_id"]
    with pytest.raises(live.LiveShowError, match="once a segment has run"):
        live.react(db, show, "u1", first, "cheer")
    view = live.step(db, w, show, _quiet)
    assert view["segments"][0]["status"] == "done" and "winner" in view["segments"][0]
    assert "winner" not in view["segments"][1]
    live.react(db, show, "u1", first, "cheer")
    view = live.react(db, show, "u1", first, "fire")
    assert view["segments"][0]["reactions"] == {"cheer": 0, "fire": 1}
    assert view["segments"][0]["your_reaction"] == "fire"


def test_going_live_closes_pickem(db):
    w, fed, _, roster = _world(db)
    show = _book(db, w, fed, roster, matches=1, promo=False)
    match_id = live.sim.card_segments(db, show)[0].match_id
    db.add(UserDB(id="u-fan", username="fan", email="fan@example.test", password_hash="x"))
    db.flush()
    pickem_service.make_pick(db, w.id, "u-fan", show.id, match_id, roster[0].id)
    live.start(db, w, show)
    with pytest.raises(pickem_service.PickemError, match="closed"):
        pickem_service.make_pick(db, w.id, "u-fan", show.id, match_id, roster[1].id)
    assert pickem_service.card(db, w.id, show.id, "u-fan")["status"] == "live"


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "live.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as db:
        w, fed, other, roster = _world(db)
        for uid in ("u-boss", "u-rival", "u-fan", "u-out"):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
        db.flush()
        db.add(PlayerDB(user_id="u-boss", world_id=w.id, player_type="promoter", federation_id=fed.id))
        db.add(PlayerDB(user_id="u-rival", world_id=w.id, player_type="promoter", federation_id=other.id))
        db.add(WorldSpectatorDB(world_id=w.id, user_id="u-fan"))
        show = _book(db, w, fed, roster, matches=1, promo=False)
        ids_ = {"world": w.id, "show": show.id, "b": roster[1].id}
        db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"}
              for n in ("boss", "rival", "fan", "out")}

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, ids_, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


def test_routes_round_trip(api):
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
    with sessions() as db:
        assert db.get(ShowDB, ids_["show"]).is_completed
        assert db.query(GameWrestlerDB).count() > 0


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
    pytest.param({"mode": "full", "overrides": {f: f == "commentary" for f in llm_policy.FEATURES}},
                 True, 0, True, id="commentary-only"),
])
def test_live_next_applies_world_policy_and_records_usage(
    api, monkeypatch, fake_llm, settings, server_enabled, spent, expected,
):
    from models.core_models import WorldDB, WorldStateDB

    client, tokens, ids_, sessions = api
    with sessions() as db:
        llm_policy.set_settings(db.get(WorldDB, ids_["world"]), settings)
        db.get(ShowDB, ids_["show"]).show_type = "ppv"  # the booth calls every match on a PPV
        if spent:
            db.add(WorldStateDB(world_id=ids_["world"], key=llm_policy.USAGE_KEY, value={
                llm_policy._today(): {"calls": 1, "cost_usd": spent,
                                      "by_feature": {"promo": {"calls": 1, "cost_usd": spent}}},
            }))
        db.commit()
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
    with sessions() as db:
        world = db.get(WorldDB, ids_["world"])
        today = llm_policy.usage_report(db, world)["today"]
        assert today["calls"] == calls + int(bool(spent))
        assert today["cost_usd"] == pytest.approx(spent + 0.01 * calls)
        assert sum(v["calls"] for v in today["by_feature"].values()) == today["calls"]
        if expected and "daily_budget_usd" not in settings:
            assert today["by_feature"]["commentary"]["calls"] == 1
        if settings["mode"] == "key_moments":
            assert "character_agency" not in today["by_feature"]
