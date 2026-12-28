"""Promos said out loud: pace and pauses move the judge's score a little."""

import pytest

from game_service import promo_delivery as delivery
from models.game_models import PromoBattleDB

WORDS = "Bo you walked into my ring and you smiled and I want you to remember that smile because " * 4  # 72 words


@pytest.mark.parametrize("words, seconds, pauses, worth", [
    (120, 60, 3, 0.3), (120, 60, 0, 0.15), (120, 35, 3, 0.15), (120, 20, 0, -0.15), (120, 200, 30, -0.3), (5, 3, 0, 0.0)])
def test_pace_and_pauses(words, seconds, pauses, worth):
    got, said = delivery.verdict(words, seconds, pauses)
    assert got == worth and abs(got) <= delivery.MOST and said.endswith(".")


@pytest.fixture
def ring(small_api):
    s = small_api.small
    s.fed("red", is_npc=False)
    s.fed("blue")
    s.wrestler("ana", "red")
    s.wrestler("bo", "blue")
    small_api.player("r", fed="red")
    s.db.commit()
    return small_api.as_user("r")


def say(api, **kw):
    body = {"challenger_wrestler_id": "ana", "opponent_wrestler_id": "bo", "content": WORDS, **kw}
    return api.post("/worlds/w/promo-battles", body, 201)["challenger_promo"]


def test_a_spoken_promo_is_judged_on_both(ring):
    written = say(ring)
    db = ring.small.db
    db.query(PromoBattleDB).delete()
    db.commit()
    spoken = say(ring, spoken={"seconds": 32, "pauses": 3})
    assert spoken["judge_score"] == pytest.approx(min(5.0, written["judge_score"] + 0.3), abs=0.01)
    assert "pauses were in the right places" in spoken["judge_reason"] and "pauses" not in written["judge_reason"]


def test_an_answer_can_be_spoken_and_nonsense_is_refused(ring):
    ring.post("/worlds/w/promo-battles", {"challenger_wrestler_id": "ana", "opponent_wrestler_id": "bo", "content": WORDS,
                                           "spoken": {"seconds": -1, "pauses": 0}}, 422)
    ring.small.fed("green", is_npc=False)
    ring.small.wrestler("cy", "green")
    ring.player("g", fed="green")
    ring.small.db.commit()
    battle = ring.post("/worlds/w/promo-battles", {"challenger_wrestler_id": "ana", "opponent_wrestler_id": "cy", "content": WORDS}, 201)
    done = ring.as_user("g").post(f"/worlds/w/promo-battles/{battle['id']}/answer", {"content": WORDS, "spoken": {"seconds": 32, "pauses": 3}})
    assert done["status"] == "judged" and "right places" in done["response_promo"]["judge_reason"]
