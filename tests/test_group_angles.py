"""Up to six people in one angle: groups, celebrations and stablemates who turn up."""

import random

import pytest

from game_service import angle_service as angles, quarter_hours, show_service
from models.game_models import GameWrestlerDB, StableDB, StableMemberDB, StorylineDB, StorylineParticipantDB


@pytest.fixture
def ring(small):
    small.fed("mine")
    small.show("raw", "mine")
    for wid in "abcdefg":
        small.wrestler(wid, "mine", stats={"charisma": 60, "mic_skill": 60})
    random.seed(4)
    return small


def _w(small, *ids):
    return [small.db.get(GameWrestlerDB, i) for i in ids]


def _stable(small, name, *ids):
    small.add(StableDB(id=name, world_id="w", federation_id="mine", name=name.title(), is_active=True))
    for wid in ids:
        small.add(StableMemberDB(stable_id=name, wrestler_id=wid, is_active=True))


def _run(small, seg):
    out = angles.run(small.db, seg, seg_show(small), small.world.current_game_date, small.log)
    small.db.flush()
    return out


def seg_show(small):
    from models.game_models import ShowDB
    return small.db.get(ShowDB, "raw")


def test_three_on_three_hurts_everyone_on_the_other_side_and_heats_it_more(ring):
    seg = show_service.book_angle_segment(ring.db, "raw", "attack", "a", "d", partners=["b", "c"], against=["e", "f"])
    assert seg.description == "Angle: A, B and C attack D, E and F"
    assert quarter_hours.segment_people(ring.db, seg) == ["a", "d", "b", "c", "e", "f"]
    _run(ring, seg)
    assert {w.id for w in ring.db.query(GameWrestlerDB) if w.condition < 100} == {"d", "e", "f"}
    assert ring.db.query(StorylineDB).count() == 1  # the two leads have the feud


def test_a_real_group_reads_better_than_extras(ring):
    a, b, c, d = _w(ring, "a", "b", "c", "d")
    random.seed(1)
    extras = angles.rate(ring.db, "backstage", a, d, 0, [b], [])
    _stable(ring, "pack", "a", "b")
    random.seed(1)
    assert angles.rate(ring.db, "backstage", a, d, 0, [b], []) == pytest.approx(extras + angles.TOGETHER_RATING_BONUS)


@pytest.mark.parametrize("kind,target,partners,against,message", [
    ("betrayal", "b", ["c"], [], "Groups work in"),
    ("attack", "b", ["b"], [], "only be in the segment once"),
    ("interview", None, [], ["c"], "leads the other side"),
    ("attack", "b", ["c", "d", "e"], ["f", "g"], "up to 6"),
])
def test_casts_that_make_no_sense(ring, kind, target, partners, against, message):
    with pytest.raises(ValueError, match=message):
        show_service.book_angle_segment(ring.db, "raw", kind, "a", target, partners=partners, against=against)


def test_a_celebration_lifts_the_group_and_more_so_with_a_new_belt(ring):
    seg = show_service.book_angle_segment(ring.db, "raw", "celebration", "a", partners=["b"])
    assert seg.description == "Celebration: A and B"
    random.seed(9)
    plain, _ = _run(ring, seg)
    assert [w.morale for w in _w(ring, "a", "b", "c")] == [63, 63, 60]
    ring.title("gold", "mine", holder="b", since="2026-02-25")
    again = show_service.book_angle_segment(ring.db, "raw", "celebration", "a", partners=["b"])
    random.seed(9)
    assert _run(ring, again)[0] == pytest.approx(plain + angles.NEW_CHAMPION_BONUS)


def test_a_crashed_celebration_starts_a_feud_and_lifts_nobody(ring):
    seg = show_service.book_angle_segment(ring.db, "raw", "celebration", "a", "d", partners=["b"], against=["e"])
    assert seg.description == "Celebration: A and B, until D and E crash it"
    _run(ring, seg)
    assert [w.morale for w in _w(ring, "a", "b")] == [60, 60]
    assert {p.wrestler_id for p in ring.db.query(StorylineParticipantDB)} == {"a", "d"}


def test_the_ai_brings_the_stable(ring, monkeypatch):
    _stable(ring, "pack", "a", "b", "c", "g")
    monkeypatch.setattr(angles, "npc_angle_for_card", lambda *_: ("attack", *_w(ring, "a", "d")))
    from game_service import surprise_service
    monkeypatch.setattr(surprise_service, "npc_surprise", lambda *a: None)
    segs = [show_service.book_promo_segment(ring.db, "raw", "x", wrestler_id="f", world_id="w") for _ in range(3)]
    show_service._npc_angle(ring.db, seg_show(ring), segs, {"c"})
    booked = next(s for s in show_service.get_show_card(ring.db, "raw") if s.angle)
    assert booked.angle["partners"] == ["b", "g"] and "against" not in booked.angle


def test_over_http(small_api):
    small = small_api.small
    small.fed("mine", is_npc=False)
    small.show("raw", "mine")
    for wid in "abc":
        small.wrestler(wid, "mine")
    small_api.player("me", fed="mine")
    small.db.commit()
    me = small_api.as_user("me")
    made = me.post("/shows/raw/angles", {"kind": "backstage", "wrestler_id": "a", "target_wrestler_id": "c",
                                         "partners": ["b"]}, 201)
    assert made["description"] == "Backstage: A and B confront C"
    me.post("/shows/raw/angles", {"kind": "backstage", "wrestler_id": "a", "target_wrestler_id": "c",
                                  "partners": ["nobody"]}, 400)
    me.post("/shows/raw/angles", {"kind": "backstage", "wrestler_id": "a", "target_wrestler_id": "c",
                                  "partners": ["b"], "surprise": True}, 400)
