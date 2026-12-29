"""Financial statements: a promotion's profit and loss, by quarter.

Every Sunday, when the world settles each promotion's week, the week is
written down line by line (``FinanceWeekDB``):

- income: TV money, ticket gates, PPV buys, merchandise, sponsors;
- costs (negative): salaries, the wrestlers' cut of merchandise, venue hire,
  operations, production;
- other show money: whatever else moved through the week's show takings
  (celebrity fees, a joint supershow's gate split, house-show merchandise),
  so the lines always add up to what the week did to the budget.

A statement adds up the weeks in each calendar quarter of the game. Its net
is exactly the change in the promotion's budget over those weeks.
"""

from __future__ import annotations

from collections import OrderedDict
from datetime import date, timedelta
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from game_service import house_shows
from models.game_models import FinanceWeekDB, GameFederationDB, ShowDB

PPV_PRICE = 49.99
INCOME = ("tv", "gates", "ppv", "merch", "sponsors")
COSTS = ("salaries", "merch_to_talent", "venue", "operations", "production", "medical")
OTHER = "other_show_money"
LABELS = {
    "tv": "TV money", "gates": "Ticket gates", "ppv": "PPV buys", "merch": "Merchandise", "sponsors": "Sponsors",
    "salaries": "Salaries", "merch_to_talent": "Wrestlers' merchandise cut", "venue": "Venue hire",
    "operations": "Office, crew and buildings", "production": "Production", "medical": "Medical staff",
    OTHER: "Other show money",
}


def quarter_of(day: str) -> str:
    d = date.fromisoformat(day[:10])
    return f"{d.year} Q{(d.month - 1) // 3 + 1}"


def _week_start(week_ending: str) -> str:
    return (date.fromisoformat(week_ending[:10]) - timedelta(days=7)).isoformat()


def week_gates(db: Session, fed_id: str, week_ending: str) -> float:
    """What the week's shows took at the door."""
    db.flush()
    rows = db.query(ShowDB.gate_revenue).filter(ShowDB.federation_id == fed_id, ShowDB.is_completed.is_(True),
                                                ShowDB.game_date > _week_start(week_ending), ShowDB.game_date <= week_ending)
    return float(sum(gate or 0 for (gate,) in rows))


def _show_lines(db: Session, fed_id: str, week_ending: str) -> Dict[str, float]:
    start = _week_start(week_ending)
    shows = db.query(ShowDB).filter(ShowDB.federation_id == fed_id, ShowDB.is_completed.is_(True),
                                    ShowDB.game_date > start, ShowDB.game_date <= week_ending).all()
    lines = {"gates": 0.0, "ppv": 0.0, "merch": 0.0, "merch_to_talent": 0.0, "venue": 0.0}
    for s in shows:
        lines["gates"] += float(s.gate_revenue or 0)
        if s.show_type == "ppv":
            lines["ppv"] += (s.ppv_buys or 0) * PPV_PRICE
        elif not house_shows.is_house(s):
            lines["venue"] -= float(s.venue_cost or 0)
        impact = s.audience_impact if isinstance(s.audience_impact, dict) else {}
        lines["merch"] += float(impact.get("merch_revenue") or 0)
        lines["merch_to_talent"] -= float(impact.get("merch_paid_to_talent") or 0)
    return lines


def record_week(db: Session, fed: GameFederationDB, week_ending: str, *, tv: float, shows_net: float,
                sponsors: float, salaries: float, operations: float, production: float,
                medical: float = 0.0) -> FinanceWeekDB:
    """Write down the week just settled. ``shows_net`` is what the week's shows put in the budget."""
    lines = {"tv": float(tv or 0), **_show_lines(db, fed.id, week_ending), "sponsors": float(sponsors or 0),
             "salaries": -float(salaries or 0), "operations": -float(operations or 0),
             "production": -float(production or 0), "medical": -float(medical or 0)}
    show_parts = sum(lines[k] for k in ("gates", "ppv", "merch", "merch_to_talent", "venue"))
    lines[OTHER] = float(shows_net or 0) - show_parts
    lines = {k: round(v, 2) for k, v in lines.items()}
    row = FinanceWeekDB(world_id=fed.world_id, federation_id=fed.id, week_ending=week_ending, lines=lines,
                        net=round(sum(lines.values()), 2), budget_after=None)
    db.add(row)
    return row


def statements(db: Session, fed: GameFederationDB, quarters: int = 4) -> Dict:
    weeks = (db.query(FinanceWeekDB).filter(FinanceWeekDB.federation_id == fed.id)
             .order_by(FinanceWeekDB.week_ending).all())
    by_quarter: "OrderedDict[str, List[FinanceWeekDB]]" = OrderedDict()
    for w in weeks:
        by_quarter.setdefault(quarter_of(w.week_ending), []).append(w)
    out = []
    for label, rows in list(by_quarter.items())[-max(1, quarters):]:
        totals: Dict[str, float] = {}
        for w in rows:
            for k, v in (w.lines or {}).items():
                totals[k] = totals.get(k, 0.0) + float(v)
        income: List[Dict[str, Any]] = [{"key": k, "label": LABELS[k], "amount": round(totals.get(k, 0.0), 2)} for k in INCOME]
        costs: List[Dict[str, Any]] = [{"key": k, "label": LABELS[k], "amount": round(totals.get(k, 0.0), 2)} for k in COSTS]
        other = round(totals.get(OTHER, 0.0), 2)
        out.append({
            "quarter": label, "weeks": len(rows), "from": rows[0].week_ending, "to": rows[-1].week_ending,
            "income": income, "costs": costs, "other": {"key": OTHER, "label": LABELS[OTHER], "amount": other},
            "total_income": round(sum(i["amount"] for i in income), 2),
            "total_costs": round(sum(c["amount"] for c in costs), 2),
            "net": round(sum(totals.values()), 2),
            "budget_at_end": rows[-1].budget_after,
        })
    return {"federation_id": fed.id, "quarters": out}
