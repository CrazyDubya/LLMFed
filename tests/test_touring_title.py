"""The touring champion: who joins, where the champion goes next, and what happens to the title when someone leaves."""

import pytest

from game_service import custom_roster_service, rival_service, unification_service, world_notes
from game_service import touring_title_service as tour
from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB,
    ShowSegmentDB,
)


@pytest.fixture
def road(small):
    """A player's promotion and two computer-run ones, three wrestlers each."""
    small.fed("war", is_npc=False, name="War")
    small.fed("east", name="East")
    small.fed("north", name="North")
    for n, fed in enumerate(("war", "east", "north")):
        for k in range(3):
            small.wrestler(f"{fed}{k}", fed=fed, popularity=80 - 10 * k - n, gender="male", experience_years=5)
    small.war = small.db.get(GameFederationDB, "war")
    return small


def _start(small, invite=("east", "north"), **kw):
    said = tour.start(small.db, small.world, small.war, kw.get("name", "Territory Crown"), kw.get("division", "men"), list(invite))
    return said, _title(small)


def _title(small):
    return small.db.get(ChampionshipDB, _note(small)["title_id"])


def _note(small):
    return world_notes.load(small.db, "w", tour.KEY)


def _day(small, day):
    from datetime import date, timedelta
    small.world.current_game_date = day
    return tour.before_shows(small.db, small.world, (date.fromisoformat(day) - timedelta(days=1)).isoformat(), day, small.log, small.tell)


def _ai_card(small, sid, fed, day, pairs):
    show = small.show(sid, fed, day=day)
    for n, (a, b) in enumerate(pairs):
        small.match(f"{sid}-{n}", [], [a, b], show=sid, position=n + 1, is_completed=False)
    return show


def _people(small, match_id):
    return {w for (w,) in small.db.query(MatchParticipantDB.wrestler_id).filter_by(match_id=match_id)}


def _finish(small, winner, day):
    """What the show does to the booked match."""
    match = small.db.get(MatchDB, _note(small)["stop"]["match_id"])
    title = _title(small)
    match.winner_id, match.is_completed, match.match_rating = winner, True, 4.0
    if title.current_holder_id != winner:
        for old in small.db.query(ChampionshipHistoryDB).filter_by(championship_id=title.id, reign_end=None):
            old.reign_end = day
        title.current_holder_id, title.current_reign_start, title.defenses = winner, day, 0
        small.add(ChampionshipHistoryDB(championship_id=title.id, wrestler_id=winner, reign_start=day))
    small.db.query(ShowSegmentDB).filter_by(match_id=match.id).one().show.is_completed = True
    small.db.flush()


def test_ai_promotions_answer_at_once_and_people_are_invited(road):
    road.fed("south", is_npc=False, name="South")
    rival_service._standing(road.db, "north", "war", create=True).regard = -50
    road.db.flush()
    said, title = _start(road, ("east", "north", "south"))
    assert said == {"joined": ["East"], "refused": ["North"], "invited": ["South"]}
    assert _note(road)["members"] == ["war", "east"] and title.current_holder_id is None
    south = road.db.get(GameFederationDB, "south")
    assert tour.view(road.db, road.world, south)["tour"]["invited"] is True
    tour.join(road.db, road.world, south)
    assert "south" in _note(road)["members"] and not _note(road)["invited"]
    with pytest.raises(ValueError, match="already has"):
        _start(road)


def test_the_first_stop_fills_the_title_and_it_moves_with_the_champion(road):
    _said, title = _start(road)
    assert _day(road, "2026-03-05") == []           # a week to get going
    _ai_card(road, "e1", "east", "2026-03-09", [("east0", "east1"), ("east1", "east2")])
    lines = _day(road, "2026-03-09")
    stop = _note(road)["stop"]
    assert "War0 fights for the Territory Crown against East0" in lines[0]
    assert _people(road, stop["match_id"]) == {"war0", "east0"}
    assert road.db.get(MatchDB, "e1-0") is None and road.db.get(MatchDB, "e1-1") is not None  # their own match made way
    _finish(road, "east0", "2026-03-09")
    assert "East0 takes the Territory Crown for East" in _day(road, "2026-03-10")[0]
    assert title.federation_id == "east" and _note(road)["next"] == "2026-03-30"
    assert road.war.budget == 500_000 + tour.FEE + 80 * tour.FEE_PER_NAME


def test_the_champion_visits_whoever_waited_longest(road):
    _said, title = _start(road)
    title.current_holder_id, title.current_reign_start = "war0", "2026-03-02"
    note = _note(road)
    world_notes.save(road.db, "w", tour.KEY, {**note, "visited": {"east": "2026-02-01"}})
    _ai_card(road, "e1", "east", "2026-03-10", [("east1", "east2")])
    _ai_card(road, "n1", "north", "2026-03-10", [("north1", "north2")])
    assert "defends the Territory Crown against North0 on North's" in _day(road, "2026-03-10")[0]


def test_it_is_the_turn_of_one_promotion_until_they_let_it_slip(road):
    _said, title = _start(road)
    title.current_holder_id = "war0"
    note = _note(road)
    world_notes.save(road.db, "w", tour.KEY, {**note, "visited": {"north": "2026-02-01"}, "met": {"north": "north0"}})
    _ai_card(road, "n1", "north", "2026-03-12", [("north1", "north2")])
    assert _day(road, "2026-03-12") == []            # East's turn, and East has no show
    _ai_card(road, "n2", "north", "2026-03-22", [("north1", "north2")])
    assert "against North1" in _day(road, "2026-03-22")[0]   # North0 had a turn last time


def test_a_players_card_gets_the_match_ahead_and_their_own_challenger(road):
    _said, title = _start(road, ("east",))
    title.current_holder_id, title.current_reign_start = "east0", "2026-03-02"
    tour.choose(road.db, road.world, road.war, "war2")
    road.show("big", "war", day="2026-03-15")
    _day(road, "2026-03-09")
    stop = _note(road)["stop"]
    assert _people(road, stop["match_id"]) == {"east0", "war2"} and "[TOUR]" in road.private[-1][0]
    seen = tour.view(road.db, road.world, road.war)["tour"]
    assert seen["stop"]["match"] == "East0 against War2" and seen["can_choose"] is False
    with pytest.raises(ValueError, match="on your card already"):
        tour.choose(road.db, road.world, road.war, None)
    # the title changes hands at home first: the old match comes off and the new champion is booked
    title.current_holder_id = "east1"
    road.db.flush()
    _day(road, "2026-03-11")
    assert road.db.get(MatchDB, stop["match_id"]) is None
    assert _people(road, _note(road)["stop"]["match_id"]) == {"east1", "war2"}


def test_a_match_taken_off_is_tried_again(road):
    _said, title = _start(road, ("east",))
    title.current_holder_id = "east0"
    road.show("big", "war", day="2026-03-15")
    _day(road, "2026-03-09")
    tour._call_off(road.db, {"stop": _note(road)["stop"]})
    assert _note(road)["stop"] is not None
    road.db.flush()
    assert "East0 defends" in _day(road, "2026-03-10")[0]


def test_leaving_the_tour_vacates_the_title(road):
    _said, title = _start(road)
    title.current_holder_id, title.current_reign_start, title.defenses = "war0", "2026-03-02", 2
    road.add(ChampionshipHistoryDB(championship_id=title.id, wrestler_id="war0", reign_start="2026-03-02"))
    tour.leave(road.db, road.world, road.war)
    assert title.current_holder_id is None and title.federation_id == "east"
    reign = road.db.query(ChampionshipHistoryDB).filter_by(championship_id=title.id).one()
    assert reign.how_lost == "vacated" and reign.defenses == 2


def test_a_champion_who_signs_with_another_member_takes_it_along(road):
    _said, title = _start(road)
    title.current_holder_id = "war0"
    road.db.query(ContractDB).filter_by(wrestler_id="war0").one().federation_id = "north"
    road.db.flush()
    _day(road, "2026-03-04")
    assert title.federation_id == "north" and title.current_holder_id == "war0"


def test_one_promoter_cannot_retire_or_change_it(road):
    _said, title = _start(road)
    own = road.title("belt", "war", holder="war1")
    with pytest.raises(ValueError, match="whole tour"):
        custom_roster_service.retire_title(road.db, road.world, road.war, title, road.log)
    with pytest.raises(ValueError, match="whole tour"):
        custom_roster_service.edit_title(road.db, road.world, road.war, title, {"name": "Mine"})
    title.current_holder_id = "war0"
    match = road.match("both", [], ["war0", "war1"], is_completed=False, is_title_match=True, championship_id=own.id)
    with pytest.raises(ValueError, match="whole tour"):
        unification_service.attach(road.db, match, title.id)


@pytest.mark.parametrize("change,says", [
    ({"name": "x"}, "3 to 60"), ({"division": "teams"}, "men, women"), ({"invite": ("war",)}, "at least one other"), ({"invite": ("nowhere",)}, "at least one other"),
])
def test_tours_that_cannot_start(road, change, says):
    with pytest.raises(ValueError, match=says):
        _start(road, **change)


def test_over_the_routes(small_api):
    small = small_api.small
    for fed, npc in (("war", False), ("riv", False), ("east", True)):
        small.fed(fed, is_npc=npc)
        for n in range(2):
            small.wrestler(f"{fed}{n}", fed=fed, gender="female")
    small_api.player("boss", fed="war")
    small_api.player("other", fed="riv")
    small.db.commit()
    small_api.as_user("boss")
    path = "/federations/war/touring-title"
    assert [p["id"] for p in small_api.get(path)["promotions"]] == ["east", "riv"]
    seen = small_api.post(path, {"name": "Open Road", "division": "women", "invite": ["riv", "east"]})
    assert seen["said"] == {"joined": ["East"], "refused": [], "invited": ["Riv"]}
    assert small_api.put(f"{path}/challenger", {"wrestler_id": "war1"})["tour"]["challenger"] == "war1"
    small_api.put(f"{path}/challenger", {"wrestler_id": "east1"}, status=409)
    small_api.get("/federations/riv/touring-title", status=403)
    small_api.as_user("other")
    assert small_api.get("/federations/riv/touring-title")["tour"]["invited"] is True
    assert small_api.post("/federations/riv/touring-title/join")["tour"]["member"] is True
    assert small_api.post("/federations/riv/touring-title/leave")["tour"]["member"] is False
    assert small.db.query(GameWrestlerDB).count() == 6
