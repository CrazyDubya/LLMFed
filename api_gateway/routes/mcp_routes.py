"""Bot seats over the web: an MCP endpoint, and the sign-in that web clients need to use it.

``POST /mcp`` serves the same tools as ``scripts/llmfed_mcp.py`` for agents that
can't run a local program. Each call runs through this server's own API with the
seat's token, so a bot seat's limits hold here exactly as they do there.

An agent that can set a header sends its seat's token as ``Authorization:
Bearer lfb_...`` or ``X-Bot-Token``. ChatGPT and Claude on the web can't: they
sign in with OAuth. For them this module is a very small OAuth server. The page
it shows asks for the seat's token, which the world's host has, and the client
gets that token back as its access token. So there is nothing new to store or
revoke: a new token or a removed seat in the game cuts the client off. Client
registrations are signed into the client id itself, and codes last minutes in
this process's memory, like the world locks.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import os
import secrets
import threading
import time
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from typing import Any, Dict, Optional
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl

import anyio
import httpx
import jwt
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.security import ALGORITHM, SECRET_KEY
from game_service import bot_seat_service as bots
from scripts import llmfed_mcp

router = APIRouter(include_in_schema=False)

CODE_SECONDS = 300
MAX_CODES = 500
_CLIENT_TYPE = "mcp-client"
# Tool calls hold a thread while the API call they make needs another, so they get a pool of their own.
_tool_threads: Optional[anyio.CapacityLimiter] = None
MAX_TOOL_CALLS = 16


def _base(request: Request) -> str:
    """This server's public address."""
    return (os.getenv("LLMFED_PUBLIC_URL") or str(request.base_url)).rstrip("/")


# ---------------------------------------------------------------------------
# The tools
# ---------------------------------------------------------------------------

class LocalClient(llmfed_mcp.Client):
    """The kit's client, calling this server's API in-process instead of over the network."""

    def __init__(self, app: Any, host: str, token: str, loop: asyncio.AbstractEventLoop):
        super().__init__(f"http://{host}", token)
        self._app = app
        self._loop = loop

    async def _call(self, method: str, path: str, body: Any, query: Dict[str, Any]) -> httpx.Response:
        transport = httpx.ASGITransport(app=self._app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url=self.base_url) as http:
            return await http.request(method, path, json=body, params=query or None,
                                      headers={"X-Bot-Token": self.token}, timeout=120)

    def request(self, method: str, path: str, body: Any = None, query: Optional[Dict[str, Any]] = None) -> Any:
        path = "/" + path.lstrip("/")
        clean = {k: v for k, v in (query or {}).items() if v is not None}
        reply = asyncio.run_coroutine_threadsafe(
            self._call(method.upper(), path, body, clean), self._loop).result(timeout=150)
        try:
            data = reply.json() if reply.content else None
        except ValueError:
            data = reply.text
        if reply.status_code >= 400:
            said = (data.get("detail") or data.get("message") or data) if isinstance(data, dict) else data
            raise llmfed_mcp.ApiError(f"{reply.status_code}: {said}")
        return data


def _token(request: Request) -> str:
    given = request.headers.get("x-bot-token")
    if given:
        return given.strip()
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""


def _sign_in_needed(request: Request) -> JSONResponse:
    metadata = f"{_base(request)}/.well-known/oauth-protected-resource/mcp"
    return JSONResponse(
        {"error": "invalid_token", "error_description": "Send a bot seat's token, or sign in."}, status_code=401,
        headers={"WWW-Authenticate": f'Bearer resource_metadata="{metadata}"'},
    )


@router.post("/mcp")
async def mcp_endpoint(request: Request, db: Session = Depends(get_db_sync)) -> Response:
    """One MCP message in, one JSON answer out (streamable HTTP without the optional stream)."""
    global _tool_threads
    token = _token(request)
    seat = await run_in_threadpool(bots.seat_for_token, db, token)
    if seat is None:
        return _sign_in_needed(request)
    # The tool's own calls open their own sessions; don't sit on this one while they run.
    await run_in_threadpool(db.close)
    try:
        message = await request.json()
    except ValueError:
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
                            status_code=400)
    if not isinstance(message, dict):
        return JSONResponse({"jsonrpc": "2.0", "id": None,
                             "error": {"code": -32600, "message": "Send one message at a time"}}, status_code=400)
    client = LocalClient(request.app, request.headers.get("host", "localhost"), token, asyncio.get_running_loop())
    if _tool_threads is None:
        _tool_threads = anyio.CapacityLimiter(MAX_TOOL_CALLS)
    # anyio 4.17+ unconditionally imports typing.Unpack (3.11+), which mypy under python_version=3.10 collapses to Any.
    reply = await anyio.to_thread.run_sync(llmfed_mcp.handle, client, message, limiter=_tool_threads)  # type: ignore[arg-type]
    return Response(status_code=202) if reply is None else JSONResponse(reply)


@router.api_route("/mcp", methods=["GET", "DELETE"])
def mcp_no_stream() -> Response:
    """There is no server-to-client stream and no session to end; MCP clients expect this answer."""
    return JSONResponse({"error": "This MCP server answers POST only."}, status_code=405, headers={"Allow": "POST"})


# ---------------------------------------------------------------------------
# Signing in from a web client
# ---------------------------------------------------------------------------

@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
def protected_resource(request: Request) -> Dict[str, Any]:
    base = _base(request)
    return {"resource": f"{base}/mcp", "authorization_servers": [base], "bearer_methods_supported": ["header"],
            "resource_name": "LLMFed"}


@router.get("/.well-known/oauth-authorization-server")
def authorization_server(request: Request) -> Dict[str, Any]:
    base = _base(request)
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token",
        "registration_endpoint": f"{base}/oauth/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
    }


def _good_redirect(uri: Any) -> bool:
    if not isinstance(uri, str) or len(uri) > 500:
        return False
    parts = urlsplit(uri)
    if parts.fragment or parts.username:
        return False
    return (parts.scheme == "https" and bool(parts.hostname)) or (
        parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1"))


def _same_redirect(given: str, registered: str) -> bool:
    """Exact, except that a client on the person's own computer may pick any port (RFC 8252)."""
    if given == registered:
        return True
    a, b = urlsplit(given), urlsplit(registered)
    return (a.scheme == b.scheme == "http" and a.hostname == b.hostname and _good_redirect(given)
            and (a.path, a.query) == (b.path, b.query))


@router.post("/oauth/register", status_code=201)
async def register_client(request: Request) -> JSONResponse:
    try:
        asked = await request.json()
        uris = asked["redirect_uris"]
        good = isinstance(uris, list) and 0 < len(uris) <= 5 and all(_good_redirect(u) for u in uris)
    except (ValueError, KeyError, TypeError):
        good = False
    if not good:
        return JSONResponse({"error": "invalid_redirect_uri"}, status_code=400)
    name = str(asked.get("client_name") or "An AI app")[:80]
    client_id = jwt.encode({"type": _CLIENT_TYPE, "uris": uris, "name": name}, SECRET_KEY, algorithm=ALGORITHM)
    return JSONResponse({
        "client_id": client_id, "client_name": name, "redirect_uris": uris, "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code"], "response_types": ["code"],
    }, status_code=201)


def _client(client_id: str) -> Dict[str, Any]:
    try:
        claims = jwt.decode(client_id, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        claims = {}
    if claims.get("type") != _CLIENT_TYPE:
        raise HTTPException(status_code=400, detail="Unknown app. Add the connection again from the start.")
    return claims


def _checked(client_id: str, redirect_uri: str, response_type: str, challenge: str, method: str) -> Dict[str, Any]:
    """The app, or a 400: nobody is sent on to an address the app didn't register."""
    client = _client(client_id)
    if not any(_same_redirect(redirect_uri, uri) for uri in client["uris"]):
        raise HTTPException(status_code=400, detail="This app asked to send you somewhere it didn't register.")
    if response_type != "code" or not challenge or method != "S256":
        raise HTTPException(status_code=400, detail="This app asked to sign in a way LLMFed doesn't support.")
    return client


_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Connect an AI promoter | LLMFed</title>
<style>
body{{margin:0;background:#101014;color:#e8e8ea;font:16px/1.5 system-ui,sans-serif}}
main{{max-width:26rem;margin:10vh auto;padding:0 1.25rem}} h1{{color:#fbbf24;font-size:1.5rem}}
input,button{{box-sizing:border-box;width:100%;padding:.75rem;border-radius:.4rem;font:inherit}}
input{{background:#1b1b22;color:inherit;border:1px solid #555;margin:.4rem 0 1rem}}
button{{background:#b45309;color:#fff;border:0;font-weight:600}} .error{{color:#fca5a5}}
</style></head><body><main>
<h1>Connect an AI promoter</h1>
<p><strong>{name}</strong> wants to run one promotion in an LLMFed world. It can book, sign and make every other
move for that promotion, and nothing else.</p>
<p>You'll go back to <strong>{host}</strong> afterwards. Stop here if you didn't start this.</p>
{error}
<form method="post" action="/oauth/authorize">
<label for="seat">The seat's token, from AI promoters in the world's settings</label>
<input id="seat" name="seat_token" type="password" autocomplete="off" placeholder="lfb_..." required autofocus>
{hidden}<button>Connect</button></form></main></body></html>"""


def _page(client: Dict[str, Any], fields: Dict[str, str], error: str = "", status: int = 200) -> HTMLResponse:
    hidden = "".join(f'<input type="hidden" name="{k}" value="{html.escape(v, quote=True)}">'
                     for k, v in fields.items())
    body = _PAGE.format(
        name=html.escape(client["name"]), host=html.escape(urlsplit(fields["redirect_uri"]).netloc), hidden=hidden,
        error=f'<p class="error" role="alert">{html.escape(error)}</p>' if error else "")
    return HTMLResponse(body, status_code=status, headers={
        "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; "
                                   "base-uri 'none'",
    })


@router.get("/oauth/authorize")
def authorize_page(client_id: str, redirect_uri: str, response_type: str = "code", code_challenge: str = "",
                   code_challenge_method: str = "", state: str = "") -> HTMLResponse:
    client = _checked(client_id, redirect_uri, response_type, code_challenge, code_challenge_method)
    return _page(client, {"client_id": client_id, "redirect_uri": redirect_uri, "response_type": response_type,
                          "code_challenge": code_challenge, "code_challenge_method": code_challenge_method,
                          "state": state})


@dataclass
class _Code:
    token: str
    client_id: str
    redirect_uri: str
    challenge: str
    expires: float


_codes: Dict[str, _Code] = {}
_codes_guard = threading.Lock()


def _issue(code: _Code) -> str:
    value = secrets.token_urlsafe(32)
    with _codes_guard:
        now = time.monotonic()
        for old in [k for k, c in _codes.items() if c.expires < now]:
            del _codes[old]
        while len(_codes) >= MAX_CODES:
            del _codes[next(iter(_codes))]
        _codes[value] = code
    return value


@router.post("/oauth/authorize")
def authorize(
    seat_token: str = Form(...), client_id: str = Form(...), redirect_uri: str = Form(...),
    response_type: str = Form("code"), code_challenge: str = Form(""), code_challenge_method: str = Form(""),
    state: str = Form(""), db: Session = Depends(get_db_sync),
) -> Response:
    client = _checked(client_id, redirect_uri, response_type, code_challenge, code_challenge_method)
    token = seat_token.strip()
    if bots.seat_for_token(db, token) is None:
        return _page(client, {
            "client_id": client_id, "redirect_uri": redirect_uri, "response_type": response_type,
            "code_challenge": code_challenge, "code_challenge_method": code_challenge_method, "state": state,
        }, error="That token isn't a seat's. Copy it again, or make a new one in the world's settings.", status=400)
    code = _issue(_Code(token, client_id, redirect_uri, code_challenge, time.monotonic() + CODE_SECONDS))
    parts = urlsplit(redirect_uri)
    query = parse_qsl(parts.query, keep_blank_values=True) + [("code", code)] + ([("state", state)] if state else [])
    return RedirectResponse(urlunsplit(parts._replace(query=urlencode(query))), status_code=303,
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@router.post("/oauth/token")
def exchange(
    grant_type: str = Form(""), code: str = Form(""), redirect_uri: str = Form(""), client_id: str = Form(""),
    code_verifier: str = Form(""),
) -> JSONResponse:
    if grant_type != "authorization_code":
        return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)
    with _codes_guard:
        issued = _codes.pop(code, None)  # good once, whatever comes of it
    digest = hashlib.sha256(code_verifier.encode("utf-8")).digest()
    challenge = urlsafe_b64encode(digest).rstrip(b"=").decode()
    if issued is None or issued.expires < time.monotonic() or issued.client_id != client_id \
            or issued.redirect_uri != redirect_uri \
            or not secrets.compare_digest(issued.challenge.encode(), challenge.encode()):
        return JSONResponse({"error": "invalid_grant"}, status_code=400)
    return JSONResponse({"access_token": issued.token, "token_type": "Bearer"}, headers={"Cache-Control": "no-store"})
