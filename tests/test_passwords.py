"""Changing a password while signed in, and a one-time code for somebody who forgot theirs."""

from unittest.mock import patch
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient

from agent_service.database import SessionLocal
from api_gateway import security, tries
from api_gateway.main import app
from models.game_models import UserDB
from scripts import reset_password

client = TestClient(app, base_url="http://localhost")
OLD, NEW = "the-old-one-1", "the-new-one-2"


@pytest.fixture(autouse=True)
def quick():
    tries.passwords.clear()
    with patch("api_gateway.routes.auth_routes.get_password_hash", lambda p: f"hash:{p}"), \
            patch("api_gateway.routes.auth_routes.verify_password", lambda p, h: h == f"hash:{p}"):
        yield
    tries.passwords.clear()


@pytest.fixture
def account():
    name = f"pw_{uuid4().hex[:10]}"
    reply = client.post("/game/auth/register", json={"email": f"{name}@example.com", "username": name, "password": OLD})
    assert reply.status_code == 201
    return {"name": name, **reply.json()}


def _as(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def _login(name, password):
    return client.post("/game/auth/login", json={"username": name, "password": password}).status_code


def _refresh(tokens):
    return client.post("/game/auth/refresh", json={"refresh_token": tokens["refresh_token"]})


def _code(who):
    with SessionLocal() as db:
        return reset_password.reset_code(db, who)


def _reset(code, password=NEW):
    return client.post("/game/auth/password/reset", json={"code": code, "new_password": password})


def test_a_new_password_signs_out_everywhere_else(account):
    phone = client.post("/game/auth/login", json={"username": account["name"], "password": OLD}).json()
    reply = client.post("/game/auth/password", headers=_as(account), json={"current_password": OLD, "new_password": NEW})
    assert reply.status_code == 200, reply.text
    here = reply.json()
    assert client.get("/game/auth/me", headers=_as(here)).status_code == 200
    assert _refresh(here).status_code == 200
    assert client.get("/game/auth/me", headers=_as(phone)).status_code == 401
    assert _refresh(phone).status_code == 401
    assert (_login(account["name"], OLD), _login(account["name"], NEW)) == (401, 200)


def test_the_current_password_has_to_be_right_and_wrong_ones_run_out(account):
    def change(current, new=NEW):
        return client.post("/game/auth/password", headers=_as(account), json={"current_password": current, "new_password": new})

    assert client.post("/game/auth/password", json={"current_password": OLD, "new_password": NEW}).status_code == 401
    assert change(OLD, "short").status_code == 422
    first = change("wrong")
    assert (first.status_code, first.json()["message"]) == (400, "That isn't your current password")
    assert [change("wrong").status_code for _ in range(9)] == [400] * 9
    assert change(OLD).status_code == 429
    assert client.get("/game/auth/me", headers=_as(account)).status_code == 200


def test_a_reset_code_works_once_and_takes_the_api_key_with_it(account):
    key = client.post("/game/auth/api-key", headers=_as(account)).json()["api_key"]
    first, second = _code(account["name"]), _code(f"{account['name'].upper()}@example.com")
    reply = _reset(first)
    assert reply.status_code == 200, reply.text
    assert client.get("/game/auth/me", headers=_as(reply.json())).json()["username"] == account["name"]
    assert client.get("/game/auth/me", headers=_as(account)).status_code == 401
    assert client.get("/game/auth/me", headers={"X-API-Key": key}).status_code == 401
    assert _login(account["name"], NEW) == 200
    for used in (first, second):
        assert _reset(used, "another-one-3").status_code == 400
    assert _login(account["name"], NEW) == 200


def test_only_a_reset_code_resets(account):
    for code in (account["access_token"], account["refresh_token"], "nonsense"):
        assert _reset(code).status_code == 400
    code = _code(account["name"])
    assert client.get("/game/auth/me", headers={"Authorization": f"Bearer {code}"}).status_code == 401
    stale = {**jwt.decode(code, security.SECRET_KEY, algorithms=[security.ALGORITHM]), "exp": 1}
    assert _reset(jwt.encode(stale, security.SECRET_KEY, algorithm=security.ALGORITHM)).status_code == 400
    assert _login(account["name"], OLD) == 200


def test_the_script_prints_a_code_or_a_link(account, capsys):
    reset_password.main([account["name"]])
    out = capsys.readouterr()
    assert out.out.count(".") == 2 and "works once" in out.err
    reset_password.main([account["name"], "--site", "https://game.example.com/"])
    assert capsys.readouterr().out.startswith("https://game.example.com/login#reset=")
    with pytest.raises(SystemExit, match="No account"):
        reset_password.main(["nobody-by-this-name"])


def test_somebody_switched_off_gets_no_code_and_cannot_use_one(account):
    code = _code(account["name"])
    with SessionLocal.begin() as db:
        db.query(UserDB).filter_by(username=account["name"]).one().is_active = False
    assert _reset(code).status_code == 400
    with pytest.raises(SystemExit, match="switched off"):
        _code(account["name"])
