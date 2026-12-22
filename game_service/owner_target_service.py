"""Owner targets: the board's quarterly goals for a player-run promotion.

Each calendar quarter (Jan-Mar, Apr-Jun, Jul-Sep, Oct-Dec of the game
calendar) the board sets three targets from how the last quarter went:

* **Show quality**: the average star rating of the quarter's shows, at least
  a tenth of a star better than last quarter (between 2.5 and 4.5).
* **Full houses**: the average share of seats filled, three points better
  than last quarter (between 50% and 95%).
* **In the black**: end the quarter with at least as much money as it began.

A new promotion with no last quarter gets 2.8 stars and 60% full. Progress
is visible all quarter. When the quarter ends the board grades it: each
target met pays a bonus (USD 10,000, scaled by prestige, never under half),
meeting all three adds a point of prestige, and meeting one or none puts a
warning from the board in the news. Nobody is fired.

AI-run promotions have no board to answer to here.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Callable, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from models.game_models import GameFederationDB, OwnerTargetDB, ShowDB, WorldDB

RATING, FILL, MONEY = "rating", "fill", "money"
LABELS = {RATING: "Show quality", FILL: "Full houses", MONEY: "In the black"}
RATING_STEP, RATING_FLOOR, RATING_CAP, RATING_START = 0.1, 2.5, 4.5, 2.8
FILL_STEP, FILL_FLOOR, FILL_CAP, FILL_START = 0.03, 0.5, 0.95, 0.6
BONUS_PER_TARGET = 10_000.0
SWEEP_PRESTIGE = 1
HISTORY = 4
CLOSE_BUDGET = "close_budget"  # key in an open row's results: the balance on the quarter's last day


def quarter_of(day: str) -> Tuple[str, str, str]:
    """(label, first day, last day) of the quarter that holds ``day``."""
    d = date.fromisoformat(day)
    q = (d.month - 1) // 3
    start = date(d.year, q * 3 + 1, 1)
    end = (date(d.year + 1, 1, 1) if q == 3 else date(d.year, q * 3 + 4, 1)) - timedelta(days=1)
    return f"{d.year}-Q{q + 1}", start.isoformat(), end.isoformat()


def _shows(db: Session, fed_id: str, start: str, end: str) -> List[ShowDB]:
    return (db.query(ShowDB)
            .filter(ShowDB.federation_id == fed_id, ShowDB.is_completed.is_(True),
                    ShowDB.is_canceled.isnot(True), ShowDB.game_date >= start, ShowDB.game_date <= end)
            .order_by(ShowDB.game_date, ShowDB.id).all())


def _averages(shows: List[ShowDB]) -> Dict[str, Optional[float]]:
    rated = [s.overall_rating for s in shows if s.overall_rating is not None]
    fills = [min(1.0, (s.attendance or 0) / s.capacity) for s in shows if s.attendance is not None and s.capacity]
    return {RATING: round(sum(rated) / len(rated), 2) if rated else None,
            FILL: round(sum(fills) / len(fills), 3) if fills else None}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _goals(db: Session, fed: GameFederationDB, starts_on: str) -> Dict[str, dict]:
    prev_end = (date.fromisoformat(starts_on) - timedelta(days=1)).isoformat()
    _label, prev_start, _ = quarter_of(prev_end)
    last = _averages(_shows(db, fed.id, prev_start, prev_end))
    rating = RATING_START if last[RATING] is None else round(
        _clamp(last[RATING] + RATING_STEP, RATING_FLOOR, RATING_CAP), 1)
    fill = FILL_START if last[FILL] is None else round(_clamp(last[FILL] + FILL_STEP, FILL_FLOOR, FILL_CAP), 2)
    return {
        RATING: {"label": LABELS[RATING], "goal": rating, "last_quarter": last[RATING]},
        FILL: {"label": LABELS[FILL], "goal": fill, "last_quarter": last[FILL]},
        MONEY: {"label": LABELS[MONEY], "goal": 0.0, "last_quarter": None},
    }


def _player_run(fed: Optional[GameFederationDB]) -> bool:
    return fed is not None and fed.is_npc is False and fed.is_active is not False


def current(db: Session, fed: GameFederationDB, today: str) -> Optional[OwnerTargetDB]:
    """This quarter's targets, set now if the quarter has none yet. None for an AI-run promotion."""
    if not _player_run(fed) or not today:
        return None
    label, start, end = quarter_of(today)
    row = db.query(OwnerTargetDB).filter_by(federation_id=fed.id, quarter=label).first()
    if row is None:
        row = OwnerTargetDB(world_id=fed.world_id, federation_id=fed.id, quarter=label, starts_on=start,
                            ends_on=end, start_budget=float(fed.budget or 0), targets=_goals(db, fed, start))
        db.add(row)
        db.flush()
    return row


def _actuals(db: Session, fed: GameFederationDB, row: OwnerTargetDB, through: str) -> Dict[str, dict]:
    end = min(through, row.ends_on)
    shows = _shows(db, fed.id, row.starts_on, end)
    avg = _averages(shows)
    closing = (row.results or {}).get(CLOSE_BUDGET) if through >= row.ends_on else None
    balance = float(fed.budget or 0) if closing is None else float(closing)
    money = round(balance - float(row.start_budget or 0), 2)
    out = {}
    for key, target in (row.targets or {}).items():
        actual = money if key == MONEY else avg.get(key)
        out[key] = {**target, "actual": actual, "met": None if actual is None else actual >= target["goal"]}
    return {"shows": len(shows), "targets": out}


def bonus_per_target(fed: GameFederationDB) -> float:
    return round(BONUS_PER_TARGET * max(0.5, (fed.prestige or 50) / 50.0), 2)


def grade(db: Session, fed: GameFederationDB, row: OwnerTargetDB, game_date: str,
          log_event: Optional[Callable] = None) -> OwnerTargetDB:
    """Close a finished quarter: pay a bonus per target met, and praise or warn."""
    if row.status == "graded":
        return row
    final = _actuals(db, fed, row, row.ends_on)
    met = [k for k, t in final["targets"].items() if t["met"]]
    reward = round(bonus_per_target(fed) * len(met), 2)
    fed.budget = float(fed.budget or 0) + reward
    total = len(final["targets"])
    if len(met) == total:
        fed.prestige = min(100, (fed.prestige or 50) + SWEEP_PRESTIGE)
        verdict = f"The board is delighted with {row.quarter}: every target met."
    elif len(met) <= 1:
        verdict = f"The board is unhappy with {row.quarter}: {len(met)} of {total} targets met."
    else:
        verdict = f"The board is satisfied with {row.quarter}: {len(met)} of {total} targets met."
    row.status, row.results, row.reward, row.verdict, row.graded_on = "graded", final, reward, verdict, game_date
    if log_event is not None:
        text = verdict + (f" Bonus: ${reward:,.0f}." if reward else "")
        log_event("owner_targets", f"{fed.name}: {text}", [fed.id], 7 if len(met) <= 1 else 5)
    return row


def tick(db: Session, world: WorldDB, game_date: str, log_event: Optional[Callable] = None) -> List[str]:
    """Grade quarters that have ended and set the new quarter's targets, for every player-run promotion."""
    lines = []
    feds = (db.query(GameFederationDB)
            .filter(GameFederationDB.world_id == world.id, GameFederationDB.is_npc.is_(False),
                    GameFederationDB.is_active.isnot(False))
            .order_by(GameFederationDB.id).all())
    for fed in feds:
        # On a quarter's last day, note the balance, so grading tomorrow isn't
        # swayed by tomorrow's takings or payroll.
        for row in (db.query(OwnerTargetDB)
                    .filter(OwnerTargetDB.federation_id == fed.id, OwnerTargetDB.status == "open",
                            OwnerTargetDB.ends_on == game_date).all()):
            row.results = {**(row.results or {}), CLOSE_BUDGET: float(fed.budget or 0)}
        for row in (db.query(OwnerTargetDB)
                    .filter(OwnerTargetDB.federation_id == fed.id, OwnerTargetDB.status == "open",
                            OwnerTargetDB.ends_on < game_date)
                    .order_by(OwnerTargetDB.ends_on).all()):
            lines.append(grade(db, fed, row, game_date, log_event).verdict)
        current(db, fed, game_date)
    return lines


def view(db: Session, fed: GameFederationDB, today: str) -> Dict:
    """This quarter's targets with progress so far, and the last few graded quarters."""
    row = current(db, fed, today)
    history = (db.query(OwnerTargetDB)
               .filter(OwnerTargetDB.federation_id == fed.id, OwnerTargetDB.status == "graded")
               .order_by(OwnerTargetDB.ends_on.desc()).limit(HISTORY).all())
    cur = None
    if row is not None and today:
        progress = _actuals(db, fed, row, today)
        days_left = (date.fromisoformat(row.ends_on) - date.fromisoformat(today)).days
        cur = {"quarter": row.quarter, "starts_on": row.starts_on, "ends_on": row.ends_on,
               "days_left": max(0, days_left), "shows": progress["shows"],
               "targets": [{"key": k, **t} for k, t in progress["targets"].items()],
               "bonus_per_target": bonus_per_target(fed)}
    return {
        "federation_id": fed.id, "has_board": row is not None, "current": cur,
        "history": [{"quarter": h.quarter, "verdict": h.verdict, "reward": h.reward,
                     "met": sum(1 for t in (h.results or {}).get("targets", {}).values() if t.get("met")),
                     "total": len((h.results or {}).get("targets", {}))} for h in history],
    }
