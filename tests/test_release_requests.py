"""A release request in the news is a real request in the Locker Room."""

import pytest

from game_service import career_asks, world_ticker
from game_service.world_ticker import WorldTicker
from models.game_models import ContractDB, WrestlerIntentDB

MONDAY = "2026-03-02"


@pytest.fixture
def ticker(small, monkeypatch):
    monkeypatch.setattr(world_ticker.random, "random", lambda: 0.0)
    small.fed("home")
    small.wrestler("sad", fed="home", morale=5, last_booked_date="2026-03-01", win_streak=-3)
    small.wrestler("free", morale=5)
    return WorldTicker(small.db, "w")


def test_rock_bottom_files_a_request_and_the_news_says_so(small, ticker):
    ticker._process_morale(MONDAY)

    ask = small.db.query(WrestlerIntentDB).one()
    assert (ask.wrestler_id, ask.intent_type, ask.status, ask.federation_id) == (
        "sad", "release_request", "pending", "home")
    assert ask.payload["cost"] == career_asks.COSTS["release_request"]
    assert list(ticker.events) == ["Sad requests release!"]


def test_no_second_request_and_no_second_headline(small, ticker):
    ticker._process_morale(MONDAY)
    ticker._process_morale("2026-03-09")
    assert small.db.query(WrestlerIntentDB).count() == 1
    assert len(ticker.events) == 1


def test_a_deal_that_is_nearly_up_just_runs_out(small, ticker):
    small.db.get(ContractDB, "c-sad").end_date = "2026-04-01"
    small.db.flush()
    ticker._process_morale(MONDAY)
    assert small.db.query(WrestlerIntentDB).count() == 0 and list(ticker.events) == []
