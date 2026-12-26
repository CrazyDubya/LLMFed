"""Contract clauses: what a wrestler can ask for besides money.

A promoter can put clauses in a renewal offer; each one makes the wrestler
take less money to sign: 8% as a rule, more or less depending on what drives
them (``drive_service``). Once signed they live on the contract:

* ``creative_control``: the wrestler won't be booked to lose. A booking with a
  planned winner other than them is refused. (A result the promoter didn't
  plan can still go against them.)
* ``title_guarantee``: a title match within 90 days of signing. Kept once
  they wrestle in one; broken if the 90 days pass without it, which costs 10
  morale and tells the promoter, once.
* ``no_trade``: they can't be traded or loaned while the contract runs.

Nothing here is random.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Callable, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from game_service import drive_service
from models.game_models import (
    ContractDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB,
)

CLAUSES = ("creative_control", "title_guarantee", "no_trade")
LABELS = {"creative_control": "Creative control", "title_guarantee": "Title match within 90 days",
          "no_trade": "No trades or loans"}
GUARANTEE_DAYS = 90
BROKEN_MORALE = 10


class ClauseError(ValueError):
    pass


def clean(clauses: Optional[Iterable[str]]) -> List[str]:
    out = []
    for c in clauses or []:
        if c not in CLAUSES:
            raise ClauseError(f"Clauses are {', '.join(CLAUSES)}.")
        if c not in out:
            out.append(c)
    return out


def effective_ask(ask: float, clauses: Optional[Iterable[str]], drive: drive_service.Drive = drive_service.NEUTRAL,
                  ) -> float:
    return ask * (1 - sum(drive_service.clause_worth(drive, c) for c in clean(clauses)))


def build(clauses: Optional[Iterable[str]], game_date: str) -> Optional[Dict]:
    names = clean(clauses)
    if not names:
        return None
    out: Dict[str, Dict] = {}
    for c in names:
        if c == "title_guarantee":
            due = (date.fromisoformat(game_date[:10]) + timedelta(days=GUARANTEE_DAYS)).isoformat()
            out[c] = {"since": game_date, "due": due, "status": "open"}
        else:
            out[c] = {"since": game_date}
    return out


def _active_contract(db: Session, wrestler_id: str) -> Optional[ContractDB]:
    return (db.query(ContractDB).filter(ContractDB.wrestler_id == wrestler_id, ContractDB.status == "active",
                                        ContractDB.loan_deal_id.is_(None))
            .order_by(ContractDB.start_date.desc()).first())


def has(db: Session, wrestler_id: str, clause: str) -> bool:
    contract = _active_contract(db, wrestler_id)
    return bool(contract is not None and clause in (contract.clauses or {}))


def no_trade_ids(db: Session, wrestler_ids: Iterable[str]) -> set:
    ids = list(wrestler_ids)
    if not ids:
        return set()
    rows = db.query(ContractDB.wrestler_id, ContractDB.clauses).filter(
        ContractDB.wrestler_id.in_(ids), ContractDB.status == "active")
    return {wid for wid, clauses in rows if "no_trade" in (clauses or {})}


def check_planned_finish(db: Session, wrestler_ids: Iterable[str], planned_winner_id: Optional[str]) -> None:
    """Refuse a booking that has a wrestler with creative control planned to lose."""
    if not planned_winner_id:
        return
    for wid in wrestler_ids:
        if wid != planned_winner_id and has(db, wid, "creative_control"):
            w = db.get(GameWrestlerDB, wid)
            raise ClauseError(f"{w.name if w else 'A wrestler'} has creative control and won't agree to lose.")


def _title_match_since(db: Session, wrestler_id: str, since: str) -> bool:
    return db.query(MatchDB.id).join(MatchParticipantDB, MatchParticipantDB.match_id == MatchDB.id) \
        .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id) \
        .filter(MatchParticipantDB.wrestler_id == wrestler_id, MatchDB.is_completed.is_(True),
                MatchDB.is_title_match.is_(True), ShowDB.game_date >= since).first() is not None


def weekly(db: Session, world_id: str, game_date: str, notify: Optional[Callable] = None) -> List[Dict]:
    """Check title guarantees: kept once a title match happens, broken once the deadline passes."""
    out = []
    contracts = db.query(ContractDB).filter(ContractDB.world_id == world_id, ContractDB.status == "active",
                                            ContractDB.clauses.isnot(None)).order_by(ContractDB.id).all()
    for c in contracts:
        clause = (c.clauses or {}).get("title_guarantee")
        if not clause or clause.get("status") != "open":
            continue
        if _title_match_since(db, c.wrestler_id, clause.get("since") or ""):
            status = "kept"
        elif game_date > (clause.get("due") or game_date):
            status = "broken"
        else:
            continue
        c.clauses = {**c.clauses, "title_guarantee": {**clause, "status": status, "settled": game_date}}
        out.append({"contract_id": c.id, "wrestler_id": c.wrestler_id, "status": status})
        if status == "broken":
            w = db.get(GameWrestlerDB, c.wrestler_id)
            if w is not None:
                w.morale = max(0, (w.morale if w.morale is not None else 50) - BROKEN_MORALE)
                if notify is not None:
                    notify(f"[CONTRACT] {w.name}'s guaranteed title match never came. They're unhappy about it.",
                           c.federation_id)
    return out


def describe(clauses: Optional[Dict]) -> List[Dict]:
    return [{"key": k, "label": LABELS.get(k, k), **(v or {})} for k, v in (clauses or {}).items()]
