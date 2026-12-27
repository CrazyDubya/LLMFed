"""Sealed-bid night: in a league, a big star whose deal runs out is settled in one night.

When a wrestler with a popularity of :data:`STAR` or more reaches the end of
a contract in a shared world with league rules, nobody can sign them straight
away. Every promotion has :data:`DAYS` days to hand in one sealed offer: a
weekly wage and a length. Nobody sees anybody else's, not even how many there
are. AI promotions bid by rule. Then the envelopes are opened:

    worth = wage x (1 + (prestige - 50) / 250) x (1.05 where they came from, if they liked it)

The best worth signs, as long as it's at least :data:`FLOOR` of what the
market says they're worth. If nobody gets close they become an ordinary free
agent. What the others bid stays private: everyone hears who won and how many
bid, and each bidder hears where they finished.

The promotion losing them can still renew before the deal ends. Offers "for
when the deal ends" aren't taken for these stars; that's what the night is for.
The host can switch it off with the other league rules.
"""

from __future__ import annotations

import random
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import league_rules, rng, world_notes
from models.defaults import unless_none
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, WorldDB
from models.ids import stable_key

KEY = "sealed_bids"
STAR, DAYS, FLOOR = 70, 7, 0.8
WEEKS_MIN, WEEKS_MAX, WEEKS_USUAL = 13, 156, 52
HOME_MORALE, HOME_SHARE = 60, 1.05
KEPT = 5


class SealedBidError(ValueError):
    """Can't be done; the text says why."""


def _money(amount: float) -> str:
    return f"${amount:,.0f}"


def on(world: Optional[WorldDB]) -> bool:
    r = league_rules.rules(world)
    return bool(r["on"] and r["sealed_bids"])


def is_star(world: Optional[WorldDB], wrestler: GameWrestlerDB) -> bool:
    """Whether this wrestler's next deal goes to a sealed-bid night."""
    return on(world) and bool(wrestler.is_npc) and (wrestler.popularity or 0) >= STAR


def _state(db: Session, world_id: str) -> Dict[str, Any]:
    raw = world_notes.load(db, world_id, KEY)
    return {"open": {k: dict(v) for k, v in (raw.get("open") or {}).items()}, "past": list(raw.get("past") or [])}


def on_the_block(db: Session, world_id: str, wrestler_id: str) -> Optional[Dict[str, Any]]:
    return _state(db, world_id)["open"].get(wrestler_id)


def tick(db: Session, world: WorldDB, today: str, log_event: Callable, private: Callable) -> List[str]:
    """Open a night for every star whose deal ended today, and settle the ones that are due."""
    state = _state(db, world.id)
    lines = _open(db, world, state, today, log_event) if on(world) else []
    due = sorted((wid for wid, night in state["open"].items() if night["night"] <= today or not on(world)),
                 key=lambda w: (state["open"][w]["night"], w))
    for wid in due:
        lines.append(_settle(db, world, state, wid, state["open"].pop(wid), today, log_event, private))
    if lines or due:
        state["past"] = state["past"][:KEPT]
        world_notes.save(db, world.id, KEY, state)
    return [line for line in lines if line]


def _open(db: Session, world: WorldDB, state: Dict[str, Any], today: str, log_event: Callable) -> List[str]:
    from game_service import notification_service
    from game_service.contract_renewal_service import market_salary
    from game_service.inter_federation_service import advance_game_date

    signed = db.query(ContractDB.wrestler_id).filter(ContractDB.world_id == world.id, ContractDB.status == "active")
    lines = []
    for contract, w in (db.query(ContractDB, GameWrestlerDB).join(GameWrestlerDB, GameWrestlerDB.id == ContractDB.wrestler_id)
                        .filter(ContractDB.world_id == world.id, ContractDB.status == "expired", ContractDB.end_date == today,
                                GameWrestlerDB.is_active.is_(True), GameWrestlerDB.id.not_in(signed))
                        .order_by(GameWrestlerDB.id)):
        if not is_star(world, w) or w.id in state["open"]:
            continue
        night = advance_game_date(today, DAYS)
        state["open"][w.id] = {"name": w.name, "opened": today, "night": night, "from": contract.federation_id,
                               "worth": round(market_salary(db, w)), "bids": {}}
        line = f"{w.name} is out of contract. Sealed bids are open until {night}, and one night settles it."
        log_event("sealed_bids", line, [w.id], 7)
        notification_service.safely(
            notification_service.notify_players, db, world.id, "offer", f"{w.name} is on the block",
            f"One sealed bid each, opened on {night}.", federation_ids=league_rules.league_federation_ids(db, world.id),
            key=f"sealed:{w.id}:{today}")
        lines.append(line)
    return lines


def bid(db: Session, world: WorldDB, federation_id: str, wrestler_id: str, salary: float, weeks: int) -> None:
    """Hand in an envelope, or swap the one you handed in."""
    state = _state(db, world.id)
    night = state["open"].get(wrestler_id)
    if night is None:
        raise SealedBidError("The bidding on them is closed.")
    if not WEEKS_MIN <= weeks <= WEEKS_MAX:
        raise SealedBidError(f"A deal runs {WEEKS_MIN} to {WEEKS_MAX} weeks.")
    if not 100 <= salary <= 1_000_000:
        raise SealedBidError("Offer between $100 and $1,000,000 a week.")
    league_rules.check(db, world, federation_id, add_wrestlers=1, add_salary=salary)
    night["bids"][federation_id] = {"salary": round(float(salary), 2), "weeks": int(weeks)}
    world_notes.save(db, world.id, KEY, state)


def withdraw(db: Session, world: WorldDB, federation_id: str, wrestler_id: str) -> None:
    state = _state(db, world.id)
    night = state["open"].get(wrestler_id)
    if night is None or federation_id not in night["bids"]:
        raise SealedBidError("You have no bid in on them.")
    night["bids"].pop(federation_id)
    world_notes.save(db, world.id, KEY, state)


def _ai_bids(db: Session, world: WorldDB, wrestler: GameWrestlerDB, night: Dict[str, Any]) -> Dict[str, dict]:
    from game_service.contract_renewal_service import federation_cap
    out = {}
    for fed in db.query(GameFederationDB).filter(
            GameFederationDB.world_id == world.id, GameFederationDB.is_npc.is_(True),
            GameFederationDB.is_active.is_(True)).order_by(GameFederationDB.id):
        with rng.seeded(rng.world_seed(world), f"sealed:{stable_key(fed.id)}:{stable_key(wrestler.id)}:{night['night']}",
                        world.id):
            salary = round(night["worth"] * random.uniform(0.75, 1.2))
        if salary <= federation_cap(fed):
            out[fed.id] = {"salary": salary, "weeks": WEEKS_USUAL}
    return out


def _settle(db: Session, world: WorldDB, state: Dict[str, Any], wrestler_id: str, night: Dict[str, Any], today: str,
            log_event: Callable, private: Callable) -> str:
    from game_service.inter_federation_service import advance_game_date
    from game_service.manager_service import end_foreign_bonds

    w = db.get(GameWrestlerDB, wrestler_id)
    if w is None or not w.is_active or db.query(ContractDB.id).filter_by(
            wrestler_id=wrestler_id, world_id=world.id, status="active").first():
        return ""  # retired, or signed some other way before the night
    bids = {**_ai_bids(db, world, w, night), **night["bids"]}
    feds = {f.id: f for f in db.query(GameFederationDB).filter(GameFederationDB.id.in_(bids),
                                                               GameFederationDB.is_active.is_(True))} if bids else {}
    ranked = []
    for fid, offer in bids.items():
        fed = feds.get(fid)
        if fed is None:
            continue
        try:
            league_rules.check(db, world, fid, add_wrestlers=1, add_salary=offer["salary"])
        except league_rules.LeagueRuleError as e:
            private(f"Your bid for {w.name} was thrown out: {e}", federation_ids=[fid])
            continue
        home = HOME_SHARE if fid == night["from"] and (50 if w.morale is None else w.morale) >= HOME_MORALE else 1.0
        ranked.append((offer["salary"] * (1 + ((fed.prestige or 0) - 50) / 250) * home, fed.prestige or 0, fid))
    ranked.sort(key=lambda r: (-r[0], -r[1], r[2]))
    winner = ranked[0] if ranked and ranked[0][0] >= night["worth"] * FLOOR else None
    place = {fid: i + 1 for i, (_, _, fid) in enumerate(ranked)}
    if winner is None:
        line = f"Sealed-bid night for {w.name} came and went. Nobody got close, so they're a free agent."
        log_event("sealed_bids", line, [w.id], 6)
    else:
        fed = feds[winner[2]]
        offer = bids[fed.id]
        db.add(ContractDB(
            world_id=world.id, wrestler_id=w.id, federation_id=fed.id, salary_weekly=offer["salary"], start_date=today,
            end_date=advance_game_date(today, offer["weeks"] * 7), is_exclusive=True))
        end_foreign_bonds(db, world.id, w, fed.id, today)
        count = "The only bid" if len(ranked) == 1 else f"The best of {len(ranked)} bids"
        line = f"Sealed-bid night: {w.name} signs with {fed.name}. {count} took it."
        log_event("talent_signing", line, [w.id, fed.id], 8)
        fed.momentum = min(100, unless_none(fed.momentum, 50) + 3)
    for fid in night["bids"]:
        if fid in place and (winner is None or fid != winner[2]):
            private(f"Your bid for {w.name} finished {place[fid]} of {len(ranked)}.", federation_ids=[fid])
    state["past"].insert(0, {"wrestler_id": w.id, "name": w.name, "date": today, "bids": len(ranked),
                             "winner": feds[winner[2]].name if winner else None})
    db.flush()
    return line


def view(db: Session, world: WorldDB, federation_id: str) -> Dict[str, Any]:
    """The open nights with your own envelope, and how the last ones went."""
    state = _state(db, world.id)
    people = {w.id: w for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(state["open"]))} if state["open"] else {}
    return {
        "on": on(world), "star": STAR, "days": DAYS, "weeks": {"min": WEEKS_MIN, "max": WEEKS_MAX, "usual": WEEKS_USUAL},
        "open": [{"wrestler_id": wid, "name": night["name"], "night": night["night"],
                  "popularity": people[wid].popularity if wid in people else None,
                  "worth": round(night["worth"] / 100) * 100, "yours": night["bids"].get(federation_id)}
                 for wid, night in sorted(state["open"].items(), key=lambda kv: (kv[1]["night"], kv[1]["name"]))],
        "past": state["past"],
    }
