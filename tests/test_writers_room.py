"""The writers' room: hire up to three, take or bin a pitch a week, and don't work them into the ground."""

import pytest

from game_service import world_notes
from game_service import writers_room_service as room
from models.game_models import GameFederationDB, StorylineDB


@pytest.fixture
def office(small):
    small.fed("war", budget=100_000, is_npc=False)
    for n in range(6):
        small.wrestler(f"w{n}", fed="war", popularity=30 + 10 * n, alignment="face" if n % 2 else "heel")
    small.war = small.db.get(GameFederationDB, "war")
    return small


def _hire(small, count=1, **change):
    for w in room.view(small.db, small.world, small.war)["looking"][:count]:
        room.hire(small.db, small.world, small.war, w["id"])
    if change:
        book = world_notes.load(small.db, "w", room.KEY)
        for w in book["war"]["staff"]:
            w.update(change)
        world_notes.save(small.db, "w", room.KEY, book)
    return _staff(small)


def _staff(small):
    return world_notes.load(small.db, "w", room.KEY)["war"]["staff"]


def _monday(small, day="2026-03-09"):
    small.world.current_game_date = day
    room.weekly(small.db, small.world, day, small.tell)
    return room.view(small.db, small.world, small.war)


def test_the_same_people_are_looking_all_quarter(office):
    seen = room.view(office.db, office.world, office.war)["looking"]
    assert len(seen) == room.LOOKING and all(1 <= w["skill"] <= 5 and w["wage"] == 300 + 200 * w["skill"] for w in seen)
    office.world.current_game_date = "2026-03-30"
    assert room.view(office.db, office.world, office.war)["looking"] == seen
    office.world.current_game_date = "2026-04-01"
    assert not {w["id"] for w in room.view(office.db, office.world, office.war)["looking"]} & {w["id"] for w in seen}


def test_three_is_the_most(office):
    _hire(office, 3)
    with pytest.raises(ValueError, match="holds 3"):
        room.hire(office.db, office.world, office.war, "anyone")
    room.let_go(office.db, office.world, office.war, _staff(office)[0]["id"])
    assert len(room.view(office.db, office.world, office.war)["looking"]) == 1  # who you let go doesn't come back


def test_each_writer_pitches_a_different_feud_on_monday(office):
    staff = _hire(office, 2)
    seen = _monday(office)
    assert office.war.budget == 100_000 - sum(room.wage(w) for w in staff)
    assert len(seen["pitches"]) == 2 and all(len(p["beats"]) >= 4 for p in seen["pitches"])
    pairs = [{p["a"], p["b"]} for p in world_notes.load(office.db, "w", room.KEY)["war"]["pitches"]]
    assert not pairs[0] & pairs[1]
    assert office.private[-1][1] == {"federation_ids": ["war"]}


def test_a_taken_pitch_starts_a_hotter_feud(office):
    _hire(office, story="revenge", skill=5)
    pitch = _monday(office)["pitches"][0]
    sid = room.decide(office.db, office.world, office.war, pitch["id"], True)
    feud = office.db.get(StorylineDB, sid)
    assert feud.heat >= 30 + 20 and feud.ai_notes["written_by"] == pitch["writer"] and feud.ai_notes["template_plan"]
    assert _staff(office)[0]["spirits"] == room.START + room.WEEK + room.TAKEN
    with pytest.raises(ValueError, match="any more"):
        room.decide(office.db, office.world, office.war, pitch["id"], True)
    free = {w["id"] for w in room._free(office.db, office.world, office.war)}
    assert len(free) == 4  # those two are busy now


def test_an_underdog_story_is_about_an_underdog(office):
    _hire(office, story="underdog", likes="names")
    for week in ("2026-03-09", "2026-03-16", "2026-03-23"):
        _monday(office, week)
        for p in world_notes.load(office.db, "w", room.KEY)["war"]["pitches"]:
            assert int(p["a"][1]) < int(p["b"][1])


def test_binned_ignored_and_tired_writers_quit(office):
    writer = _hire(office)[0]
    pitch = _monday(office)["pitches"][0]
    room.decide(office.db, office.world, office.war, pitch["id"], False)
    assert _staff(office)[0]["spirits"] == room.START + room.WEEK + room.BINNED
    weeks = [f"2026-{m:02d}-{d:02d}" for m, d in ((3, 16), (3, 23), (3, 30), (4, 6), (4, 13), (4, 20), (4, 27), (5, 4), (5, 11))]
    for day in weeks:
        if _monday(office, day)["staff"] == []:
            break
    assert _staff(office) == [] and writer["name"] in office.private[-1][0]


def test_a_week_off_brings_them_back(office):
    writer = _hire(office, spirits=20, straight=6)[0]
    room.rest(office.db, office.world, office.war, writer["id"], True)
    seen = _monday(office)
    assert seen["pitches"] == [] and seen["staff"][0]["straight"] == 0 and not seen["staff"][0]["resting"]
    assert _staff(office)[0]["spirits"] == 45


def test_only_your_own_room(small_api):
    small = small_api.small
    small.fed("war", is_npc=False)
    small.fed("rival", is_npc=False)
    small_api.player("boss", fed="war")
    small_api.player("other", fed="rival")
    small.db.commit()
    small_api.as_user("other")
    small_api.get("/federations/war/writers", status=403)
    small_api.as_user("boss")
    first = small_api.get("/federations/war/writers")["looking"][0]
    assert small_api.post(f"/federations/war/writers/{first['id']}")["staff"][0]["name"] == first["name"]
    assert small_api.put(f"/federations/war/writers/{first['id']}/rest", {"resting": True})["staff"][0]["resting"]
    small_api.post("/federations/war/writers/pitches/none", {"take": True}, status=409)
    assert small_api.delete(f"/federations/war/writers/{first['id']}")["staff"] == []
