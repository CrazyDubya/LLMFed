"""What drives a wrestler: the reason they're in the business, and what it does to a deal.

Every wrestler has a stored motivation (``WrestlerBackstoryDB.wrestling_motivation``). It
changes five things:

* **the ask**: how much more or less than their worth they want to stay;
* **clauses**: which of them is worth real money to them, and which is not;
* **settling**: how far under the ask an offer can be and still get a yes;
* **offers elsewhere**: how much weekly money a more famous promotion is worth to them;
* **what they knock on your door about**: a wrestler here for the money notices being
  underpaid sooner, and one here to compete won't sit at home as long.

A wrestler with no backstory behaves as everyone did before: nothing here is random.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Mapping, Optional

from sqlalchemy.orm import Session

CLAUSE_WORTH = 0.08  # what a clause takes off the ask for someone who doesn't care either way
FAMOUS_PRESTIGE = 65  # a promotion that makes stars
SMALL_PRESTIGE = 40
FAME_SWING = 0.10  # less to stay somewhere famous, more to stay somewhere small


@dataclass(frozen=True)
class Drive:
    label: str
    reads: str  # what a promoter should know at the table
    ask: float = 1.0
    settle: float = 1.0  # signs at this share of the ask
    clauses: Mapping[str, float] = field(default_factory=dict)
    prestige_pull: float = 0.0  # 0.3: a promotion 10 prestige higher is worth 3% more pay
    underpaid_share: Optional[float] = None  # asks for a raise under this share of their worth
    unused_days: Optional[int] = None  # complains after this many days without a match
    fame: bool = False


NEUTRAL = Drive("", "")
DRIVES: Dict[str, Drive] = {
    "money": Drive(
        "Money", "Wants more than the going rate, and clauses hardly count.",
        ask=1.10, clauses={"creative_control": 0.03, "title_guarantee": 0.03, "no_trade": 0.03},
        underpaid_share=0.92),
    "legacy": Drive(
        "Legacy", "A promised title match is worth twice the usual to them.",
        clauses={"title_guarantee": 0.16}, prestige_pull=0.3),
    "fame": Drive(
        "Fame", "Takes less to stay somewhere famous, and wants more to stay somewhere small.",
        clauses={"creative_control": 0.10}, prestige_pull=0.6, fame=True),
    "passion": Drive(
        "Love of wrestling", "Settles for a little under the ask, but hates sitting at home.",
        settle=0.93, unused_days=14),
    "competition": Drive(
        "Competition", "A promised title match goes a long way, and they hate sitting at home.",
        clauses={"title_guarantee": 0.14, "creative_control": 0.02}, unused_days=14),
    "artistic_expression": Drive(
        "The art of it", "Creative control is worth twice the usual to them.",
        clauses={"creative_control": 0.16}),
    "family_tradition": Drive(
        "Family tradition", "Asks for less to stay put, and a no-trade promise counts for more.",
        ask=0.95, clauses={"no_trade": 0.14}),
    "escape": Drive(
        "A way out", "Security matters most: a no-trade promise is worth twice the usual.",
        settle=0.97, clauses={"no_trade": 0.16}),
    "prove_doubters_wrong": Drive(
        "Proving people wrong", "Notices a lowball offer, and a promised title match helps.",
        ask=1.05, clauses={"title_guarantee": 0.12}, underpaid_share=0.88),
}


def of(motivation: Optional[str]) -> Drive:
    return DRIVES.get(motivation or "", NEUTRAL)


def of_wrestlers(db: Session, wrestler_ids) -> Dict[str, Drive]:
    from models.wrestler_models import WrestlerBackstoryDB
    ids = sorted(set(wrestler_ids))
    if not ids:
        return {}
    rows = db.query(WrestlerBackstoryDB.wrestler_id, WrestlerBackstoryDB.wrestling_motivation).filter(
        WrestlerBackstoryDB.wrestler_id.in_(ids))
    return {wid: of(motivation) for wid, motivation in rows}


def of_wrestler(db: Session, wrestler_id: str) -> Drive:
    return of_wrestlers(db, [wrestler_id]).get(wrestler_id, NEUTRAL)


def ask_factor(db: Session, drive: Drive, federation_id: str) -> float:
    """What the drive does to the salary they name."""
    from models.game_models import GameFederationDB
    factor = drive.ask
    if drive.fame:
        fed = db.get(GameFederationDB, federation_id)
        prestige = fed.prestige if fed is not None and fed.prestige is not None else 50
        if prestige >= FAMOUS_PRESTIGE:
            factor *= 1 - FAME_SWING
        elif prestige < SMALL_PRESTIGE:
            factor *= 1 + FAME_SWING
    return factor


def clause_worth(drive: Drive, clause: str) -> float:
    return drive.clauses.get(clause, CLAUSE_WORTH)


def pay_worth(drive: Drive, salary: float, prestige: Optional[float]) -> float:
    """What an offer is worth to them when they weigh it against another promotion's."""
    return salary * (1 + drive.prestige_pull * ((50 if prestige is None else prestige) - 50) / 100)


def summary(drive: Drive) -> Optional[dict]:
    """For the promoter at the table: what drives them and what each clause is worth."""
    from game_service import clause_service
    if not drive.label:
        return None
    return {"label": drive.label, "reads": drive.reads,
            "clauses": {c: round(clause_worth(drive, c) * 100) for c in clause_service.CLAUSES}}
