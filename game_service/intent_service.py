"""Wrestler intents: turn what a wrestler wants into a request a booker answers.

Character agency (``character_agent.tick_character_agency``) picks an action
for a wrestler each day with a small chance. Actions that ask the booker for
something (a title shot, a match, a feud, an alliance) become a
:class:`~models.intent_models.WrestlerIntentDB` through :data:`INTENT_MAP`.
Flavor actions (promos, training, tirades) keep their stat effects and make no
request.

Caps keep cards from flooding: one open request per wrestler and a weekly cap
per federation (see ``lifecycle_constants``). Pending requests expire after
``INTENT_EXPIRY_DAYS``. This works the same with the LLM on or off.
"""

from __future__ import annotations

import logging
import random
from datetime import datetime, timedelta
from typing import Dict, Iterable, List, Optional


from game_service.lifecycle_constants import (
    INTENT_DENY_MORALE_BASE,
    INTENT_DENY_MORALE_EGO_DIVISOR,
    INTENT_DENY_MORALE_POLITICS_DIVISOR,
    INTENT_EXPIRE_MORALE_PENALTY,
    INTENT_EXPIRY_DAYS,
    INTENT_GRANT_THRESHOLD,
    INTENT_MAX_OPEN_PER_WRESTLER,
    INTENT_MAX_PER_FED_PER_WEEK,
    INTENT_PIPELINE_BONUS,
    INTENT_PUSH_SCORES,
    INTENT_TITLE_SHOT_PENALTY,
)
from models.game_models import (
    BookingVisionDB,
    ChampionshipDB,
    ContractDB,
    GameFederationDB,
    GameWrestlerDB,
    WrestlerBackstoryDB,
    WrestlerHistoryDB,
    WrestlerIntentDB,
    WrestlerPushDB,
    WrestlerStatsDB,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# Career asks (raise, release, time off, gimmick change, booking complaint)
# live in game_service.career_asks.
CAREER_TYPES = ("raise_request", "release_request", "time_off", "gimmick_change", "booking_complaint")
INTENT_TYPES = ("match_request", "challenge", "title_shot", "feud_proposal", "alliance_proposal") + CAREER_TYPES
TARGETED_TYPES = ("challenge", "feud_proposal", "alliance_proposal")
STATUSES = ("pending", "granted", "denied", "expired", "fulfilled")
# Granted requests of these types wait for a show; the others are settled on grant.
MATCH_TYPES = ("match_request", "challenge", "title_shot", "booking_complaint")
OPEN_STATUSES = ("pending", "granted")
SOURCES = ("agent", "player")

# Character agency action -> intent type. Actions not listed are flavor only.
INTENT_MAP: Dict[str, str] = {
    "demand_title_shot": "title_shot",
    "issue_open_challenge": "match_request",
    "demand_stipulation_match": "challenge",
    "challenge_someone_above": "challenge",
    "call_out_specific_rival": "feud_proposal",
    "form_alliance": "alliance_proposal",
}

# Same display names the hardcore booking style uses.
DEFAULT_STIPULATIONS = ("No DQ", "Street Fight", "Steel Cage", "Ladder", "Tables")


def _parse(date: str) -> datetime:
    return datetime.strptime(date, "%Y-%m-%d")


def _days_before(date: str, days: int) -> str:
    return (_parse(date) - timedelta(days=days)).strftime("%Y-%m-%d")


async def active_federation_id(db: AsyncSession, world_id: str, wrestler_id: str) -> Optional[str]:
    contract = (await db.scalars(select(ContractDB).where(ContractDB.world_id == world_id, ContractDB.wrestler_id == wrestler_id, ContractDB.status == "active"))).first()
    return contract.federation_id if contract else None


async def roster(db: AsyncSession, world_id: str, federation_id: str) -> List[GameWrestlerDB]:
    """Active, uninjured wrestlers under contract with the federation."""
    ids = [c.wrestler_id for c in list((await db.execute(select(ContractDB.wrestler_id).where(ContractDB.world_id == world_id, ContractDB.federation_id == federation_id, ContractDB.status == "active"))).all())]
    if not ids:
        return []
    return list((await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.id.in_(ids), GameWrestlerDB.is_active, GameWrestlerDB.is_injured.is_(False)).order_by(GameWrestlerDB.id))).all())


async def open_intent_count(db: AsyncSession, wrestler_id: str) -> int:
    return (await db.scalar(select(func.count()).select_from(WrestlerIntentDB).where(WrestlerIntentDB.wrestler_id == wrestler_id, WrestlerIntentDB.status.in_(OPEN_STATUSES))) or 0)


async def weekly_count(db: AsyncSession, federation_id: str, game_date: str) -> int:
    since = _days_before(game_date, 6)
    return (await db.scalar(select(func.count()).select_from(WrestlerIntentDB).where(WrestlerIntentDB.federation_id == federation_id, WrestlerIntentDB.created_date >= since, WrestlerIntentDB.created_date <= game_date)) or 0)


async def create_intent(
    db: AsyncSession,
    world_id: str,
    wrestler_id: str,
    intent_type: str,
    game_date: str,
    *,
    federation_id: Optional[str] = None,
    target_wrestler_id: Optional[str] = None,
    championship_id: Optional[str] = None,
    payload: Optional[dict] = None,
    source: str = "agent",
    enforce_caps: bool = True,
) -> Optional[WrestlerIntentDB]:
    """Record a request. Returns None when a cap or a missing contract blocks it."""
    if intent_type not in INTENT_TYPES:
        raise ValueError(f"Unknown intent type: {intent_type}")
    if source not in SOURCES:
        raise ValueError(f"Unknown intent source: {source}")
    if intent_type in TARGETED_TYPES and not target_wrestler_id:
        raise ValueError(f"{intent_type} needs a target wrestler")
    if target_wrestler_id == wrestler_id:
        raise ValueError("A wrestler cannot target themselves")
    federation_id = federation_id or await active_federation_id(db, world_id, wrestler_id)
    if not federation_id:
        return None
    if enforce_caps:
        if await open_intent_count(db, wrestler_id) >= INTENT_MAX_OPEN_PER_WRESTLER:
            return None
        if await weekly_count(db, federation_id, game_date) >= INTENT_MAX_PER_FED_PER_WEEK:
            return None
    intent = WrestlerIntentDB(
        world_id=world_id,
        federation_id=federation_id,
        wrestler_id=wrestler_id,
        intent_type=intent_type,
        target_wrestler_id=target_wrestler_id,
        championship_id=championship_id,
        payload=dict(payload or {}),
        source=source,
        status="pending",
        created_date=game_date,
    )
    db.add(intent)
    await db.flush()
    await _alert_booker(db, intent)
    return intent


async def _alert_booker(db: AsyncSession, intent: WrestlerIntentDB) -> None:
    """A player-run federation hears about new Locker Room requests, once per game day."""
    from game_service import notification_service
    if not await is_player_run(db, intent.federation_id):
        return
    wrestler = await db.get(GameWrestlerDB, intent.wrestler_id)
    await notification_service.safely(
        notification_service.notify_players, db, intent.world_id, "request", "New Locker Room requests",
        f"{wrestler.name if wrestler else 'A wrestler'} asked for a {_label(intent)}. "
        "Requests left unanswered expire.",
        federation_ids=[intent.federation_id], link=notification_service.LOCKER_ROOM,
        key=f"request:{intent.federation_id}:{intent.created_date}",
    )


async def _alert_wrestler(db: AsyncSession, intent: WrestlerIntentDB, decision: str) -> None:
    """A wrestler player hears their booker's answer."""
    from game_service import notification_service
    if (intent.payload or {}).get("booker_talk") and intent.resolved_date == intent.created_date:
        return  # an AI booker answered while they were talking; they saw it
    word = "yes" if decision == "grant" else "no"
    await notification_service.safely(
        notification_service.notify_players, db, intent.world_id, "answer",
        f"Your booker said {word} to your {_label(intent)}",
        intent.resolution_note or "", wrestler_ids=[intent.wrestler_id],
        link=notification_service.WRESTLER, key=f"answer:{intent.id}",
    )


# -- Picking targets for agency actions ---------------------------------------

async def _top_title_for(db: AsyncSession, world_id: str, federation_id: str,
                   wrestler: GameWrestlerDB) -> Optional[ChampionshipDB]:
    titles = list((await db.scalars(select(ChampionshipDB).where(ChampionshipDB.world_id == world_id, ChampionshipDB.federation_id == federation_id, ChampionshipDB.is_active.is_(True), ChampionshipDB.is_tag_team.is_(False)).order_by(ChampionshipDB.prestige.desc(), ChampionshipDB.id))).all())
    for title in titles:
        if title.current_holder_id == wrestler.id:
            continue
        if title.weight_class and wrestler.weight_class and title.weight_class != wrestler.weight_class \
                and title.weight_class not in ("open", "any"):
            continue
        return title
    return None


def _pick_above(wrestler: GameWrestlerDB, others: Iterable[GameWrestlerDB]) -> Optional[GameWrestlerDB]:
    above = sorted((o for o in others if o.popularity > wrestler.popularity),
                   key=lambda o: (o.popularity, o.id))
    return above[0] if above else None


def _pick_near(wrestler: GameWrestlerDB, others: Iterable[GameWrestlerDB], *,
               same_alignment: bool) -> Optional[GameWrestlerDB]:
    pool = [o for o in others if (o.alignment == wrestler.alignment) == same_alignment]
    if not pool:
        return None
    pool.sort(key=lambda o: (abs(o.popularity - wrestler.popularity), o.id))
    return random.choice(pool[:3])


async def intent_from_action(
    db: AsyncSession,
    world_id: str,
    wrestler: GameWrestlerDB,
    action: str,
    game_date: str,
    *,
    rival_id: Optional[str] = None,
    reasoning: str = "",
) -> Optional[WrestlerIntentDB]:
    """Turn an agency action into a request, or None for flavor actions and capped ones."""
    intent_type = INTENT_MAP.get(action)
    if intent_type is None:
        return None
    if wrestler.is_npc is False:
        return None  # A player's wrestler makes their own requests.
    federation_id = await active_federation_id(db, world_id, wrestler.id)
    if not federation_id:
        return None
    payload = {"action": action}
    if reasoning:
        payload["reasoning"] = reasoning[:500]
    target_id = None
    championship_id = None
    others = [w for w in await roster(db, world_id, federation_id) if w.id != wrestler.id]

    if intent_type == "title_shot":
        title = await _top_title_for(db, world_id, federation_id, wrestler)
        if title is None:
            return None
        championship_id = title.id
    elif action == "demand_stipulation_match":
        if not rival_id or rival_id not in {o.id for o in others}:
            return None
        target_id = rival_id
        payload["stipulation"] = random.choice(DEFAULT_STIPULATIONS)
    elif action == "challenge_someone_above":
        target = _pick_above(wrestler, others)
        if target is None:
            return None
        target_id = target.id
    elif intent_type == "feud_proposal":
        target = _pick_near(wrestler, others, same_alignment=False)
        if target is None:
            return None
        target_id = target.id
    elif intent_type == "alliance_proposal":
        target = _pick_near(wrestler, others, same_alignment=True)
        if target is None:
            return None
        target_id = target.id

    return await create_intent(
        db, world_id, wrestler.id, intent_type, game_date,
        federation_id=federation_id,
        target_wrestler_id=target_id,
        championship_id=championship_id,
        payload=payload,
        source="agent",
    )


# -- Housekeeping --------------------------------------------------------------

async def expire_intents(db: AsyncSession, world_id: str, game_date: str) -> List[WrestlerIntentDB]:
    """Mark pending requests older than INTENT_EXPIRY_DAYS as expired."""
    cutoff = _days_before(game_date, INTENT_EXPIRY_DAYS)
    stale = list((await db.scalars(select(WrestlerIntentDB).where(WrestlerIntentDB.world_id == world_id, WrestlerIntentDB.status == "pending", WrestlerIntentDB.created_date <= cutoff).order_by(WrestlerIntentDB.created_date, WrestlerIntentDB.id))).all())
    for intent in stale:
        intent.status = "expired"
        intent.resolved_date = game_date
        intent.resolution_note = "No answer from the booker"
        wrestler = await db.get(GameWrestlerDB, intent.wrestler_id)
        if wrestler is not None:
            _lower_morale(wrestler, INTENT_EXPIRE_MORALE_PENALTY)
            if intent.intent_type in CAREER_TYPES:
                from game_service import career_asks
                await career_asks.ignored(db, intent, wrestler)
            _history(db, intent, wrestler, "request_ignored", game_date,
                     f"{wrestler.name}'s {_label(intent)} went unanswered")
    if stale:
        await db.flush()
    return stale


async def list_intents(db: AsyncSession, *, federation_id: Optional[str] = None,
                 wrestler_id: Optional[str] = None,
                 statuses: Optional[Iterable[str]] = None) -> List[WrestlerIntentDB]:
    stmt = select(WrestlerIntentDB)
    if federation_id:
        stmt = stmt.where(WrestlerIntentDB.federation_id == federation_id)
    if wrestler_id:
        stmt = stmt.where(WrestlerIntentDB.wrestler_id == wrestler_id)
    if statuses:
        stmt = stmt.where(WrestlerIntentDB.status.in_(list(statuses)))
    return list((await db.scalars(stmt.order_by(WrestlerIntentDB.created_date.desc(), WrestlerIntentDB.id))).all())


def serialize(intent: WrestlerIntentDB, names: Optional[Dict[str, str]] = None) -> dict:
    names = names or {}
    return {
        "id": intent.id,
        "world_id": intent.world_id,
        "federation_id": intent.federation_id,
        "wrestler_id": intent.wrestler_id,
        "wrestler_name": names.get(intent.wrestler_id),
        "intent_type": intent.intent_type,
        "target_wrestler_id": intent.target_wrestler_id,
        "target_wrestler_name": names.get(intent.target_wrestler_id) if intent.target_wrestler_id else None,
        "championship_id": intent.championship_id,
        "payload": intent.payload or {},
        "source": intent.source,
        "status": intent.status,
        "created_date": intent.created_date,
        "resolved_date": intent.resolved_date,
        "resolution_note": intent.resolution_note,
    }


# -- Resolution ----------------------------------------------------------------

_LABELS = {
    "match_request": "match request",
    "challenge": "challenge",
    "title_shot": "title shot request",
    "feud_proposal": "feud pitch",
    "alliance_proposal": "alliance pitch",
    "raise_request": "raise request",
    "release_request": "release request",
    "time_off": "time off request",
    "gimmick_change": "gimmick change pitch",
    "booking_complaint": "booking complaint",
}


def _label(intent: WrestlerIntentDB) -> str:
    return _LABELS.get(intent.intent_type, intent.intent_type.replace("_", " "))


def _lower_morale(wrestler: GameWrestlerDB, amount: int) -> None:
    wrestler.morale = max(0, (wrestler.morale if wrestler.morale is not None else 75) - amount)


def _history(db: AsyncSession, intent: WrestlerIntentDB, wrestler: GameWrestlerDB,
             event_type: str, game_date: str, description: str) -> None:
    db.add(WrestlerHistoryDB(
        wrestler_id=wrestler.id,
        game_date=game_date,
        event_type=event_type,
        description=description,
        details={"intent_id": intent.id, "intent_type": intent.intent_type},
    ))


async def deny_morale_cost(db: AsyncSession, wrestler: GameWrestlerDB) -> int:
    """Morale lost on a denial: a little for everyone, more for big egos and politicians."""
    backstory = (await db.scalars(select(WrestlerBackstoryDB).filter_by(wrestler_id=wrestler.id))).first()
    ego = ((backstory.real_personality or {}).get("ego") if backstory else None)
    if not isinstance(ego, (int, float)):
        ego = 50
    stats = (await db.scalars(select(WrestlerStatsDB).filter_by(wrestler_id=wrestler.id))).first()
    politics = stats.backstage_politics if stats and stats.backstage_politics is not None else 50
    return (INTENT_DENY_MORALE_BASE
            + int(ego) // INTENT_DENY_MORALE_EGO_DIVISOR
            + int(politics) // INTENT_DENY_MORALE_POLITICS_DIVISOR)


async def resolve_intent(db: AsyncSession, intent: WrestlerIntentDB, decision: str, game_date: str,
                   *, note: str = "") -> WrestlerIntentDB:
    """Grant or deny a pending request and apply what follows from it.

    Granting a feud or alliance starts the storyline at once (status
    ``fulfilled``). Granting a match, challenge or title shot leaves it
    ``granted`` until the next weekly show books it. Denying costs the
    wrestler morale (see :func:`deny_morale_cost`). Each answer is written to
    the wrestler's history.
    """
    if decision not in ("grant", "deny"):
        raise ValueError("decision must be 'grant' or 'deny'")
    if intent.status != "pending":
        raise ValueError(f"Request is already {intent.status}")
    wrestler = await db.get(GameWrestlerDB, intent.wrestler_id)
    if wrestler is None:
        raise ValueError("Wrestler not found")
    intent.resolved_date = game_date
    intent.resolution_note = (note or "").strip()[:500] or None

    if decision == "deny":
        intent.status = "denied"
        _lower_morale(wrestler, await deny_morale_cost(db, wrestler))
        if intent.intent_type in CAREER_TYPES:
            from game_service import career_asks
            await career_asks.ignored(db, intent, wrestler)
        _history(db, intent, wrestler, "request_denied", game_date,
                 f"The booker turned down {wrestler.name}'s {_label(intent)}")
        await db.flush()
        await _alert_wrestler(db, intent, decision)
        return intent

    if intent.intent_type in CAREER_TYPES:
        from game_service import career_asks
        # Raises an error, and leaves the ask pending, when it can't be granted now.
        try:
            intent.status = await career_asks.grant(db, intent, wrestler, game_date)
        except ValueError:
            intent.resolved_date = None
            intent.resolution_note = None
            raise
        _history(db, intent, wrestler, "request_granted", game_date,
                 f"The booker approved {wrestler.name}'s {_label(intent)}")
        await db.flush()
        await _alert_wrestler(db, intent, decision)
        return intent

    intent.status = "granted"
    event_type = "title_shot_granted" if intent.intent_type == "title_shot" else "request_granted"
    _history(db, intent, wrestler, event_type, game_date,
             f"The booker approved {wrestler.name}'s {_label(intent)}")
    if intent.intent_type in ("feud_proposal", "alliance_proposal"):
        await _start_storyline(db, intent, game_date)
    elif intent.intent_type == "title_shot" and intent.federation_id and intent.championship_id:
        from game_service import creative_plan_service
        await creative_plan_service.add_title_challenger(
            db, intent.federation_id, intent.championship_id, intent.wrestler_id, game_date)
    await db.flush()
    await _alert_wrestler(db, intent, decision)
    return intent


async def _start_storyline(db: AsyncSession, intent: WrestlerIntentDB, game_date: str) -> None:
    from game_service import storyline_service

    storyline_type = "feud" if intent.intent_type == "feud_proposal" else "alliance"
    storyline = await storyline_service.create_storyline(
        db, intent.world_id, intent.federation_id,
        [intent.wrestler_id, intent.target_wrestler_id],
        storyline_type=storyline_type, game_date=game_date,
    )
    payload = dict(intent.payload or {})
    payload["storyline_id"] = storyline.id
    intent.payload = payload
    intent.status = "fulfilled"


def mark_fulfilled(db: AsyncSession, intent: WrestlerIntentDB, game_date: str, *,
                   show_id: Optional[str] = None, segment_id: Optional[str] = None) -> None:
    payload = dict(intent.payload or {})
    if show_id:
        payload["show_id"] = show_id
    if segment_id:
        payload["segment_id"] = segment_id
    intent.payload = payload
    intent.status = "fulfilled"
    intent.resolved_date = intent.resolved_date or game_date


# -- NPC booker -----------------------------------------------------------------

async def evaluate_intent(db: AsyncSession, intent: WrestlerIntentDB) -> tuple:
    """Rule-based NPC booker. Returns (decision, score, note).

    Score: push tier, a quarter of popularity, a little backstage politics,
    a bonus when the vision already has the wrestler next in line for that
    title, and how the target compares for challenges and feuds. A title shot
    has to clear a higher bar.
    """
    wrestler = await db.get(GameWrestlerDB, intent.wrestler_id)
    if wrestler is None:
        return "deny", 0, "Wrestler not found"
    if intent.intent_type in CAREER_TYPES:
        from game_service import career_asks
        return await career_asks.evaluate(db, intent, wrestler)
    if intent.source == "player" and intent.intent_type in ("match_request", "challenge"):
        # NPC bookers have always found a spot for a player's match request.
        return "grant", INTENT_GRANT_THRESHOLD, "The booker found a spot on the card"
    push = (await db.scalars(select(WrestlerPushDB).filter_by(federation_id=intent.federation_id, wrestler_id=wrestler.id))).first()
    tier = push.push_tier if push else "midcard"
    score = INTENT_PUSH_SCORES.get(tier, INTENT_PUSH_SCORES["midcard"])
    score += (wrestler.popularity or 0) // 4
    stats = (await db.scalars(select(WrestlerStatsDB).filter_by(wrestler_id=wrestler.id))).first()
    politics = stats.backstage_politics if stats and stats.backstage_politics is not None else 50
    score += politics // 10

    if intent.intent_type == "title_shot":
        score -= INTENT_TITLE_SHOT_PENALTY
        vision = (await db.scalars(select(BookingVisionDB).filter_by(federation_id=intent.federation_id))).first()
        pipeline = ((vision.title_pipelines or {}) if vision else {}).get(intent.championship_id or "", {})
        if wrestler.id in (pipeline.get("next_challengers") or []):
            score += INTENT_PIPELINE_BONUS
    elif intent.target_wrestler_id:
        target = await db.get(GameWrestlerDB, intent.target_wrestler_id)
        if target is None or not target.is_active or target.is_injured:
            return "deny", score, "The other wrestler isn't available"
        gap = (target.popularity or 0) - (wrestler.popularity or 0)
        if intent.intent_type == "alliance_proposal":
            score += 10 if abs(gap) <= 15 else 0
        else:
            # Punching a little up is good TV; punching far up or down isn't.
            score += 10 if 0 <= gap <= 15 else (-10 if abs(gap) > 30 else 0)

    decision = "grant" if score >= INTENT_GRANT_THRESHOLD else "deny"
    note = f"Booker score {score} (needs {INTENT_GRANT_THRESHOLD})"
    return decision, score, note


async def is_player_run(db: AsyncSession, federation_id: str) -> bool:
    fed = await db.get(GameFederationDB, federation_id)
    return bool(fed is not None and fed.is_npc is False)


async def resolve_npc_intents(db: AsyncSession, world_id: str, game_date: str) -> List[WrestlerIntentDB]:
    """Answer pending requests in NPC-run federations. Player-run ones wait for the promoter."""
    pending = list((await db.scalars(select(WrestlerIntentDB).where(WrestlerIntentDB.world_id == world_id, WrestlerIntentDB.status == "pending").order_by(WrestlerIntentDB.created_date, WrestlerIntentDB.id))).all())
    resolved = []
    player_run: Dict[str, bool] = {}
    for intent in pending:
        fed_id = intent.federation_id
        if fed_id not in player_run:
            player_run[fed_id] = await is_player_run(db, fed_id)
        if player_run[fed_id]:
            continue
        decision, _score, note = await evaluate_intent(db, intent)
        try:
            await resolve_intent(db, intent, decision, game_date, note=note)
        except ValueError:
            logger.warning("Could not resolve intent %s", intent.id, exc_info=True)
            continue
        resolved.append(intent)
    return resolved


async def granted_match_intents(db: AsyncSession, federation_id: str) -> List[WrestlerIntentDB]:
    """Granted match, challenge and title-shot requests waiting for a show, oldest first.

    Player requests come before agent ones.
    """
    rows = list((await db.scalars(select(WrestlerIntentDB).where(WrestlerIntentDB.federation_id == federation_id, WrestlerIntentDB.status == "granted", WrestlerIntentDB.intent_type.in_(MATCH_TYPES)).order_by(WrestlerIntentDB.resolved_date, WrestlerIntentDB.created_date, WrestlerIntentDB.id))).all())
    return sorted(rows, key=lambda i: 0 if i.source == "player" else 1)


# -- Legacy queue -------------------------------------------------------------------

LEGACY_KEY = "pending_match_requests"


async def migrate_legacy_requests(db: AsyncSession, world) -> List[WrestlerIntentDB]:
    """Turn the old world_config["pending_match_requests"] list into granted intents.

    Kept for one release so worlds saved before intents existed don't lose a
    queued player match. Removes the key afterwards.
    """
    config = dict(world.world_config or {})
    legacy = config.pop(LEGACY_KEY, None)
    if legacy is None:
        return []
    made = []
    fed_ids = {f.id for f in await db.execute(select(GameFederationDB.id).where(GameFederationDB.world_id == world.id))}
    wrestler_ids = {w.id for w in await db.execute(select(GameWrestlerDB.id).where(GameWrestlerDB.world_id == world.id))}
    for req in legacy if isinstance(legacy, list) else []:
        if not isinstance(req, dict):
            continue
        wrestler_id = req.get("wrestler_id")
        if wrestler_id not in wrestler_ids or req.get("federation_id") not in fed_ids:
            continue  # Points at nothing in this world; drop it.
        if await open_intent_count(db, wrestler_id):
            continue  # Already has a request in the new system.
        opponent_id = req.get("opponent_id") if req.get("type") == "open_challenge" else None
        if opponent_id == wrestler_id or opponent_id not in wrestler_ids:
            opponent_id = None
        intent = WrestlerIntentDB(
            world_id=world.id,
            federation_id=req["federation_id"],
            wrestler_id=wrestler_id,
            intent_type="challenge" if opponent_id else "match_request",
            target_wrestler_id=opponent_id,
            payload={"legacy": True, "type": req.get("type")},
            source="player",
            status="granted",
            created_date=req.get("date") or world.current_game_date,
            resolved_date=req.get("date") or world.current_game_date,
            resolution_note="Queued before requests existed",
        )
        db.add(intent)
        await db.flush()
        made.append(intent)
    world.world_config = config
    await db.flush()
    return made


_STATUS_WORDS = {
    "granted": "approved", "fulfilled": "approved", "denied": "turned down", "expired": "went unanswered",
}


async def describe(db: AsyncSession, intent: WrestlerIntentDB) -> str:
    """One line for the live feed, e.g. "Booker approved Ace's title shot request"."""
    wrestler = await db.get(GameWrestlerDB, intent.wrestler_id)
    name = wrestler.name if wrestler else "A wrestler"
    word = _STATUS_WORDS.get(intent.status, intent.status)
    if intent.status == "expired":
        return f"[BOOKER] {name}'s {_label(intent)} {word}"
    return f"[BOOKER] Booker {word} {name}'s {_label(intent)}"


async def describe_new(db: AsyncSession, intent: WrestlerIntentDB) -> str:
    """One line for a new request, e.g. "Ace wants a raise request answered"."""
    wrestler = await db.get(GameWrestlerDB, intent.wrestler_id)
    name = wrestler.name if wrestler else "A wrestler"
    return f"{name} made a {_label(intent)}"
