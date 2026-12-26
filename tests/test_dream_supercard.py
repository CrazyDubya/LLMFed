"""Dream supercard: a whole card from any of your worlds, with nothing changed anywhere."""

import pytest

from game_service import dream_match_service as dreams, snapshot_service
from models.game_models import GameWrestlerDB, MatchDB, ShowDB


@pytest.fixture
def desk(small_api):
    s = small_api.small
    s.fed("ours", is_npc=False)
    for i in range(8):
        s.wrestler(f"w{i}", "ours", popularity=30 + i * 10 if i < 7 else 95)
    small_api.player("boss", fed="ours")
    s.db.commit()
    return small_api.as_user("boss")


def pick(*ids, kind="singles", source="world:w"):
    return {"match_type": kind, "entrants": [{"source": source, "wrestler_id": i} for i in ids]}


def test_a_card_gets_a_rating_a_crowd_and_every_result(desk):
    before = [(w.id, w.popularity, w.condition, w.morale) for w in desk.small.db.query(GameWrestlerDB).order_by(GameWrestlerDB.id)]
    got = desk.post("/worlds/w/dream-supercards", {"matches": [pick("w0", "w1"), pick("w2", "w3"), pick("w6", "w7")]})
    ratings = [m["match_rating"] for m in got["matches"]]
    assert len(ratings) == 3 and all("won by" in m["result"] or m["result"] == "No winner." for m in got["matches"])
    assert got["rating"] == round(max(0, min(5, sum(ratings) / 3 + got["flow"])), 1)
    small = desk.post("/worlds/w/dream-supercards", {"matches": [pick("w6", "w7"), pick("w2", "w3"), pick("w0", "w1")]})
    assert 4_000 < small["crowd"] < got["crowd"] <= dreams.STADIUM
    db = desk.small.db
    db.expire_all()
    assert [(w.id, w.popularity, w.condition, w.morale) for w in db.query(GameWrestlerDB).order_by(GameWrestlerDB.id)] == before
    assert db.query(MatchDB).count() == 0 and db.query(ShowDB).count() == 0


def test_the_same_star_from_a_checkpoint_can_work_too(desk):
    snap = snapshot_service.save_snapshot(desk.small.db, "w", name="then")
    desk.small.db.commit()
    got = desk.post("/worlds/w/dream-supercards", {"matches": [
        pick("w0", "w1"), pick("w2", "w3"),
        {"match_type": "singles", "entrants": [{"source": "world:w", "wrestler_id": "w7"},
                                               {"source": f"snapshot:{snap.id}", "wrestler_id": "w7"}]}]})
    assert got["matches"][2]["entrants"][1]["popularity"] == 95


def test_what_a_card_refuses(desk):
    two = [pick("w0", "w1"), pick("w2", "w3")]
    assert "3 to 8" in desk.post("/worlds/w/dream-supercards", {"matches": two}, 400)["message"]
    assert "twice" in desk.post("/worlds/w/dream-supercards", {"matches": [*two, pick("w0", "w4")]}, 400)["message"]
    desk.as_user("stranger").post("/worlds/w/dream-supercards", {"matches": two}, 404)
