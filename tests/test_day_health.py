"""A step of the day that breaks is undone, said out loud, and doesn't hurt the next one."""

import pytest

from game_service import day_health, needs_you_service
from game_service.world_ticker import WorldTicker
from models.game_models import GameFederationDB, GameNarrativeLogDB, PlayerDB, UserDB, WorldStateDB


@pytest.fixture
def ticker(small):
    small.fed("home")
    small.db.commit()
    return WorldTicker(small.db, "w")


def test_a_broken_step_is_undone_and_the_day_goes_on(small, ticker):
    def broken():
        small.db.get(GameFederationDB, "home").budget = -1
        small.db.add(GameNarrativeLogDB(world_id="w", game_date="2026-03-02", tick=0, event_type="x",
                                        description="half done", involved_entities=[], importance=1))
        ticker.events.append("half a line")
        small.db.flush()
        raise RuntimeError("no such table: scoops")

    ticker._safe_tick("Press", broken)
    ticker._safe_tick("Hype", lambda: ticker.events.append("hype ran"))
    small.db.commit()

    assert list(ticker.events) == ["Part of the day didn't run: press. Everything else did.", "hype ran"]
    assert [line["text"] for line in ticker.feed] == list(ticker.events)
    assert small.db.get(GameFederationDB, "home").budget == 500_000
    assert small.db.query(GameNarrativeLogDB).count() == 0
    row = small.db.query(WorldStateDB).filter_by(key=day_health.STATE_KEY).one()
    assert row.value == [{"date": "2026-03-02", "step": "Press", "error": "RuntimeError: no such table: scoops"}]


def test_recent_failures_show_in_what_needs_you_for_a_week(small):
    small.fed("home", is_npc=False)
    small.add(UserDB(id="u", username="u", email="u@example.test", password_hash="x"))
    player = small.add(PlayerDB(id="p", world_id="w", user_id="u", player_type="promoter", federation_id="home"))
    for day in ("2026-02-20", "2026-02-27", "2026-03-01"):
        day_health.record(small.db, "w", "Weekly money", ValueError("x"), day)

    texts = [i["text"] for i in needs_you_service.build(small.db, small.world, player)["items"]]
    assert texts == ["Part of the day didn't run on 2026-03-01: weekly money. It has failed 2 times this week."]


def test_only_the_last_twenty_are_kept(small):
    for i in range(25):
        day_health.record(small.db, "w", f"Step {i}", ValueError("x"), "2026-03-02")
    row = small.db.query(WorldStateDB).filter_by(key=day_health.STATE_KEY).one()
    assert [row.value[0]["step"], len(row.value)] == ["Step 5", 20]
