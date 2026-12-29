"""Wrong passwords and sign-up codes run out, and checking them holds nobody else up."""

import asyncio
import time
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from api_gateway import tries
from api_gateway.limiter import limiter
from api_gateway.main import app

client = TestClient(app, base_url="http://localhost")


@pytest.fixture(autouse=True)
def fresh_counts(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)
    tries.passwords.clear()
    tries.signup_codes.clear()
    yield
    tries.passwords.clear()
    tries.signup_codes.clear()


@pytest.fixture(autouse=True)
def quick_hashes():
    with patch("api_gateway.routes.auth_routes.get_password_hash", lambda p: f"hash:{p}"), \
            patch("api_gateway.routes.auth_routes.verify_password", lambda p, h: h == f"hash:{p}"):
        yield


def _account():
    name = f"tries_{uuid4().hex[:10]}"
    body = {"email": f"{name}@example.com", "username": name, "password": "the-right-one"}
    assert client.post("/game/auth/register", json=body).status_code == 201
    return name


def _login(name, password):
    return client.post("/game/auth/login", json={"username": name, "password": password})


def test_a_limit_lets_go_as_time_passes():
    now = [0.0]
    limit = tries.Limit(2, 60, clock=lambda: now[0])
    limit.count("a")
    now[0] = 20
    limit.count("a")
    assert limit.wait("a") == 40 and limit.wait("b") == 0
    now[0] = 61
    assert limit.wait("a") == 0


def test_a_limit_remembers_only_so_many_keys():
    limit = tries.Limit(1, 60, keys=3)
    for key in "abcd":
        limit.count(key)
    assert [limit.wait(key) > 0 for key in "abcd"] == [False, True, True, True]


def test_wrong_passwords_run_out_and_the_right_one_waits_too():
    name = _account()
    assert [_login(name, f"wrong-{n}").status_code for n in range(10)] == [401] * 10
    refused = _login(name.upper(), "wrong again")
    assert refused.status_code == 429
    assert refused.json()["message"] == "Too many tries. Wait 15 minutes and try again."
    assert 0 < int(refused.headers["Retry-After"]) <= 900
    assert _login(name, "the-right-one").status_code == 429
    assert _login(_account(), "the-right-one").status_code == 200  # somebody else still gets in


def test_right_passwords_are_never_counted():
    name = _account()
    assert {_login(name, "the-right-one").status_code for _ in range(60)} == {200}


def test_a_name_nobody_has_is_answered_like_a_wrong_password():
    name = _account()
    nobody = f"nobody_{uuid4().hex[:8]}"
    for _ in range(10):
        assert _login(name, "wrong").json()["message"] == _login(nobody, "wrong").json()["message"]
    assert _login(name, "wrong").status_code == _login(nobody, "wrong").status_code == 429


def test_wrong_sign_up_codes_run_out(monkeypatch):
    monkeypatch.setenv("LLMFED_SIGNUP_CODE", "ringside")

    def join(code):
        name = f"tries_{uuid4().hex[:10]}"
        return client.post("/game/auth/register", json={
            "email": f"{name}@example.com", "username": name, "password": "the-right-one", "signup_code": code,
        }).status_code

    assert join("ringside") == 201
    assert [join(f"guess-{n}") for n in range(20)] == [403] * 20
    assert join("guess") == 429
    assert join("ringside") == 429


def test_a_slow_check_holds_nobody_up_and_the_line_has_an_end():
    async def go():
        checks = [asyncio.create_task(tries.off_the_loop(time.sleep, 0.05)) for _ in range(tries.MAX_WAITING)]
        started = time.monotonic()
        await asyncio.sleep(0)
        assert time.monotonic() - started < 0.04  # the loop kept moving
        with pytest.raises(HTTPException) as busy:
            await tries.off_the_loop(time.sleep, 0)
        assert busy.value.status_code == 503
        await asyncio.gather(*checks)
        assert await tries.off_the_loop(lambda: "free again") == "free again"

    asyncio.run(go())


def test_a_try_turned_away_because_the_server_is_busy_is_not_counted():
    async def go():
        counted = tries.passwords.start("a", "b", "c")
        with patch.object(tries, "MAX_WAITING", 0), pytest.raises(HTTPException):
            await tries.passwords.check(counted, lambda: False)
        assert all(not any(limit._tries.values()) for limit in tries.passwords.limits)

    asyncio.run(go())
