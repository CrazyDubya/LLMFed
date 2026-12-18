"""Per-world LLM switch and spend ledger (game_service.llm_policy)."""

from sqlalchemy.ext.asyncio import create_async_engine
import random

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from game_service import llm_policy
from game_service.world_service import create_world
from game_service.world_ticker import WorldTicker
from models.core_models import WorldStateDB
from models.game_models import Base


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(bind=engine, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


@pytest.fixture
async def world(db):
    random.seed(7)
    created = await create_world(db, "Policy World")
    await db.commit()
    return created


# -- settings -----------------------------------------------------------------

def test_defaults_are_off_with_one_dollar_budget(world):
    assert llm_policy.get_settings(world) == {
        "mode": "off", "daily_budget_usd": 1.0, "overrides": {},
    }
    assert llm_policy.DEFAULT_DAILY_BUDGET_USD == 1.0


def test_explicit_none_removes_the_cap():
    assert llm_policy.normalize_settings({"daily_budget_usd": None})["daily_budget_usd"] is None
    assert llm_policy.normalize_settings({"mode": "full"})["daily_budget_usd"] == 1.0


def test_normalize_drops_bad_values():
    settings = llm_policy.normalize_settings({
        "mode": "everything", "daily_budget_usd": -3, "overrides": {"promo": 1, "bogus": True},
    })
    assert settings == {"mode": "off", "daily_budget_usd": 1.0, "overrides": {"promo": True}}
    assert llm_policy.normalize_settings({"daily_budget_usd": "lots"})["daily_budget_usd"] == 1.0
    assert llm_policy.normalize_settings({"daily_budget_usd": "2.5"})["daily_budget_usd"] == 2.5
    assert llm_policy.normalize_settings("junk") == llm_policy.default_settings()


@pytest.mark.parametrize("mode,feature,expected", [
    ("off", "promo", False),
    ("key_moments", "promo", True),
    ("key_moments", "match_narrative", True),
    ("key_moments", "social", False),
    ("key_moments", "character_agency", False),
    ("full", "social", True),
    ("full", "memory", True),
])
def test_feature_enabled_by_mode(mode, feature, expected):
    assert llm_policy.feature_enabled({"mode": mode, "overrides": {}}, feature) is expected


def test_overrides_win_but_off_is_off():
    assert llm_policy.feature_enabled({"mode": "key_moments", "overrides": {"social": True}}, "social")
    assert not llm_policy.feature_enabled({"mode": "full", "overrides": {"promo": False}}, "promo")
    assert not llm_policy.feature_enabled({"mode": "off", "overrides": {"promo": True}}, "promo")


async def test_set_settings_reassigns_world_config(db, world):
    world.world_config = {"difficulty": "hard"}
    await db.commit()
    llm_policy.set_settings(world, {"mode": "full", "daily_budget_usd": 1})
    await db.commit()
    db.expire_all()
    await db.refresh(world)
    assert world.world_config["difficulty"] == "hard"
    assert world.world_config["llm"]["mode"] == "full"
    assert world.world_config["llm"]["daily_budget_usd"] == 1.0


# -- allowed() ------------------------------------------------------------------

async def test_env_is_the_ceiling(db, world, monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    llm_policy.set_settings(world, {"mode": "full"})
    assert not llm_policy.allowed("promo")
    async with llm_policy.world_scope(db, world):
        assert not llm_policy.allowed("promo")


def test_outside_a_world_only_env_applies(monkeypatch):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    assert llm_policy.allowed("social")
    monkeypatch.setenv("LLMFED_USE_LLM", "0")
    assert not llm_policy.allowed("social")


async def test_inside_a_world_its_mode_applies(db, world, monkeypatch):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    async with llm_policy.world_scope(db, world):
        assert llm_policy.current_world_id() == world.id
        assert not llm_policy.allowed("promo")
    llm_policy.set_settings(world, {"mode": "key_moments"})
    async with llm_policy.world_scope(db, world):
        assert llm_policy.allowed("promo")
        assert not llm_policy.allowed("social")
    assert llm_policy.current_world_id() is None


# -- ticking a world ------------------------------------------------------------

async def _ledger(db, world_id):
    row = (await db.scalars(select(WorldStateDB).filter_by(world_id=world_id, key=llm_policy.USAGE_KEY))).first()
    return row.value if row else None


async def test_world_left_off_never_calls_the_llm(db, world, monkeypatch, fake_llm):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    await WorldTicker(db, world.id).tick(7)
    assert fake_llm.calls == []
    assert await _ledger(db, world.id) is None


async def test_tick_records_spend_per_feature(db, world, monkeypatch, fake_llm):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    fake_llm.cost_per_call = 0.01
    llm_policy.set_settings(world, {"mode": "full"})
    await db.commit()
    await WorldTicker(db, world.id).tick(7)
    assert fake_llm.calls, "a full-mode week should make at least one LLM call"
    report = await llm_policy.usage_report(db, world)
    today = report["today"]
    assert today["calls"] == len(fake_llm.calls)
    assert today["cost_usd"] == pytest.approx(0.01 * len(fake_llm.calls))
    assert sum(f["calls"] for f in today["by_feature"].values()) == today["calls"]
    assert set(today["by_feature"]) <= set(llm_policy.FEATURES)
    assert report["history"][0]["date"] == today["date"]


async def test_key_moments_skips_high_volume_features(db, world, monkeypatch, fake_llm):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    llm_policy.set_settings(world, {"mode": "key_moments"})
    await db.commit()
    await WorldTicker(db, world.id).tick(7)
    by_feature = (await llm_policy.usage_report(db, world))["today"]["by_feature"]
    assert not set(by_feature) & llm_policy.FULL_ONLY_FEATURES


async def test_daily_budget_stops_calls(db, world, monkeypatch, fake_llm):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    fake_llm.cost_per_call = 0.01
    llm_policy.set_settings(world, {"mode": "full", "daily_budget_usd": 0.03})
    await db.commit()
    await WorldTicker(db, world.id).tick(7)
    today = (await llm_policy.usage_report(db, world))["today"]
    # The check runs before each call, so spend can pass the cap by at most one call.
    assert 3 <= len(fake_llm.calls) <= 4
    assert today["budget_reached"] is True
    assert today["remaining_usd"] == 0.0

    before = len(fake_llm.calls)
    await WorldTicker(db, world.id).tick(3)
    assert len(fake_llm.calls) == before, "a world over its budget uses templates for the rest of the day"


async def test_budget_is_per_world(db, world, monkeypatch, fake_llm):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    fake_llm.cost_per_call = 0.01
    other = await create_world(db, "Other World")
    llm_policy.set_settings(world, {"mode": "full", "daily_budget_usd": 0.0})
    llm_policy.set_settings(other, {"mode": "full"})
    await db.commit()
    await WorldTicker(db, world.id).tick(3)
    assert fake_llm.calls == []
    await WorldTicker(db, other.id).tick(3)
    assert fake_llm.calls
    assert await _ledger(db, world.id) is None
    assert await _ledger(db, other.id)


async def test_ledger_keeps_a_bounded_history(db, world):
    old = {f"2026-01-{d:02d}": {"calls": 1, "cost_usd": 0.1, "by_feature": {}} for d in range(1, 32)}
    db.add(WorldStateDB(world_id=world.id, key=llm_policy.USAGE_KEY, value=old))
    await db.commit()
    scope = llm_policy._Scope(world_id=world.id, settings={}, date="2026-12-05", spent_before=0.0)
    scope.pending = {"calls": 1, "cost_usd": 0.2, "by_feature": {"promo": {"calls": 1, "cost_usd": 0.2}}}
    await llm_policy._flush(db, scope)
    ledger = await _ledger(db, world.id)
    assert len(ledger) == llm_policy.USAGE_HISTORY_DAYS
    assert ledger["2026-12-05"]["by_feature"]["promo"]["calls"] == 1
    assert "2026-01-01" not in ledger


async def test_report_says_templates_when_server_is_off(db, world, monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    llm_policy.set_settings(world, {"mode": "full"})
    report = await llm_policy.usage_report(db, world)
    assert report["server_enabled"] is False
    assert report["provider"] == {"available": False, "reason": "disabled_on_server"}
    assert report["using_templates"] is True


async def test_report_with_a_working_provider(db, world, monkeypatch, fake_llm):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    llm_policy.set_settings(world, {"mode": "key_moments"})
    report = await llm_policy.usage_report(db, world)
    assert report["provider"] == {"available": True, "provider": "FakeProvider"}
    assert report["using_templates"] is False


async def test_unpriced_model_calls_are_counted_and_reported(db, world, monkeypatch, fake_llm):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    fake_llm.cost_per_call = 0.01
    fake_llm.price_known = False
    fake_llm.model = "mystery-model-9"
    llm_policy.set_settings(world, {"mode": "full"})
    await db.commit()
    await WorldTicker(db, world.id).tick(3)
    assert fake_llm.calls
    today = (await llm_policy.usage_report(db, world))["today"]
    assert today["unpriced_calls"] == len(fake_llm.calls)
    assert today["unpriced_models"] == ["mystery-model-9"]


async def test_report_names_the_price_table_date(db, world):
    from llm_abstraction.pricing import PRICES_CHECKED

    report = await llm_policy.usage_report(db, world)
    assert report["prices_checked"] == PRICES_CHECKED
    assert report["today"]["unpriced_calls"] == 0
