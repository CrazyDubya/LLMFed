"""The men and the women each have a briefcase of their own."""

import pytest

from game_service import briefcase_service as cases, show_service
from models.game_models import BriefcaseDB, GameWrestlerDB, WorldDB
from tests.small_world import TODAY


@pytest.fixture
def two(small):
    small.fed("mine")
    small.show("raw", "mine")
    for wid in ("m1", "m2", "m3", "m4"):
        small.wrestler(wid, "mine")
    for wid in ("w1", "w2", "w3", "w4"):
        small.wrestler(wid, "mine", gender="female")
    small.db.flush()
    return small


def _case(small, cid, holder, division=None):
    case = BriefcaseDB(id=cid, world_id="w", federation_id="mine", holder_id=holder, won_on="2026-01-05",
                       expires_on="2027-01-05", status="held", division=division)
    small.db.add(case)
    small.db.flush()
    return case


def _people(small, *ids):
    return [small.db.get(GameWrestlerDB, i) for i in ids]


def test_each_division_books_its_own(two):
    db = two.db
    show_service.book_match(db, "raw", "w", ["m1", "m2", "m3"], "ladder", stipulation="Briefcase")
    show_service.book_match(db, "raw", "w", ["w1", "w2", "w3"], "ladder", stipulation="Briefcase")
    with pytest.raises(ValueError, match="men's briefcase is already booked"):
        show_service.book_match(db, "raw", "w", ["m4", "m1", "m2"], "ladder", stipulation="Briefcase")


def test_one_out_in_a_division_leaves_the_other_free(two):
    _case(two, "old", "m1")  # won before cases had a division: goes by its holder
    view = cases.for_federation(two.db, "mine", TODAY)
    assert [(c["id"], c["division"]) for c in view["briefcases"]] == [("old", "men")]
    assert [(d["division"], d["can_contest"]) for d in view["divisions"]] == [("men", False), ("women", True)]


def test_a_mixed_ladder_counts_for_both(two):
    assert cases.division_for(_people(two, "m1", "w1")) == "open"
    _case(two, "mixed", "m1", "open")
    assert all(cases.can_contest(two.db, "mine", TODAY, d) for d in ("men", "women"))


def test_an_ai_promotion_takes_the_divisions_in_turn(two):
    db = two.db
    fed = two.fed("ai", is_npc=True)
    show = two.show("night", "ai", show_type="ppv")
    db.flush()
    people = _people(two, "m1", "m2", "m3", "m4", "w1", "w2", "w3", "w4")
    assert {w.id[0] for w in cases.npc_ladder(db, show, fed, people)} == {"m"}
    for holder, left in (("m1", {"w"}), ("w1", set())):
        db.add(BriefcaseDB(world_id="w", federation_id="ai", holder_id=holder, won_on="2026-01-05",
                           expires_on="2027-01-05", status="held"))
        db.flush()
        assert {w.id[0] for w in cases.npc_ladder(db, show, fed, people)} == left


def test_with_two_out_you_say_which_to_cash_in(small_api):
    small = small_api.small
    small.fed("mine", is_npc=False)
    small_api.player("owner", fed="mine")
    small.show("raw", "mine")
    for wid in ("m1", "m2", "m3"):
        small.wrestler(wid, "mine")
    for wid in ("w1", "w2", "w3"):
        small.wrestler(wid, "mine", gender="female")
    small_api.as_user("owner")
    small.title("top", "mine", holder="m1", division="men", prestige=80)
    small.title("top-w", "mine", holder="w1", division="women", prestige=70)
    small.db.flush()
    show_service.book_match(small.db, "raw", "w", ["m1", "m3"], "singles")
    show_service.book_match(small.db, "raw", "w", ["w1", "w3"], "singles")
    _case(small, "m-case", "m2", "men")
    _case(small, "w-case", "w2", "women")
    assert small.db.get(WorldDB, "w")
    small.db.commit()
    url = "/federations/mine/briefcase"
    view = small_api.get(url)
    assert {c["id"]: c["championship_id"] for c in view["briefcases"]} == {"m-case": "top", "w-case": "top-w"}
    assert all([s["show_id"] for s in c["cash_in_shows"]] == ["raw"] for c in view["briefcases"])
    assert "say which one" in str(small_api.post(url + "/cash-in", {"show_id": "raw"}, 409))
    assert "doesn't hold that" in str(small_api.post(url + "/cash-in", {"show_id": "raw", "briefcase_id": "x"}, 409))
    done = small_api.post(url + "/cash-in", {"show_id": "raw", "briefcase_id": "w-case"})
    assert {c["id"]: c["status"] for c in done["briefcases"]} == {"m-case": "held", "w-case": "pending"}
