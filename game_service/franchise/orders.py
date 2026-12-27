"""The queue: moves an owner has planned, each with its moment and what to do if it can't be made.

Orders are looked at in their order, every game day, before the autopilot
decides anything. An order runs when its moment has come and the one it waits
for is done. If the move can't be made, its fallback says what happens:

* ``wait``: try again tomorrow, until it works or expires;
* ``next_best``: hand it to the autopilot, which picks the best it can of the same kind;
* ``skip``: drop it, with the reason;
* ``ask``: put it to the owner.

The queue runs whatever the autopilot's mode, because every order in it is the
owner's own decision, made early.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import league_rules
from game_service.franchise import autopilot, guidance as guidance_service, ledger, moves
from game_service.franchise.deciding import Option
from game_service.franchise.moves import Desk, MoveError
from models.franchise_models import FranchiseOrderDB
from models.game_models import ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, WorldDB

MAX_ORDERS = 60
FALLBACKS = ("wait", "next_best", "skip", "ask")
REPEATS = ("never", "season")
WHENS: Dict[str, Dict[str, Any]] = {
    "now": {"label": "As soon as possible", "needs": []},
    "date": {"label": "On a date", "needs": ["date"]},
    "season": {"label": "At the start of a season", "needs": ["year"]},
    "cash_over": {"label": "When we have at least", "needs": ["amount"]},
    "cash_under": {"label": "When cash falls under", "needs": ["amount"]},
    "roster_under": {"label": "When the roster falls under", "needs": ["count"]},
    "title_vacant": {"label": "When a title is vacant", "needs": ["championship_id"]},
    "popularity_over": {"label": "When a wrestler's popularity reaches", "needs": ["wrestler_id", "value"]},
    "deal_ending": {"label": "When a wrestler's deal has four weeks left", "needs": ["wrestler_id"]},
}
DEAL_ENDING_DAYS = 28


class OrderError(ValueError):
    """An order that can't be queued; the message is for the owner."""


def _day(value: Any, what: str) -> str:
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise OrderError(f"{what} is a date like 2027-03-01.") from None


def clean_when(db: Session, world_id: str, when: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    when = dict(when or {"type": "now"})
    kind = when.get("type")
    if kind not in WHENS:
        raise OrderError("Pick when it should happen.")
    out: Dict[str, Any] = {"type": kind}
    for need in WHENS[kind]["needs"]:
        value = when.get(need)
        if value is None or value == "":
            raise OrderError(f"{WHENS[kind]['label']}: say which.")
        if need == "date":
            value = _day(value, "The day")
        elif need in ("amount", "value", "count", "year"):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise OrderError(f"{WHENS[kind]['label']}: that needs a number.")
            value = value if need == "amount" else int(value)
        else:
            model = ChampionshipDB if need == "championship_id" else GameWrestlerDB
            found = db.get(model, value) if isinstance(value, str) else None
            if found is None or found.world_id != world_id:
                raise OrderError("That isn't in this world.")
        out[need] = value
    return out


def _clean_params(move: str, params: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
    missing = [n for n in moves.QUEUE_MOVES[move]["needs"] if n not in params]
    if missing:
        raise OrderError(f"{moves.QUEUE_MOVES[move]['label']}: say {missing[0].replace('_id', '').replace('_', ' ')}.")
    if len(str(params)) > 4000:
        raise OrderError("That order is too long.")
    return params


def listed(db: Session, federation_id: str, *, open_only: bool = False) -> List[FranchiseOrderDB]:
    q = db.query(FranchiseOrderDB).filter(FranchiseOrderDB.federation_id == federation_id)
    if open_only:
        q = q.filter(FranchiseOrderDB.status == "queued")
    return q.order_by(FranchiseOrderDB.position, FranchiseOrderDB.id).all()


def add(db: Session, world: WorldDB, fed: GameFederationDB, *, move: str, params: Optional[Dict[str, Any]] = None,
        when: Optional[Dict[str, Any]] = None, fallback: str = "wait", repeat: str = "never",
        expires_on: Optional[str] = None, after_order_id: Optional[str] = None) -> FranchiseOrderDB:
    if move not in moves.QUEUE_MOVES:
        raise OrderError("That isn't something the queue can do.")
    if fallback not in FALLBACKS or repeat not in REPEATS:
        raise OrderError("Pick what happens if it can't be done.")
    queued = listed(db, fed.id, open_only=True)
    if len(queued) >= MAX_ORDERS:
        raise OrderError(f"The queue holds {MAX_ORDERS} moves.")
    if after_order_id is not None and after_order_id not in {o.id for o in queued}:
        raise OrderError("The move it waits for isn't in your queue.")
    params = _clean_params(move, params)
    if move == "change_guidance":
        # Checked now, so a bad change isn't found out in three years.
        row = guidance_service.row(db, fed.id)
        try:
            guidance_service.clean(db, world.id, params["guidance"], row.guidance if row else None)
        except (guidance_service.GuidanceError, AttributeError) as exc:
            raise OrderError(str(exc)) from exc
    last = max((o.position for o in listed(db, fed.id)), default=0)
    found = FranchiseOrderDB(
        world_id=world.id, federation_id=fed.id, position=last + 1, move=move, params=params,
        due_when=clean_when(db, world.id, when), fallback=fallback, repeat=repeat,
        expires_on=_day(expires_on, "The last day") if expires_on else None, after_order_id=after_order_id,
        created_on=world.current_game_date, status="queued",
    )
    db.add(found)
    db.flush()
    return found


def cancel(db: Session, order: FranchiseOrderDB, today: str) -> None:
    """Take an order out, and anything that was waiting for it."""
    if order.status != "queued":
        raise OrderError("That move is no longer waiting.")
    order.status, order.finished_on, order.last_note = "canceled", today, "You took it out."
    for later in listed(db, order.federation_id, open_only=True):
        if later.after_order_id == order.id:
            cancel(db, later, today)
            later.last_note = "The move it waited for was taken out."


def reorder(db: Session, federation_id: str, order_ids: List[str]) -> None:
    queued = {o.id: o for o in listed(db, federation_id, open_only=True)}
    if set(order_ids) != set(queued) or len(order_ids) != len(queued):
        raise OrderError("The queue changed. Load it again and try once more.")
    slots = sorted(o.position for o in queued.values())
    for position, order_id in zip(slots, order_ids):
        queued[order_id].position = position


def due(d: Desk, order: FranchiseOrderDB) -> bool:
    """Whether this order's moment has come."""
    if order.after_order_id:
        before = d.db.get(FranchiseOrderDB, order.after_order_id)
        if before is not None and before.status == "queued":
            return False
    when = order.due_when or {}
    kind = when.get("type", "now")
    if kind == "now":
        return True
    if kind == "date":
        return d.today >= when["date"]
    if kind == "season":
        return int(d.today[:4]) >= when["year"]
    if kind == "cash_over":
        return (d.fed.budget or 0) >= when["amount"]
    if kind == "cash_under":
        return (d.fed.budget or 0) < when["amount"]
    if kind == "roster_under":
        return league_rules.standing(d.db, d.fed.id)[0] < when["count"]
    if kind == "title_vacant":
        title = d.db.get(ChampionshipDB, when["championship_id"])
        return title is not None and bool(title.is_active) and title.current_holder_id is None
    if kind == "popularity_over":
        w = d.db.get(GameWrestlerDB, when["wrestler_id"])
        return w is not None and (w.popularity or 0) >= when["value"]
    if kind == "deal_ending":
        contract = d.db.query(ContractDB).filter(
            ContractDB.federation_id == d.fed.id, ContractDB.wrestler_id == when["wrestler_id"],
            ContractDB.status == "active").first()
        return bool(contract and contract.end_date and contract.end_date <= ledger.after(d.today, DEAL_ENDING_DAYS))
    return False


def _finish(d: Desk, order: FranchiseOrderDB, status: str, note: str) -> None:
    order.status, order.last_note, order.finished_on = status, note, d.today
    if status == "done" and order.repeat == "season":
        again = add(d.db, d.world, d.fed, move=order.move, params=order.params, fallback=order.fallback,
                    repeat="season", when={"type": "season", "year": int(d.today[:4]) + 1})
        again.position = order.position


def _next_best(d: Desk, order: FranchiseOrderDB, why: str) -> bool:
    """Let the autopilot choose the best of the same kind. True when it did something."""
    kind = moves.QUEUE_MOVES[order.move]["kind"]
    before = len(ledger.recent(d.db, d.fed.id, limit=500, since_tick=(d.world.current_tick or 0) - 1))
    if order.move == "sign":
        options = [o for o in autopilot.signing_options(d, short=True) if o.key != "nothing"]
        autopilot.choose(d, "signing", options, weight=2, label=order.id)
    elif kind == "feud":
        autopilot.feuds(d)
    elif kind == "push" and order.move == "push":
        autopilot.pushes(d)
    elif kind == "business":
        autopilot.business(d)
    elif kind == "school":
        autopilot.school(d)
    did = len(ledger.recent(d.db, d.fed.id, limit=500, since_tick=(d.world.current_tick or 0) - 1)) > before
    return did


def run_due(d: Desk) -> int:
    """Run every order whose moment has come. Returns how many were carried out."""
    done = 0
    for order in listed(d.db, d.fed.id, open_only=True):
        if order.status != "queued":
            continue  # taken out with the one it waited for
        if order.expires_on and d.today > order.expires_on:
            note = f"Its last day passed. {order.last_note}" if order.last_note else "Its last day passed."
            _finish(d, order, "expired", note)
            continue
        if not due(d, order):
            continue
        order.tries = (order.tries or 0) + 1
        try:
            line = moves.run(d, order.move, order.params)
        except MoveError as exc:
            _fall_back(d, order, str(exc))
            continue
        _finish(d, order, "done", line)
        done += 1
        ledger.record(d.db, d.world, d.fed, kind=moves.QUEUE_MOVES[order.move]["kind"], source="queue", headline=line,
                      reason="From your queue.", weight=2, subject_id=(order.params or {}).get("wrestler_id"))
    return done


def _fall_back(d: Desk, order: FranchiseOrderDB, why: str) -> None:
    order.last_note = why
    if order.fallback == "wait":
        return
    if order.fallback == "next_best":
        if _next_best(d, order, why):
            _finish(d, order, "done", f"{why} It did the next best thing.")
        return
    if order.fallback == "skip":
        _finish(d, order, "skipped", why)
    else:
        label = describe(d.db, order)
        ledger.record(d.db, d.world, d.fed, kind=moves.QUEUE_MOVES[order.move]["kind"], source="queue",
                      headline=f"Couldn't do this from your queue: {label}", reason=why, status="waiting", weight=2,
                      options=[{"key": "again", "label": "Try it again now", "move": order.move, "params": order.params},
                               {"key": "nothing", "label": "Drop it"}],
                      answer_by=ledger.after(d.today, d.guidance["answer_days"]))
        _finish(d, order, "skipped", why)
    if order.status != "queued":
        ledger.record(d.db, d.world, d.fed, kind=moves.QUEUE_MOVES[order.move]["kind"], source="queue", status="failed",
                      headline=f"Not done: {describe(d.db, order)}", reason=why, weight=1)


def run_day(db: Session, world: WorldDB, log_event: Any) -> int:
    """Run the due orders of every promotion with a queue."""
    fed_ids = [f for (f,) in db.query(FranchiseOrderDB.federation_id).filter(
        FranchiseOrderDB.world_id == world.id, FranchiseOrderDB.status == "queued").distinct()]
    done = 0
    for fed_id in sorted(fed_ids):
        fed = db.get(GameFederationDB, fed_id)
        if fed is None or not fed.is_active:
            continue
        from game_service import creative_plan_service, llm_policy
        with llm_policy.offline(), creative_plan_service._isolated_random():
            done += run_due(moves.desk(db, world, fed, log_event))
    return done


# -- reading it --------------------------------------------------------------

def _name(db: Session, model: Any, entity_id: Any) -> str:
    found = db.get(model, entity_id) if isinstance(entity_id, str) else None
    return found.name if found is not None else "someone"


def describe(db: Session, order: FranchiseOrderDB) -> str:
    p = order.params or {}
    label = moves.QUEUE_MOVES[order.move]["label"]
    bits = []
    if p.get("championship_id"):
        bits.append(f"{_name(db, GameWrestlerDB, p.get('wrestler_id'))} wins the {_name(db, ChampionshipDB, p['championship_id'])}")
    elif p.get("wrestler_id"):
        bits.append(_name(db, GameWrestlerDB, p["wrestler_id"]))
    if p.get("rival_id"):
        bits.append(f"against {_name(db, GameWrestlerDB, p['rival_id'])}")
    for key in ("tier", "region", "culture", "plan", "tickets", "production", "medical"):
        if p.get(key):
            word = str(p[key]).replace("_", " ")
            bits.append(f"{key} {word}" if key in ("tickets", "production", "medical") else word)
    if isinstance(p.get("guidance"), dict):
        bits.append(", ".join(k.replace("_", " ") for k in p["guidance"]))
    if p.get("salary"):
        bits.append(f"${float(p['salary']):,.0f} a week")
    return f"{label}: {' '.join(bits)}" if bits else label


def describe_when(db: Session, when: Dict[str, Any]) -> str:
    kind = when.get("type", "now")
    label = WHENS[kind]["label"]
    if kind == "now":
        return label
    if kind == "date":
        return f"On {when['date']}"
    if kind == "season":
        return f"When {when['year']} starts"
    if kind in ("cash_over", "cash_under"):
        return f"{label} ${when['amount']:,.0f}"
    if kind == "roster_under":
        return f"{label} {when['count']}"
    if kind == "title_vacant":
        return f"When the {_name(db, ChampionshipDB, when['championship_id'])} is vacant"
    who = _name(db, GameWrestlerDB, when["wrestler_id"])
    return f"When {who}'s popularity reaches {when['value']}" if kind == "popularity_over" \
        else f"When {who}'s deal has four weeks left"


def serialize(db: Session, order: FranchiseOrderDB) -> Dict[str, Any]:
    return {
        "id": order.id, "position": order.position, "move": order.move, "params": order.params, "what": describe(db, order),
        "when": order.due_when, "when_text": describe_when(db, order.due_when or {}), "fallback": order.fallback,
        "repeat": order.repeat, "expires_on": order.expires_on, "after_order_id": order.after_order_id,
        "status": order.status, "tries": order.tries or 0, "note": order.last_note, "created_on": order.created_on,
        "finished_on": order.finished_on,
    }


__all__ = ["Option", "add", "cancel", "listed", "reorder", "run_day", "run_due", "serialize"]
