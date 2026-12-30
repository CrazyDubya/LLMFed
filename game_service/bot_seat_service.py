"""Bot seats: an outside AI agent plays a promoter seat in one world.

The host of a world adds a bot seat. The seat is an ordinary promoter player
with its own federation, owned by a bot account that nobody can sign in to.
The agent acts through the normal API with an ``X-Bot-Token`` header. The
token works only for that seat:

* reads (``GET``) of the game, which the usual world checks keep to its world;
* a promoter's moves for its own federation, the same ones a person has:
  booking, signing, renewals, talks, incidents, deals with other promoters,
  the business office, the school, brands, the press, rivals, and the ready
  check in a shared world.

It can never advance the day directly, change the world's settings or AI
spend, hand out invites, take checkpoints, start or join other worlds, or
touch accounts. The agent's own thinking runs on its owner's model and
account; by default nothing it does spends the world's AI budget either (see
``llm_policy.bot_request``), and the host can switch that on per world.

Only a SHA-256 hash of each token is kept; the token is shown once.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from models.game_models import (
    BotSeatDB, ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, ShowDB, UserDB, WorldDB, WorldStateDB,
)

TOKEN_PREFIX = "lfb_"
MAX_BOTS_PER_WORLD = 4
NAME_MAX = 60
# world_config key: whether moves a bot makes may use the world's AI storytelling budget.
USES_WORLD_AI_KEY = "bots_use_world_ai"


class BotSeatError(ValueError):
    """A bot seat request that can't go ahead."""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def uses_world_ai(world: Optional[WorldDB]) -> bool:
    return bool(world is not None and (world.world_config or {}).get(USES_WORLD_AI_KEY))


def set_uses_world_ai(world: WorldDB, value: bool) -> None:
    config = dict(world.world_config or {})
    config[USES_WORLD_AI_KEY] = bool(value)
    world.world_config = config


# ---------------------------------------------------------------------------
# Adding, listing and removing seats (the host)
# ---------------------------------------------------------------------------

def active_seats(db: Session, world_id: str) -> List[BotSeatDB]:
    return db.query(BotSeatDB).filter(
        BotSeatDB.world_id == world_id, BotSeatDB.revoked_at.is_(None),
    ).order_by(BotSeatDB.created_at).all()


def create_seat(db: Session, world: WorldDB, host_user_id: str, name: str,
                federation_name: Optional[str] = None, federation: Optional[GameFederationDB] = None) -> tuple[BotSeatDB, str]:
    """Add a bot seat with its own federation, a new one unless ``federation`` is given. Returns the seat and its
    token (shown once)."""
    from game_service.world_service import stage_player

    name = (name or "").strip()[:NAME_MAX]
    if not name:
        raise BotSeatError("Give the bot a name")
    if len(active_seats(db, world.id)) >= MAX_BOTS_PER_WORLD:
        raise BotSeatError(f"A world can have at most {MAX_BOTS_PER_WORLD} bot seats")

    active_players = db.query(PlayerDB).filter(PlayerDB.world_id == world.id, PlayerDB.is_active).count()
    if active_players >= (world.max_players or 1):
        if world.is_multiplayer:
            raise BotSeatError("The world is full; free a seat before adding a bot")
        # A solo world grows a seat for the bot; its host still advances the day.
        world.max_players = active_players + 1

    user = UserDB(
        username=f"bot-{secrets.token_hex(5)}",
        email=f"bot-{secrets.token_hex(8)}@bots.llmfed.invalid",
        password_hash="!bot-account-no-password",
        role="player",
        api_key=None,
    )
    db.add(user)
    db.flush()
    if federation is not None:
        federation.is_npc = False
        player = PlayerDB(user_id=user.id, world_id=world.id, player_type="promoter", federation_id=federation.id)
        db.add(player)
    else:
        player = stage_player(
            db, user.id, world.id, "promoter",
            federation_name=(federation_name or f"{name} Wrestling").strip()[:100],
            federation_description=f"A promotion run by {name}, an AI promoter.",
        )
    db.flush()
    token = new_token()
    seat = BotSeatDB(
        world_id=world.id, user_id=user.id, player_id=player.id, created_by_user_id=host_user_id,
        name=name, token_hash=hash_token(token), token_hint=token[:10],
    )
    db.add(seat)
    db.flush()
    return seat, token


def get_seat(db: Session, world_id: str, seat_id: str) -> BotSeatDB:
    seat = db.query(BotSeatDB).filter(BotSeatDB.id == seat_id, BotSeatDB.world_id == world_id).first()
    if seat is None:
        raise BotSeatError("Bot seat not found")
    return seat


def rotate_token(db: Session, seat: BotSeatDB) -> str:
    if seat.revoked_at is not None:
        raise BotSeatError("This bot seat was removed")
    token = new_token()
    seat.token_hash = hash_token(token)
    seat.token_hint = token[:10]
    db.flush()
    return token


def revoke_seat(db: Session, seat: BotSeatDB) -> BotSeatDB:
    """Remove the bot: its token stops working and its federation goes back to being AI-run."""
    if seat.revoked_at is not None:
        return seat
    seat.revoked_at = _now()
    player = db.get(PlayerDB, seat.player_id)
    if player is not None:
        player.is_active = False
        if player.federation_id:
            fed = db.get(GameFederationDB, player.federation_id)
            if fed is not None:
                fed.is_npc = True
    user = db.get(UserDB, seat.user_id)
    if user is not None:
        user.is_active = False
    db.flush()
    return seat


def describe(db: Session, seat: BotSeatDB) -> Dict[str, Any]:
    player = db.get(PlayerDB, seat.player_id)
    fed = db.get(GameFederationDB, player.federation_id) if player and player.federation_id else None
    return {
        "id": seat.id,
        "name": seat.name,
        "federation_id": fed.id if fed else None,
        "federation_name": fed.name if fed else None,
        "token_hint": seat.token_hint,
        "last_used_at": seat.last_used_at.isoformat() if seat.last_used_at else None,
        "revoked_at": seat.revoked_at.isoformat() if seat.revoked_at else None,
        "created_at": seat.created_at.isoformat() if seat.created_at else None,
    }


# ---------------------------------------------------------------------------
# Signing in with a token, and what it may do
# ---------------------------------------------------------------------------

def seat_for_token(db: Session, token: str) -> Optional[BotSeatDB]:
    if not token or not token.startswith(TOKEN_PREFIX):
        return None
    return db.query(BotSeatDB).filter(
        BotSeatDB.token_hash == hash_token(token), BotSeatDB.revoked_at.is_(None),
    ).first()


_ID = r"[^/]+"


# A promoter's moves on their own promotion, under /game/federations/{their federation}/.
_FEDERATION_MOVES: tuple = (
    ({"POST"}, rf"scouting-shortlist(/{_ID}/scout)?"),
    ({"DELETE"}, rf"(scouting-shortlist|show-presets)/{_ID}"),
    ({"POST"}, r"shows|talks|deals|vignettes|feud-templates|briefcase/cash-in"),
    ({"PUT"}, r"vision|locker-culture"),
    ({"POST"}, r"vision/regenerate"),
    ({"POST"}, rf"championships(/{_ID}/(split|revive|retire|vacate|award))?"),
    ({"PATCH"}, rf"championships/{_ID}"),
    ({"POST"}, rf"wrestlers(/{_ID}/repackage)?"),
    ({"PATCH"}, rf"wrestlers/{_ID}"),
    ({"POST"}, rf"injuries/{_ID}|storylines/{_ID}/handshake|tag-teams(/{_ID}/(name|disband))?"),
    ({"PATCH"}, rf"tag-teams/{_ID}"),
    ({"POST"}, rf"mentorships(/{_ID}/end)?"),
    ({"PUT"}, r"business/levers"),
    ({"POST"}, r"business/(tv|sponsors)"),
    ({"PUT"}, r"franchise/(guidance|orders)"),
    ({"POST"}, rf"franchise/(orders|decisions/{_ID}/answer)"),
    ({"DELETE"}, rf"franchise/orders/{_ID}"),
    ({"POST"}, r"owner-targets/argue|show-scouts|contest(/save)?|crowdfund(/quote)?|festival/booth"),
    ({"PUT"}, r"kayfabe|persona|cup|ring|rookie-draft|commentary-team"),
    ({"POST"}, r"pacts"),
    ({"PUT", "DELETE"}, rf"pacts/{_ID}|sealed-bids/{_ID}"),
    ({"POST"}, rf"road-agents|second-careers/{_ID}|festival/shows/{_ID}"),
    ({"DELETE"}, rf"road-agents/{_ID}|writers/{_ID}"),
    ({"POST"}, rf"writers/{_ID}|writers/pitches/{_ID}|couples(/{_ID}/(rival|split))?"),
    ({"PUT"}, rf"writers/{_ID}/rest|name-rights/{_ID}|touring-title/challenger"),
    ({"POST"}, rf"name-rights/{_ID}/(buy|new-name)|touring-title(/(join|leave))?"),
)

# Moves on one show, wrestler, deal and so on. Each route checks the thing is the caller's own.
_OWN_THING_MOVES: tuple = (
    ({"POST"}, rf"intents/{_ID}/resolve"),
    ({"POST"}, rf"incidents/{_ID}/respond"),
    ({"POST"}, rf"renewals/{_ID}/(accept|accept-counter|counter|offer|release|walk)"),
    ({"POST"}, rf"deals/{_ID}/(accept|decline|withdraw)"),
    ({"POST"}, rf"shows/{_ID}/(angles|card-draft|card-draft/book|celebrity|copy-last-card|interviews"
               r"|matches|preset|promos)"),
    ({"PATCH"}, rf"shows/{_ID}/(card/order|segments/{_ID})"),
    ({"DELETE"}, rf"shows/{_ID}/(celebrity|segments/{_ID})"),
    ({"PATCH"}, rf"stables/{_ID}(/members/{_ID}/role)?"),
    ({"POST"}, rf"stables/{_ID}/members"),
    ({"DELETE"}, rf"stables/{_ID}/members/{_ID}"),
    ({"PATCH"}, rf"storylines/{_ID}"),
    ({"DELETE"}, rf"(manager-bonds|vignettes)/{_ID}"),
    ({"POST"}, rf"managers/{_ID}/promo"),
    ({"PUT", "DELETE"}, rf"wrestlers/{_ID}/follow"),
    ({"POST"}, rf"life-events/{_ID}/respond|matches/{_ID}/booth|shows/{_ID}/commission/licence"),
    ({"PUT"}, rf"wrestlers/{_ID}/(moves|persona)|matches/{_ID}/my-stars|shows/{_ID}/(benefit|commission|matches/{_ID}/road-agent)"),
    ({"PATCH"}, rf"wrestlers/{_ID}/career/memories/{_ID}"),
    ({"DELETE"}, rf"shows/{_ID}/benefit"),
)

# Moves in the seat's own world, under /game/worlds/{world}/. They act for the caller's promotion.
_WORLD_MOVES: tuple = (
    ({"POST"}, r"actions|digest/seen|first-month/dismiss|manager-bonds|managers|promos|stables|storylines"),
    ({"POST"}, rf"promo-battles(/{_ID}/answer)?"),
    ({"POST", "DELETE"}, r"ready"),
    ({"PUT", "DELETE"}, rf"pickem/shows/{_ID}/matches/{_ID}"),
    ({"POST"}, rf"live/{_ID}/(start|next|audible|react|trouble)"),
    ({"PUT"}, rf"season/awards/{_ID}/vote"),
    ({"POST"}, r"season/challenges"),
    ({"DELETE"}, rf"season/challenges/{_ID}"),
    ({"PUT"}, rf"career/pitches/{_ID}"),
    ({"POST"}, r"school|school/scouting"),
    ({"PUT"}, r"school/(level|coach)"),
    ({"POST"}, rf"school/trainees/{_ID}/(enroll|call-up)"),
    ({"DELETE"}, rf"school/trainees/{_ID}"),
    ({"POST", "DELETE"}, r"brands"),
    ({"PUT"}, rf"brands/{_ID}|brand-roster/{_ID}(/protect)?|brand-titles/{_ID}|brand-ppvs/{_ID}"),
    ({"POST"}, r"brand-trades"),
    ({"POST"}, rf"press/(leaks|conferences/{_ID}/answers)"),
    ({"POST"}, rf"rivals/{_ID}/talks|rivals/invasions(/{_ID}/(call-off|response))?"),
    ({"POST"}, rf"skips/{_ID}/(agree|decline)"),
    ({"PUT"}, rf"eras/{_ID}/(estate|heir)"),
    ({"POST"}, rf"rivals/calls/{_ID}/answer|contests/{_ID}/vote|fantasy/swap"),
    ({"PUT"}, r"fantasy"),
    ({"PUT", "DELETE"}, rf"follows/{_ID}/{_ID}"),
)

# Every write route a bot seat is refused on purpose, by the route's own path. A new write route has
# to be allowed above or listed here: tests/test_bot_seats.py fails until someone decides.
REFUSED_MOVES: Dict[str, str] = {
    "accounts, joining and starting worlds": (
        r"/game/auth/.*|/game/(new-game|worlds|players)|/game/notifications/.*|/game/worlds/\{world_id\}/spectators.*"),
    "the host's own controls": (
        r"/game/worlds/\{world_id\}/(invites.*|bots.*|bot-settings|turn|league|league-clock|llm-settings|llm-test|tick"
        r"|advance(/stop)?|chat-channel.*|sandbox.*|skips|skips/\{skip_id\}/resume|eras|eras/\{run_id\}(/(go|stop|return))?)"
        r"|/game/deals/\{deal_id\}/host|/scheduler/.*"),
    "checkpoints and rewinds": r"/game/snapshots.*",
    "seats that aren't a promotion's owner": (
        r"/game/worlds/\{world_id\}/(career/\{wrestler_id\}/.*|my-manager/.*|booker/.*|campaign/next)"),
    "extras that spend the world's AI or stand outside the league": (
        r"/game/federations/\{federation_id\}/(assistant|roster/import|bake-off(/stop)?)"
        r"|/game/shows/\{show_id\}/(interviews/draft|revoice/\{match_id\})"
        r"|/game/worlds/\{world_id\}/dream-(matches|supercards)|/game/puzzle"),
    "the old agent simulator": r"/agents.*|/federations.*|/engine/.*|/prompter/.*|/metrics/.*",
}


def _write_patterns(world_id: str, federation_id: str) -> List[tuple[set, re.Pattern]]:
    w, f = re.escape(world_id), re.escape(federation_id)
    rules = [(methods, rf"/game/federations/{f}/({tail})") for methods, tail in _FEDERATION_MOVES]
    rules += [(methods, rf"/game/({tail})") for methods, tail in _OWN_THING_MOVES]
    rules += [(methods, rf"/game/worlds/{w}/({tail})") for methods, tail in _WORLD_MOVES]
    rules += [
        ({"PUT"}, r"/game/bot/notes"),
        ({"POST"}, rf"/game/worlds/{w}/federations/{f}/(talent-offers|tournaments"
                   rf"|tournaments/crowns|tournaments/{_ID}/bouts/{_ID}/book)"),
        ({"POST"}, rf"/worlds/{w}/federations/{f}/ppv-calendar(/{_ID}/show)?"),
        ({"PATCH", "DELETE"}, rf"/worlds/{w}/federations/{f}/ppv-calendar/{_ID}"),
    ]
    return [(methods, re.compile(pattern + r"/?")) for methods, pattern in rules]


def _read_patterns(world_id: str, federation_id: Optional[str]) -> List[re.Pattern]:
    w = re.escape(world_id)
    rules = [
        r"/game/bot/me",
        r"/game/bot/moves",
        rf"/game/worlds/{w}",
        rf"/game/worlds/{w}/(actions|actions/{_ID}|brands|digest|dream-matches|dream-matches/roster"
        rf"|dream-matches/{_ID}|federations|first-month|free-agents|history|league|live|live/{_ID}"
        rf"|manager-bonds|managers|my-player|narrative|news|pickem|pickem/shows/{_ID}|press"
        rf"|promo-battles|promo-battles/{_ID}|promotion-war|records|rivals|scenario|school|season"
        rf"|social|stables|storylines|timelines|turn|wrestlers)",
        rf"/worlds/{w}/(shows|ppv-calendar)",
        rf"/game/analytics/world/{w}/(summary|wrestler/{_ID}|match-quality|head-to-head|leaderboard)",
        rf"/game/shows/{_ID}/(card|interviews)",
        rf"/game/wrestlers/{_ID}(/(career|intents|manager|page|renewal|stable))?",
        rf"/game/matches/{_ID}(/play-by-play)?",
        rf"/game/championships/{_ID}/history",
    ]
    if federation_id:
        f = re.escape(federation_id)
        rules.extend([
            rf"/game/federations/{f}",
            rf"/game/federations/{f}/(assistant|briefcase|business|championships|deals|identity"
            rf"|incidents|intents|merch|renewals|roster|roster/export|scouting-shortlist"
            rf"|show-presets|shows|talks|venues|vision|workshop)",
            rf"/game/worlds/{w}/federations/{f}/(audience|audience/current|talent-offers"
            rf"|tournaments|tournaments/{_ID})",
            rf"/game/analytics/world/{w}/federation/{f}",
        ])
    return [re.compile(pattern + r"/?") for pattern in rules]


def allowed(method: str, path: str, world_id: str, federation_id: Optional[str]) -> bool:
    """Whether a bot seat's token may make this request."""
    method = method.upper()
    if method in ("GET", "HEAD"):
        return any(pattern.fullmatch(path) for pattern in _read_patterns(world_id, federation_id))
    if not federation_id:
        return False
    return any(method in methods and pattern.fullmatch(path)
               for methods, pattern in _write_patterns(world_id, federation_id))


def touch(db: Session, seat: BotSeatDB) -> None:
    seat.last_used_at = _now()


# ---------------------------------------------------------------------------
# The bot's private notes: kept here so an agent that loses its own memory can carry on
# ---------------------------------------------------------------------------

NOTES_MAX = 8000


def _notes_key(seat: BotSeatDB) -> str:
    return f"bot_notes:{seat.id}"


def notes(db: Session, seat: BotSeatDB) -> str:
    row = db.query(WorldStateDB).filter_by(world_id=seat.world_id, key=_notes_key(seat)).first()
    return row.value if row is not None and isinstance(row.value, str) else ""


def save_notes(db: Session, seat: BotSeatDB, text: str) -> str:
    row = db.query(WorldStateDB).filter_by(world_id=seat.world_id, key=_notes_key(seat)).first()
    if row is None:
        db.add(WorldStateDB(world_id=seat.world_id, key=_notes_key(seat), value=text))
    else:
        row.value = text
    db.flush()
    return text


# ---------------------------------------------------------------------------
# What a seat may do, listed for the agent
# ---------------------------------------------------------------------------

def moves(openapi: Dict[str, Any], world_id: str, federation_id: Optional[str], *,
          reads: bool = False, search: str = "") -> List[Dict[str, Any]]:
    """The routes this seat's token may call, with its own ids filled in, from the API's own description."""
    schemas = (openapi.get("components") or {}).get("schemas") or {}
    needle = search.strip().lower().rstrip("s")
    out = []
    for path, operations in (openapi.get("paths") or {}).items():
        mine = path.replace("{world_id}", world_id).replace("{federation_id}", federation_id or "{federation_id}")
        for method, operation in operations.items():
            if (method.upper() == "GET") != reads or method.upper() not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                continue
            if not allowed(method, mine, world_id, federation_id):
                continue
            about = (operation.get("description") or operation.get("summary") or "").strip().split("\n")[0]
            entry: Dict[str, Any] = {"method": method.upper(), "path": mine, "about": about}
            query = [p["name"] for p in operation.get("parameters") or [] if p.get("in") == "query"]
            if query:
                entry["query"] = query
            content = ((operation.get("requestBody") or {}).get("content") or {}).get("application/json") or {}
            ref = (content.get("schema") or {}).get("$ref")
            if ref:
                schema = schemas.get(ref.rsplit("/", 1)[-1]) or {}
                required = set(schema.get("required") or [])
                entry["body"] = {name: ("required" if name in required else "optional")
                                 for name in schema.get("properties") or {}}
            if needle and needle not in f"{mine} {about}".lower():
                continue
            out.append(entry)
    return out


# ---------------------------------------------------------------------------
# The bot's own view: one compact read of where its promotion stands
# ---------------------------------------------------------------------------

def state(db: Session, seat: BotSeatDB) -> Dict[str, Any]:
    from game_service import needs_you_service, promo_battle_service, turn_service

    world = db.get(WorldDB, seat.world_id)
    player = db.get(PlayerDB, seat.player_id)
    fed = db.get(GameFederationDB, player.federation_id) if player and player.federation_id else None
    roster: List[Dict[str, Any]] = []
    shows: List[Dict[str, Any]] = []
    titles: List[Dict[str, Any]] = []
    if fed is not None:
        contracts = db.query(ContractDB).filter(
            ContractDB.federation_id == fed.id, ContractDB.status == "active").all()
        for c in contracts:
            wr = db.get(GameWrestlerDB, c.wrestler_id)
            if wr is None:
                continue
            roster.append({
                "id": wr.id, "name": wr.name, "alignment": wr.alignment, "popularity": wr.popularity,
                "morale": wr.morale, "condition": wr.condition, "salary_weekly": c.salary_weekly,
                "contract_ends": c.end_date,
            })
        roster.sort(key=lambda r: -(r["popularity"] or 0))
        # A show whose day went by with nothing on it is never marked completed; it isn't upcoming either.
        for s in db.query(ShowDB).filter(
                ShowDB.federation_id == fed.id, ShowDB.is_completed.is_(False), ShowDB.is_canceled.isnot(True),
                ShowDB.game_date >= world.current_game_date).order_by(ShowDB.game_date).limit(5):
            shows.append({"id": s.id, "name": s.name, "game_date": s.game_date})
        for t in db.query(ChampionshipDB).filter(ChampionshipDB.federation_id == fed.id).all():
            holder = db.get(GameWrestlerDB, t.current_holder_id) if t.current_holder_id else None
            titles.append({"id": t.id, "name": t.name, "holder": holder.name if holder else None,
                           "holder_id": t.current_holder_id})

    my_ids = {r["id"] for r in roster}
    waiting = [promo_battle_service.describe(db, b, seat.user_id)
               for b in promo_battle_service.list_battles(db, seat.world_id)
               if b.status == "open" and b.opponent_wrestler_id in my_ids]
    turn = turn_service.status(db, world, player) if world is not None else None
    return {
        "bot": {"id": seat.id, "name": seat.name},
        "world": {"id": world.id, "name": world.name, "game_date": world.current_game_date,
                  "tick": world.current_tick, "shared": bool(world.is_multiplayer)} if world else None,
        "federation": {"id": fed.id, "name": fed.name, "budget": fed.budget, "prestige": fed.prestige}
        if fed else None,
        "roster": roster,
        "upcoming_shows": shows,
        "titles": titles,
        "needs_you": needs_you_service.build(db, world, player) if world is not None and player is not None else None,
        "promo_battles_waiting": waiting,
        "your_notes": notes(db, seat),
        "turn": turn,
        "uses_world_ai": uses_world_ai(world),
        "you_cannot": [
            "advance the day directly (mark yourself ready in a shared world)",
            "change world settings, AI spend, invites or checkpoints",
            "join or start other worlds, or touch accounts",
        ],
    }
