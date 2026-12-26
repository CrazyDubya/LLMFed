"""The Hall of Fame by ballot: a shortlist on Mar 1, a vote, one legend in on Apr 1."""

import pytest

from game_service import season_service as season
from game_service.world_ticker import WorldTicker
from game_service.wrestler_lifecycle_service import hall_of_fame_ceremony
from models.game_models import HallOfFameDB, SeasonAwardDB, UserDB
from tests.small_world import TODAY


@pytest.fixture
def legends(small):
    """Seven retired careers of 40 to 28 years, a short one, and one still going."""
    for i in range(7):
        small.wrestler(f"r{i}", is_active=False, retirement_date="2025-01-01", experience_years=40 - 2 * i,
                       popularity=30 + i)
    small.wrestler("short", is_active=False, retirement_date="2025-01-01", experience_years=1)
    small.wrestler("going", experience_years=45)
    for uid in ("u1", "u2"):
        small.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
    return small


def test_the_shortlist_is_the_biggest_finished_careers(legends):
    ballot = season.name_ballot(legends.db, legends.world, TODAY)
    assert [n["id"] for n in ballot.nominees] == ["r0", "r1", "r2", "r3", "r4"]
    assert season.name_ballot(legends.db, legends.world, TODAY) is ballot


def test_the_vote_can_put_the_last_name_in_and_the_rest_wait(legends):
    db, world = legends.db, legends.world
    ballot = season.name_ballot(db, world, TODAY)
    for uid in ("u1", "u2"):
        season.vote(db, world, uid, ballot.id, "r4")
    assert hall_of_fame_ceremony(db, "w", "2026-04-01").id == "r4"
    assert ballot.status == "awarded" and ballot.tally["r4"]["people"] == 15
    assert hall_of_fame_ceremony(db, "w", "2026-04-01") is None  # once a year
    after = season.name_ballot(db, world, "2027-03-01")
    assert [n["id"] for n in after.nominees] == ["r0", "r1", "r2", "r3", "r5"]


def test_with_no_votes_or_no_shortlist_writers_and_fans_decide(legends):
    inductee = hall_of_fame_ceremony(legends.db, "w", "2026-04-01")
    assert inductee.id in {"r0", "r1", "r2", "r3", "r4"}
    assert legends.db.query(HallOfFameDB).one().wrestler_id == inductee.id


def test_the_year_end_awards_leave_the_ballot_alone(legends):
    db, world = legends.db, legends.world
    ballot = season.name_ballot(db, world, TODAY)
    assert season.announce(db, world, "2026-12-31") == [] and ballot.status == "nominated"
    view = season.view(db, world, None, None)
    assert view["awards"][0]["name"] == "Hall of Fame" and view["awards"][0]["voting_open"]
    assert any("shortlist" in b["label"] for b in view["calendar"])


def test_nobody_with_the_career_for_it_means_no_ballot(small):
    small.wrestler("short", is_active=False, retirement_date="2025-01-01", experience_years=1)
    assert season.name_ballot(small.db, small.world, TODAY) is None
    assert hall_of_fame_ceremony(small.db, "w", "2026-04-01") is None


def test_the_ballot_opens_on_the_day(legends):
    legends.fed("mine")
    ticker = WorldTicker(legends.db, "w")
    ticker._lifecycle_annual("2026-03-01")
    assert legends.db.query(SeasonAwardDB).one().category == season.HALL_OF_FAME
