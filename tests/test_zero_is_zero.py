"""A stat of zero is a real number, not a missing one."""

import ast
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import goal_service, storyline_service
from game_service.world_service import create_world
from models.db_models import Base
from models.defaults import unless_none
from models.game_models import GameWrestlerDB, MatchDB, StorylineDB, WrestlerGoalDB

ROOT = Path(__file__).resolve().parents[1]
STATS = {
    "popularity", "morale", "momentum", "prestige", "condition", "charisma", "psychology", "technical", "power", "speed",
    "stamina", "mic_skill", "loyalty", "credibility", "trust_level", "satisfaction", "effectiveness", "fanbase_loyalty",
}


def test_only_a_missing_value_gets_the_default():
    assert [unless_none(v, 50) for v in (None, 0, 0.0, 7)] == [50, 0, 0.0, 7]


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False)()
    yield session
    session.close()
    engine.dispose()


def test_losing_a_feud_never_lifts_somebody_at_rock_bottom(db):
    world = create_world(db, "Low", world_config={"seed": 1})
    winner, loser = db.query(GameWrestlerDB).filter_by(world_id=world.id).limit(2).all()
    winner.popularity = winner.morale = loser.popularity = loser.morale = 0
    storyline = StorylineDB(world_id=world.id, name="The end", storyline_type="feud", status="climax", heat=50,
                            start_date="2026-01-01")
    match = MatchDB(world_id=world.id, match_type="singles", match_rating=2.0)
    db.add_all([storyline, match])
    db.flush()
    storyline_service.blowoff_storyline(db, storyline, match, winner, loser, "2026-01-02")
    assert loser.popularity == 0 and loser.morale <= 20
    assert winner.popularity <= 15


@pytest.mark.parametrize(("morale", "amount", "left"), [
    (None, 3, 47), (60, 3, 57), (26, 3, 25), (25, 5, 25), (10, 3, 10), (0, 3, 0),
])
def test_everyday_grievances_only_wear_somebody_down_so_far(morale, amount, left):
    assert goal_service.worn_down(morale, amount) == left


def test_a_stuck_goal_neither_empties_nor_rescues_somebody(db):
    world = create_world(db, "Stuck", world_config={"seed": 1})
    w = db.query(GameWrestlerDB).filter_by(world_id=world.id).first()
    goal = WrestlerGoalDB(wrestler_id=w.id, goal_type="win_title", status="active", frustration=100, set_date="2026-01-01")
    w.satisfaction = 0
    ends = []
    for start in (60, 0):
        w.morale = start
        for _ in range(52):
            goal_service.evaluate_goals(db, w, "2026-06-01", active_goals=[goal], pushes=[])
        ends.append(w.morale)
    assert ends == [25, 0]


def _reads_zero_as_missing(path: Path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or) and isinstance(node.values[0], ast.Attribute) \
                and node.values[0].attr in STATS and isinstance(node.values[-1], ast.Constant) and node.values[-1].value:
            yield f"{path.relative_to(ROOT)}:{node.lineno}: {ast.unparse(node)}"


def test_no_stat_is_read_with_or():
    found = [line for folder in ("game_service", "core_engine", "api_gateway")
             for path in sorted((ROOT / folder).rglob("*.py")) for line in _reads_zero_as_missing(path)]
    assert not found, "Use models.defaults.unless_none, so a 0 stays a 0:\n" + "\n".join(found)
