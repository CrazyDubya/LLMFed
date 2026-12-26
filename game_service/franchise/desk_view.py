"""Everything the owner's franchise screen needs, in one read."""

from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy.orm import Session

from game_service.franchise import guidance as guidance_service
from game_service.franchise import ledger, moves, orders, plans
from models.game_models import ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, WorldDB

FREE_AGENTS = 40


def _choices(db: Session, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    """What the queue's forms can pick from."""
    from game_service import creative_plan_service, culture_service, school_service

    def people(rows) -> List[Dict[str, Any]]:
        return [{"id": w.id, "name": w.name, "popularity": w.popularity or 0} for w in rows]

    signed = db.query(ContractDB.wrestler_id).filter(ContractDB.world_id == world.id, ContractDB.status == "active")
    base = db.query(GameWrestlerDB).filter(GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active.is_(True))
    by_name = (GameWrestlerDB.popularity.desc(), GameWrestlerDB.id)
    return {
        "roster": people(base.filter(GameWrestlerDB.id.in_(signed.filter(
            ContractDB.federation_id == fed.id))).order_by(*by_name)),
        "free_agents": people(base.filter(GameWrestlerDB.id.notin_(signed), GameWrestlerDB.is_npc.is_(True)).order_by(
            *by_name).limit(FREE_AGENTS)),
        "titles": [{"id": t.id, "name": t.name} for t in db.query(ChampionshipDB).filter(
            ChampionshipDB.federation_id == fed.id, ChampionshipDB.is_active.is_(True)).order_by(
            ChampionshipDB.name, ChampionshipDB.id)],
        "tiers": [{"key": t, "label": t.replace("_", " ")} for t in creative_plan_service.PUSH_TIERS],
        "regions": [{"key": k, "label": r["label"]} for k, r in sorted(school_service.REGIONS.items())],
        "cultures": [{"key": k, "label": c["label"]} for k, c in culture_service.CULTURES.items()],
        "plans": [{"key": k, "label": p["label"], "blurb": p["blurb"]} for k, p in plans.PLANS.items()],
    }


def view(db: Session, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    rows = orders.listed(db, fed.id)
    settled = sorted((o for o in rows if o.status != "queued"), key=lambda o: (o.finished_on or "", o.position), reverse=True)
    return {
        **guidance_service.view(db, fed),
        "today": world.current_game_date,
        "queue": [orders.serialize(db, o) for o in rows if o.status == "queued"],
        "queue_done": [orders.serialize(db, o) for o in settled[:10]],
        "waiting": [ledger.serialize(r) for r in ledger.waiting(db, fed.id)],
        "decisions": [ledger.serialize(r) for r in ledger.recent(db, fed.id, limit=30) if r.status != "waiting"],
        "moves": [{"key": k, "label": m["label"], "needs": m["needs"]} for k, m in moves.QUEUE_MOVES.items()],
        "whens": [{"key": k, "label": w["label"], "needs": w["needs"]} for k, w in orders.WHENS.items()],
        "choices": _choices(db, world, fed),
    }
