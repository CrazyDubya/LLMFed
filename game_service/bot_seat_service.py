"""Bot seats: an outside AI agent plays a promoter seat in one world.

The host of a world adds a bot seat. The seat is an ordinary promoter player
with its own federation, owned by a bot account that nobody can sign in to.
The agent acts through the normal API with an ``X-Bot-Token`` header. The
token works only for that seat:

* reads (``GET``) of the game, which the usual world checks keep to its world;
* a promoter's moves for its own federation: booking shows and matches,
  signing talent, renewals, talks, storylines, promo battles, and the ready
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


from models.game_models import (
    BotSeatDB, ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, ShowDB, UserDB, WorldDB,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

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

async def active_seats(db: AsyncSession, world_id: str) -> List[BotSeatDB]:
    return list((await db.scalars(select(BotSeatDB).where(BotSeatDB.world_id == world_id, BotSeatDB.revoked_at.is_(None)).order_by(BotSeatDB.created_at))).all())


async def create_seat(db: AsyncSession, world: WorldDB, host_user_id: str, name: str,
                federation_name: Optional[str] = None) -> tuple[BotSeatDB, str]:
    """Add a bot seat with its own federation. Returns the seat and its token (shown once)."""
    from game_service.world_service import stage_player

    name = (name or "").strip()[:NAME_MAX]
    if not name:
        raise BotSeatError("Give the bot a name")
    if len(await active_seats(db, world.id)) >= MAX_BOTS_PER_WORLD:
        raise BotSeatError(f"A world can have at most {MAX_BOTS_PER_WORLD} bot seats")

    active_players = (await db.scalar(select(func.count()).select_from(PlayerDB).where(PlayerDB.world_id == world.id, PlayerDB.is_active)) or 0)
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
    await db.flush()
    player = await stage_player(
        db, user.id, world.id, "promoter",
        federation_name=(federation_name or f"{name} Wrestling").strip()[:100],
        federation_description=f"A promotion run by {name}, an AI promoter.",
    )
    await db.flush()
    token = new_token()
    seat = BotSeatDB(
        world_id=world.id, user_id=user.id, player_id=player.id, created_by_user_id=host_user_id,
        name=name, token_hash=hash_token(token), token_hint=token[:10],
    )
    db.add(seat)
    await db.flush()
    return seat, token


async def get_seat(db: AsyncSession, world_id: str, seat_id: str) -> BotSeatDB:
    seat = (await db.scalars(select(BotSeatDB).where(BotSeatDB.id == seat_id, BotSeatDB.world_id == world_id))).first()
    if seat is None:
        raise BotSeatError("Bot seat not found")
    return seat


async def rotate_token(db: AsyncSession, seat: BotSeatDB) -> str:
    if seat.revoked_at is not None:
        raise BotSeatError("This bot seat was removed")
    token = new_token()
    seat.token_hash = hash_token(token)
    seat.token_hint = token[:10]
    await db.flush()
    return token


async def revoke_seat(db: AsyncSession, seat: BotSeatDB) -> BotSeatDB:
    """Remove the bot: its token stops working and its federation goes back to being AI-run."""
    if seat.revoked_at is not None:
        return seat
    seat.revoked_at = _now()
    player = await db.get(PlayerDB, seat.player_id)
    if player is not None:
        player.is_active = False
        if player.federation_id:
            fed = await db.get(GameFederationDB, player.federation_id)
            if fed is not None:
                fed.is_npc = True
    user = await db.get(UserDB, seat.user_id)
    if user is not None:
        user.is_active = False
    await db.flush()
    return seat


async def describe(db: AsyncSession, seat: BotSeatDB) -> Dict[str, Any]:
    player = await db.get(PlayerDB, seat.player_id)
    fed = await db.get(GameFederationDB, player.federation_id) if player and player.federation_id else None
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

async def seat_for_token(db: AsyncSession, token: str) -> Optional[BotSeatDB]:
    if not token or not token.startswith(TOKEN_PREFIX):
        return None
    return (await db.scalars(select(BotSeatDB).where(BotSeatDB.token_hash == hash_token(token), BotSeatDB.revoked_at.is_(None)))).first()


_ID = r"[^/]+"


def _write_patterns(world_id: str, federation_id: str) -> List[tuple[set, re.Pattern]]:
    w, f = re.escape(world_id), re.escape(federation_id)
    rules = [
        ({"POST"}, rf"/game/federations/{f}/(scouting-shortlist|shows|talks|vision|vision/regenerate)"),
        ({"PUT"}, rf"/game/federations/{f}/vision"),
        ({"DELETE"}, rf"/game/federations/{f}/(scouting-shortlist|show-presets)/{_ID}"),
        ({"POST"}, rf"/game/intents/{_ID}/resolve"),
        ({"POST"}, rf"/game/renewals/{_ID}/(accept|accept-counter|counter|offer|release|walk)"),
        ({"POST"}, rf"/game/shows/{_ID}/(card-draft|card-draft/book|matches|preset|promos)"),
        ({"PATCH"}, rf"/game/shows/{_ID}/card/order"),
        ({"DELETE"}, rf"/game/shows/{_ID}/segments/{_ID}"),
        ({"PATCH"}, rf"/game/stables/{_ID}(/members/{_ID}/role)?"),
        ({"POST"}, rf"/game/stables/{_ID}/members"),
        ({"DELETE"}, rf"/game/stables/{_ID}/members/{_ID}"),
        ({"PATCH"}, rf"/game/storylines/{_ID}"),
        ({"DELETE"}, rf"/game/manager-bonds/{_ID}"),
        ({"POST"}, rf"/game/worlds/{w}/(actions|digest/seen|manager-bonds|managers|promos|stables|storylines"
                   rf"|promo-battles|promo-battles/{_ID}/answer)"),
        ({"POST", "DELETE"}, rf"/game/worlds/{w}/ready"),
        ({"POST"}, rf"/game/worlds/{w}/federations/{f}/(talent-offers|tournaments"
                   rf"|tournaments/{_ID}/bouts/{_ID}/book)"),
        ({"POST"}, rf"/worlds/{w}/federations/{f}/ppv-calendar(/{_ID}/show)?"),
    ]
    return [(methods, re.compile(pattern + r"/?")) for methods, pattern in rules]


_READ_DENIED = re.compile(r"/game/(auth|snapshots|bots/manage)(/.*)?|/game/worlds/[^/]+/(bots|invites)(/.*)?")


def allowed(method: str, path: str, world_id: str, federation_id: Optional[str]) -> bool:
    """Whether a bot seat's token may make this request."""
    method = method.upper()
    if method in ("GET", "HEAD"):
        if _READ_DENIED.fullmatch(path):
            return False
        return path.startswith("/game/") or path.startswith("/worlds/")
    if not federation_id:
        return False
    return any(method in methods and pattern.fullmatch(path)
               for methods, pattern in _write_patterns(world_id, federation_id))


def touch(db: AsyncSession, seat: BotSeatDB) -> None:
    seat.last_used_at = _now()


# ---------------------------------------------------------------------------
# The bot's own view: one compact read of where its promotion stands
# ---------------------------------------------------------------------------

async def state(db: AsyncSession, seat: BotSeatDB) -> Dict[str, Any]:
    from game_service import promo_battle_service, turn_service

    world = await db.get(WorldDB, seat.world_id)
    player = await db.get(PlayerDB, seat.player_id)
    fed = await db.get(GameFederationDB, player.federation_id) if player and player.federation_id else None
    roster: List[Dict[str, Any]] = []
    shows: List[Dict[str, Any]] = []
    titles: List[Dict[str, Any]] = []
    if fed is not None:
        contracts = list((await db.scalars(select(ContractDB).where(ContractDB.federation_id == fed.id, ContractDB.status == "active"))).all())
        for c in contracts:
            wr = await db.get(GameWrestlerDB, c.wrestler_id)
            if wr is None:
                continue
            roster.append({
                "id": wr.id, "name": wr.name, "alignment": wr.alignment, "popularity": wr.popularity,
                "morale": wr.morale, "condition": wr.condition, "salary_weekly": c.salary_weekly,
                "contract_ends": c.end_date,
            })
        roster.sort(key=lambda r: -(r["popularity"] or 0))
        for s in await db.scalars(select(ShowDB).where(ShowDB.federation_id == fed.id, ShowDB.is_completed.is_(False)).order_by(ShowDB.game_date).limit(5)):
            shows.append({"id": s.id, "name": s.name, "game_date": s.game_date})
        for t in list((await db.scalars(select(ChampionshipDB).where(ChampionshipDB.federation_id == fed.id))).all()):
            holder = await db.get(GameWrestlerDB, t.current_holder_id) if t.current_holder_id else None
            titles.append({"id": t.id, "name": t.name, "holder": holder.name if holder else None,
                           "holder_id": t.current_holder_id})

    my_ids = {r["id"] for r in roster}
    waiting = [await promo_battle_service.describe(db, b, seat.user_id)
               for b in await promo_battle_service.list_battles(db, seat.world_id)
               if b.status == "open" and b.opponent_wrestler_id in my_ids]
    turn = await turn_service.status(db, world, player) if world is not None else None
    return {
        "bot": {"id": seat.id, "name": seat.name},
        "world": {"id": world.id, "name": world.name, "game_date": world.current_game_date,
                  "tick": world.current_tick, "shared": bool(world.is_multiplayer)} if world else None,
        "federation": {"id": fed.id, "name": fed.name, "budget": fed.budget, "prestige": fed.prestige}
        if fed else None,
        "roster": roster,
        "upcoming_shows": shows,
        "titles": titles,
        "promo_battles_waiting": waiting,
        "turn": turn,
        "uses_world_ai": uses_world_ai(world),
        "you_cannot": [
            "advance the day directly (mark yourself ready in a shared world)",
            "change world settings, AI spend, invites or checkpoints",
            "join or start other worlds, or touch accounts",
        ],
    }
