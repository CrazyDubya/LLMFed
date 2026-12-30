"""New match types: handicap, I Quit, Last Man Standing, and six and eight-way matches."""

import random

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core_engine import match_rules
from core_engine.match_engine import MatchParticipantState, MatchSimulator, simulate_match_from_db
from game_service.show_service import book_match, create_show
from game_service.world_service import create_world
from models.db_models import Base
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB


def _p(wid, team=None, **overrides):
    stats = {k: 50 for k in ("power", "technical", "aerial", "brawling", "submission", "stamina",
                             "toughness", "speed", "charisma", "psychology", "selling")}
    return MatchParticipantState(wrestler_id=wid, name=wid.upper(), stats=stats, finisher_name="The End",
                                 team=team, **overrides)


def _run(match_type, people, seed, **kwargs):
    random.seed(seed)
    return MatchSimulator(match_type=match_type, **kwargs).simulate(people)


@pytest.mark.parametrize("match_type,finish", [("i_quit", "i_quit"), ("last_man_standing", "ten_count")])
def test_brutal_matches_end_only_their_own_way(match_type, finish):
    for seed in range(40):
        result = _run(match_type, [_p("a"), _p("b")], seed, planned_winner_id="a", planned_finish="disqualification")
        assert result.finish_type == finish, seed
        assert result.winner_id in ("a", "b")
        loser = next(s for s in result.spots if s.is_finish).defender_id
        assert loser != result.winner_id
    # Nobody quits fresh: the finish waits for a beaten wrestler, unless time runs out.
    result = _run("i_quit", [_p("a"), _p("b")], 3, planned_winner_id="a")
    assert "I QUIT" in result.finish_description


def test_a_brutal_match_has_no_disqualification_even_when_a_manager_is_caught(monkeypatch):
    from core_engine import match_engine
    from core_engine.match_engine import ManagerContext
    monkeypatch.setattr(match_engine, "INTERFERENCE_CATCH_CHANCE", 1.0)
    monkeypatch.setattr(match_engine, "INTERFERENCE_DQ_CHANCE", 1.0)
    manager = ManagerContext(manager_id="m", manager_name="Slick", client_wrestler_id="a",
                             interference_skill=100, cunning=100)
    for seed in range(20):
        result = _run("last_man_standing", [_p("a"), _p("b")], seed, managers=[manager])
        assert result.finish_type == "ten_count"


def test_handicap_side_can_win_through_any_member_and_numbers_help():
    side_wins = 0
    for seed in range(60):
        result = _run("handicap", [_p("solo", team=0), _p("x", team=1), _p("y", team=1)], seed)
        assert result.finish_type in match_rules.NORMAL_FINISHES + ("time_limit_draw",)
        side_wins += result.winner_id in ("x", "y")
    assert side_wins > 30  # two on one usually wins with nobody booked to win


def test_handicap_booked_for_the_side_lets_either_partner_score():
    winners = set()
    for seed in range(60):
        result = _run("handicap", [_p("solo", team=0), _p("x", team=1), _p("y", team=1), _p("z", team=1)], seed,
                      planned_winner_id="x")
        if result.winner_id:
            winners.add(result.winner_id)
    assert winners & {"y", "z"}  # a partner of the booked winner can score the pin


def test_six_and_eight_way_are_one_fall_with_no_eliminations():
    for match_type, n in (("six_way", 6), ("eight_way", 8)):
        for seed in range(15):
            people = [_p(f"w{i}") for i in range(n)]
            result = _run(match_type, people, seed, planned_finish="count_out")
            assert result.elimination_order == []
            assert result.finish_type in ("pinfall", "submission")
            assert not any(s.move_name == "Elimination" for s in result.spots)


def test_finish_rules_table():
    assert match_rules.finish_for("i_quit", "submission") == "i_quit"
    assert match_rules.finish_for("last_man_standing", "pinfall") == "ten_count"
    assert match_rules.finish_for("six_way", "disqualification") == "pinfall"
    assert match_rules.finish_for("handicap", "count_out") == "count_out"
    assert match_rules.finish_for("singles", "count_out") == "count_out"
    with pytest.raises(ValueError, match="three or four"):
        match_rules.check_size("handicap", 2)
    with pytest.raises(ValueError, match="exactly 8"):
        match_rules.check_size("eight_way", 6)
    with pytest.raises(ValueError, match="exactly 4"):
        match_rules.check_size("mixed_tag", 2)
    assert match_rules.finish_for("mixed_tag", "count_out") == "count_out"
    assert match_rules.is_team_match("mixed_tag") and match_rules.is_team_match("tag_team")
    assert not match_rules.is_team_match("fatal_four_way")


# -- booking and the full match path -----------------------------------------

@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def card(db):
    world = create_world(db, "Match Types", world_config={"intergender": True, "seed": 5})
    feds = db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id).all()
    fed, wrestlers = next(
        (f, ws) for f in feds
        if len(ws := db.query(GameWrestlerDB).join(
            ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id,
        ).filter(
            GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active.is_(True),
            ContractDB.federation_id == f.id, ContractDB.status == "active",
        ).order_by(GameWrestlerDB.id).limit(8).all()) == 8
    )
    show = create_show(db, world.id, fed.id, "Fight Night", game_date="2026-01-05")
    return world, show, [w.id for w in wrestlers]


def test_booking_checks_sizes_sets_teams_and_fixes_the_finish(db, card):
    world, show, ids = card
    with pytest.raises(ValueError, match="three or four"):
        book_match(db, show.id, world.id, wrestler_ids=ids[:2], match_type="handicap")
    with pytest.raises(ValueError, match="exactly 2"):
        book_match(db, show.id, world.id, wrestler_ids=ids[:3], match_type="i_quit")
    with pytest.raises(ValueError, match="exactly 6"):
        book_match(db, show.id, world.id, wrestler_ids=ids[:5], match_type="six_way")

    seg = book_match(db, show.id, world.id, wrestler_ids=ids[:4], match_type="handicap",
                     planned_winner_id=ids[2], planned_finish="pinfall")
    teams = [p.team for p in db.query(MatchParticipantDB).filter_by(match_id=seg.match_id)
             .order_by(MatchParticipantDB.id)]
    assert sorted(teams) == [0, 1, 1, 1]

    seg = book_match(db, show.id, world.id, wrestler_ids=ids[4:6], match_type="i_quit",
                     planned_winner_id=ids[4], planned_finish="pinfall")
    assert db.get(MatchDB, seg.match_id).finish_type == "i_quit"


def test_a_booked_last_man_standing_match_runs_to_a_ten_count(db, card):
    world, show, ids = card
    seg = book_match(db, show.id, world.id, wrestler_ids=ids[:2], match_type="last_man_standing",
                     planned_winner_id=ids[0])
    match = db.get(MatchDB, seg.match_id)
    random.seed(11)
    simulate_match_from_db(db, match)
    db.refresh(match)
    assert match.is_completed and match.finish_type == "ten_count" and match.winner_id in ids[:2]


def test_an_eight_way_match_runs_through_the_full_path(db, card):
    world, show, ids = card
    seg = book_match(db, show.id, world.id, wrestler_ids=ids[:8], match_type="eight_way")
    match = db.get(MatchDB, seg.match_id)
    random.seed(4)
    simulate_match_from_db(db, match)
    db.refresh(match)
    assert match.is_completed and match.finish_type in ("pinfall", "submission") and match.winner_id in ids
