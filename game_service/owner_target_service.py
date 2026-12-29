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

Early in the quarter (its first two weeks, or until the first show if that's
later) the promoter can argue. Raising a target makes it harder and doubles
what it pays. Once a quarter, one target can be traded away: the board drops
it and makes another one harder, for the usual bonus.

AI-run promotions have no board to answer to here.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from game_service import lookups
from models.defaults import unless_none
from models.game_models import GameFederationDB, OwnerTargetDB, ShowDB, WorldDB

RATING, FILL, MONEY = "rating", "fill", "money"
LABELS = {RATING: "Show quality", FILL: "Full houses", MONEY: "In the black"}
RATING_STEP, RATING_FLOOR, RATING_CAP, RATING_START = 0.1, 2.5, 4.5, 2.8
FILL_STEP, FILL_FLOOR, FILL_CAP, FILL_START = 0.03, 0.5, 0.95, 0.6
BONUS_PER_TARGET = 10_000.0
ARGUE_DAYS = 14
HARDER_PAYS = 2
HARDER_STEP = {RATING: 0.3, FILL: 0.1}
HARDEST = {RATING: 4.8, FILL: 0.98}
HARDER_MONEY_SHARE, HARDER_MONEY_FLOOR = 0.05, 25_000.0  # of the money the quarter began with
SWEEP_PRESTIGE = 1
HISTORY = 4
CLOSE_BUDGET = "close_budget"  # key in an open row's results: the balance on the quarter's last day


class OwnerTargetError(ValueError):
    """The board won't hear it; the message says why."""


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
    last_rating, last_fill = last[RATING], last[FILL]
    rating = RATING_START if last_rating is None else round(
        _clamp(last_rating + RATING_STEP, RATING_FLOOR, RATING_CAP), 1)
    fill = FILL_START if last_fill is None else round(_clamp(last_fill + FILL_STEP, FILL_FLOOR, FILL_CAP), 2)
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
    row = lookups.one(db, OwnerTargetDB, federation_id=fed.id, quarter=label)
    if row is None:
        row = OwnerTargetDB(world_id=fed.world_id, federation_id=fed.id, quarter=label, starts_on=start,
                            ends_on=end, start_budget=float(fed.budget or 0), targets=_goals(db, fed, start))
        db.add(row)
        db.flush()
    return row


def _live(row: OwnerTargetDB) -> Dict[str, dict]:
    return {k: t for k, t in (row.targets or {}).items() if not t.get("dropped")}


def _actuals(db: Session, fed: GameFederationDB, row: OwnerTargetDB, through: str) -> Dict[str, Any]:
    end = min(through, row.ends_on)
    shows = _shows(db, fed.id, row.starts_on, end)
    avg = _averages(shows)
    closing = (row.results or {}).get(CLOSE_BUDGET) if through >= row.ends_on else None
    balance = float(fed.budget or 0) if closing is None else float(closing)
    money = round(balance - float(row.start_budget or 0), 2)
    out = {}
    for key, target in _live(row).items():
        actual = money if key == MONEY else avg.get(key)
        out[key] = {**target, "actual": actual, "met": None if actual is None else actual >= target["goal"]}
    return {"shows": len(shows), "targets": out}


def bonus_per_target(fed: GameFederationDB) -> float:
    return round(BONUS_PER_TARGET * max(0.5, unless_none(fed.prestige, 50) / 50.0), 2)


def _may_argue(db: Session, fed: GameFederationDB, row: OwnerTargetDB, today: str) -> bool:
    early = (date.fromisoformat(today) - date.fromisoformat(row.starts_on)).days < ARGUE_DAYS
    return row.status == "open" and (early or not _shows(db, fed.id, row.starts_on, today))


def _harder(key: str, target: dict, start_budget: float) -> Optional[dict]:
    """The target made harder, or None when it's as hard as it gets."""
    if target.get("harder"):
        return None
    if key == MONEY:
        goal = round(max(HARDER_MONEY_FLOOR, HARDER_MONEY_SHARE * start_budget), -3)
    else:
        goal = round(min(HARDEST[key], target["goal"] + HARDER_STEP[key]), 2)
        if goal <= target["goal"]:
            return None
    return {**target, "goal": goal, "harder": True, "first_goal": target["goal"]}


def _pick(row: OwnerTargetDB, key: str) -> dict:
    target = _live(row).get(key)
    if target is None:
        raise OwnerTargetError("That isn't one of this quarter's targets")
    return target


def argue(db: Session, fed: GameFederationDB, today: str, key: str, trade_away: Optional[str] = None) -> OwnerTargetDB:
    """Make ``key`` harder: for double its bonus, or in exchange for dropping ``trade_away``."""
    row = current(db, fed, today)
    if row is None:
        raise OwnerTargetError("This promotion has no board")
    if not _may_argue(db, fed, row, today):
        raise OwnerTargetError(f"The board hears arguments in the first {ARGUE_DAYS} days of a quarter")
    targets = {k: dict(t) for k, t in (row.targets or {}).items()}
    if trade_away is not None:
        _pick(row, trade_away)
        if trade_away == key:
            raise OwnerTargetError("Trade a target away against a different one")
        if any(t.get("dropped") for t in targets.values()):
            raise OwnerTargetError("The board has already dropped a target this quarter")
        if targets[trade_away].get("harder"):
            raise OwnerTargetError("You've already agreed to a harder version of that target")
        if trade_away == MONEY and float(fed.budget or 0) < 0:
            raise OwnerTargetError("The board won't drop the money target while you're in debt")
        targets[trade_away]["dropped"] = True
    harder = _harder(key, _pick(row, key), float(row.start_budget or 0))
    if harder is None:
        raise OwnerTargetError(f"{LABELS[key]} is as hard as the board will make it")
    targets[key] = {**harder, "pays": 1 if trade_away else HARDER_PAYS}
    row.targets = targets
    db.flush()
    return row


def grade(db: Session, fed: GameFederationDB, row: OwnerTargetDB, game_date: str,
          log_event: Optional[Callable] = None) -> OwnerTargetDB:
    """Close a finished quarter: pay a bonus per target met, and praise or warn."""
    if row.status == "graded":
        return row
    final = _actuals(db, fed, row, row.ends_on)
    met = [k for k, t in final["targets"].items() if t["met"]]
    reward = round(bonus_per_target(fed) * sum(final["targets"][k].get("pays", 1) for k in met), 2)
    fed.budget = float(fed.budget or 0) + reward
    total = len(final["targets"])
    if len(met) == total:
        fed.prestige = min(100, unless_none(fed.prestige, 50) + SWEEP_PRESTIGE)
        verdict = f"The board is delighted with {row.quarter}: every target met."
    elif not met or total - len(met) > 1:
        verdict = f"The board is unhappy with {row.quarter}: {len(met)} of {total} targets met."
    else:
        verdict = f"The board is satisfied with {row.quarter}: {len(met)} of {total} targets met."
    row.status, row.results, row.reward, row.verdict, row.graded_on = "graded", final, reward, verdict, game_date
    if log_event is not None:
        text = verdict + (f" Bonus: ${reward:,.0f}." if reward else "")
        log_event("owner_targets", f"{fed.name}: {text}", [fed.id], 7 if "unhappy" in verdict else 5)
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
               "targets": [{"key": k, "pays": 1, "harder": False,
                            "could_be": (_harder(k, t, float(row.start_budget or 0)) or {}).get("goal"), **t}
                           for k, t in progress["targets"].items()],
               "dropped": next((t["label"] for t in (row.targets or {}).values() if t.get("dropped")), None),
               "can_argue": _may_argue(db, fed, row, today),
               "bonus_per_target": bonus_per_target(fed)}
    return {
        "federation_id": fed.id, "has_board": row is not None, "current": cur,
        "history": [{"quarter": h.quarter, "verdict": h.verdict, "reward": h.reward,
                     "met": sum(1 for t in (h.results or {}).get("targets", {}).values() if t.get("met")),
                     "total": len((h.results or {}).get("targets", {}))} for h in history],
    }
