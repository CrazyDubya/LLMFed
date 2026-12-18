"""The creative plan: a federation's booking vision as the promoter sees and steers it.

NPC federations get their vision at world creation and adapt it on their own
(booking_vision_service). This module gives player federations one too, keeps
it in step with their roster, and validates the promoter's edits. The plan is
advisory except for push tiers, which feed card scoring through WrestlerPushDB.
"""

import random
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.ext.asyncio import AsyncSession

from game_service.booking_vision_service import PUSH_TIERS, generate_federation_vision
from game_service.lifecycle_constants import (
    PUSH_COLD_ACT_MARGIN,
    PUSH_HOT_ACT_MARGIN,
    PUSH_TIER_POPULARITY_EXPECTATIONS,
    VISION_MAX_NEXT_CHALLENGERS,
    VISION_MIN_ROSTER,
)
from models.game_models import (
    BookingVisionDB,
    ChampionshipDB,
    ContractDB,
    GameFederationDB,
    GameWrestlerDB,
    PPVEventDB,
    WorldDB,
    WrestlerPushDB,
)
from sqlalchemy import delete, select

TIER_LABELS = {
    "main_event": "Main event",
    "upper_midcard": "Upper midcard",
    "midcard": "Midcard",
    "lower_card": "Lower card",
    "jobber": "Enhancement",
}
DIRECTIONS = ("rising", "established", "transitional", "cooling_off")
PLAN_STATUSES = ("penciled", "ink")
# Planned storylines can also be delayed or cancelled by injury/departure adaptation.
STORYLINE_STATUSES = PLAN_STATUSES + ("delayed", "cancelled")
STORYLINE_TYPES = ("feud", "championship_chase", "betrayal", "alliance")
MAX_NOTE = 200
MAX_PLANNED_STORYLINES = 8
LOG_SHOWN = 30
DEFAULT_TIER = "midcard"


@contextmanager
def _isolated_random() -> Iterator[None]:
    """Draw a plan without moving the world's shared random sequence.

    Seeded worlds replay the same days whether or not a player drafts or
    redrafts their plan.
    """
    state = random.getstate()
    try:
        yield
    finally:
        random.setstate(state)


async def get_vision(db: AsyncSession, federation_id: str) -> Optional[BookingVisionDB]:
    return (await db.scalars(select(BookingVisionDB).where(BookingVisionDB.federation_id == federation_id))).first()


async def roster(db: AsyncSession, federation: GameFederationDB) -> List[GameWrestlerDB]:
    """Everyone under an active contract, injured wrestlers included."""
    return list((await db.scalars(select(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).where(ContractDB.federation_id == federation.id, ContractDB.world_id == federation.world_id, ContractDB.status == "active", GameWrestlerDB.is_active.is_(True)).order_by(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id))).all())


def _log(vision: BookingVisionDB, game_date: Optional[str], change: str, reason: str) -> None:
    log = list(vision.adaptation_log or [])
    log.append({"date": game_date, "change": change, "reason": reason})
    vision.adaptation_log = log
    flag_modified(vision, "adaptation_log")


def _placed(vision: BookingVisionDB) -> Dict[str, str]:
    return {wid: tier for tier, ids in (vision.push_tiers or {}).items() for wid in (ids or [])}


async def draft_vision(db: AsyncSession, federation: GameFederationDB, game_date: Optional[str],
                 *, reason: str) -> BookingVisionDB:
    """(Re)draft a suggested plan from the current roster, replacing any old one."""
    old = await get_vision(db, federation.id)
    old_log = list(old.adaptation_log or []) if old else []
    if old is not None:
        await db.delete(old)
    (await db.execute(delete(WrestlerPushDB).where(WrestlerPushDB.federation_id == federation.id).execution_options(synchronize_session=False))).rowcount
    await db.flush()
    with _isolated_random():
        vision = await generate_federation_vision(db, federation, await roster(db, federation))
    vision.adaptation_log = old_log
    _log(vision, game_date, reason, "drafted")
    await db.flush()
    return vision


async def sync_player_vision(db: AsyncSession, federation: GameFederationDB, game_date: Optional[str]) -> List[str]:
    """Make sure a player federation has a plan that covers its roster.

    Drafts the plan if there is none, redrafts it the first time the roster
    reaches VISION_MIN_ROSTER with nobody placed yet, and otherwise pencils
    new signings in at midcard and drops wrestlers who have left. Returns
    feed lines for drafts only.
    """
    if federation.is_npc:
        return []
    vision = await get_vision(db, federation.id)
    wrestlers = await roster(db, federation)
    if vision is None:
        size = len(wrestlers)
        await draft_vision(db, federation, game_date,
                     reason=f"Suggested plan drafted for a roster of {size}")
        return [f"Suggested creative plan drafted for a roster of {size}"] if size else []
    placed = _placed(vision)
    if not placed and len(wrestlers) >= VISION_MIN_ROSTER:
        await draft_vision(db, federation, game_date,
                     reason=f"Roster reached {len(wrestlers)}; suggested plan redrafted")
        return [f"Roster reached {len(wrestlers)}, so a suggested creative plan is ready"]
    if not placed:
        return []
    on_roster = {w.id for w in wrestlers}
    for wrestler in wrestlers:
        if wrestler.id not in placed:
            await _set_tier(db, federation, vision, wrestler, DEFAULT_TIER, game_date,
                      change=f"{wrestler.name} penciled in at {TIER_LABELS[DEFAULT_TIER].lower()} after signing",
                      reason="signing")
    gone = [wid for wid in placed if wid not in on_roster]
    if gone:
        tiers = {tier: [wid for wid in ids if wid in on_roster] for tier, ids in (vision.push_tiers or {}).items()}
        vision.push_tiers = tiers
        flag_modified(vision, "push_tiers")
    await db.flush()
    return []


# -- Push tiers ------------------------------------------------------------------

async def _push_row(db: AsyncSession, federation: GameFederationDB, wrestler_id: str) -> WrestlerPushDB:
    push = (await db.scalars(select(WrestlerPushDB).where(WrestlerPushDB.federation_id == federation.id, WrestlerPushDB.wrestler_id == wrestler_id))).first()
    if push is None:
        push = WrestlerPushDB(world_id=federation.world_id, federation_id=federation.id,
                              wrestler_id=wrestler_id, push_tier=DEFAULT_TIER, weeks_at_tier=0)
        db.add(push)
    return push


async def _set_tier(db: AsyncSession, federation: GameFederationDB, vision: BookingVisionDB,
              wrestler: GameWrestlerDB, tier: str, game_date: Optional[str], *, change: str,
              reason: str = "promoter") -> None:
    old = _placed(vision).get(wrestler.id)
    tiers = {t: [wid for wid in (ids or []) if wid != wrestler.id] for t, ids in (vision.push_tiers or {}).items()}
    tiers.setdefault(tier, []).append(wrestler.id)
    vision.push_tiers = tiers
    flag_modified(vision, "push_tiers")

    push = await _push_row(db, federation, wrestler.id)
    if old in PUSH_TIERS and old != tier:
        push.direction = "rising" if PUSH_TIERS.index(tier) < PUSH_TIERS.index(old) else "cooling_off"
    elif push.direction is None:
        push.direction = "established"
    push.push_tier = tier
    push.protected = tier in ("main_event", "upper_midcard") and push.direction != "transitional"
    push.weeks_at_tier = 0
    _log(vision, game_date, change, reason)


# -- Title pipelines ---------------------------------------------------------------

async def add_title_challenger(db: AsyncSession, federation_id: str, championship_id: str, wrestler_id: str,
                         game_date: Optional[str]) -> bool:
    """Put a wrestler at the front of a title's next-challenger list (a granted title shot)."""
    vision = await get_vision(db, federation_id)
    if vision is None or not championship_id:
        return False
    pipelines = {k: dict(v or {}) for k, v in (vision.title_pipelines or {}).items()}
    pipeline = pipelines.setdefault(championship_id, {})
    challengers = [wid for wid in (pipeline.get("next_challengers") or []) if wid != wrestler_id]
    pipeline["next_challengers"] = ([wrestler_id] + challengers)[:VISION_MAX_NEXT_CHALLENGERS]
    vision.title_pipelines = pipelines
    flag_modified(vision, "title_pipelines")
    name = await db.scalar(select(GameWrestlerDB.name).where(GameWrestlerDB.id == wrestler_id)) or "A wrestler"
    _log(vision, game_date, f"{name} moved to the front of the title line after a granted title shot",
         "title_shot")
    await db.flush()
    return True


# -- Drift --------------------------------------------------------------------

def drift(tier: Optional[str], popularity: int) -> Optional[str]:
    """'hot' when a wrestler is far more over than their tier, 'cold' when a top-two-tier act isn't."""
    expected = PUSH_TIER_POPULARITY_EXPECTATIONS.get(tier or "")
    if expected is None:
        return None
    if popularity > expected + PUSH_HOT_ACT_MARGIN:
        return "hot"
    if popularity < expected - PUSH_COLD_ACT_MARGIN and tier in ("main_event", "upper_midcard"):
        return "cold"
    return None


def _drift_message(name: str, tier: str, popularity: int, kind: str) -> str:
    expected = PUSH_TIER_POPULARITY_EXPECTATIONS[tier]
    label = TIER_LABELS[tier].lower()
    if kind == "hot":
        return (f"{name} is booked at {label}, but their popularity ({popularity}) is "
                f"{popularity - expected} above what that tier expects ({expected}).")
    return (f"{name} is booked at {label}, but their popularity ({popularity}) is "
            f"{expected - popularity} below what that tier expects ({expected}).")


# -- Reading -------------------------------------------------------------------

async def _upcoming_ppvs(db: AsyncSession, federation: GameFederationDB, today: Optional[str]) -> List[PPVEventDB]:
    stmt = select(PPVEventDB).where(
        PPVEventDB.federation_id == federation.id, PPVEventDB.is_completed.is_(False),
    )
    if today:
        stmt = stmt.where(PPVEventDB.scheduled_date >= today)
    return list((await db.scalars(stmt.order_by(PPVEventDB.scheduled_date))).all())


async def serialize(db: AsyncSession, federation: GameFederationDB, vision: BookingVisionDB,
              today: Optional[str]) -> Dict[str, Any]:
    wrestlers = await roster(db, federation)
    by_id = {w.id: w for w in wrestlers}
    pushes = {p.wrestler_id: p for p in await db.scalars(select(WrestlerPushDB).where(WrestlerPushDB.federation_id == federation.id))}
    names = {w.id: w.name for w in wrestlers}

    async def name_of(wid: Optional[str]) -> Optional[str]:
        if not wid:
            return None
        if wid not in names:
            names[wid] = await db.scalar(select(GameWrestlerDB.name).where(GameWrestlerDB.id == wid))
        return names[wid]

    tiers, warnings = [], []
    placed = _placed(vision)
    for tier in PUSH_TIERS:
        members = []
        for wid in (vision.push_tiers or {}).get(tier, []) or []:
            w = by_id.get(wid)
            if w is None:
                continue
            push = pushes.get(wid)
            kind = drift(tier, w.popularity or 0)
            members.append({
                "id": w.id, "name": w.name, "popularity": w.popularity, "is_injured": bool(w.is_injured),
                "direction": push.direction if push else None,
                "protected": bool(push.protected) if push else False,
                "weeks_at_tier": push.weeks_at_tier if push else 0,
                "drift": kind,
            })
            if kind:
                warnings.append({
                    "wrestler_id": w.id, "name": w.name, "tier": tier, "kind": kind,
                    "popularity": w.popularity, "expected": PUSH_TIER_POPULARITY_EXPECTATIONS[tier],
                    "message": _drift_message(w.name, tier, w.popularity or 0, kind),
                })
        tiers.append({
            "tier": tier, "label": TIER_LABELS[tier],
            "expected_popularity": PUSH_TIER_POPULARITY_EXPECTATIONS[tier], "wrestlers": members,
        })

    trajectories = [
        {"wrestler_id": wid, "name": await name_of(wid), **{k: t.get(k) for k in
                                                       ("direction", "target_tier", "notes", "status")}}
        for wid, t in (vision.trajectories or {}).items() if wid in by_id and isinstance(t, dict)
    ]

    pipelines = []
    pipeline_data = vision.title_pipelines or {}
    for champ in await db.scalars(select(ChampionshipDB).where(ChampionshipDB.federation_id == federation.id, ChampionshipDB.is_active.is_(True)).order_by(ChampionshipDB.prestige.desc(), ChampionshipDB.name)):
        data = pipeline_data.get(champ.id) or {}
        pipelines.append({
            "championship_id": champ.id, "name": champ.name, "is_tag_team": bool(champ.is_tag_team),
            "holder_id": champ.current_holder_id, "holder_name": await name_of(champ.current_holder_id),
            "planned_reign_weeks": data.get("planned_reign_weeks"),
            "next_challengers": [{"id": wid, "name": await name_of(wid)}
                                 for wid in (data.get("next_challengers") or []) if wid in by_id],
        })

    ppvs = await _upcoming_ppvs(db, federation, today)
    ppv_by_id = {p.id: p for p in ppvs}
    planned = []
    for i, entry in enumerate(vision.planned_storylines or []):
        if not isinstance(entry, dict):
            continue
        ppv = ppv_by_id.get(entry.get("target_ppv_id") or "")
        planned.append({
            "index": i, "type": entry.get("type"), "status": entry.get("status"), "notes": entry.get("notes"),
            "wrestlers": [{"id": wid, "name": await name_of(wid)} for wid in entry.get("wrestler_ids") or []],
            "target_ppv_id": entry.get("target_ppv_id"),
            "target_ppv_name": ppv.name if ppv else None,
            "target_ppv_date": ppv.scheduled_date if ppv else None,
        })

    return {
        "federation_id": federation.id,
        "identity": vision.identity,
        "long_term_goal": vision.long_term_goal,
        "roster_size": len(wrestlers),
        "min_roster": VISION_MIN_ROSTER,
        "unplaced": [{"id": w.id, "name": w.name} for w in wrestlers if w.id not in placed],
        "tiers": tiers,
        "drift_warnings": warnings,
        "trajectories": trajectories,
        "title_pipelines": pipelines,
        "planned_storylines": planned,
        "upcoming_ppvs": [{"id": p.id, "name": p.name, "scheduled_date": p.scheduled_date,
                           "is_crown_jewel": bool(p.is_crown_jewel)} for p in ppvs],
        "adaptation_log": list(reversed((vision.adaptation_log or [])[-LOG_SHOWN:])),
    }


async def public_identity(db: AsyncSession, federation: GameFederationDB) -> Dict[str, Any]:
    """What a rival may see: the federation's identity and long-term goal, nothing else."""
    vision = await get_vision(db, federation.id)
    return {
        "federation_id": federation.id,
        "name": federation.name,
        "identity": vision.identity if vision else None,
        "long_term_goal": vision.long_term_goal if vision else None,
    }


# -- Editing -------------------------------------------------------------------

def _text(value: Any, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text")
    value = value.strip()
    if len(value) > MAX_NOTE:
        raise ValueError(f"{field} must be {MAX_NOTE} characters or fewer")
    return value or None


async def update_vision(db: AsyncSession, federation: GameFederationDB, vision: BookingVisionDB,
                  changes: Dict[str, Any], today: Optional[str]) -> None:
    """Apply the promoter's edits. Everything is checked before anything changes.

    ``changes`` may hold:
    - ``identity`` / ``long_term_goal``: text
    - ``tiers``: {wrestler_id: tier}
    - ``trajectories``: {wrestler_id: {direction, target_tier, notes, status} or None to clear}
    - ``title_pipelines``: {championship_id: {next_challengers: [ids], planned_reign_weeks}}
    - ``planned_storylines``: the full list of {wrestler_ids, type, status, notes, target_ppv_id}
    """
    wrestlers = {w.id: w for w in await roster(db, federation)}

    def on_roster(wid: Any, field: str) -> str:
        if not isinstance(wid, str) or wid not in wrestlers:
            raise ValueError(f"{field}: {wid!r} isn't on your roster")
        return wid

    plan: List = []

    for field in ("identity", "long_term_goal"):
        if field in changes:
            plan.append(("text", field, _text(changes[field], field)))

    tiers = changes.get("tiers")
    if tiers is not None:
        if not isinstance(tiers, dict):
            raise ValueError("tiers must map wrestler ids to tiers")
        for wid, tier in tiers.items():
            on_roster(wid, "tiers")
            if tier not in PUSH_TIERS:
                raise ValueError(f"tiers: unknown tier {tier!r}")
            plan.append(("tier", wid, tier))

    trajectories = changes.get("trajectories")
    if trajectories is not None:
        if not isinstance(trajectories, dict):
            raise ValueError("trajectories must map wrestler ids to plans")
        for wid, traj in trajectories.items():
            on_roster(wid, "trajectories")
            if traj is None:
                plan.append(("trajectory", wid, None))
                continue
            if not isinstance(traj, dict):
                raise ValueError("trajectories: each plan must be an object")
            direction = traj.get("direction", "established")
            target = traj.get("target_tier")
            status = traj.get("status", "penciled")
            if direction not in DIRECTIONS:
                raise ValueError(f"trajectories: unknown direction {direction!r}")
            if target is not None and target not in PUSH_TIERS:
                raise ValueError(f"trajectories: unknown tier {target!r}")
            if status not in PLAN_STATUSES:
                raise ValueError("trajectories: status must be penciled or ink")
            plan.append(("trajectory", wid, {"direction": direction, "target_tier": target, "status": status,
                                             "notes": _text(traj.get("notes"), "notes")}))

    pipelines = changes.get("title_pipelines")
    if pipelines is not None:
        if not isinstance(pipelines, dict):
            raise ValueError("title_pipelines must map championship ids to pipelines")
        for champ_id, data in pipelines.items():
            champ = (await db.scalars(select(ChampionshipDB).where(ChampionshipDB.id == champ_id, ChampionshipDB.federation_id == federation.id, ChampionshipDB.is_active.is_(True)))).first()
            if champ is None:
                raise ValueError(f"title_pipelines: {champ_id!r} isn't one of your active titles")
            if not isinstance(data, dict):
                raise ValueError("title_pipelines: each pipeline must be an object")
            challengers = data.get("next_challengers", [])
            if not isinstance(challengers, list) or len(challengers) > VISION_MAX_NEXT_CHALLENGERS:
                raise ValueError(f"title_pipelines: up to {VISION_MAX_NEXT_CHALLENGERS} next challengers")
            if len(set(challengers)) != len(challengers):
                raise ValueError("title_pipelines: a challenger is listed twice")
            for wid in challengers:
                on_roster(wid, "title_pipelines")
                if wid == champ.current_holder_id:
                    raise ValueError("title_pipelines: the champion can't challenge for their own title")
            weeks = data.get("planned_reign_weeks")
            if weeks is not None and (not isinstance(weeks, int) or isinstance(weeks, bool)
                                      or not 1 <= weeks <= 104):
                raise ValueError("title_pipelines: planned_reign_weeks must be 1 to 104")
            plan.append(("pipeline", champ_id, {"next_challengers": challengers, "planned_reign_weeks": weeks,
                                                "has_weeks": "planned_reign_weeks" in data}))

    storylines = changes.get("planned_storylines")
    if storylines is not None:
        if not isinstance(storylines, list) or len(storylines) > MAX_PLANNED_STORYLINES:
            raise ValueError(f"planned_storylines must be a list of up to {MAX_PLANNED_STORYLINES}")
        ppv_ids = {p.id for p in await _upcoming_ppvs(db, federation, today)}
        cleaned = []
        for entry in storylines:
            if not isinstance(entry, dict):
                raise ValueError("planned_storylines: each entry must be an object")
            ids = entry.get("wrestler_ids")
            if not isinstance(ids, list) or not 2 <= len(ids) <= 4 or len(set(ids)) != len(ids):
                raise ValueError("planned_storylines: each needs two to four different wrestlers")
            for wid in ids:
                on_roster(wid, "planned_storylines")
            stype = entry.get("type", "feud")
            if stype not in STORYLINE_TYPES:
                raise ValueError(f"planned_storylines: unknown type {stype!r}")
            status = entry.get("status", "penciled")
            if status not in STORYLINE_STATUSES:
                raise ValueError("planned_storylines: status must be penciled, ink, delayed or cancelled")
            ppv_id = entry.get("target_ppv_id")
            if ppv_id is not None and ppv_id not in ppv_ids:
                raise ValueError("planned_storylines: target_ppv_id must be one of your upcoming PPVs")
            cleaned.append({"wrestler_ids": ids, "type": stype, "status": status,
                            "notes": _text(entry.get("notes"), "notes"), "target_ppv_id": ppv_id})
        plan.append(("storylines", None, cleaned))

    # Everything checked; apply.
    for kind, key, value in plan:
        if kind == "text":
            setattr(vision, key, value)
        elif kind == "tier":
            w = wrestlers[key]
            old = _placed(vision).get(key)
            if old != value:
                before = TIER_LABELS.get(old, "unplaced").lower()
                await _set_tier(db, federation, vision, w, value, today,
                          change=f"{w.name} moved from {before} to {TIER_LABELS[value].lower()}")
        elif kind == "trajectory":
            trajs = dict(vision.trajectories or {})
            if value is None:
                trajs.pop(key, None)
            else:
                trajs[key] = value
            vision.trajectories = trajs
            flag_modified(vision, "trajectories")
        elif kind == "pipeline":
            pipes = {k: dict(v or {}) for k, v in (vision.title_pipelines or {}).items()}
            pipe = pipes.setdefault(key, {})
            pipe["next_challengers"] = value["next_challengers"]
            if value["has_weeks"]:
                pipe["planned_reign_weeks"] = value["planned_reign_weeks"]
            vision.title_pipelines = pipes
            flag_modified(vision, "title_pipelines")
        elif kind == "storylines":
            vision.planned_storylines = value
            flag_modified(vision, "planned_storylines")
    if plan:
        await db.flush()


async def current_date(db: AsyncSession, world_id: str) -> Optional[str]:
    return await db.scalar(select(WorldDB.current_game_date).where(WorldDB.id == world_id))
