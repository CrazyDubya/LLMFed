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

from sqlalchemy.orm import Session

from game_service.lifecycle_constants import (
    INTENT_EXPIRY_DAYS,
    INTENT_MAX_OPEN_PER_WRESTLER,
    INTENT_MAX_PER_FED_PER_WEEK,
)
from models.game_models import (
    ChampionshipDB,
    ContractDB,
    GameWrestlerDB,
    WrestlerIntentDB,
)

logger = logging.getLogger(__name__)

INTENT_TYPES = ("match_request", "challenge", "title_shot", "feud_proposal", "alliance_proposal")
TARGETED_TYPES = ("challenge", "feud_proposal", "alliance_proposal")
STATUSES = ("pending", "granted", "denied", "expired", "fulfilled")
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


def active_federation_id(db: Session, world_id: str, wrestler_id: str) -> Optional[str]:
    contract = db.query(ContractDB).filter(
        ContractDB.world_id == world_id,
        ContractDB.wrestler_id == wrestler_id,
        ContractDB.status == "active",
    ).first()
    return contract.federation_id if contract else None


def roster(db: Session, world_id: str, federation_id: str) -> List[GameWrestlerDB]:
    """Active, uninjured wrestlers under contract with the federation."""
    ids = [c.wrestler_id for c in db.query(ContractDB.wrestler_id).filter(
        ContractDB.world_id == world_id,
        ContractDB.federation_id == federation_id,
        ContractDB.status == "active",
    ).all()]
    if not ids:
        return []
    return db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id.in_(ids),
        GameWrestlerDB.is_active,
        GameWrestlerDB.is_injured.is_(False),
    ).order_by(GameWrestlerDB.id).all()


def open_intent_count(db: Session, wrestler_id: str) -> int:
    return db.query(WrestlerIntentDB).filter(
        WrestlerIntentDB.wrestler_id == wrestler_id,
        WrestlerIntentDB.status.in_(OPEN_STATUSES),
    ).count()


def weekly_count(db: Session, federation_id: str, game_date: str) -> int:
    since = _days_before(game_date, 6)
    return db.query(WrestlerIntentDB).filter(
        WrestlerIntentDB.federation_id == federation_id,
        WrestlerIntentDB.created_date >= since,
        WrestlerIntentDB.created_date <= game_date,
    ).count()


def create_intent(
    db: Session,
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
    federation_id = federation_id or active_federation_id(db, world_id, wrestler_id)
    if not federation_id:
        return None
    if enforce_caps:
        if open_intent_count(db, wrestler_id) >= INTENT_MAX_OPEN_PER_WRESTLER:
            return None
        if weekly_count(db, federation_id, game_date) >= INTENT_MAX_PER_FED_PER_WEEK:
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
    db.flush()
    return intent


# -- Picking targets for agency actions ---------------------------------------

def _top_title_for(db: Session, world_id: str, federation_id: str,
                   wrestler: GameWrestlerDB) -> Optional[ChampionshipDB]:
    titles = db.query(ChampionshipDB).filter(
        ChampionshipDB.world_id == world_id,
        ChampionshipDB.federation_id == federation_id,
        ChampionshipDB.is_active.is_(True),
        ChampionshipDB.is_tag_team.is_(False),
    ).order_by(ChampionshipDB.prestige.desc(), ChampionshipDB.id).all()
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


def intent_from_action(
    db: Session,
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
    federation_id = active_federation_id(db, world_id, wrestler.id)
    if not federation_id:
        return None
    payload = {"action": action}
    if reasoning:
        payload["reasoning"] = reasoning[:500]
    target_id = None
    championship_id = None
    others = [w for w in roster(db, world_id, federation_id) if w.id != wrestler.id]

    if intent_type == "title_shot":
        title = _top_title_for(db, world_id, federation_id, wrestler)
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

    return create_intent(
        db, world_id, wrestler.id, intent_type, game_date,
        federation_id=federation_id,
        target_wrestler_id=target_id,
        championship_id=championship_id,
        payload=payload,
        source="agent",
    )


# -- Housekeeping --------------------------------------------------------------

def expire_intents(db: Session, world_id: str, game_date: str) -> List[WrestlerIntentDB]:
    """Mark pending requests older than INTENT_EXPIRY_DAYS as expired."""
    cutoff = _days_before(game_date, INTENT_EXPIRY_DAYS)
    stale = db.query(WrestlerIntentDB).filter(
        WrestlerIntentDB.world_id == world_id,
        WrestlerIntentDB.status == "pending",
        WrestlerIntentDB.created_date <= cutoff,
    ).order_by(WrestlerIntentDB.created_date, WrestlerIntentDB.id).all()
    for intent in stale:
        intent.status = "expired"
        intent.resolved_date = game_date
        intent.resolution_note = "No answer from the booker"
    if stale:
        db.flush()
    return stale


def list_intents(db: Session, *, federation_id: Optional[str] = None,
                 wrestler_id: Optional[str] = None,
                 statuses: Optional[Iterable[str]] = None) -> List[WrestlerIntentDB]:
    query = db.query(WrestlerIntentDB)
    if federation_id:
        query = query.filter(WrestlerIntentDB.federation_id == federation_id)
    if wrestler_id:
        query = query.filter(WrestlerIntentDB.wrestler_id == wrestler_id)
    if statuses:
        query = query.filter(WrestlerIntentDB.status.in_(list(statuses)))
    return query.order_by(WrestlerIntentDB.created_date.desc(), WrestlerIntentDB.id).all()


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
