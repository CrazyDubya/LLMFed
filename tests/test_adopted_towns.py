"""Adopted home towns: a market that has seen enough good nights claims a wrestler."""

import pytest

from core_engine import crowd
from game_service import adopted_town_service as towns, record_book
from game_service.show_simulation_service import simulate_show
from game_service.world_service import get_venue_markets
from models.game_models import GameFederationDB, GameWrestlerDB, MatchDB


@pytest.fixture
def tour(small):
    small.fed("apex", home_region="Northeast")
    small.wrestler("ana", "apex", hometown="Dallas, TX")
    small.wrestler("bo", "apex", hometown="Chicago, IL")
    small.wrestler("cy", "apex")
    small.wrestler("di", "apex")
    small.region = crowd.home_region("Chicago, IL")
    return small


def nights(small, count, rating, pair=("ana", "bo"), tag="n", region=None):
    for i in range(count):
        day = f"2026-0{1 + i // 28}-{1 + i % 28:02d}"
        small.show(f"{tag}{i}", "apex", day, region=region or small.region, is_completed=True)
        small.match(f"m-{tag}{i}", [pair[0]], [pair[1]], show=f"{tag}{i}", match_rating=rating)


def week(small, day="2026-03-02"):
    return towns.weekly(small.db, small.world, day, small.log)


def test_good_nights_in_one_place_earn_a_home_there(tour):
    nights(tour, towns.MATCHES, 4.2)
    assert week(tour, "2026-03-03") == []  # Mondays only
    assert week(tour) == [f"The {tour.region} crowd has adopted Ana as one of its own."]
    assert week(tour) == []  # Bo is from there already, and Ana is told once
    assert record_book.wrestler_page(tour.db, tour.db.get(GameWrestlerDB, "ana"), "2026-03-02")["adopted_home"]["region"] == tour.region
    markets = {m["region"]: m["favorites"] for m in get_venue_markets(tour.db.get(GameFederationDB, "apex"), tour.db, "2026-03-02")}
    assert markets[tour.region] == ["Ana"]


@pytest.mark.parametrize("count,rating", [(towns.MATCHES - 1, 4.8), (towns.MATCHES, 3.9)])
def test_too_few_or_too_plain_earns_nothing(tour, count, rating):
    nights(tour, count, rating)
    assert week(tour) == []


def test_a_crowd_only_has_room_for_two_and_forgets_who_stays_away(tour):
    nights(tour, towns.MATCHES, 4.9, ("ana", "cy"), "a")
    nights(tour, towns.MATCHES, 4.5, ("di", "bo"), "b")
    tour.wrestler("late", "apex")
    assert {line.split("adopted ")[1].split(" as")[0] for line in week(tour)} == {"Ana", "Cy"}
    assert set(towns.adopted(tour.db, "w")) == {"ana", "cy"}
    assert week(tour, "2027-06-07") == []
    assert towns.adopted(tour.db, "w") == {}


def test_the_crowd_greets_them_like_one_of_its_own(tour):
    towns.world_notes.save(tour.db, "w", towns.KEY, {"ana": {"region": tour.region, "since": "2026-01-05"}})
    show = tour.show("tonight", "apex", region=tour.region)
    match = tour.match("m", [], ["ana", "cy"], show="tonight", is_completed=False)
    people = [tour.db.get(GameWrestlerDB, w) for w in ("ana", "cy")]
    cold = crowd.read(tour.db, match, people, show, is_main_event=False, game_date="2026-03-02")
    match._adopted_ids = towns.ids_at(tour.db, show)
    warm = crowd.read(tour.db, match, people, show, is_main_event=False, game_date="2026-03-02")
    assert warm.hometown_ids == ["ana"] and cold.hometown_ids == []
    assert warm.heat_delta > cold.heat_delta and "adopted Ana" in " ".join(warm.notes)
    away = tour.show("away", "apex", region="Nowhere")
    assert towns.ids_at(tour.db, away) == set()
    simulate_show(tour.db, show, tour.world, tour.log)
    assert tour.db.get(MatchDB, "m").is_completed
