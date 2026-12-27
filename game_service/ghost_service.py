"""Race your ghost: a promotion's last run beside this one, week by week.

There are two ways back to an earlier day, and both leave a run to race:

* **rewinding** a world to a checkpoint throws the days after it away, so what
  each player promotion did with them is written down first (``GhostRunDB``);
* **branching** makes a new world and the old one carries on existing, so its
  weeks are read from there.

A week is one the business office settled: how many people came to its shows,
their average rating and the money left. Only weeks this run has also reached
are shown, so the ghost never gives away what's coming.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from game_service import timeline_service
from models.game_models import FinanceWeekDB, GameFederationDB, GhostRunDB, PlayerDB, ShowDB, WorldDB

SHOWN = 26  # weeks in the table; the totals cover the whole race
FEDS = "game_federations"


def weeks(db: Session, fed_id: str, after: str) -> List[Dict[str, Any]]:
    """The promotion's settled weeks after ``after``, oldest first."""
    settled = db.query(FinanceWeekDB).filter(
        FinanceWeekDB.federation_id == fed_id, FinanceWeekDB.week_ending > after,
    ).order_by(FinanceWeekDB.week_ending).all()
    if not settled:
        return []
    by_week: Dict[str, List[ShowDB]] = {str(w.week_ending): [] for w in settled}
    ends = list(by_week)
    for show in db.query(ShowDB).filter(
            ShowDB.federation_id == fed_id, ShowDB.is_completed.is_(True), ShowDB.game_date > after,
            ShowDB.game_date <= ends[-1]):
        end = next((e for e in ends if show.game_date <= e), None)
        if end is not None and show.game_date > (date.fromisoformat(end) - timedelta(days=7)).isoformat():
            by_week[end].append(show)
    out = []
    for w in settled:
        shows = by_week[str(w.week_ending)]
        rated = [s.overall_rating for s in shows if s.overall_rating is not None]
        out.append({"week": w.week_ending, "crowd": sum(s.attendance or 0 for s in shows),
                    "rating": round(sum(rated) / len(rated), 2) if rated else None, "money": w.budget_after})
    return out


def keep(db: Session, world: WorldDB, back_to: str) -> int:
    """Before a rewind: write down what each player promotion did after ``back_to``. Returns how many it kept."""
    kept = 0
    owners = {fid for (fid,) in db.query(PlayerDB.federation_id).filter(
        PlayerDB.world_id == world.id, PlayerDB.is_active.is_(True), PlayerDB.federation_id.isnot(None))}
    for fid in sorted(owners):
        run = weeks(db, fid, back_to)
        if not run:
            continue  # nothing was played, so the last ghost still stands
        db.query(GhostRunDB).filter(GhostRunDB.federation_id == fid).delete()
        db.add(GhostRunDB(world_id=world.id, federation_id=fid, started_on=back_to,
                          ended_on=str(world.current_game_date), weeks=run))
        kept += 1
    db.flush()
    return kept


def _parent(db: Session, world: WorldDB, fed_id: str, user_id: str) -> Optional[Tuple[WorldDB, str, str]]:
    """The world this one branched from, the promotion's id there and the day they split, if the user plays there."""
    lineage = timeline_service.lineage_of(world)
    parent = db.get(WorldDB, lineage.get("parent_world_id")) if lineage else None
    if lineage is None or parent is None or not lineage.get("branched_at_date") or db.query(PlayerDB.id).filter_by(
            world_id=parent.id, user_id=user_id, is_active=True).first() is None:
        return None
    origin = next((o for o, mine in ((lineage.get("id_map") or {}).get(FEDS) or {}).items() if mine == fed_id), None)
    if origin is None:
        return None
    grand = timeline_service.lineage_of(parent)
    there = ((grand.get("id_map") or {}).get(FEDS) or {}).get(origin) if grand else origin
    return (parent, there, str(lineage["branched_at_date"])) if there else None


def _score(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    rated = [r["rating"] for r in rows if r["rating"] is not None]
    money = [r["money"] for r in rows if r["money"] is not None]
    return {"crowd": sum(r["crowd"] for r in rows), "rating": round(sum(rated) / len(rated), 2) if rated else None,
            "money": money[-1] if money else None}


def view(db: Session, world: WorldDB, fed: GameFederationDB, user_id: str) -> Dict[str, Any]:
    """This run against the last one. ``ghost`` is None when there's no earlier run to race."""
    kept = db.query(GhostRunDB).filter_by(federation_id=fed.id, world_id=world.id).order_by(
        GhostRunDB.created_at.desc()).first()
    parent = None if kept is not None else _parent(db, world, str(fed.id), user_id)
    if kept is not None:
        started, ended, run, name = str(kept.started_on), str(kept.ended_on), list(kept.weeks or []), None
    elif parent is not None:
        there, fed_there, started = parent
        run, ended, name = weeks(db, fed_there, started), str(there.current_game_date), there.name
    else:
        return {"federation_id": fed.id, "ghost": None, "weeks": [], "you": None, "them": None}
    mine = {w["week"]: w for w in weeks(db, str(fed.id), started)}
    both = [(mine[w["week"]], w) for w in run if w["week"] in mine]
    return {
        "federation_id": fed.id,
        "ghost": {"started_on": started, "ended_on": ended, "world_name": name, "weeks": len(run),
                  "finished": bool(run) and str(world.current_game_date) > run[-1]["week"]},
        "weeks": [{"week": a["week"], "you": a, "them": b} for a, b in both[-SHOWN:]],
        "raced": len(both),
        "you": _score([a for a, _ in both]) if both else None,
        "them": _score([b for _, b in both]) if both else None,
    }
