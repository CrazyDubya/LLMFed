"""The API serves the built web app, so one process runs the whole game."""

import pytest
from fastapi.testclient import TestClient

from api_gateway.main import app

HTML = {"Accept": "text/html,application/xhtml+xml"}


@pytest.fixture
def client():
    return TestClient(app, base_url="http://localhost")


@pytest.fixture
def built(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<title>LLMFed</title>")
    (dist / "favicon.svg").write_text("<svg/>")
    (dist / "assets" / "app-abc123.js").write_text("start()")
    (tmp_path / "secret.txt").write_text("not for the web")
    monkeypatch.setenv("LLMFED_WEB_DIR", str(dist))


@pytest.mark.parametrize("path", ["/", "/play", "/join/ABC123", "/show/some-id/book", "/promoter/roster"])
def test_a_browser_gets_the_web_app(client, built, path):
    reply = client.get(path, headers=HTML)
    assert reply.status_code == 200
    assert "<title>LLMFed</title>" in reply.text
    assert reply.headers["cache-control"] == "no-cache"
    policy = reply.headers["content-security-policy"]
    assert "connect-src 'self' ws://localhost wss://localhost" in policy
    assert "script" not in policy, "scripts only come from this server"


def test_files_are_served_and_the_named_ones_are_kept(client, built):
    script = client.get("/assets/app-abc123.js")
    assert script.text == "start()"
    assert "javascript" in script.headers["content-type"]
    assert "immutable" in script.headers["cache-control"]
    assert client.get("/favicon.svg").status_code == 200


@pytest.mark.parametrize("path", ["/..%2fsecret.txt", "/assets/..%2f..%2fsecret.txt", "/%2e%2e/secret.txt"])
def test_nothing_outside_the_build_is_served(client, built, path):
    reply = client.get(path)
    assert reply.status_code == 404
    assert "not for the web" not in reply.text


def test_api_clients_still_get_json(client, built):
    assert "Welcome" in client.get("/").json()["message"]
    assert client.get("/game/no-such-thing").status_code == 404
    assert client.get("/game/no-such-thing").headers["content-type"] == "application/json"
    assert client.post("/play", headers=HTML).status_code == 404
    assert client.get("/health", headers=HTML).json()["status"] == "ok"


def test_without_a_build_the_api_is_as_it_was(client, monkeypatch, tmp_path):
    monkeypatch.setenv("LLMFED_WEB_DIR", str(tmp_path))
    assert "Welcome" in client.get("/", headers=HTML).json()["message"]
    assert client.get("/play", headers=HTML).status_code == 404


def _account(name, **more):
    return {"email": f"{name}@example.com", "username": name, "password": "long-enough-1", **more}


def test_a_server_can_ask_for_a_sign_up_code(client, monkeypatch):
    import uuid
    name = f"signup_{uuid.uuid4().hex[:8]}"
    monkeypatch.setenv("LLMFED_SIGNUP_CODE", "ringside")
    assert client.get("/game/auth/signup").json() == {"code_required": True}
    refused = client.post("/game/auth/register", json=_account(name))
    assert refused.status_code == 403
    assert "code" in refused.json()["message"]
    assert client.post("/game/auth/register", json=_account(name, signup_code="ringsid\u00e9")).status_code == 403
    assert client.post("/game/auth/register", json=_account(name, signup_code=" ringside ")).status_code == 201
    # Signing in again never needs it
    assert client.post("/game/auth/login", json={"username": name, "password": "long-enough-1"}).status_code == 200


def test_without_a_code_anyone_can_register(client, monkeypatch):
    monkeypatch.delenv("LLMFED_SIGNUP_CODE", raising=False)
    assert client.get("/game/auth/signup").json() == {"code_required": False}
