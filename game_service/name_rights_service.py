"""Name rights: who owns the name a wrestler works under.

A name a wrestler arrived with is theirs. A name a promotion gave them is the promotion's, and
a promotion can buy the rights to a signed wrestler's name if they're content enough to sell.
When someone works for a promotion that doesn't own their name, there are two weeks to settle
it: the new promotion buys the name, or the wrestler starts again under a new one, and part of
their following is lost with the old. The owner decides whether the name is for sale.

Computer-run promotions buy the rights to one star each month, sell to anybody, and pay for a name
that draws. A wrestler with a player of their own never loses their name.

The state is one note per world, so there is no table for it.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import content_pack_service, name_pool, repackage_service, rng, world_notes
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, WorldDB
from models.ids import stable_key

KEY = "name_rights"
DAYS = 14                      # to settle it once they work somewhere else
BASE, PER_POINT = 5_000, 500   # what a name is worth: more for a bigger star
CONTENT = 50                   # the morale it takes to sell your own name
STAR = 60                      # AI promotions buy and buy back names this popular
AI_KEEPS = 10                  # and only with ten times the price in the bank


def price(wrestler: GameWrestlerDB) -> int:
    return BASE + PER_POINT * (wrestler.popularity or 0)


def _signed(db: Session, world_id: str) -> Dict[str, str]:
    return dict(db.query(ContractDB.wrestler_id, ContractDB.federation_id).filter(
        ContractDB.world_id == world_id, ContractDB.status == "active"))


def _played(db: Session, world_id: str) -> set:
    return {w for (w,) in db.query(PlayerDB.wrestler_id).filter(
        PlayerDB.world_id == world_id, PlayerDB.is_active.is_(True), PlayerDB.wrestler_id.isnot(None))}


def is_owned(db: Session, world: WorldDB, wrestler: GameWrestlerDB) -> bool:
    return wrestler.id in world_notes.load(db, world.id, KEY)


def given(db: Session, world: WorldDB, fed: GameFederationDB, wrestler: GameWrestlerDB) -> None:
    """A promotion just gave them this name, so it owns it."""
    book = world_notes.load(db, world.id, KEY)
    book[wrestler.id] = {"name": wrestler.name, "owner": fed.id, "since": world.current_game_date, "for_sale": True}
    world_notes.save(db, world.id, KEY, book)


def _why_not(db: Session, wrestler: GameWrestlerDB, book: Dict[str, Any], played: set) -> Optional[str]:
    if wrestler.id in book:
        return "Somebody owns that name already."
    if wrestler.id in played:
        return "They keep their own name."
    if (wrestler.morale or 0) < CONTENT:
        return f"{wrestler.name} isn't happy enough here to sell their name."
    return None


def buy_from_wrestler(db: Session, world: WorldDB, fed: GameFederationDB, wrestler: GameWrestlerDB) -> None:
    """Pay a signed wrestler for the rights to their name."""
    book = world_notes.load(db, world.id, KEY)
    if _signed(db, world.id).get(wrestler.id) != fed.id:
        raise ValueError("Only somebody signed to you can sell you their name.")
    problem = _why_not(db, wrestler, book, _played(db, world.id))
    if problem:
        raise ValueError(problem)
    _spend(fed, price(wrestler))
    given(db, world, fed, wrestler)


def _spend(fed: GameFederationDB, amount: int) -> None:
    if (fed.budget or 0) < amount:
        raise ValueError(f"The name costs ${amount:,} and the budget can't cover it.")
    fed.budget -= amount


def _row(book: Dict[str, Any], wrestler: GameWrestlerDB) -> Dict[str, Any]:
    row = book.get(wrestler.id)
    if row is None:
        raise ValueError("Nobody owns that name.")
    return row


def set_for_sale(db: Session, world: WorldDB, fed: GameFederationDB, wrestler: GameWrestlerDB, for_sale: bool) -> None:
    book = world_notes.load(db, world.id, KEY)
    row = _row(book, wrestler)
    if row["owner"] != fed.id:
        raise ValueError("That name isn't yours.")
    book[wrestler.id] = {**row, "for_sale": for_sale}
    world_notes.save(db, world.id, KEY, book)


def buy_from_owner(db: Session, world: WorldDB, fed: GameFederationDB, wrestler: GameWrestlerDB, tell: Callable) -> None:
    """The promotion they work for now buys the name from the one that owns it."""
    book = world_notes.load(db, world.id, KEY)
    row = _row(book, wrestler)
    if row["owner"] == fed.id:
        raise ValueError("You own that name already.")
    if _signed(db, world.id).get(wrestler.id) != fed.id:
        raise ValueError("They have to be signed to you.")
    if not row["for_sale"]:
        raise ValueError("The owner won't sell it.")
    cost = price(wrestler)
    _spend(fed, cost)
    owner = db.get(GameFederationDB, row["owner"])
    if owner is not None:
        owner.budget = (owner.budget or 0) + cost
    given(db, world, fed, wrestler)
    tell(f"{fed.name} bought the name {wrestler.name} for ${cost:,}.", federation_ids=[row["owner"], fed.id])


def rename(db: Session, world: WorldDB, fed: GameFederationDB, wrestler: GameWrestlerDB, name: Optional[str], log_event: Callable) -> str:
    """Start again under a new name. The new one is their own."""
    book = world_notes.load(db, world.id, KEY)
    row = _row(book, wrestler)
    if row["owner"] == fed.id:
        raise ValueError("You own the name, so nothing needs changing.")
    if _signed(db, world.id).get(wrestler.id) != fed.id:
        raise ValueError("They have to be signed to you.")
    old = wrestler.name
    if name is not None and " ".join(name.split()).lower() == old.lower():
        raise ValueError("That's the name they have to give up.")
    if name is None:
        with rng.seeded(rng.world_seed(world), f"name-rights:{stable_key(wrestler.id)}:{world.current_game_date}", world.id):
            name = name_pool.pick(wrestler.gender or "male", name_pool.taken_in_world(db, world.id),
                                  own=content_pack_service.names(world))
    repackage_service.become(db, world, wrestler, name, wrestler.alignment or "face", None, repackage_service.NEW_NAME,
                             f"{old} left the name behind with its owner.")
    book.pop(wrestler.id, None)
    world_notes.save(db, world.id, KEY, book)
    log_event("new_ring_name", f"{old} can't use that name at {fed.name} and is now {wrestler.name}.", [wrestler.id], 5)
    return wrestler.name


def daily(db: Session, world: WorldDB, today: str, log_event: Callable, tell: Callable) -> List[str]:
    """Start and settle the two weeks, and let AI promotions deal in names."""
    events: List[str] = []
    book = world_notes.load(db, world.id, KEY)
    signed = _signed(db, world.id) if book or today.endswith("-01") else {}
    feds = {f.id: f for f in db.query(GameFederationDB).filter(GameFederationDB.world_id == world.id)} if signed else {}
    changed = False
    for wid, row in sorted(book.items()):
        here = feds.get(signed.get(wid))
        wrestler = db.get(GameWrestlerDB, wid)
        if wrestler is None or not wrestler.is_active or wrestler.name != row["name"] or feds.get(row["owner"]) is None:
            book.pop(wid)
            changed = True
        elif here is None or here.id == row["owner"]:
            if row.pop("until", None):
                changed = True
        elif "until" not in row:
            row["until"] = (date.fromisoformat(today) + timedelta(days=DAYS)).isoformat()
            changed = True
            tell(f"[NAME] {feds[row['owner']].name} owns the name {wrestler.name}. {here.name} has until {row['until']} to buy it "
                 f"for ${price(wrestler):,}, or they start again under a new one.", federation_ids=[row["owner"], here.id])
    if changed:
        world_notes.save(db, world.id, KEY, book)
    played = _played(db, world.id) if book or signed else set()
    for wid, row in sorted(book.items()):
        if "until" not in row:
            continue
        here, wrestler = feds[signed[wid]], db.get(GameWrestlerDB, wid)
        if wid in played:
            world_notes.save(db, world.id, KEY, {k: v for k, v in world_notes.load(db, world.id, KEY).items() if k != wid})
        elif here.is_npc and row["for_sale"] and (wrestler.popularity or 0) >= STAR and (here.budget or 0) >= AI_KEEPS * price(wrestler):
            buy_from_owner(db, world, here, wrestler, tell)
        elif row["until"] <= today or here.is_npc:
            old = wrestler.name
            events.append(f"{old} is now {rename(db, world, here, wrestler, None, log_event)}.")
    if today.endswith("-01"):
        _ai_buys(db, world, signed, feds, played)
    db.flush()
    return events


def _ai_buys(db: Session, world: WorldDB, signed: Dict[str, str], feds: Dict[str, GameFederationDB], played: set) -> None:
    """Each AI promotion owns one more of its stars' names, if it can afford to."""
    book = world_notes.load(db, world.id, KEY)
    stars = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active.is_(True), GameWrestlerDB.popularity >= STAR,
    ).order_by(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id).all()
    for fed in sorted((f for f in feds.values() if f.is_npc and f.is_active), key=lambda f: f.id):
        star = next((w for w in stars if signed.get(w.id) == fed.id and _why_not(db, w, book, played) is None), None)
        if star is not None and (fed.budget or 0) >= AI_KEEPS * price(star):
            buy_from_wrestler(db, world, fed, star)


def view(db: Session, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    """What a promoter sees: names they own, names they could buy, and names to settle by a date."""
    book = world_notes.load(db, world.id, KEY)
    signed, played = _signed(db, world.id), _played(db, world.id)
    feds = {f.id: f.name for f in db.query(GameFederationDB).filter(GameFederationDB.world_id == world.id)}
    ids = {w for w, f in signed.items() if f == fed.id} | {w for w, r in book.items() if r["owner"] == fed.id}
    owned, buyable, settle = [], [], []
    for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(ids)).order_by(GameWrestlerDB.name, GameWrestlerDB.id):
        row, line = book.get(w.id), {"wrestler_id": w.id, "name": w.name, "price": price(w)}
        if row is None:
            if _why_not(db, w, book, played) is None:
                buyable.append(line)
        elif row["owner"] == fed.id:
            elsewhere = signed.get(w.id)
            owned.append({**line, "for_sale": row["for_sale"], "until": row.get("until"),
                          "works_for": feds.get(elsewhere) if elsewhere != fed.id else None, "signed_here": elsewhere == fed.id})
        elif signed.get(w.id) == fed.id and w.id not in played:
            settle.append({**line, "owner": feds.get(row["owner"]), "for_sale": row["for_sale"], "until": row.get("until")})
    return {"owned": owned, "buyable": buyable, "settle": settle, "days": DAYS}
