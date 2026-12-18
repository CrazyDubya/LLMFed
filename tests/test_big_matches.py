"""War Games and the Elimination Chamber."""

from sqlalchemy.ext.asyncio import create_async_engine
import random

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from core_engine import match_rules
from core_engine.match_engine import MatchParticipantState, MatchSimulator, simulate_match_from_db
from game_service.show_service import book_match, create_show
from game_service.world_service import create_world
from models.db_models import Base
from models.game_models import ChampionshipDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB


def _p(wid, team=None):
    stats = {k: 50 for k in ("power", "technical", "aerial", "brawling", "submission", "stamina",
                             "toughness", "speed", "charisma", "psychology", "selling")}
    return MatchParticipantState(wrestler_id=wid, name=wid.upper(), stats=stats, finisher_name="The End", team=team)


def _run(match_type, people, seed, **kwargs):
    random.seed(seed)
    return MatchSimulator(match_type=match_type, **kwargs).simulate(people)


def _war(n):
    return [_p(f"a{i}", 0) for i in range(n // 2)] + [_p(f"b{i}", 1) for i in range(n // 2)]


@pytest.mark.parametrize("n", [6, 8, 10])
def test_war_games_staggers_entries_and_cannot_end_until_everyone_is_in(n):
    for seed in range(25):
        result = _run("war_games", _war(n), seed, planned_finish="disqualification")
        order = result.order
        assert order["kind"] == "war_games" and len(order["entries"]) == n
        assert [e["team"] for e in order["entries"][:2]] == [0, 1]  # one from each side starts
        advantage = order["advantage"]
        later = [e["team"] for e in order["entries"][2:]]
        assert later[0] == advantage  # the advantage side gets the next body in
        assert later == [advantage, 1 - advantage] * (len(later) // 2)
        minutes = [e["minute"] for e in order["entries"]]
        assert minutes == sorted(minutes)
        finish = next(s for s in result.spots if s.is_finish)
        assert finish.tick >= order["entries"][-1]["minute"]  # nobody wins before the last one is in
        assert result.finish_type in ("pinfall", "submission")
        assert result.winner_id


def test_war_games_booked_side_usually_wins_and_any_member_can_score():
    side_wins, scorers = 0, set()
    for seed in range(60):
        result = _run("war_games", _war(8), seed, planned_winner_id="a0")
        if result.winner_id.startswith("a"):
            side_wins += 1
            scorers.add(result.winner_id)
    assert side_wins > 45
    assert scorers - {"a0"}  # a partner of the booked winner can score the fall


def test_chamber_eliminates_five_in_order_and_last_one_left_wins():
    for seed in range(40):
        people = [_p(f"w{i}") for i in range(6)]
        result = _run("elimination_chamber", people, seed)
        order = result.order
        assert order["kind"] == "elimination_chamber"
        assert [e["pod"] for e in order["entries"]] == [None, None, 1, 2, 3, 4]
        assert [e["id"] for e in order["entries"]] == [f"w{i}" for i in range(6)]  # pods open in booking order
        out = [e["id"] for e in order["eliminations"]]
        assert len(out) == 5 and len(set(out)) == 5
        assert result.winner_id not in out and result.winner_id in {f"w{i}" for i in range(6)}
        assert order["eliminations"][-1]["by_id"] == result.winner_id
        assert result.elimination_order == out[:-1]
        minutes = [e["minute"] for e in order["eliminations"]]
        assert minutes == sorted(minutes)
        for e in order["eliminations"]:
            entered = next(x["minute"] for x in order["entries"] if x["id"] == e["id"])
            assert e["minute"] >= entered and e["by_id"] != e["id"]


def test_chamber_booked_winner_rarely_goes_out():
    wins = sum(_run("elimination_chamber", [_p(f"w{i}") for i in range(6)], seed,
                    planned_winner_id="w5").winner_id == "w5" for seed in range(50))
    assert wins >= 40  # the last pod out still wins most of the time


def test_rules_table():
    assert match_rules.team_numbers("war_games", 8) == [0, 0, 0, 0, 1, 1, 1, 1]
    assert match_rules.team_numbers("mixed_tag", 4) == [0, 0, 1, 1]
    assert match_rules.team_numbers("elimination_chamber", 6) == [None] * 6
    assert match_rules.wins_as_side("war_games") and not match_rules.wins_as_side("elimination_chamber")
    assert match_rules.finish_for("war_games", "count_out") == "pinfall"
    assert match_rules.finish_for("elimination_chamber", "disqualification") == "pinfall"
    with pytest.raises(ValueError, match="six, eight or ten"):
        match_rules.check_size("war_games", 7)
    with pytest.raises(ValueError, match="exactly 6"):
        match_rules.check_size("elimination_chamber", 4)


# -- booking and the full path -------------------------------------------------------------

@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


@pytest.fixture
async def card(db):
    world = await create_world(db, "Big Matches", world_config={"intergender": True, "seed": 5})
    fed = (await db.scalars(select(GameFederationDB).filter_by(world_id=world.id))).first()
    show = await create_show(db, world.id, fed.id, "Night of Cages", game_date="2026-01-05")
    wrestlers = list((await db.scalars(select(GameWrestlerDB).filter_by(world_id=world.id, is_active=True).order_by(GameWrestlerDB.id).limit(8))).all())
    return world, fed, show, [w.id for w in wrestlers]


async def test_war_games_books_two_teams_and_the_whole_team_wins(db, card):
    world, fed, show, ids = card
    assert len(ids) == 8
    with pytest.raises(ValueError, match="six, eight or ten"):
        await book_match(db, show.id, world.id, wrestler_ids=ids[:7], match_type="war_games")
    title = (await db.scalars(select(ChampionshipDB).filter_by(world_id=world.id, federation_id=fed.id, is_active=True))).first()
    if title is not None:
        with pytest.raises(ValueError, match="No title"):
            await book_match(db, show.id, world.id, wrestler_ids=ids, match_type="war_games",
                       is_title_match=True, championship_id=title.id)
    seg = await book_match(db, show.id, world.id, wrestler_ids=ids, match_type="war_games", planned_winner_id=ids[5])
    parts = list((await db.scalars(select(MatchParticipantDB).filter_by(match_id=seg.match_id).order_by(MatchParticipantDB.id))).all())
    assert [p.team for p in parts] == [0, 0, 0, 0, 1, 1, 1, 1]
    match = await db.get(MatchDB, seg.match_id)
    random.seed(3)
    await simulate_match_from_db(db, match)
    await db.refresh(match)
    assert match.is_completed and match.notes["order"]["kind"] == "war_games"
    winners = {p.wrestler_id for p in parts if p.is_winner}
    assert winners in (set(ids[:4]), set(ids[4:]))


async def test_chamber_runs_through_the_full_path(db, card):
    world, _, show, ids = card
    seg = await book_match(db, show.id, world.id, wrestler_ids=ids[:6], match_type="elimination_chamber",
                     planned_finish="count_out")
    match = await db.get(MatchDB, seg.match_id)
    assert match.finish_type == "pinfall"
    random.seed(9)
    await simulate_match_from_db(db, match)
    await db.refresh(match)
    assert match.is_completed and match.winner_id in ids[:6]
    assert len(match.notes["order"]["eliminations"]) == 5
    winners = [p for p in await db.scalars(select(MatchParticipantDB).filter_by(match_id=match.id)) if p.is_winner]
    assert [p.wrestler_id for p in winners] == [match.winner_id]
