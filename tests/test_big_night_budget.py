"""Part of the day's AI budget is kept for the shows that matter most."""

import pytest

from game_service import llm_policy
from models.game_models import PPVEventDB


@pytest.fixture
def world(small, monkeypatch):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    small.fed("mine", is_npc=False)
    small.fed("ai")
    llm_policy.set_settings(small.world, {"mode": "key_moments", "daily_budget_usd": 1.0})
    return small


def _ppv(small, fed, day, show=None):
    return small.add(PPVEventDB(world_id="w", federation_id=fed, name=f"{fed} night", scheduled_date=day,
                                show_id=show))


class Bill:
    price_known = True
    cost_usd = 0.75


def test_ordinary_days_stop_short_and_the_big_night_spends_the_rest(world):
    _ppv(world, "mine", "2026-03-08", "ppv")
    ppv = world.show("ppv", "mine", "2026-03-08", show_type="ppv", is_completed=False, is_canceled=False)
    tv = world.show("tv", "mine", "2026-03-03", is_completed=False, is_canceled=False)
    with llm_policy.world_scope(world.db, world.world):
        assert llm_policy.allowed("commentary")
        llm_policy._record_usage(Bill)
        assert not llm_policy.allowed("commentary")  # 75 cents spent, 30 held
        with llm_policy.show_time(world.db, world.world, tv):
            assert not llm_policy.allowed("commentary")
        with llm_policy.show_time(world.db, world.world, ppv):
            assert llm_policy.allowed("commentary")
        assert not llm_policy.allowed("commentary")
    today = llm_policy.usage_report(world.db, world.world)["today"]
    assert today["held_usd"] == 0.3 and today["big_night"] == {"name": "mine night", "date": "2026-03-08"}
    assert not today["budget_reached"]


def test_a_call_refused_over_held_money_doesnt_end_the_day(world):
    from llm_abstraction.provider import BudgetExceededError
    _ppv(world, "mine", "2026-03-08")
    with llm_policy.world_scope(world.db, world.world):
        with pytest.raises(BudgetExceededError):
            llm_policy._guard_spend(0.8)
        llm_policy._guard_spend(0.6)
    today = llm_policy.usage_report(world.db, world.world)["today"]
    assert today["refused_calls"] == 0 and not today["budget_reached"]


@pytest.mark.parametrize("which,fed,day,held", [
    ("yours", "mine", "2026-03-09", 0.3),
    ("yours", "mine", "2026-03-10", 0.0),   # more than a week off
    ("yours", "ai", "2026-03-05", 0.0),
    ("all", "ai", "2026-03-05", 0.3),
    ("none", "mine", "2026-03-05", 0.0),
])
def test_what_is_saved_for(world, which, fed, day, held):
    _ppv(world, fed, day)
    llm_policy.set_settings(world.world, {**llm_policy.get_settings(world.world), "big_nights": which})
    assert llm_policy.usage_report(world.db, world.world)["today"]["held_usd"] == held


def test_money_is_released_once_the_show_has_run(world):
    _ppv(world, "mine", "2026-03-02", "ppv")
    world.show("ppv", "mine", "2026-03-02", show_type="ppv", is_completed=True)
    with llm_policy.world_scope(world.db, world.world):
        llm_policy._record_usage(Bill)
        assert llm_policy.allowed("commentary")


def test_the_share_is_kept_in_bounds():
    assert llm_policy.normalize_settings({"big_night_share": 5})["big_night_share"] == 0.8
    assert llm_policy.normalize_settings({"big_night_share": "lots", "big_nights": "tuesdays"}) == \
        llm_policy.default_settings()


def test_the_host_sets_it(small_api):
    small_api.small.fed("mine", is_npc=False)
    small_api.player("boss", fed="mine")
    small_api.small.db.commit()
    small_api.as_user("boss").put("/worlds/w/llm-settings", {"big_nights": "all", "big_night_share": 0.5})
    saved = small_api.get("/worlds/w/llm-settings")["settings"]
    assert saved["big_nights"] == "all" and saved["big_night_share"] == 0.5
    small_api.put("/worlds/w/llm-settings", {"big_night_share": 0.95}, 422)
