"""Two players in one match call it together: sealed picks that play off each other."""

import pytest

from game_service import live_show_service
from game_service import play_match_service as play
from game_service import shared_call_service as shared
from game_service import show_service
from game_service import show_simulation_service as sim
from models.game_models import MatchDB, NotificationDB, PlayedMatchDB


@pytest.fixture
def bout(small_api):
    small = small_api.small
    small.fed("raw")
    for wid in ("ace", "bo", "cy", "di"):
        small.wrestler(wid, "raw", gender="male")
    small_api.player("a", wrestler="ace")
    small_api.player("b", wrestler="bo")
    small.show("mon", "raw")
    match = small.db.get(MatchDB, show_service.book_match(small.db, "mon", "w", ["ace", "bo"]).match_id)
    small.db.commit()
    return small, match


def _call(small, match, who, *keys):
    for key in keys:
        row = play.call(small.db, small.world, who, match.id, key)
    return row


def test_a_pick_stays_sealed_until_the_other_player_makes_theirs(small_api, bout):
    small, match = bout
    small_api.as_user("a").post("/worlds/w/career/ace/match", {"match_id": match.id, "call": "fly"})
    mine = small_api.get("/worlds/w/career/ace/match")
    assert mine["with"] == {"wrestler_id": "bo", "name": "Bo", "picked": 0}
    assert mine["beats"][0]["sealed"] and mine["edge"] == mine["crowd"] == 0
    theirs = small_api.as_user("b").get("/worlds/w/career/bo/match")
    assert theirs["with"]["picked"] == 1 and theirs["beats"] == [] and "air" not in str(theirs["with"])
    assert [n.title for n in small.db.query(NotificationDB).filter_by(user_id="b")] == ["Ace is calling your match"]
    both = small_api.post("/worlds/w/career/bo/match", {"match_id": match.id, "call": "feel_out"})
    assert both["beats"][0]["theirs"] == "Take to the air early" and "sealed" not in both["beats"][0]
    assert small.db.query(NotificationDB).count() == 1


def test_one_can_pick_ahead_and_the_beats_play_as_the_other_catches_up(bout):
    small, match = bout
    ahead = _call(small, match, "ace", "lock_up", "sell", "signature")
    _call(small, match, "bo", "brawl", "cheat")
    assert [bool(b.get("sealed")) for b in ahead.beats] == [False, False, True]
    assert ahead.edge == sum(b["edge"] for b in ahead.beats)


def test_order_of_picking_does_not_matter(bout):
    small, match = bout
    _call(small, match, "ace", "fly", "sell")
    first = _call(small, match, "bo", "feel_out", "cheat").beats
    small.db.query(PlayedMatchDB).delete()
    small.db.flush()
    _call(small, match, "bo", "feel_out", "cheat")
    _call(small, match, "ace", "fly", "sell")
    assert play.played(small.db, match.id, "bo").beats == first


@pytest.mark.parametrize("mine,theirs,won,they,crowd", [
    ("high_risk", "sell", True, None, 1), ("high_risk", "sell", False, False, 0),
    ("kick_out", "kick_out", True, True, 2), ("kick_out", "kick_out", False, False, -1),
    ("kick_out", "kick_out", True, False, 0), ("feel_out", "feel_out", None, None, -1),
    ("cheat", "cheat", True, True, -1), ("cheat", "sell", True, False, 1),
    ("lock_up", "brawl", True, True, 1), ("counter", "finisher", True, False, 1),
])
def test_how_two_picks_go_together(mine, theirs, won, they, crowd):
    assert shared._together(mine, theirs, won, they)[0] == crowd == shared._together(theirs, mine, they, won)[0]


def test_reading_the_finisher_helps_the_counter_and_hurts_the_finisher():
    assert shared._nudge("counter", "finisher") > 0 > shared._nudge("finisher", "counter")
    assert shared._nudge("fly", "feel_out") > 0 == shared._nudge("feel_out", "fly")


def test_unanswered_picks_are_played_alone_at_the_bell(bout):
    small, match = bout
    _call(small, match, "ace", "fly", "sell")
    result = sim.simulate_show(small.db, play.show_of(small.db, match), small.world,
                               live_show_service.narrative_logger(small.db, small.world))
    row = play.played(small.db, match.id, "ace")
    assert row.used and not any(b.get("sealed") for b in row.beats) and row.beats[0]["success"] is not None
    assert any("Ace called their own match (2 of 5 beats" in e for e in result["events"])


def test_two_players_swing_is_capped(bout):
    small, match = bout
    _call(small, match, "ace", "fly")
    _call(small, match, "bo", "fly")
    for row in small.db.query(PlayedMatchDB):
        row.crowd = 20
    assert play.settle(small.db, match, 3.0)[0] == 3.7


def test_partners_and_ai_opponents_do_not_seal(small_api, bout):
    small, match = bout
    small.show("fri", "raw", "2026-03-06")
    tag = show_service.book_match(small.db, "fri", "w", ["ace", "bo", "cy", "di"], match_type="tag_team")
    solo = show_service.book_match(small.db, "fri", "w", ["ace", "cy"])
    small.db.flush()
    assert shared.other_player(small.db, small.db.get(MatchDB, solo.match_id), "ace") is None
    assert shared.other_player(small.db, small.db.get(MatchDB, tag.match_id), "ace") is None
    assert shared.other_player(small.db, match, "bo").id == "ace"
