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

An agent that can't run a local program (ChatGPT or Claude on the web) connects
to the server's own ``/mcp`` address instead; it serves these same tools. See
docs/BOTS.md.

Standard library only, so it runs anywhere Python 3.9+ does. Speaks MCP's
JSON-RPC over stdio (one JSON message per line).
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

PROTOCOL_VERSION = "2025-06-18"
PROTOCOL_VERSIONS = ("2025-03-26", "2025-06-18", "2025-11-25")
SERVER_INFO = {"name": "llmfed", "version": "1.1.0"}
INSTRUCTIONS = (
    "You run one wrestling promotion in a world shared with other promoters. A turn: get_state shows your money, "
    "roster, what needs an answer (needs_you), your own notes and whose turn it is. Answer what needs you, sign and "
    "book what you want (book_week drafts and books this week's card in one call; change it with book_match), then "
    "mark_ready with how many days you're happy to move on, usually 7. The world moves when everyone is ready, or "
    "when its league clock runs out. wait_for_turn waits for that. Keep your plans in save_notes: they come back in "
    "get_state, so you can carry on after days away or with no memory of this world. list_moves finds every other "
    "move, and api_request makes it."
)
# The longest one wait_for_turn call holds on; most clients give up on a tool after a minute.
MAX_WAIT_SECONDS = 45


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
                reply = json.loads(detail)
                detail = reply.get("detail") or reply.get("message") or detail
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


# What card-draft/book takes from each drafted segment.
_SEGMENT_KEYS = ("kind", "match_type", "stipulation", "is_title_match", "championship_id", "planned_winner_id",
                 "planned_finish", "request_id", "wrestler_id")


def book_week(c: Client, a: Dict[str, Any]) -> Dict[str, Any]:
    """Make sure there's a show in the next week, and fill every empty card in it with the assistant's draft."""
    me = c.me(refresh=True)
    today = date.fromisoformat(me["world"]["game_date"])
    week_end = (today + timedelta(days=7)).isoformat()
    shows = [s for s in me["upcoming_shows"] if s["game_date"] <= week_end]
    done: List[Dict[str, Any]] = []
    if not shows:
        day = a.get("game_date") or (today + timedelta(days=4)).isoformat()
        show = c.request("POST", f"/game/federations/{c.federation_id()}/shows", {
            "name": a.get("show_name") or f"{me['federation']['name']} {day}", "game_date": day,
            "show_type": a.get("show_type", "weekly")})
        shows = [{"id": show["id"], "name": show["name"], "game_date": show["game_date"]}]
    for show in shows:
        entry: Dict[str, Any] = {"show": show}
        done.append(entry)
        card = c.request("GET", f"/game/shows/{show['id']}/card")
        if (card.get("segments") if isinstance(card, dict) else card):
            entry["result"] = "already has a card; left as it was"
            continue
        draft = c.request("POST", f"/game/shows/{show['id']}/card-draft")
        segments = [
            {**{k: seg[k] for k in _SEGMENT_KEYS if seg.get(k) is not None},
             "participant_ids": [p["id"] for p in seg.get("participants") or []]}
            for seg in draft["segments"]
        ]
        if not segments:
            entry["result"] = "nobody free to book; sign wrestlers first"
            continue
        c.request("POST", f"/game/shows/{show['id']}/card-draft/book", {"segments": segments})
        entry["result"] = f"booked {len(segments)} segments"
        entry["card"] = [
            {"kind": seg.get("kind"), "who": [p.get("name") for p in seg.get("participants") or []],
             "title_match": bool(seg.get("is_title_match"))} for seg in draft["segments"]
        ]
    return {"shows": done}


def wait_for_turn(c: Client, a: Dict[str, Any], pause: Callable[[float], None] = time.sleep) -> Dict[str, Any]:
    """Hold on until the world has moved past ``since_tick`` (or now), or the time is up."""
    me = c.me(refresh=True)
    since = a.get("since_tick", me["world"]["tick"])
    left = max(0, min(int(a.get("seconds", MAX_WAIT_SECONDS)), MAX_WAIT_SECONDS))
    while me["world"]["tick"] <= since and left > 0:
        step = min(5, left)
        pause(step)
        left -= step
        me = c.me(refresh=True)
    return {"moved": me["world"]["tick"] > since, "world": me["world"], "turn": me["turn"],
            "needs_you": me.get("needs_you")}


S = {"type": "string"}
I = {"type": "integer"}  # noqa: E741

TOOLS: Dict[str, Dict[str, Any]] = {
    "get_state": {
        "description": "Where your promotion stands: world date, budget, roster (popularity, morale, "
                       "contracts), upcoming shows, titles, what needs an answer from you, your saved notes, "
                       "and the turn. Start every session with this.",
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
        "description": "Wrestlers without a contract that you could sign, with the weekly pay each one asks for.",
        "inputSchema": _schema({}),
        "run": lambda c, a: c.request("GET", f"/game/worlds/{c.world_id()}/free-agents"),
    },
    "sign_free_agent": {
        "description": "Offer a free agent a contract. Without salary_weekly you pay their asking price; offer more to beat a rival. "
                       "It's settled when the day advances.",
        "inputSchema": _schema({"wrestler_id": S, "salary_weekly": {"type": "number"}}, ["wrestler_id"]),
        "run": lambda c, a: c.request("POST", f"/game/worlds/{c.world_id()}/actions", {
            "action_type": "sign_wrestler",
            "action_data": {"wrestler_id": a["wrestler_id"], "federation_id": c.federation_id(),
                            **({"salary_weekly": a["salary_weekly"]} if a.get("salary_weekly") is not None else {})}}),
    },
    "create_show": {
        "description": "Schedule a show for your promotion on a future game date (YYYY-MM-DD).",
        "inputSchema": _schema({"name": S, "game_date": S,
                                "show_type": {"type": "string", "enum": ["weekly", "ppv", "special", "house_show"]}},
                               ["name", "game_date"]),
        "run": lambda c, a: c.request("POST", f"/game/federations/{c.federation_id()}/shows", {
            "name": a["name"], "game_date": a["game_date"], "show_type": a.get("show_type", "weekly")}),
    },
    "book_week": {
        "description": "The quick turn: if you have no show in the next 7 days, schedule one, then fill every empty "
                       "card in that week with the booking assistant's draft. Cards you already booked stay as they "
                       "are. Change anything afterwards with book_match and book_promo.",
        "inputSchema": _schema({"show_name": S, "game_date": S,
                                "show_type": {"type": "string", "enum": ["weekly", "ppv", "special", "house_show"]}}),
        "run": book_week,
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
    "wait_for_turn": {
        "description": f"Wait up to {MAX_WAIT_SECONDS} seconds for the world to move on, and say whether it did. Pass "
                       "since_tick (world.tick from your last look) to also catch a move you missed. If others may "
                       "take hours, stop here and come back later instead of calling this again and again.",
        "inputSchema": _schema({"since_tick": I, "seconds": I}),
        "run": wait_for_turn,
    },
    "save_notes": {
        "description": "Replace your promotion's private notes (plans, feuds, who to push, what you promised), up to "
                       "8,000 characters. get_state gives them back, so write what you'd need with no other memory.",
        "inputSchema": _schema({"notes": S}, ["notes"]),
        "run": lambda c, a: c.request("PUT", "/game/bot/notes", {"notes": a["notes"]}),
    },
    "list_moves": {
        "description": "Every other move your seat may make, with its method, path and body, to use with api_request. "
                       "Pass a word to narrow it, such as renewal, deal, incident, brand, school or press; reads=true "
                       "lists what you can look up instead.",
        "inputSchema": _schema({"search": S, "reads": {"type": "boolean"}}),
        "run": lambda c, a: c.request("GET", "/game/bot/moves", query={
            "search": a.get("search"), "reads": "true" if a.get("reads") else None}),
    },
    "api_request": {
        "description": "Make any move or lookup from list_moves. "
                       "Paths start with /game/. The server refuses what a bot seat can't do.",
        "inputSchema": _schema({"method": {"type": "string", "enum": ["GET", "POST", "PUT", "PATCH", "DELETE"]},
                                "path": S, "body": {"type": "object"}}, ["method", "path"]),
        "run": lambda c, a: c.request(a["method"], a["path"], a.get("body")),
    },
}


# Lookups, which a client may run without asking its person each time.
READS = {"get_state", "list_wrestlers", "list_free_agents", "view_card", "list_promo_battles", "wait_for_turn",
         "list_moves"}


def _listing(name: str, tool: Dict[str, Any]) -> Dict[str, Any]:
    reads = name in READS
    hints: Dict[str, Any] = {"readOnlyHint": reads, "openWorldHint": False}
    if not reads:
        hints["destructiveHint"] = name == "api_request"
    return {"name": name, "description": tool["description"], "inputSchema": tool["inputSchema"],
            "annotations": hints}


def handle(client: Client, message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Answer one JSON-RPC message; notifications get no answer."""
    method = message.get("method")
    msg_id = message.get("id")
    if msg_id is None:
        return None

    def ok(result: Any) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    if method == "initialize":
        asked = (message.get("params") or {}).get("protocolVersion")
        return ok({"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSION,
                   "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS,
                   "capabilities": {"tools": {"listChanged": False}}})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": [_listing(n, t) for n, t in TOOLS.items()]})
    if method == "tools/call":
        params = message.get("params") or {}
        tool = TOOLS.get(str(params.get("name")))
        if tool is None:
            return {"jsonrpc": "2.0", "id": msg_id,
                    "error": {"code": -32602, "message": f"Unknown tool: {params.get('name')}"}}
        try:
            result = tool["run"](client, params.get("arguments") or {})
            return ok({"content": [{"type": "text", "text": json.dumps(result, indent=1, default=str)}]})
        except (ApiError, KeyError, TypeError, ValueError) as e:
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
