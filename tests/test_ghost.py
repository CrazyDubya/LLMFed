"""Racing your last run, after a rewind and in a branch."""

import pytest

from game_service import ghost_service as ghost, snapshot_service
from models.game_models import FinanceWeekDB, GhostRunDB, PlayerDB, WorldDB
from tests.small_world import TODAY

START = TODAY  # 2026-03-02, a Monday
WEEKS = ("2026-03-09", "2026-03-16", "2026-03-23")


def _play(small, fed, crowds, money=100_000.0, rating=3.0, start=0, prefix="s"):
    """A show and a settled week for each crowd."""
    for i, crowd in enumerate(crowds, start):
        week = WEEKS[i]
        small.show(f"{prefix}{week}", fed, day=week, is_completed=True, attendance=crowd, overall_rating=rating)
        small.add(FinanceWeekDB(world_id=small.world.id, federation_id=fed, week_ending=week, lines={}, net=0,
                                budget_after=money + i))
        small.world.current_game_date = week
    small.db.flush()


@pytest.fixture
def seat(small_api):
    small = small_api.small
    small.fed("mine", is_npc=False)
    small.wrestler("ace", "mine")
    small_api.player("owner", fed="mine")
    small.add(FinanceWeekDB(world_id="w", federation_id="mine", week_ending=START, lines={}, net=0, budget_after=1))
    small.db.commit()
    snap = snapshot_service.save_snapshot(small.db, world_id="w", name="Before", created_by_user_id="owner")
    small.db.commit()
    return small_api.as_user("owner"), small, snap.id


def test_a_week_adds_up_its_own_shows(small):
    small.fed("mine")
    _play(small, "mine", (1000, 2000))
    small.show("extra", "mine", day="2026-03-12", is_completed=True, attendance=500, overall_rating=4.0)
    small.show("early", "mine", day="2026-02-20", is_completed=True, attendance=9999)
    assert ghost.weeks(small.db, "mine", START) == [
        {"week": WEEKS[0], "crowd": 1000, "rating": 3.0, "money": 100_000.0},
        {"week": WEEKS[1], "crowd": 2500, "rating": 3.5, "money": 100_001.0}]


def test_rewinding_leaves_the_run_you_threw_away(seat):
    api, small, snap = seat
    assert api.get("/federations/mine/ghost")["ghost"] is None
    _play(small, "mine", (1000, 2000, 3000))
    small.db.commit()
    api.post("/snapshots/restore", {"snapshot_id": snap, "create_new_world": False})
    small.db.expire_all()
    world = small.db.get(WorldDB, "w")
    assert world.current_game_date == START and small.db.query(FinanceWeekDB).count() == 1
    race = api.get("/federations/mine/ghost")
    assert race["ghost"] == {"started_on": START, "ended_on": WEEKS[2], "world_name": None, "weeks": 3,
                             "finished": False}
    assert race["weeks"] == [] and race["you"] is None  # nothing given away before you get there

    small.world = world
    _play(small, "mine", (1500, 1500), money=50_000.0, rating=3.5, prefix="again")
    small.db.commit()
    race = api.get("/federations/mine/ghost")
    assert race["raced"] == 2 and race["you"] == {"crowd": 3000, "rating": 3.5, "money": 50_001.0}
    assert race["them"] == {"crowd": 3000, "rating": 3.0, "money": 100_001.0}


def test_rewinding_with_nothing_played_keeps_the_older_ghost(seat):
    api, small, snap = seat
    _play(small, "mine", (1000,))
    small.db.commit()
    for _ in range(2):
        api.post("/snapshots/restore", {"snapshot_id": snap, "create_new_world": False})
    small.db.expire_all()
    assert small.db.query(GhostRunDB).one().ended_on == WEEKS[0]
    assert "ghost_runs" not in snapshot_service._model_classes_by_table()


def test_a_branch_races_the_world_it_left(seat):
    api, small, snap = seat
    branch = api.post("/snapshots/restore", {"snapshot_id": snap, "create_new_world": True, "branch_name": "Take two"})
    _play(small, "mine", (1000, 2000))
    small.db.commit()
    seat_there = small.db.query(PlayerDB).filter_by(world_id=branch["world_id"], user_id="owner").one()
    small.world = small.db.get(WorldDB, branch["world_id"])
    fed = seat_there.federation_id
    small.add(FinanceWeekDB(world_id=small.world.id, federation_id=fed, week_ending=WEEKS[0], lines={}, net=0,
                            budget_after=5.0))
    small.db.commit()
    race = api.get(f"/federations/{fed}/ghost")
    assert race["ghost"]["world_name"] == "Small" and race["ghost"]["weeks"] == 2
    assert race["them"]["crowd"] == 1000 and race["you"] == {"crowd": 0, "rating": None, "money": 5.0}
