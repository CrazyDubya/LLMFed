"""Re-voice an old show: spend some AI budget to write its commentary properly.

A show called from templates can be called again by the AI booth, one match at
a time, so the work can stop whenever the budget or the player says so. Only
the words change: the spots, the result, the rating and anything a guest wrote
for the match stay as they were. A match whose move-by-move log is gone can't
be called again.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy.orm import Session, undefer

from game_service import commentary_service, llm_policy, spend_forecast_service
from llm_abstraction import pricing
from models.game_models import GameFederationDB, GameWrestlerDB, MatchDB, ShowDB, ShowSegmentDB, WorldDB

FEATURE = "commentary"


class RevoiceError(ValueError):
    """Can't be done; the text says why."""


def _matches(db: Session, show: ShowDB) -> List[MatchDB]:
    return (db.query(MatchDB).options(undefer(MatchDB.simulation_log)).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .filter(ShowSegmentDB.show_id == show.id, MatchDB.is_completed.is_(True))
            .order_by(ShowSegmentDB.position).all())


def _state(match: MatchDB) -> str:
    if (match.commentary or {}).get("source") == "llm":
        return "written"
    return "ready" if match.simulation_log else "gone"


def _blocked() -> Optional[str]:
    """Why the AI can't write now, inside the world's scope; None when it can."""
    if llm_policy.allowed(FEATURE):
        return None
    if not llm_policy.env_enabled():
        return "AI writing is off on this server."
    if not llm_policy.within_budget():
        return "Today's AI budget is spent. Try again tomorrow."
    return "AI commentary is off in this world. Turn it on in the AI settings."


def _price(db: Session, world: WorldDB) -> float:
    """What one match costs: this world's own average, or a typical call."""
    own = spend_forecast_service._per_call_history(db, world.id).get(FEATURE)
    if own:
        return own
    model, free = spend_forecast_service._model()
    return 0.0 if free else pricing.estimate_cost(
        model, spend_forecast_service.TYPICAL_PROMPT, spend_forecast_service.TYPICAL_OUTPUT)


def view(db: Session, world: WorldDB, show: ShowDB) -> Dict:
    """Which matches could be called again and roughly what it costs. Call inside the world's scope."""
    matches = _matches(db, show)
    names = dict(db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(
        GameWrestlerDB.id.in_({p.wrestler_id for m in matches for p in m.participants}))) if matches else {}
    rows = [{"match_id": m.id, "state": _state(m),
             "title": " vs. ".join(names.get(p.wrestler_id, "?") for p in m.participants if p.role == "competitor")}
            for m in matches]
    ready = sum(r["state"] == "ready" for r in rows)
    return {"matches": rows, "ready": ready, "blocked": _blocked() if ready else None,
            "price_usd": round(_price(db, world) * ready, 4)}


def revoice(db: Session, world: WorldDB, show: ShowDB, match_id: str) -> Dict:
    """Call one match again. Raises when the AI can't, and then nothing changes."""
    match = next((m for m in _matches(db, show) if m.id == match_id), None)
    if match is None:
        raise RevoiceError("That match isn't on this show.")
    state = _state(match)
    if state == "written":
        raise RevoiceError("The booth already wrote this one properly.")
    if state == "gone":
        raise RevoiceError("The move-by-move of this match wasn't kept.")
    why = _blocked()
    if why:
        raise RevoiceError(why)
    fed = db.get(GameFederationDB, show.federation_id)
    old = match.commentary or {}
    data = commentary_service.build_commentary(db, match, show=show, fed=fed, allow_llm=True)
    if data["source"] != "llm":
        raise RevoiceError("The booth lost its place. Nothing changed; try again.")
    # A pruned log keeps each spot's old place, which is what the replay points at.
    log = match.simulation_log or []
    for line in data["lines"]:
        line["spot_index"] = (log[line["spot_index"]] or {}).get("index", line["spot_index"])
    data["team"] = old.get("team") or data["team"]
    if old.get("guests"):
        data["guests"] = old["guests"]
    match.commentary = data
    db.flush()
    return view(db, world, show)
