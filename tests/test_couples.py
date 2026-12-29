"""On-screen couples: a pop, somebody jealous and a way to end it."""

import pytest

from game_service import couples_service as couples
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, StorylineDB


@pytest.fixture
def tv(small):
    small.fed("war", is_npc=False)
    small.wrestler("ana", fed="war", gender="female", popularity=50, age=27)
    small.wrestler("bo", fed="war", gender="male", popularity=50, age=30)
    small.wrestler("cal", fed="war", gender="male", popularity=70, age=33)
    small.wrestler("dee", fed="war", gender="female", popularity=40, age=17)
    small.war = small.db.get(GameFederationDB, "war")
    small.who = lambda wid: small.db.get(GameWrestlerDB, wid)
    return small


def _pair(small, a="bo", b="ana"):
    couples.pair(small.db, small.world, small.war, a, b, small.log)
    return couples.world_notes.load(small.db, "w", couples.KEY)["now"]["war"][-1]


def _week(small, day, together=True):
    if together:
        show = small.show(f"s{day}", "war", day=small.world.current_game_date, is_completed=True)
        small.match(f"m{day}", ["bo"], ["cal"], show=show.id)
        small.match(f"n{day}", ["ana"], ["dee"], show=show.id, position=2)
    small.world.current_game_date = day
    return couples.weekly(small.db, small.world, day, small.log, small.tell)


def _set(small, **kw):
    book = couples.world_notes.load(small.db, "w", couples.KEY)
    book["now"]["war"][0].update(kw)
    couples.world_notes.save(small.db, "w", couples.KEY, book)


def test_a_new_couple_gets_a_pop(tv):
    _pair(tv)
    assert tv.who("ana").popularity == tv.who("bo").popularity == 53
    assert "hand in hand" in tv.logged[-1][1]
    with pytest.raises(ValueError, match="aren't in a couple"):
        _pair(tv, "bo", "cal")
    seen = couples.view(tv.db, tv.world, tv.war)
    assert seen["couples"][0]["a"]["name"] == "Bo" and [w["id"] for w in seen["free"]] == ["cal"]


def test_adults_only(tv):
    with pytest.raises(ValueError):
        _pair(tv, "cal", "dee")


def test_being_seen_together_helps_until_it_gets_old(tv):
    _pair(tv)
    _set(tv, rival_done=True)
    _week(tv, "2026-03-09")
    assert tv.who("ana").popularity == 54
    _week(tv, "2026-03-16", together=False)
    assert tv.who("ana").popularity == 54
    _set(tv, weeks=8, shine=10)
    assert _week(tv, "2026-03-23") == ["Bo and Ana have drifted apart, and nobody much noticed."]
    assert couples.view(tv.db, tv.world, tv.war)["couples"] == []
    with pytest.raises(ValueError, match="seen that couple"):
        _pair(tv, "ana", "bo")


def test_somebody_takes_an_interest_and_it_becomes_a_feud(tv):
    _pair(tv)
    _set(tv, rival_week=1)
    _week(tv, "2026-03-09")
    assert "Cal has eyes for Ana" in tv.private[-1][0]
    assert couples.view(tv.db, tv.world, tv.war)["couples"][0]["rival"]["id"] == "cal"
    couples.answer_rival(tv.db, tv.world, tv.war, "ana", True)
    feud = tv.db.query(StorylineDB).one()
    assert feud.ai_notes["template_plan"]["kind"] == "jealousy" and feud.heat >= 40
    with pytest.raises(ValueError, match="Nobody has come between"):
        couples.answer_rival(tv.db, tv.world, tv.war, "ana", True)


def test_leaving_it_out_costs_some_shine(tv):
    before = _pair(tv)["shine"]
    _set(tv, rival="cal")
    couples.answer_rival(tv.db, tv.world, tv.war, "bo", False)
    assert couples.world_notes.load(tv.db, "w", couples.KEY)["now"]["war"][0]["shine"] == before - 10
    assert tv.db.query(StorylineDB).count() == 0


def test_a_turn_makes_a_villain_and_a_hot_feud(tv):
    _pair(tv)
    couples.split(tv.db, tv.world, tv.war, "bo", True, tv.log)
    feud = tv.db.query(StorylineDB).one()
    assert tv.who("bo").alignment == "heel" and tv.who("ana").popularity == 57
    assert feud.ai_notes["template_plan"]["antagonist"]["wrestler_id"] == "bo" and feud.heat >= 60


def test_friends_part_quietly_and_a_leaver_ends_it(tv):
    _pair(tv)
    couples.split(tv.db, tv.world, tv.war, "ana", False, tv.log)
    assert tv.db.query(StorylineDB).count() == 0 and tv.who("ana").alignment == "face"
    _pair(tv, "cal", "ana")
    tv.db.get(ContractDB, "c-ana").status = "expired"
    tv.db.flush()
    _week(tv, "2026-03-09", together=False)
    assert couples.view(tv.db, tv.world, tv.war)["couples"] == []


def test_a_player_decides_their_own_story(small_api):
    small = small_api.small
    small.fed("war", is_npc=False)
    for wid in ("a", "b", "c"):
        small.wrestler(wid, fed="war", age=25)
    small_api.player("boss", fed="war")
    small_api.player("star", wrestler="c")
    small.db.commit()
    small_api.as_user("star")
    small_api.get("/federations/war/couples", status=403)
    small_api.as_user("boss")
    assert [w["id"] for w in small_api.get("/federations/war/couples")["free"]] == ["a", "b"]
    small_api.post("/federations/war/couples", {"a": "a", "b": "c"}, status=409)
    assert small_api.post("/federations/war/couples", {"a": "a", "b": "b"})["couples"][0]["weeks"] == 0
    small_api.post("/federations/war/couples/a/rival", {"write_in": True}, status=409)
    assert small_api.post("/federations/war/couples/a/split", {})["couples"] == []
