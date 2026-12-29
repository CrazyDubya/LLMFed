"""Rival promoters who ring first: complaints, offers and dares."""

from collections import Counter

import pytest

from game_service import rival_calls as calls, rival_service as rivals
from models.game_models import PlayerDB, RivalCallDB, RivalPromoterDB, RivalStandingDB, UserDB
from tests.small_world import TODAY


def _setup(small, style="shark", regard=0, grudges=()):
    small.fed("mine", is_npc=False, momentum=50)
    small.fed("them", momentum=50)
    small.add(RivalPromoterDB(world_id="w", federation_id="them", name="Margo Pike", style=style, catchphrase="Hm.",
                              respects="x", despises="y"))
    small.add(RivalStandingDB(world_id="w", rival_federation_id="them", player_federation_id="mine", regard=regard,
                              grudges=list(grudges)))
    small.wrestler("ace", "mine", popularity=80)
    small.add(UserDB(id="owner", username="owner", email="owner@example.test", password_hash="x"))
    small.add(PlayerDB(user_id="owner", world_id="w", player_type="promoter", federation_id="mine", is_active=True))
    return small


def _feed():
    lines = []
    return lines, lambda text, **kw: lines.append((text, kw))


def _call(small, kind, topic, **kw):
    return small.add(RivalCallDB(world_id="w", rival_federation_id="them", player_federation_id="mine",
                                 game_date=TODAY, answer_by="2026-03-08", kind=kind, topic=topic, line="?",
                                 status="ringing", **kw))


def _standing(small):
    return small.db.query(RivalStandingDB).one()


GRUDGE = {"date": "2026-02-25", "reason": "talked trash about us", "weight": 8}


def test_what_they_ring_about_and_how_often(small, monkeypatch):
    _setup(small, grudges=[GRUDGE])
    lines, feed = _feed()
    kinds = Counter()
    monkeypatch.setattr(calls, "QUIET_DAYS", 0)
    for week in range(200):
        day = calls._after(TODAY, 7 * (week % 3))  # while the grudge is fresh
        small.world.world_config = {"seed": week}
        calls.monday(small.db, small.world, day, feed)
        for row in small.db.query(RivalCallDB):
            kinds[row.kind] += 1
            small.db.delete(row)
        small.db.flush()
    assert 90 < kinds["complaint"] < 150 and kinds["dare"] > 0
    assert lines[0][1] == {"federation_ids": ["mine"]} and "Margo Pike of THEM is on the phone" in lines[0][0]
    assert any("You talked trash about me" in text for text, _ in lines)


def test_one_call_a_fortnight_and_never_the_same_complaint_twice(small):
    _setup(small, grudges=[GRUDGE])
    _, feed = _feed()
    call = _call(small, "complaint", GRUDGE)
    calls.monday(small.db, small.world, "2026-03-09", feed)
    call.status = "answered"
    calls.monday(small.db, small.world, "2026-03-09", feed)  # too soon
    assert small.db.query(RivalCallDB).count() == 1
    for seed in range(40):
        small.world.world_config = {"seed": seed}
        calls.monday(small.db, small.world, "2026-03-23", feed)
    assert all(c.kind != "complaint" for c in small.db.query(RivalCallDB) if c.id != call.id)


@pytest.mark.parametrize("choice,regard,grudges,budget", [
    ("sorry", -16, 0, 500_000), ("pay", -8, 0, 490_000), ("brush_off", -25, 1, 500_000)])
def test_answering_a_complaint(small, choice, regard, grudges, budget):
    _setup(small, regard=-20, grudges=[GRUDGE])
    call = calls.answer(small.db, small.world, "mine", _call(small, "complaint", GRUDGE).id, choice)
    assert call.status == "answered" and _standing(small).regard == regard
    assert len(_standing(small).grudges) == grudges
    from models.game_models import GameFederationDB
    assert small.db.get(GameFederationDB, "mine").budget == budget


def test_letting_a_complaint_ring_is_a_brush_off(small):
    _setup(small)
    call = _call(small, "complaint", GRUDGE)
    _, feed = _feed()
    calls.daily(small.db, small.world, "2026-03-08", feed)
    assert call.status == "ringing"
    calls.daily(small.db, small.world, "2026-03-09", feed)
    assert call.status == "missed" and _standing(small).regard == -5
    with pytest.raises(calls.CallError, match="over"):
        calls.answer(small.db, small.world, "mine", call.id, "sorry")


def test_lending_someone_for_a_night(small):
    from models.game_models import GameFederationDB, GameWrestlerDB
    _setup(small, style="showman")
    topic = {"wrestler_id": "ace", "wrestler": "Ace", "fee": 14_000}
    call = calls.answer(small.db, small.world, "mine", _call(small, "offer", topic).id, "take")
    ace, mine = small.db.get(GameWrestlerDB, "ace"), small.db.get(GameFederationDB, "mine")
    assert (ace.condition, ace.popularity, mine.budget) == (92, 81, 514_000) and "$14,000" in call.outcome
    # Holding out sometimes pays and sometimes loses the deal
    seen = set()
    for seed in range(12):
        small.world.world_config = {"seed": seed}
        before = mine.budget
        calls.answer(small.db, small.world, "mine", _call(small, "offer", topic).id, "more")
        seen.add(mine.budget - before)
    assert seen == {0, 19_600}
    ace.is_injured = True
    with pytest.raises(calls.CallError, match="can't make it"):
        calls.answer(small.db, small.world, "mine", _call(small, "offer", topic).id, "take")


@pytest.mark.parametrize("mine,theirs,money", [(3.5, 3.0, 10_000), (2.0, 3.0, -10_000), (3.0, 3.0, 0)])
def test_a_dare_goes_to_the_better_next_show(small, mine, theirs, money):
    from models.game_models import GameFederationDB
    _setup(small)
    lines, feed = _feed()
    call = calls.answer(small.db, small.world, "mine", _call(small, "dare", {"stake": 10_000}).id, "take")
    small.show("today", "mine", day=TODAY, is_completed=True, overall_rating=5.0)  # already on when the bet was made
    small.show("a", "mine", day="2026-03-06", is_completed=True, overall_rating=mine)
    calls.daily(small.db, small.world, "2026-03-07", feed)
    assert call.status == "running"
    small.show("b", "them", day="2026-03-09", is_completed=True, overall_rating=theirs)
    calls.daily(small.db, small.world, "2026-03-09", feed)
    assert call.status == "answered" and small.db.get(GameFederationDB, "mine").budget == 500_000 + money
    assert len(lines) == 1 and f"{mine:.2f} stars" in lines[0][0]


def test_a_dare_with_no_show_is_off(small):
    _setup(small)
    _, feed = _feed()
    call = calls.answer(small.db, small.world, "mine", _call(small, "dare", {"stake": 10_000}).id, "take")
    calls.daily(small.db, small.world, "2026-04-01", feed)
    assert call.status == "answered" and "bet is off" in call.outcome


def test_only_the_promoter_they_rang_can_answer(small_api):
    small = _setup(small_api.small)
    small.fed("other", is_npc=False)
    small_api.player("rival", fed="other")
    call = _call(small, "dare", {"stake": 10_000})
    small.db.commit()
    url = f"/worlds/w/rivals/calls/{call.id}/answer"
    small_api.as_user("rival").post(url, {"answer": "take"}, 404)
    assert all(c["id"] != call.id for c in small_api.get("/worlds/w/rivals")["calls"])
    small_api.as_user("owner").post(url, {"answer": "sorry"}, 409)
    view = small_api.post(url, {"answer": "pass"})
    assert view["calls"][0]["status"] == "answered" and view["calls"][0]["choices"] == []
    assert rivals._standing(small.db, "them", "mine", create=False) is not None
