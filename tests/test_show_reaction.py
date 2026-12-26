"""Fan moods read the show that was booked, not three fixed numbers."""

from game_service import show_reaction_service as reaction
from models.game_models import ShowSegmentDB, StorylineDB, StorylineParticipantDB


def _feud(small, a, b, heat=100, status="active", sid="feud"):
    small.add(StorylineDB(id=sid, world_id="w", federation_id="home", name="Bad blood", status=status, heat=heat))
    for wid in (a, b):
        small.add(StorylineParticipantDB(storyline_id=sid, wrestler_id=wid))


def _card(small, show_type="weekly", **match):
    small.fed("home")
    for wid, pop in (("star", 80), ("rookie", 40), ("mid", 55), ("hand", 50)):
        small.wrestler(wid, fed="home", popularity=pop)
    show = small.show("s", "home", show_type=show_type)
    small.match("m1", ["star"], ["rookie"], show="s", **match)
    small.match("m2", ["mid"], ["hand"], show="s", position=2)
    return show, small.db.query(ShowSegmentDB).order_by(ShowSegmentDB.position).all()


def test_a_plain_weekly_show_scores_about_what_every_show_used_to(small):
    show, segments = _card(small)
    got = reaction.read(small.db, show, segments)
    assert got == {"storyline_quality": 35.0, "spectacle": 36, "surprise": 22, "reasons": []}


def test_a_hot_feud_and_a_talking_segment_lift_the_story(small):
    show, segments = _card(small)
    _feud(small, "star", "rookie")
    segments.append(small.add(ShowSegmentDB(id="p", show_id="s", position=3, segment_type="promo")))
    got = reaction.read(small.db, show, segments)
    assert got["storyline_quality"] == 35 + 14 + 4
    assert got["reasons"] == ["a running feud"]


def test_a_finished_feud_or_one_from_another_match_adds_nothing(small):
    show, segments = _card(small)
    _feud(small, "star", "rookie", status="resolved")
    _feud(small, "star", "hand", sid="other")
    assert reaction.read(small.db, show, segments)["reasons"] == []


def test_surprises_upsets_and_gimmicks_are_named(small):
    show, segments = _card(small, show_type="ppv", stipulation="Steel Cage", is_title_match=True)
    small.match("m3", ["rookie"], ["star"], show="s", position=3)
    segments = small.db.query(ShowSegmentDB).order_by(ShowSegmentDB.position).all()
    segments.append(small.add(ShowSegmentDB(id="a", show_id="s", position=4, segment_type="angle",
                                            angle={"kind": "attack", "surprise": {"type": "return"}})))
    got = reaction.read(small.db, show, segments, title_changes=2, turns=1)
    assert got["spectacle"] == 62 + 12 + 4
    assert got["surprise"] == 22 + 32 + 14 + 22 + 8
    assert got["reasons"] == ["2 title changes", "a turn", "a surprise appearance", "an upset", "a gimmick match"]
