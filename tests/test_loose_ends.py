"""Loose ends: what the crowd is still waiting for."""

import pytest

from game_service import loose_ends_service as loose
from game_service import storyline_service
from models.game_models import BackstageTalkDB, BriefcaseDB, ChampionshipHistoryDB, PromoDB, ShowSegmentDB


@pytest.fixture
def fed(small):
    fed = small.fed("raw", is_npc=False)
    for wid in ("ace", "bo", "cy", "di"):
        small.wrestler(wid, "raw")
    return fed


def _angle(small, show, kind, by, to, position=1):
    small.add(ShowSegmentDB(show_id=show, position=position, segment_type="angle", is_completed=True,
                            angle={"kind": kind, "wrestler_id": by, "target_wrestler_id": to}))


def _items(small, fed):
    return [(i["kind"], i["text"], i["days"]) for i in loose.build(small.db, small.world, fed)["items"]]


def test_an_attack_waits_until_the_two_meet_again(small, fed):
    small.show("one", "raw", "2026-02-09", is_completed=True)
    _angle(small, "one", "attack", "ace", "bo")
    assert _items(small, fed) == [("unanswered", "Ace attacked Bo at One, and Bo never answered.", 21)]
    small.show("two", "raw", "2026-02-16", is_completed=True)
    small.match("m1", ["bo"], ["cy"], "two")  # Bo works, but not with Ace
    assert len(_items(small, fed)) == 1
    small.match("m2", ["bo"], ["ace"], "two", position=2)
    assert _items(small, fed) == []


def test_a_call_out_counts_but_only_after_a_week_and_only_while_both_are_here(small, fed):
    small.show("one", "raw", "2026-02-24", is_completed=True)
    promo = small.add(PromoDB(world_id="w", wrestler_id="cy", target_wrestler_id="di", content="Come out here!"))
    small.add(ShowSegmentDB(show_id="one", position=1, segment_type="promo", promo_id=promo.id, is_completed=True))
    assert _items(small, fed) == []
    small.world.current_game_date = "2026-03-03"
    assert _items(small, fed) == [("unanswered", "Cy called out Di at One, and Di never answered.", 7)]
    small.world.current_game_date = "2026-06-01"
    assert _items(small, fed) == []   # forgotten


def test_a_quiet_feud_and_the_card_that_would_settle_it(small, fed):
    storyline_service.create_storyline(small.db, "w", "raw", ["cy", "di"], name="Cy vs Di", game_date="2026-01-19")
    small.db.commit()
    (item,) = loose.build(small.db, small.world, fed)["items"]
    assert item["kind"] == "feud" and item["days"] == 42 and item["booked"] is None
    small.show("next", "raw", "2026-03-09")
    small.match("m3", [], ["cy", "di"], "next", is_completed=False)
    (item,) = loose.build(small.db, small.world, fed)["items"]
    assert item["booked"] == "Next on 2026-03-09"


def test_promises_briefcases_and_vacant_belts(small, fed):
    small.add(BackstageTalkDB(world_id="w", federation_id="raw", wrestler_id="ace", talk_date="2026-02-20",
                              approach="promise_title_shot", reply="Good.", outcome="promised",
                              promise_kind="title_shot", promise_deadline="2026-03-20", promise_status="open"))
    small.add(BriefcaseDB(world_id="w", federation_id="raw", holder_id="bo", won_on="2025-10-01",
                          expires_on="2026-10-01"))
    small.title("belt", "raw")
    small.add(ChampionshipHistoryDB(championship_id="belt", wrestler_id="cy", reign_start="2025-12-01",
                                    reign_end="2026-02-01"))
    small.title("new", "raw")   # never had a champion, so nobody is waiting for one back
    assert _items(small, fed) == [
        ("briefcase", "Bo still has the briefcase. It runs out on 2026-10-01.", 152),
        ("vacant", "The Belt has no champion.", 29),
        ("promise", "You promised Ace a title shot by 2026-03-20.", 10),
    ]


def test_only_this_promotion_reads_it(small_api):
    small = small_api.small
    small.fed("raw", is_npc=False)
    small.fed("nxt", is_npc=False)
    small_api.player("me", fed="raw")
    small_api.player("rival", fed="nxt")
    small.db.commit()
    assert small_api.as_user("me").get("/federations/raw/loose-ends")["items"] == []
    small_api.as_user("rival").get("/federations/raw/loose-ends", 404)
