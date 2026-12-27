"""The Monday meeting: one agenda a week, in the order a booker would take it.

Decisions first, then the week's cards, the roster, the stories and the money. Each
step is a short list pulled from the services that already own it, so nothing here is
stored and every line points at the screen where the promoter acts on it. The web
page walks through the steps one at a time and ends by playing the week.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import loose_ends_service, needs_you_service, owner_target_service, workload_service
from models.game_models import (
    ContractDB, FinanceWeekDB, GameFederationDB, GameWrestlerDB, PlayerDB, ShowDB, ShowSegmentDB, WorldDB,
)

WEEK_DAYS = 7
CONTRACT_DAYS = 45
LOW_MORALE = 30
MAX_LINES = 6


def _line(text: str, screen: Optional[str] = None, show_id: Optional[str] = None) -> Dict[str, Any]:
    return {"text": text, "screen": screen, "show_id": show_id}


def _named(people: List[str]) -> str:
    """'Ace, Bo and 3 others'."""
    if len(people) <= 3:
        return people[0] if len(people) == 1 else f"{', '.join(people[:-1])} and {people[-1]}"
    return f"{', '.join(people[:3])} and {len(people) - 3} other{'s' if len(people) > 4 else ''}"


def _cards(db: Session, fed_id: str, today: str, until: str) -> List[Dict[str, Any]]:
    shows = db.query(ShowDB).filter(
        ShowDB.federation_id == fed_id, ShowDB.is_completed.isnot(True), ShowDB.is_canceled.isnot(True),
        ShowDB.game_date >= today, ShowDB.game_date < until).order_by(ShowDB.game_date, ShowDB.id).all()
    out = []
    for show in shows:
        booked = db.query(ShowSegmentDB.id).filter(ShowSegmentDB.show_id == show.id).count()
        state = f"{booked} segment{'' if booked == 1 else 's'} booked" if booked else "nothing booked yet"
        out.append({**_line(f"{show.name} on {show.game_date}: {state}.", "shows", show.id), "empty": not booked})
    return out


def _roster(db: Session, fed_id: str, today: str) -> List[Dict[str, Any]]:
    people = workload_service.workload(db, fed_id, today)["wrestlers"]
    groups = (("injured", [p["name"] for p in people if p["injured"]]),
              ("worn down or overworked, so rest them", [p["name"] for p in people if p["warnings"] and not p["injured"]]))
    out = [_line(f"{_named(names)} {'is' if len(names) == 1 else 'are'} {what}.", "roster") for what, names in groups if names]
    contracts = db.query(GameWrestlerDB, ContractDB.end_date).join(
        ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == fed_id, ContractDB.status == "active").order_by(GameWrestlerDB.name, GameWrestlerDB.id).all()
    unhappy = [w.name for w, _ in contracts if w.morale is not None and w.morale < LOW_MORALE]
    if unhappy:
        out.append(_line(f"{_named(unhappy)} {'is' if len(unhappy) == 1 else 'are'} unhappy. A talk may help.", "talent"))
    soon = (date.fromisoformat(today) + timedelta(days=CONTRACT_DAYS)).isoformat()
    ending = [w.name for w, end in contracts if end and today <= end <= soon]
    if ending:
        out.append(_line(f"{_named(ending)} {'has a contract' if len(ending) == 1 else 'have contracts'} "
                         f"ending in the next {CONTRACT_DAYS} days.", "talent"))
    return out


def _money(db: Session, fed: GameFederationDB, today: str) -> List[Dict[str, Any]]:
    out = []
    week = db.query(FinanceWeekDB).filter(FinanceWeekDB.federation_id == fed.id).order_by(
        FinanceWeekDB.week_ending.desc()).first()
    if week is not None:
        net = round(sum(float(v) for v in (week.lines or {}).values()))
        out.append(_line(f"Last week you {'made' if net >= 0 else 'lost'} ${abs(net):,}. "
                         f"The budget is ${round(fed.budget or 0):,}.", "business"))
    current = owner_target_service.view(db, fed, today)["current"]
    behind = [t["label"] for t in (current or {}).get("targets", []) if not t.get("met") and not t.get("dropped")]
    if current and behind:
        out.append(_line(f"With {current['days_left']} days left in {current['quarter']}, you're short on: "
                         f"{', '.join(behind)}.", "business"))
    return out


def agenda(db: Session, world: WorldDB, player: PlayerDB) -> Dict[str, Any]:
    """This week's meeting for the player's promotion."""
    today = world.current_game_date
    fed = db.get(GameFederationDB, player.federation_id) if player.federation_id else None
    if fed is None:
        raise ValueError("Only a promoter holds this meeting")
    until = (date.fromisoformat(today) + timedelta(days=WEEK_DAYS)).isoformat()
    decisions = [_line(i["text"], i["screen"]) for i in needs_you_service.build(db, world, player)["items"]
                 if i["kind"] != "next_show"]
    stories = [_line(i["text"], "storylines") for i in loose_ends_service.build(db, world, fed)["items"]
               if not i["booked"] and i["kind"] != "promise"]
    steps = (
        ("decisions", "Decisions", "Answers other people are waiting for.", decisions),
        ("cards", "This week's cards", "Every show you run in the next seven days.", _cards(db, str(fed.id), today, until)),
        ("roster", "The roster", "Who's hurt, tired, unhappy or nearly out of contract.", _roster(db, str(fed.id), today)),
        ("stories", "The stories", "What the crowd is still waiting for.", stories),
        ("money", "The money", "Where the books and the board stand.", _money(db, fed, today)),
    )
    return {"federation_id": fed.id, "federation": fed.name, "week_of": today, "until": until,
            "steps": [{"key": key, "title": title, "about": about, "items": items[:MAX_LINES],
                       "more": max(0, len(items) - MAX_LINES)} for key, title, about, items in steps]}
