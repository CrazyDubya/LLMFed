"""Teams and stables on the line: the losing team splits, the losing stable disbands."""

import pytest

from game_service import show_service, stakes_service as stakes
from models.game_models import (
    GameWrestlerDB, MatchDB, MatchParticipantDB, StableDB, StableMemberDB, TagTeamDB,
)


@pytest.fixture
def ring(small):
    small.fed("mine")
    small.show("raw", "mine")
    for wid in "abcdefgh":
        small.wrestler(wid, "mine")
    small.add(TagTeamDB(id="t1", world_id="w", name="The Firsts", wrestler1_id="a", wrestler2_id="b", is_active=True))
    small.add(TagTeamDB(id="t2", world_id="w", name="The Seconds", wrestler1_id="d", wrestler2_id="c", is_active=True))
    for sid, ids in (("wolves", "abe"), ("lions", "cdf")):
        small.add(StableDB(id=sid, world_id="w", federation_id="mine", name=sid.title(), is_active=True, prestige=20))
        for wid in ids:
            small.add(StableMemberDB(stable_id=sid, wrestler_id=wid, is_active=True))
    return small


def _match(small, ids, kind, match_type="tag_team"):
    seg = show_service.book_match(small.db, "raw", "w", list(ids), match_type=match_type)
    match = small.db.get(MatchDB, seg.match_id)
    return match, stakes.attach(small.db, match, kind)


def _settle(small, match, winners):
    parts = small.db.query(MatchParticipantDB).filter_by(match_id=match.id).all()
    line = stakes.settle(small.db, match, [p for p in parts if p.wrestler_id in winners],
                         [p for p in parts if p.wrestler_id not in winners], "2026-03-02")
    small.db.flush()
    return line


def _w(small, wid):
    return small.db.get(GameWrestlerDB, wid)


def test_the_losing_team_is_finished_for_a_year(ring):
    match, on = _match(ring, "abcd", "team_split")
    assert on["groups"] == ["The Firsts", "The Seconds"] and match.stipulation == "Losing Team Splits"
    line = _settle(ring, match, "ab")
    assert line.startswith("The Seconds lost and are finished as a team") and "2027-03-02" in line
    assert ring.db.get(TagTeamDB, "t2").is_active is False and ring.db.get(TagTeamDB, "t1").is_active is True
    assert (_w(ring, "a").popularity, _w(ring, "c").morale) == (53, 54)
    with pytest.raises(stakes.StakesError, match="can't team until 2027-03-02"):
        show_service.book_match(ring.db, "raw", "w", ["d", "c", "e", "f"], match_type="tag_team")
    show_service.book_match(ring.db, "raw", "w", ["d", "e", "c", "f"], match_type="tag_team")  # against each other
    assert stakes.split_until(ring.db, "w", "2027-03-02") == {}
    assert _settle(ring, match, "ab") is None  # settled once


def test_the_losing_stable_is_no_more(ring):
    match, _ = _match(ring, "abcd", "stable_disbands")
    assert _settle(ring, match, "cd") == "Wolves lost, and the stable is no more."
    assert ring.db.get(StableDB, "wolves").is_active is False
    assert ring.db.get(StableDB, "lions").prestige == 30
    assert _w(ring, "e").morale == 54  # a member who wasn't in the match feels it too


def test_one_member_each_can_fight_for_the_stable(ring):
    match, on = _match(ring, "ac", "stable_disbands", "singles")
    assert on["groups"] == ["Wolves", "Lions"]
    _settle(ring, match, "a")
    assert ring.db.get(StableDB, "lions").is_active is False


@pytest.mark.parametrize("ids,kind,match_type,message", [
    ("aebd", "team_split", "tag_team", "regular tag teams"),
    ("ac", "team_split", "singles", "regular tag teams"),
    ("abgh", "stable_disbands", "tag_team", "its own stable"),
    ("ab", "stable_disbands", "singles", "its own stable"),
    ("abcd", "career", "tag_team", "one-on-one"),
])
def test_who_can_put_it_on_the_line(ring, ids, kind, match_type, message):
    with pytest.raises(stakes.StakesError, match=message):
        _match(ring, ids, kind, match_type)


def test_a_team_that_already_split_loses_nothing(ring):
    match, _ = _match(ring, "abcd", "team_split")
    ring.db.get(TagTeamDB, "t2").is_active = False
    ring.db.flush()
    assert _settle(ring, match, "ab") is None


def test_over_http(small_api):
    small = small_api.small
    small.fed("mine", is_npc=False)
    small.show("raw", "mine")
    for wid in "abcd":
        small.wrestler(wid, "mine")
    small.add(TagTeamDB(world_id="w", name="One", wrestler1_id="a", wrestler2_id="b", is_active=True))
    small.add(TagTeamDB(world_id="w", name="Two", wrestler1_id="c", wrestler2_id="d", is_active=True))
    small_api.player("me", fed="mine")
    small.db.commit()
    small_api.as_user("me").post("/shows/raw/matches", {
        "participant_ids": list("abcd"), "match_type": "tag_team", "stakes": "team_split"}, 201)
    assert small.db.query(MatchDB).one().stipulation == "Losing Team Splits"
