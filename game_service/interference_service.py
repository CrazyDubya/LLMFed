"""Booked interference: a promoter plans a run-in for one side of a singles match.

At booking, a wrestler from the promotion's roster who isn't in the match can
be set to run in for one of the two competitors (``matches.notes
["interference"]``). In the second half of the match the run-in always comes
when the side it helps has the upper hand. The referee catches it 25% of the
time (scaled by the referee's habits, core_engine.referees): then it is a
disqualification against the side it was meant to help, or, if the rules or
the referee don't go that far, the helper is thrown out. Uncaught, it hurts
the opponent and swings the momentum, which raises the helped side's chances.

After the match the outcome is saved on the match: ``helped``, ``ejected`` or
``disqualified``.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from models.game_models import ContractDB, GameWrestlerDB, MatchDB, MatchParticipantDB


class InterferenceError(ValueError):
    """A run-in that can't be booked."""


def _competitors(db: Session, match: MatchDB) -> List[str]:
    return [wid for (wid,) in db.query(MatchParticipantDB.wrestler_id).filter(
        MatchParticipantDB.match_id == match.id, MatchParticipantDB.role == "competitor")]


def attach(db: Session, match: MatchDB, federation_id: str, helper_id: str, helps_id: str) -> Dict:
    if match.is_completed:
        raise InterferenceError("That match has already happened.")
    ids = _competitors(db, match)
    if len(ids) != 2:
        raise InterferenceError("A run-in can only be booked in a one-on-one match.")
    if helps_id not in ids:
        raise InterferenceError("The run-in has to help one of the two wrestlers in the match.")
    if helper_id in ids:
        raise InterferenceError("Someone in the match can't run in on it.")
    helper = db.get(GameWrestlerDB, helper_id)
    if helper is None or helper.world_id != match.world_id:
        raise InterferenceError("Wrestler not found in this world")
    signed = db.query(ContractDB.id).filter(ContractDB.federation_id == federation_id,
                                            ContractDB.wrestler_id == helper_id,
                                            ContractDB.status == "active").first()
    if signed is None:
        raise InterferenceError(f"{helper.name} isn't on your roster.")
    if helper.is_injured:
        raise InterferenceError(f"{helper.name} is injured.")
    plan = {"helper_id": helper_id, "helps_id": helps_id}
    match.notes = {**(match.notes or {}), "interference": plan}
    return plan


def planned(match: MatchDB) -> Optional[Dict]:
    plan = (match.notes or {}).get("interference")
    return plan if isinstance(plan, dict) and plan.get("helper_id") and plan.get("helps_id") else None


def context(db: Session, match: MatchDB):
    """The run-in as the engine's ringside context, or None."""
    from core_engine.match_engine import ManagerContext
    plan = planned(match)
    if plan is None or plan.get("outcome"):
        return None
    helper = db.get(GameWrestlerDB, plan["helper_id"])
    if helper is None or helper.is_injured:
        return None
    return ManagerContext(manager_id=helper.id, manager_name=helper.name, client_wrestler_id=plan["helps_id"],
                          booked=True)


def record(match: MatchDB, spots) -> Optional[str]:
    """Save what happened to the run-in on the match."""
    plan = planned(match)
    if plan is None:
        return None
    outcome = None
    for s in spots:
        if s.move_type != "interference":
            continue
        outcome = {"Run-in": "helped", "Ejected": "ejected", "Disqualification": "disqualified"}.get(s.move_name)
        if outcome:
            break
    plan = {**plan, "outcome": outcome or "never_came"}
    match.notes = {**(match.notes or {}), "interference": plan}
    return plan["outcome"]
