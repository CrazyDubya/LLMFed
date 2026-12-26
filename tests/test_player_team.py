"""Two wrestler players as one tag team."""

import pytest

from game_service import play_match_service as play
from game_service import player_team_service as teams
from game_service import show_service
from models.game_models import GameWrestlerDB, MatchDB, MatchParticipantDB, TagTeamDB


@pytest.fixture
def pair(small_api):
    small = small_api.small
    small.fed("raw")
    small.fed("nxt")
    for wid in ("ace", "bo", "cy", "di", "eve"):
        small.wrestler(wid, "raw", gender="female" if wid == "eve" else "male", alignment="heel" if wid in ("cy", "di") else "face",
                       is_npc=wid in ("cy", "di"))
    small.wrestler("far", "nxt", gender="male")
    for user, wid in (("a", "ace"), ("b", "bo"), ("f", "far"), ("e", "eve")):
        small_api.player(user, wrestler=wid)
    small.db.commit()
    return small


ACE, BO = "/worlds/w/career/ace/team", "/worlds/w/career/bo/team"


def _team_up(api):
    api.as_user("a").post(ACE, {"partner_id": "bo"})
    offer = api.as_user("b").get(BO)["offers"][0]
    return api.put(f"{BO}/offers/{offer['id']}", {"yes": True})["team"]


def test_one_asks_and_the_other_says_yes(small_api, pair):
    view = small_api.as_user("a").get(ACE)
    why = {c["name"]: c["why_not"] for c in view["choices"]}
    assert why["Bo"] is None and "different promotions" in why["Far"] and "men's and women's" in why["Eve"]
    small_api.post(ACE, {"partner_id": "cy"}, 404)      # nobody plays Cy
    small_api.post(ACE, {"partner_id": "far"}, 409)
    offer = small_api.post(ACE, {"partner_id": "bo"})["offers"][0]
    assert offer["yours"] and offer["to"] == "Bo"
    small_api.put(f"{ACE}/offers/{offer['id']}", {"yes": True}, 409)   # can't answer your own
    small_api.as_user("f").put(f"/worlds/w/career/far/team/offers/{offer['id']}", {"yes": True}, 404)
    team = small_api.as_user("b").put(f"{BO}/offers/{offer['id']}", {"yes": True})["team"]
    assert team["partner"] == "Ace" and team["with_player"] and team["chemistry"] == 30
    small_api.as_user("a").post(ACE, {"partner_id": "eve"}, 409)       # one team each


def test_no_means_no_and_a_team_can_end_and_come_back(small_api, pair):
    small_api.as_user("a").post(ACE, {"partner_id": "bo"})
    offer = small_api.as_user("b").get(BO)["offers"][0]
    assert small_api.put(f"{BO}/offers/{offer['id']}", {"yes": False})["team"] is None
    first = _team_up(small_api)
    assert small_api.as_user("a").delete(ACE)["team"] is None
    assert _team_up(small_api)["id"] == first["id"]
    assert pair.db.query(TagTeamDB).count() == 1


def test_nobody_else_can_touch_your_team(small_api, pair):
    _team_up(small_api)
    small_api.as_user("f")
    small_api.get(ACE, 404)
    small_api.post(ACE, {"partner_id": "far"}, 404)
    small_api.post(f"{ACE}/train", status=404)
    small_api.delete(ACE, 404)
    small_api.put(f"{ACE}/offers/x", {"yes": True}, 404)
    assert small_api.as_user("a").get(ACE)["team"] is not None


def test_training_builds_chemistry_once_a_week_each(small_api, pair):
    _team_up(small_api)
    assert small_api.as_user("a").post(f"{ACE}/train")["team"]["chemistry"] == 34
    small_api.post(f"{ACE}/train", status=409)
    assert small_api.as_user("b").post(f"{BO}/train")["team"]["chemistry"] == 38
    pair.db.expire_all()
    assert pair.db.get(GameWrestlerDB, "ace").condition == 100 - 2 * teams.TRAIN_CONDITION


def _tag_match(small, show="mon", day=None):
    small.show(show, "raw", day)
    seg = show_service.book_match(small.db, show, "w", ["ace", "bo", "cy", "di"], match_type="tag_team")
    small.db.flush()
    return small.db.get(MatchDB, seg.match_id)


def test_partners_split_the_calls(small_api, pair):
    _team_up(small_api)
    match = _tag_match(pair)
    call = lambda who, key: play.call(pair.db, pair.world, who, match.id, key)  # noqa: E731
    call("ace", "lock_up")
    call("ace", "sell")          # Bo hasn't joined in, so Ace can go on
    call("bo", "signature")
    with pytest.raises(ValueError, match="next call is Ace's"):
        call("bo", "kick_out")
    view = play.view(pair.db, pair.world, "bo")
    assert [b["by"] for b in view["beats"]] == ["Ace", "Ace", "Bo"]
    assert view["partner"] == "Ace" and view["wait_for"] == "Ace" and view["with"] is None
    call("ace", "kick_out")
    call("bo", "finisher")
    assert play.view(pair.db, pair.world, "ace")["done"]
    assert set(play.boosts(pair.db, match)) == {"ace", "bo"}


def test_chemistry_raises_the_odds_and_the_opponent_is_never_your_partner(small_api, pair):
    match = _tag_match(pair)
    pair.db.get(GameWrestlerDB, "bo").popularity = 99
    assert play.opponent(pair.db, match, "ace").id in ("cy", "di")
    before = play.view(pair.db, pair.world, "ace")["next"]["calls"][0]["chance"]
    _team_up(small_api)
    pair.db.query(TagTeamDB).one().team_chemistry = 90
    pair.db.flush()
    assert play.view(pair.db, pair.world, "ace")["next"]["calls"][0]["chance"] == before + 15


def test_an_ai_booker_gives_the_team_a_match_every_two_weeks(small_api, pair):
    small = pair
    roster = small.db.query(GameWrestlerDB).filter(GameWrestlerDB.id != "far").all()
    show = small.show("mon", "raw")
    assert teams.booking_for(small.db, show, roster, set(), False) is None     # no team yet
    _team_up(small_api)
    assert teams.booking_for(small.db, show, roster, set(), False) == ["ace", "bo", "cy", "di"]
    assert teams.booking_for(small.db, show, roster, {"cy"}, False) is None
    _tag_match(small, "fri", "2026-03-06")
    later = small.show("next", "raw", "2026-03-09")
    assert teams.booking_for(small.db, later, roster, set(), False) is None
    segs = show_service.npc_book_card(small.db, small.show("april", "raw", "2026-04-06"))
    sides = {}
    for seg in segs:
        for p in small.db.query(MatchParticipantDB).filter_by(match_id=seg.match_id or ""):
            sides.setdefault((seg.match_id, p.booked_team), set()).add(p.wrestler_id)
    assert {"ace", "bo"} in sides.values()
