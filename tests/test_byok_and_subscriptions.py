"""Tests for BYOK encryption, managed subscription tiers, world-scoped provider
resolution, live connection checks, and /llm-provider + /llm-test routes.
"""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import llm_policy
from llm_abstraction.provider import (
    AnthropicProvider,
    GeminiProvider,
    LLMAbstraction,
    OpenAIProvider,
    get_llm,
    reset_llm,
)
from llm_abstraction.secrets import decrypt_secret, encrypt_secret, mask_api_key, redact_secrets
from llm_abstraction.subscriptions import list_subscription_tiers, resolve_tier
from models.core_models import WorldLLMProviderDB
from models.db_models import Base
from models.game_models import GameWrestlerDB, PlayerDB, UserDB, WorldDB


def test_secrets_encrypt_mask_and_redact(monkeypatch):
    monkeypatch.setenv("LLMFED_BYOK_MASTER_KEY", "test-master-secret-key-for-unit-tests")
    raw = "sk-ant-api03-secretvalue12345678908f2a"
    cipher = encrypt_secret(raw)
    assert raw not in cipher
    assert decrypt_secret(cipher) == raw
    assert mask_api_key(raw) == "sk-ant-••••••8f2a"

    err = f"401 Unauthorized for Bearer {raw} and key={raw}"
    redacted = redact_secrets(err, (raw,))
    assert raw not in redacted
    assert "[REDACTED]" in redacted


def test_fallback_providers_include_anthropic_and_gemini():
    llm = LLMAbstraction(provider="auto")
    assert "anthropic" in llm.fallback_providers
    assert "gemini" in llm.fallback_providers
    assert llm.fallback_providers == ["ollama", "openai", "anthropic", "gemini"]


def test_live_validate_config_cloud_providers():
    ok_resp = Mock(status_code=200)
    bad_resp = Mock(status_code=401)

    with patch("httpx.get", return_value=ok_resp) as mock_get:
        assert OpenAIProvider("gpt-4o", api_key="sk-test12345678901234").validate_config(live=True) is True
        assert AnthropicProvider("claude-sonnet-4-6", api_key="sk-ant-test1234567890").validate_config(live=True) is True
        assert GeminiProvider("gemini-2.5-flash", api_key="AIzaSyTest12345678901234").validate_config(live=True) is True
        assert mock_get.call_count == 3

    with patch("httpx.get", return_value=bad_resp):
        assert AnthropicProvider("claude-sonnet-4-6", api_key="sk-ant-bad1234567890").validate_config(live=True) is False
        assert GeminiProvider("gemini-2.5-flash", api_key="AIzaSyBad12345678901234").validate_config(live=True) is False


def test_concurrent_two_worlds_isolated_byok_providers(tmp_path, monkeypatch):
    """Two worlds on the same server run different providers, models, and encrypted BYOK keys
    concurrently without cross-world leaks."""
    monkeypatch.setenv("LLMFED_BYOK_MASTER_KEY", "multi-world-test-master-key")
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    reset_llm()

    engine = create_engine(f"sqlite:///{tmp_path / 'two_worlds.db'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)

    with sessions.begin() as db:
        w1 = WorldDB(id="world-a", name="World A", world_config={"llm": {"mode": "key_moments"}})
        w2 = WorldDB(id="world-b", name="World B", world_config={"llm": {"mode": "key_moments"}})
        db.add_all([
            w1,
            w2,
            WorldLLMProviderDB(
                world_id="world-a",
                access_mode="byok",
                provider="anthropic",
                model="claude-sonnet-4-6",
                encrypted_api_key=encrypt_secret("sk-ant-world-a-secret-1111"),
                key_hint="sk-ant-••••••1111",
            ),
            WorldLLMProviderDB(
                world_id="world-b",
                access_mode="byok",
                provider="gemini",
                model="gemini-2.5-pro",
                encrypted_api_key=encrypt_secret("AIzaWorldBSecretKey22222222"),
                key_hint="AIza••••••2222",
            ),
        ])

    def inspect_world(world_id: str):
        with sessions() as db:
            world = db.get(WorldDB, world_id)
            with llm_policy.world_scope(db, world):
                allowed = llm_policy.allowed("promo")
                client = get_llm()
                prov = client.provider
                return allowed, type(prov).__name__, prov.model, getattr(prov, "api_key", None)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(inspect_world, "world-a")
        f2 = pool.submit(inspect_world, "world-b")
        res_a = f1.result()
        res_b = f2.result()

    assert res_a == (True, "AnthropicProvider", "claude-sonnet-4-6", "sk-ant-world-a-secret-1111")
    assert res_b == (True, "GeminiProvider", "gemini-2.5-pro", "AIzaWorldBSecretKey22222222")
    engine.dispose()
    reset_llm()


def test_managed_subscription_tiers_prescriptive_labels(monkeypatch):
    monkeypatch.setenv("LLMFED_MANAGED_SUBSCRIPTIONS_ENABLED", "true")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-server-managed-key")
    monkeypatch.setenv("LLMFED_TIER_PRO_PROVIDER", "anthropic")
    monkeypatch.setenv("LLMFED_TIER_PRO_MODEL", "claude-sonnet-4-6")

    tiers = list_subscription_tiers()
    ids = [t["id"] for t in tiers]
    assert ids == ["starter", "pro", "studio"]
    pro = resolve_tier("pro")
    assert pro is not None
    assert pro["label"] == "Pro — Creative Director"
    assert pro["provider"] == "anthropic"
    assert pro["model"] == "claude-sonnet-4-6"
    assert pro["available"] is True


@pytest_asyncio.fixture
async def provider_client(tmp_path, monkeypatch):
    monkeypatch.setenv("LLMFED_BYOK_MASTER_KEY", "http-test-master-key")
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    reset_llm()

    db_path = tmp_path / "byok_http.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    auth_sessions = async_sessionmaker(bind=auth_engine)
    Base.metadata.create_all(engine)

    with sessions.begin() as db:
        host = UserDB(username="host", email="host@example.test", password_hash="unused")
        guest = UserDB(username="guest", email="guest@example.test", password_hash="unused")
        outsider = UserDB(username="outsider", email="outsider@example.test", password_hash="unused")
        db.add_all([host, guest, outsider])
        db.flush()
        world = WorldDB(
            id="byok-world",
            name="BYOK World",
            is_multiplayer=True,
            max_players=4,
            host_user_id=host.id,
        )
        db.add(world)
        db.flush()
        w1 = GameWrestlerDB(id="w-1", world_id=world.id, name="Host Star")
        w2 = GameWrestlerDB(id="w-2", world_id=world.id, name="Guest Star")
        db.add_all([
            w1,
            w2,
            PlayerDB(user_id=host.id, world_id=world.id, player_type="wrestler", wrestler_id=w1.id),
            PlayerDB(user_id=guest.id, world_id=world.id, player_type="wrestler", wrestler_id=w2.id),
        ])
        host_token = create_access_token({"sub": host.id})
        guest_token = create_access_token({"sub": guest.id})
        outsider_token = create_access_token({"sub": outsider.id})

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    client.host = {"Authorization": f"Bearer {host_token}"}
    client.guest = {"Authorization": f"Bearer {guest_token}"}
    client.outsider = {"Authorization": f"Bearer {outsider_token}"}
    try:
        yield client
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()
        reset_llm()


def test_byok_put_get_masked_and_live_test_route(provider_client, monkeypatch):
    raw_key = "sk-ant-api03-supersecretkeyvalue99998f2a"

    # Host saves BYOK Anthropic key
    resp = provider_client.put(
        "/game/worlds/byok-world/llm-provider",
        headers=provider_client.host,
        json={
            "access_mode": "byok",
            "provider": "anthropic",
            "model": "claude-sonnet-4-6",
            "api_key": raw_key,
        },
    )
    assert resp.status_code == 200, resp.text
    cfg = resp.json()["provider_config"]
    assert cfg["access_mode"] == "byok"
    assert cfg["provider"] == "anthropic"
    assert cfg["model"] == "claude-sonnet-4-6"
    assert cfg["has_api_key"] is True
    assert cfg["key_hint"] == "sk-ant-••••••8f2a"
    assert raw_key not in resp.text

    # GET /llm-settings never returns raw key
    settings_resp = provider_client.get(
        "/game/worlds/byok-world/llm-settings",
        headers=provider_client.host,
    )
    assert settings_resp.status_code == 200
    assert raw_key not in settings_resp.text
    assert settings_resp.json()["provider_config"]["key_hint"] == "sk-ant-••••••8f2a"
    assert len(settings_resp.json()["subscription_tiers"]) == 3

    # POST /llm-test runs live connection check and records latency
    with patch("httpx.get", return_value=Mock(status_code=200)):
        test_resp = provider_client.post(
            "/game/worlds/byok-world/llm-test",
            headers=provider_client.host,
            json={},
        )
    assert test_resp.status_code == 200, test_resp.text
    body = test_resp.json()
    assert body["ok"] is True
    assert body["provider"] == "anthropic"
    assert raw_key not in test_resp.text

    # Non-host guest in shared world and outsider are rejected
    assert provider_client.put(
        "/game/worlds/byok-world/llm-provider",
        headers=provider_client.guest,
        json={"access_mode": "managed", "subscription_tier": "pro"},
    ).status_code == 403
    assert provider_client.put(
        "/game/worlds/byok-world/llm-provider",
        headers=provider_client.outsider,
        json={"access_mode": "managed", "subscription_tier": "pro"},
    ).status_code == 403

    # Host switches to Managed Subscription tier
    monkeypatch.setenv("LLMFED_MANAGED_SUBSCRIPTIONS_ENABLED", "true")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-server-key-never-leaked")
    managed_resp = provider_client.put(
        "/game/worlds/byok-world/llm-provider",
        headers=provider_client.host,
        json={"access_mode": "managed", "subscription_tier": "pro"},
    )
    assert managed_resp.status_code == 200, managed_resp.text
    mcfg = managed_resp.json()["provider_config"]
    assert mcfg["access_mode"] == "managed"
    assert mcfg["subscription_tier"] == "pro"
    assert mcfg["tier_label"] == "Pro — Creative Director"
    assert "sk-ant-server-key-never-leaked" not in managed_resp.text
