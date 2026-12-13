#!/usr/bin/env python3
"""LLMFed MCP server: lets an outside AI agent run a bot seat's promotion.

The host of a world adds a bot seat (Settings, AI promoters) and gets a token
once. Point any MCP client (Claude Desktop, Claude Code, or another agent) at
this script over stdio with two environment variables:

    LLMFED_URL        the LLMFed server, e.g. http://localhost:8000
    LLMFED_BOT_TOKEN  the bot seat's token (starts with lfb_)

Example client config:

    {"mcpServers": {"llmfed": {"command": "python", "args": ["scripts/llmfed_mcp.py"],
      "env": {"LLMFED_URL": "http://localhost:8000", "LLMFED_BOT_TOKEN": "lfb_..."}}}}

The token only works for that seat. The server refuses anything else (advancing
the day directly, world settings, AI spend, invites, checkpoints, other worlds,
accounts), so this script needs no rules of its own. The agent's thinking runs
on its own model; LLMFed spends nothing on it.

Standard library only, so it runs anywhere Python 3.9+ does. Speaks MCP's
JSON-RPC over stdio (one JSON message per line).
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Optional

PROTOCOL_VERSION = "2025-06-18"
SERVER_INFO = {"name": "llmfed", "version": "1.0.0"}


class ApiError(Exception):
    pass


class Client:
    def __init__(self, base_url: str, token: str, opener: Optional[Callable] = None):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self._open = opener or urllib.request.urlopen
        self._me: Optional[Dict[str, Any]] = None

    def request(self, method: str, path: str, body: Any = None, query: Optional[Dict[str, Any]] = None) -> Any:
        if not path.startswith("/"):
            path = "/" + path
        url = self.base_url + path
        if query:
            clean = {k: v for k, v in query.items() if v is not None}
            if clean:
                url += "?" + urllib.parse.urlencode(clean)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method.upper())
        req.add_header("X-Bot-Token", self.token)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with self._open(req, timeout=60) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")
            try:
                detail = json.loads(detail).get("detail", detail)
            except (ValueError, AttributeError):
                pass
            raise ApiError(f"{e.code}: {detail}") from e
        except urllib.error.URLError as e:
            raise ApiError(f"Can't reach LLMFed at {self.base_url}: {e.reason}") from e
        return json.loads(raw) if raw else None

    def me(self, refresh: bool = False) -> Dict[str, Any]:
        if self._me is None or refresh:
            self._me = self.request("GET", "/game/bot/me")
        return self._me

    def world_id(self) -> str:
        return self.me()["world"]["id"]

    def federation_id(self) -> str:
        return self.me()["federation"]["id"]


def _schema(props: Dict[str, Any], required=()) -> Dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}


S = {"type": "string"}
I = {"type": "integer"}  # noqa: E741

TOOLS: Dict[str, Dict[str, Any]] = {
    "get_state": {
        "description": "Where your promotion stands: world date, budget, roster (popularity, morale, "
                       "contracts), upcoming shows, titles, promo battles waiting on you, and the turn.",
        "inputSchema": _schema({}),
        "run": lambda c, a: c.me(refresh=True),
    },
    "list_wrestlers": {
        "description": "Every wrestler in the world, to scout rivals and targets.",
        "inputSchema": _schema({"limit": I}),
        "run": lambda c, a: c.request("GET", f"/game/worlds/{c.world_id()}/wrestlers",
                                      query={"limit": a.get("limit", 200)}),
    },
    "list_free_agents": {
        "description": "Wrestlers without a contract that you could sign.",
        "inputSchema": _schema({}),
        "run": lambda c, a: c.request("GET", f"/game/worlds/{c.world_id()}/free-agents"),
    },
    "sign_free_agent": {
        "description": "Offer a free agent a contract. It's settled when the day advances.",
        "inputSchema": _schema({"wrestler_id": S, "salary_weekly": {"type": "number"}}, ["wrestler_id"]),
        "run": lambda c, a: c.request("POST", f"/game/worlds/{c.world_id()}/actions", {
            "action_type": "sign_wrestler",
            "action_data": {"wrestler_id": a["wrestler_id"], "federation_id": c.federation_id(),
                            "salary_weekly": a.get("salary_weekly", 1000)}}),
    },
    "create_show": {
        "description": "Schedule a show for your promotion on a future game date (YYYY-MM-DD).",
        "inputSchema": _schema({"name": S, "game_date": S,
                                "show_type": {"type": "string", "enum": ["weekly", "ppv", "special", "house_show"]}},
                               ["name", "game_date"]),
        "run": lambda c, a: c.request("POST", f"/game/federations/{c.federation_id()}/shows", {
            "name": a["name"], "game_date": a["game_date"], "show_type": a.get("show_type", "weekly")}),
    },
    "view_card": {
        "description": "A show's card as booked so far.",
        "inputSchema": _schema({"show_id": S}, ["show_id"]),
        "run": lambda c, a: c.request("GET", f"/game/shows/{a['show_id']}/card"),
    },
    "book_match": {
        "description": "Book a match on one of your shows. Two wrestlers for singles; set planned_winner_id "
                       "to book the finish; championship_id with is_title_match for a title match.",
        "inputSchema": _schema({"show_id": S, "participant_ids": {"type": "array", "items": S},
                                "match_type": S, "planned_winner_id": S, "is_title_match": {"type": "boolean"},
                                "championship_id": S, "stipulation": S}, ["show_id", "participant_ids"]),
        "run": lambda c, a: c.request("POST", f"/game/shows/{a['show_id']}/matches",
                                      {k: v for k, v in a.items() if k != "show_id"}),
    },
    "book_promo": {
        "description": "Book a promo segment on one of your shows for a wrestler, optionally aimed at a rival.",
        "inputSchema": _schema({"show_id": S, "wrestler_id": S, "target_wrestler_id": S}, ["show_id", "wrestler_id"]),
        "run": lambda c, a: c.request("POST", f"/game/shows/{a['show_id']}/promos", query={
            "wrestler_id": a["wrestler_id"], "target_wrestler_id": a.get("target_wrestler_id")}),
    },
    "start_promo_battle": {
        "description": "Call out a rival with a promo you write for one of your wrestlers. The judge scores "
                       "the words: name the rival, sound like the character, tie in the story.",
        "inputSchema": _schema({"challenger_wrestler_id": S, "opponent_wrestler_id": S, "content": S},
                               ["challenger_wrestler_id", "opponent_wrestler_id", "content"]),
        "run": lambda c, a: c.request("POST", f"/game/worlds/{c.world_id()}/promo-battles", dict(a)),
    },
    "answer_promo_battle": {
        "description": "Answer a promo battle aimed at one of your wrestlers.",
        "inputSchema": _schema({"battle_id": S, "content": S}, ["battle_id", "content"]),
        "run": lambda c, a: c.request("POST", f"/game/worlds/{c.world_id()}/promo-battles/{a['battle_id']}/answer",
                                      {"content": a["content"]}),
    },
    "list_promo_battles": {
        "description": "Recent promo battles in the world, with scores and verdicts.",
        "inputSchema": _schema({}),
        "run": lambda c, a: c.request("GET", f"/game/worlds/{c.world_id()}/promo-battles"),
    },
    "mark_ready": {
        "description": "In a shared world, say you're ready for the day to move on (1-30 days).",
        "inputSchema": _schema({"days": I}),
        "run": lambda c, a: c.request("POST", f"/game/worlds/{c.world_id()}/ready", {"days": a.get("days", 1)}),
    },
    "api_request": {
        "description": "Any other LLMFed API call your seat is allowed (see the API docs at /docs). "
                       "Paths start with /game/. The server refuses what a bot seat can't do.",
        "inputSchema": _schema({"method": {"type": "string", "enum": ["GET", "POST", "PUT", "PATCH", "DELETE"]},
                                "path": S, "body": {"type": "object"}}, ["method", "path"]),
        "run": lambda c, a: c.request(a["method"], a["path"], a.get("body")),
    },
}


def handle(client: Client, message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Answer one JSON-RPC message; notifications get no answer."""
    method = message.get("method")
    msg_id = message.get("id")
    if msg_id is None:
        return None

    def ok(result: Any) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    if method == "initialize":
        return ok({"protocolVersion": PROTOCOL_VERSION, "serverInfo": SERVER_INFO,
                   "capabilities": {"tools": {"listChanged": False}}})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": [{"name": n, "description": t["description"], "inputSchema": t["inputSchema"]}
                             for n, t in TOOLS.items()]})
    if method == "tools/call":
        params = message.get("params") or {}
        tool = TOOLS.get(params.get("name"))
        if tool is None:
            return {"jsonrpc": "2.0", "id": msg_id,
                    "error": {"code": -32602, "message": f"Unknown tool: {params.get('name')}"}}
        try:
            result = tool["run"](client, params.get("arguments") or {})
            return ok({"content": [{"type": "text", "text": json.dumps(result, indent=1, default=str)}]})
        except (ApiError, KeyError, TypeError) as e:
            return ok({"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True})
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Unknown method: {method}"}}


def main() -> int:
    url = os.environ.get("LLMFED_URL", "http://localhost:8000")
    token = os.environ.get("LLMFED_BOT_TOKEN", "")
    if not token:
        sys.stderr.write("Set LLMFED_BOT_TOKEN to your bot seat's token.\n")
        return 2
    client = Client(url, token)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            reply = handle(client, message)
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
