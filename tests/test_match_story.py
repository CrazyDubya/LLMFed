"""Matches that tell a story: shine, heat, hope, comeback and a finish that fits."""

import random
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core_engine import match_story as story
from core_engine.match_db_integration import _story_stakes, simulate_match_from_db
from core_engine.match_engine import MatchSimulator, MatchSpot
from models.db_models import Base
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, MatchDB
from game_service.show_service import book_match, create_show
from game_service.world_service import create_world
from tests.test_feud_blowoffs import _setup
from tests.test_match_engine import _make_participant


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _spot(tick, attacker, defender, *, phase, near_fall=False, reversed_=False, finish=False):
    return MatchSpot(tick=tick, attacker_id=attacker, defender_id=defender, move_name="Move",
                     move_type="power", damage=5, is_near_fall=near_fall, was_reversed=reversed_,
                     is_finish=finish, phase=phase)


def _textbook():
    """Face shines, heel works the heat, face gets a hope spot, face comes back and wins."""
    return [
        _spot(1, "face", "heel", phase="shine"),
        _spot(2, "face", "heel", phase="shine"),
        _spot(3, "heel", "face", phase="control"),
        _spot(4, "heel", "face", phase="control"),
        _spot(5, "face", "heel", phase="control", near_fall=True),
        _spot(6, "heel", "face", phase="hope"),
        _spot(7, "face", "heel", phase="comeback"),
        _spot(8, "face", "heel", phase="comeback"),
        _spot(9, "face", "heel", phase="finish", finish=True),
    ]


CAST = story.Sides(hero="face", villain="heel")


def test_phases_follow_the_length_of_the_match():
    assert [story.phase_of(t, 20) for t in (1, 4, 5, 11, 12, 14, 15, 18, 19, 20)] == [
        "shine", "shine", "control", "control", "hope", "hope", "comeback", "comeback", "finish", "finish"]


def test_sides_prefer_alignment_then_the_booked_winner():
    face, heel = SimpleNamespace(wrestler_id="a", alignment="heel"), SimpleNamespace(wrestler_id="b", alignment="face")
    assert story.sides([face, heel], "a") == story.Sides("b", "a")
    two_faces = [SimpleNamespace(wrestler_id="a", alignment="face"), SimpleNamespace(wrestler_id="b", alignment="face")]
    assert story.sides(two_faces, "b") == story.Sides("b", "a")
    assert story.sides(two_faces, None) == story.Sides("a", "b")


def test_leader_by_part_of_the_match():
    assert story.leader("shine", CAST, "heel") == "face"
    assert story.leader("control", CAST, "heel") == "heel"
    assert story.leader("hope", CAST, "heel") is None
    assert story.leader("comeback", CAST, "heel") == "heel"
    assert story.leader("comeback", CAST, None) == "face"


def test_steer_only_leans_toward_the_leader(monkeypatch):
    monkeypatch.setattr(story.random, "random", lambda: 0.0)
    assert story.steer(True, "face", "heel", "face") is False   # leader keeps control
    assert story.steer(False, "heel", "face", "face") is True   # leader takes control
    assert story.steer(True, "heel", "face", "face") is True    # the leader getting it back is untouched
    assert story.steer(True, "face", "heel", None) is True
    monkeypatch.setattr(story.random, "random", lambda: 0.99)
    assert story.steer(True, "face", "heel", "face") is True
    assert story.steer(False, "heel", "face", "face") is False


def test_a_textbook_match_hits_every_beat():
    read = story.read(_textbook(), CAST, winner_id="face", finish_type="pinfall",
                      interference=False, stakes=None)
    assert read.beats == ["shine", "heat", "hope", "comeback"]
    assert read.finish_fit == "neutral"
    assert read.rating_change == 0.32


def test_a_match_with_no_shape_gets_nothing():
    spots = [_spot(t, "heel", "face", phase="shine") for t in range(1, 4)]
    spots += [_spot(t, "face", "heel", phase="control") for t in range(4, 8)]
    read = story.read(spots, CAST, winner_id="face", finish_type="pinfall", interference=False, stakes=None)
    assert read.beats == []
    assert read.rating_change == 0.0


@pytest.mark.parametrize(("stakes", "finish", "interference", "fit", "change"), [
    (story.BLOWOFF, "pinfall", False, "clean blowoff", 0.5),
    (story.BLOWOFF, "disqualification", False, "screwy blowoff", 0.02),
    (story.BLOWOFF, "pinfall", True, "screwy blowoff", 0.02),
    (story.FEUD, "count_out", False, "keeps the feud going", 0.42),
    (story.FEUD, "pinfall", False, "neutral", 0.32),
    (None, "disqualification", False, "cheap finish", 0.22),
])
def test_the_finish_has_to_fit_the_stakes(stakes, finish, interference, fit, change):
    read = story.read(_textbook(), CAST, winner_id="face", finish_type=finish,
                      interference=interference, stakes=stakes)
    assert read.finish_fit == fit
    assert read.rating_change == change


def test_a_screwy_blowoff_with_no_beats_is_capped():
    read = story.read([], CAST, winner_id=None, finish_type="no_contest", interference=True,
                      stakes=story.BLOWOFF)
    assert read.rating_change == -0.3
    assert read.as_dict() == {"beats": [], "finish_fit": "screwy blowoff", "rating_change": -0.3}


def test_a_simulated_singles_match_is_tagged_and_read():
    random.seed(7)
    face = _make_participant("Hero", "w1", alignment="face")
    heel = _make_participant("Villain", "w2", alignment="heel")
    result = MatchSimulator(planned_winner_id="w1", story_stakes=story.BLOWOFF).simulate([face, heel])
    phases = [spot.phase for spot in result.spots]
    assert all(phase in story.PHASES for phase in phases)
    assert phases[0] == "shine"
    assert phases == sorted(phases, key=story.PHASES.index)   # the play-by-play reads in order
    assert result.spots[-1].phase == "finish"
    assert set(result.story) == {"beats", "finish_fit", "rating_change"}
    assert result.story["finish_fit"] in ("clean blowoff", "screwy blowoff")


def test_steering_gives_the_face_the_shine_and_the_heel_the_heat():
    shine = heat = 0
    for seed in range(30):
        random.seed(seed)
        face = _make_participant("Hero", "w1", alignment="face")
        heel = _make_participant("Villain", "w2", alignment="heel")
        result = MatchSimulator(planned_winner_id="w1").simulate([face, heel])
        shine += "shine" in result.story["beats"]
        heat += "heat" in result.story["beats"]
    assert shine >= 18 and heat >= 18


def test_multi_person_matches_have_no_story():
    random.seed(3)
    people = [_make_participant(f"P{i}", f"w{i}") for i in range(3)]
    result = MatchSimulator(planned_winner_id="w0").simulate(people)
    assert result.story is None
    assert all(spot.phase == "" for spot in result.spots)


def test_stakes_come_from_the_feud_between_the_two(db):
    _, match, ace, brute = _setup(db)   # climax feud, main event
    cast = [SimpleNamespace(wrestler_id=ace.id), SimpleNamespace(wrestler_id=brute.id)]
    assert _story_stakes(db, match, cast) == story.BLOWOFF


def test_an_early_card_feud_match_keeps_it_going(db):
    _, match, ace, brute = _setup(db, status="active", main_event=False, segments=3)
    cast = [SimpleNamespace(wrestler_id=ace.id), SimpleNamespace(wrestler_id=brute.id)]
    assert _story_stakes(db, match, cast) == story.FEUD


def test_no_feud_no_stakes(db):
    _, match, ace, brute = _setup(db, stype="alliance")
    cast = [SimpleNamespace(wrestler_id=ace.id), SimpleNamespace(wrestler_id=brute.id)]
    assert _story_stakes(db, match, cast) is None
    assert _story_stakes(db, match, cast + [SimpleNamespace(wrestler_id="x")]) is None


def test_the_story_is_saved_with_the_match(db, monkeypatch):
    monkeypatch.setenv("LLMFED_USE_LLM", "false")
    world = create_world(db, "Story world", world_config={"intergender": True})
    fed = db.query(GameFederationDB).filter_by(world_id=world.id).first()
    show = create_show(db, world.id, fed.id, "Story show")
    a, b = db.query(GameWrestlerDB).join(
        ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id,
    ).filter(
        GameWrestlerDB.world_id == world.id,
        GameWrestlerDB.gender == "male",
        ContractDB.federation_id == fed.id,
        ContractDB.status == "active",
    ).limit(2).all()
    segment = book_match(db, show.id, world.id, [a.id, b.id], planned_winner_id=a.id)
    db.commit()
    match = db.get(MatchDB, segment.match_id)
    random.seed(11)
    simulate_match_from_db(db, match)
    db.refresh(match)
    assert isinstance(match.simulation_log, list)
    assert {entry.get("phase") for entry in match.simulation_log} <= set(story.PHASES)
    assert match.simulation_log[0]["phase"] == "shine"
    assert set(match.notes["story"]) == {"beats", "finish_fit", "rating_change"}


def test_the_play_by_play_carries_the_story(db, monkeypatch):
    from api_gateway.routes.booking_routes import api_get_play_by_play
    from api_gateway.security import TokenData
    from models.core_models import WorldSpectatorDB
    monkeypatch.setenv("LLMFED_USE_LLM", "false")
    world = create_world(db, "Story replay", world_config={"intergender": True})
    db.add(WorldSpectatorDB(world_id=world.id, user_id="viewer"))
    fed = db.query(GameFederationDB).filter_by(world_id=world.id).first()
    show = create_show(db, world.id, fed.id, "Replay show")
    a, b = db.query(GameWrestlerDB).join(
        ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id,
    ).filter(
        GameWrestlerDB.world_id == world.id,
        GameWrestlerDB.gender == "male",
        ContractDB.federation_id == fed.id,
        ContractDB.status == "active",
    ).limit(2).all()
    segment = book_match(db, show.id, world.id, [a.id, b.id], planned_winner_id=a.id)
    db.commit()
    match = db.get(MatchDB, segment.match_id)
    random.seed(5)
    simulate_match_from_db(db, match)
    db.commit()
    data = api_get_play_by_play(match.id, current_user=TokenData(user_id="viewer"), db=db)
    assert data["story"] == match.notes["story"]
    assert data["spots"][0]["phase"] == "shine"
