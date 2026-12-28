"""The Monday meeting: the week's agenda in order."""

import pytest

from game_service import meeting_service
from models.game_models import BackstageIncidentDB, FinanceWeekDB


@pytest.fixture
def raw(small_api):
    small = small_api.small
    small.fed("raw", is_npc=False, budget=120_000)
    small.fed("nxt")
    small.wrestler("ace", "raw", ends="2026-03-20")
    small.wrestler("bo", "raw", is_injured=True)
    small.wrestler("cy", "raw", morale=10)
    small.wrestler("di", "raw", condition=20)
    small_api.player("me", fed="raw")
    return small


def _steps(api):
    return {s["key"]: [i["text"] for i in s["items"]] for s in api.as_user("me").get("/worlds/w/meeting")["steps"]}


def test_the_agenda_covers_decisions_cards_roster_stories_and_money(small_api, raw):
    raw.show("mon", "raw", "2026-03-02")
    raw.show("fri", "raw", "2026-03-06")
    raw.show("later", "raw", "2026-03-09")
    raw.show("theirs", "nxt", "2026-03-04")
    raw.match("m", [], ["ace", "di"], "fri", is_completed=False)
    raw.show("old", "raw", "2026-02-09", is_completed=True)
    from models.game_models import ShowSegmentDB
    raw.add(ShowSegmentDB(show_id="old", position=1, segment_type="angle", is_completed=True,
                          angle={"kind": "attack", "wrestler_id": "ace", "target_wrestler_id": "cy"}))
    raw.add(BackstageIncidentDB(world_id="w", federation_id="raw", kind="prank", wrestler_id="bo",
                                occurred_on="2026-03-01", summary="x", status="open"))
    raw.add(FinanceWeekDB(world_id="w", federation_id="raw", week_ending="2026-03-01", budget_after=120_000,
                          lines={"tv": 9000, "salaries": -10500}))
    raw.db.commit()
    steps = _steps(small_api)
    assert list(steps) == ["decisions", "cards", "roster", "stories", "money"]
    assert steps["decisions"] == ["Bo was in a prank on 2026-03-01. It waits for your response."]
    assert steps["cards"] == ["Mon on 2026-03-02: nothing booked yet.", "Fri on 2026-03-06: 1 segment booked."]
    assert steps["roster"] == ["Bo is injured.", "Di is worn down or overworked, so rest them.",
                               "Cy is unhappy. A talk may help.", "Ace has a contract ending in the next 45 days."]
    assert steps["stories"] == ["Ace attacked Cy at Old, and Cy never answered."]
    assert steps["money"][0] == "Last week you lost $1,500. The budget is $120,000."


def test_names_are_kept_short():
    assert meeting_service._named(["A"]) == "A"
    assert meeting_service._named(["A", "B"]) == "A and B"
    assert meeting_service._named(["A", "B", "C", "D"]) == "A, B, C and 1 other"
    assert meeting_service._named(["A", "B", "C", "D", "E"]) == "A, B, C and 2 others"


def test_only_promoters_hold_it(small_api, raw):
    small_api.player("star", wrestler="ace")
    raw.db.commit()
    small_api.as_user("star").get("/worlds/w/meeting", 409)
    small_api.as_user("stranger").get("/worlds/w/meeting", 404)
