"""Milestones: a 100th match, a 50th win, five years with one promotion.

After a player-run promotion's show, everyone who wrestled on it is checked
for round numbers:

- matches: 100, 250, 500, 1,000;
- wins: 50, 100, 250, 500;
- years with their current promotion (from their first contract there that
  is still part of one unbroken run of active contracts): 5, 10, 15, 20.

Each milestone fires once per wrestler, ever: it is written to their career
highlights under its own key, and that key is checked before anything is
announced. A news item goes out, and the player who runs the wrestler's
promotion (or plays the wrestler) gets an alert.
"""
from __future__ import annotations

from datetime import date
from typing import Dict, List, NamedTuple, Optional

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from game_service import notification_service, record_book
from models.game_models import (
    CareerHighlightDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB,
    WorldNewsDB,
)
from models.ids import stable_key

MATCH_MARKS = (100, 250, 500, 1000)
WIN_MARKS = (50, 100, 250, 500)
YEAR_MARKS = (5, 10, 15, 20)
SIGNIFICANCE = {"matches": 6, "wins": 7, "years": 6}


def _ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n:,}{suffix}"


def _counts(db: Session, world_id: str, wrestler_ids: List[str]) -> Dict[str, Dict[str, int]]:
    """wrestler id -> career matches and wins. Someone with no matches is left out."""
    rows = (db.query(MatchParticipantDB.wrestler_id, func.count(),
                     func.sum(case((MatchParticipantDB.is_winner.is_(True), 1), else_=0)))
            .join(MatchDB, MatchDB.id == MatchParticipantDB.match_id)
            .filter(MatchDB.world_id == world_id, MatchDB.is_completed.is_(True),
                    MatchParticipantDB.wrestler_id.in_(wrestler_ids),
                    MatchParticipantDB.role.notin_(record_book.NOT_WRESTLING))
            .group_by(MatchParticipantDB.wrestler_id))
    return {wid: {"matches": int(matches), "wins": int(wins or 0)} for wid, matches, wins in rows}


def tenure_years(db: Session, wrestler_id: str, federation_id: str, today: str, contracts=None) -> int:
    """Whole years since the start of the wrestler's current run at this promotion."""
    if contracts is None:
        contracts = _contracts(db, [wrestler_id]).get(wrestler_id, [])
    contracts = [c for c in contracts if c.federation_id == federation_id]
    active = [c for c in contracts if c.status == "active" and c.start_date]
    if not active:
        return 0
    start = active[0].start_date
    # Walk back through earlier contracts that ran straight into this run.
    for c in contracts:
        if c.start_date and c.start_date < start and c.end_date and c.end_date >= start:
            start = c.start_date
    try:
        now, began = date.fromisoformat(today[:10]), date.fromisoformat(start[:10])
    except (TypeError, ValueError):
        return 0
    years = now.year - began.year - ((now.month, now.day) < (began.month, began.day))
    return max(0, years)


def _contracts(db: Session, wrestler_ids: List[str]) -> Dict[str, list]:
    """wrestler id -> every contract they have signed, latest start first."""
    out: Dict[str, list] = {}
    for row in db.query(ContractDB.wrestler_id, ContractDB.federation_id, ContractDB.status, ContractDB.start_date,
                        ContractDB.end_date).filter(
            ContractDB.wrestler_id.in_(wrestler_ids)).order_by(ContractDB.start_date.desc()):
        out.setdefault(row.wrestler_id, []).append(row)
    return out


def _marked(db: Session, wrestler_ids: List[str]) -> Dict[str, set]:
    """wrestler id -> the milestones already written down for them."""
    out: Dict[str, set] = {}
    for wid, key in db.query(CareerHighlightDB.wrestler_id, CareerHighlightDB.highlight_type).filter(
            CareerHighlightDB.wrestler_id.in_(wrestler_ids), CareerHighlightDB.highlight_type.like("ms_%")):
        out.setdefault(wid, set()).add(key)
    return out


class Careers(NamedTuple):
    """What ``due`` needs about everyone on a card, read in three queries however long the card is."""
    counts: Dict[str, Dict[str, int]]
    contracts: Dict[str, list]
    marked: Dict[str, set]

    @classmethod
    def of(cls, db: Session, world_id: str, wrestler_ids: List[str]) -> "Careers":
        return cls(_counts(db, world_id, wrestler_ids), _contracts(db, wrestler_ids), _marked(db, wrestler_ids))


def due(db: Session, world_id: str, wrestler: GameWrestlerDB, federation_id: Optional[str], today: str,
        careers: Optional[Careers] = None) -> List[Dict]:
    """Milestones the wrestler has reached and that have not been marked yet."""
    careers = careers or Careers.of(db, world_id, [wrestler.id])
    counts = careers.counts.get(wrestler.id, {"matches": 0, "wins": 0})
    reached = [("matches", m) for m in MATCH_MARKS if counts["matches"] >= m]
    reached += [("wins", m) for m in WIN_MARKS if counts["wins"] >= m]
    fed_key = stable_key(federation_id)[:8] if federation_id else None
    if federation_id:
        years = tenure_years(db, wrestler.id, federation_id, today, careers.contracts.get(wrestler.id, []))
        reached += [("years", m) for m in YEAR_MARKS if years >= m]
    keys = careers.marked.get(wrestler.id, ())
    out = []
    for kind, mark in reached:
        key = f"ms_{kind}_{mark}" + (f"_{fed_key}" if kind == "years" else "")
        if key not in keys:
            out.append({"kind": kind, "mark": mark, "key": key})
    return out


def _sentence(kind: str, mark: int, name: str, fed_name: str) -> tuple:
    if kind == "matches":
        return f"MILESTONE: {name} wrestles their {_ordinal(mark)} match", \
            f"{name} has now wrestled {mark:,} matches."
    if kind == "wins":
        return f"MILESTONE: {name} picks up their {_ordinal(mark)} win", \
            f"{name} has now won {mark:,} matches."
    return f"MILESTONE: {name} marks {mark} years with {fed_name}", \
        f"{name} has been with {fed_name} for {mark} straight years."


def on_show(db: Session, show: ShowDB, fed: Optional[GameFederationDB], segments) -> List[str]:
    if fed is None or fed.is_npc is not False:
        return []
    match_ids = [s.match_id for s in segments if s.segment_type == "match" and s.match_id]
    if not match_ids:
        return []
    ids = sorted({wid for (wid,) in db.query(MatchParticipantDB.wrestler_id).filter(
        MatchParticipantDB.match_id.in_(match_ids), MatchParticipantDB.role.notin_(record_book.NOT_WRESTLING))})
    lines: List[str] = []
    careers = Careers.of(db, show.world_id, ids)
    for wrestler in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(ids)).order_by(GameWrestlerDB.id).all():
        home_id = min((c.federation_id for c in careers.contracts.get(wrestler.id, []) if c.status == "active"),
                      default=None)
        home_fed = db.get(GameFederationDB, home_id) if home_id else None
        for m in due(db, show.world_id, wrestler, home_id, show.game_date, careers):
            head, body = _sentence(m["kind"], m["mark"], wrestler.name, home_fed.name if home_fed else "")
            db.add(CareerHighlightDB(wrestler_id=wrestler.id, highlight_type=m["key"], description=body,
                                     game_date=show.game_date, significance=SIGNIFICANCE[m["kind"]]))
            db.add(WorldNewsDB(world_id=show.world_id, headline=head[:200], body=body, category="milestone",
                               game_date=show.game_date, is_kayfabe=True, source="Milestones",
                               related_entities=[wrestler.id]))
            notification_service.notify_players(
                db, show.world_id, "milestone", head.replace("MILESTONE: ", ""), body,
                federation_ids=[home_id] if home_id else [], wrestler_ids=[wrestler.id],
                link=f"/wrestlers/{wrestler.id}", key=f"{m['key']}:{wrestler.id}")
            lines.append(head.replace("MILESTONE: ", "") + ".")
        db.flush()
    return lines
