"""Merch follows stars.

A promotion's merch money per show already comes from its fan base. This
splits it across the roster by who actually sells: popular wrestlers sell far
more, faces sell more than heels, champions and fresh gimmicks get a bump, and
whoever worked the show sells more that night. Each wrestler's cut is paid
from their contract's merchandise_split, so the promotion keeps the rest.

Top sellers matter backstage: each month the promotion's three best sellers
get a morale lift, and a top seller asks for more at renewal.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Callable, Iterable, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from game_service import lookups
from models.game_models import (
    ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, GimmickHistoryDB, MerchSalesDB,
)

ALIGNMENT_APPEAL = {"face": 1.15, "tweener": 1.0, "heel": 0.9}
FRESH_GIMMICK_DAYS = 90
FRESH_GIMMICK_BOOST = 1.3
CHAMPION_BOOST = 1.2
WORKED_SHOW_BOOST = 2.0
DEFAULT_SPLIT = 0.1

TOP_SELLERS_MORALE = 3
TOP_SELLERS_REWARDED = 3
# How much more a top seller asks for at renewal, by rank in their promotion.
RENEWAL_ASK_BONUS = {1: 0.10, 2: 0.07, 3: 0.05, 4: 0.03, 5: 0.03}
RENEWAL_WINDOW_MONTHS = 3


def month_of(game_date: str) -> str:
    return game_date[:7]


def _months_back(game_date: str, count: int) -> list[str]:
    """This month and the count-1 before it, newest first."""
    year, month = int(game_date[:4]), int(game_date[5:7])
    out = []
    for _ in range(count):
        out.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return out


def _fresh(db: Session, wrestler: GameWrestlerDB, game_date: Optional[str]) -> bool:
    """Repackaged in the last few months. A wrestler's first gimmick doesn't count."""
    if not game_date or not (wrestler.gimmick_changes or 0):
        return False
    gimmick = (db.query(GimmickHistoryDB)
               .filter(GimmickHistoryDB.wrestler_id == wrestler.id, GimmickHistoryDB.is_active.is_(True))
               .order_by(GimmickHistoryDB.start_date.desc()).first())
    if gimmick is None or not gimmick.start_date:
        return False
    try:
        age = date.fromisoformat(game_date) - date.fromisoformat(gimmick.start_date)
    except ValueError:
        return False
    return timedelta(0) <= age <= timedelta(days=FRESH_GIMMICK_DAYS)


def _fresh_wrestler_ids(db: Session, wrestlers: Iterable[GameWrestlerDB], game_date: Optional[str]) -> set[str]:
    """Batch version of _fresh: IDs of wrestlers repackaged within FRESH_GIMMICK_DAYS."""
    if not game_date:
        return set()
    try:
        current_date = date.fromisoformat(game_date)
    except ValueError:
        return set()
    candidate_ids = [w.id for w in wrestlers if (w.gimmick_changes or 0) > 0]
    if not candidate_ids:
        return set()
    rows = (
        db.query(GimmickHistoryDB.wrestler_id, func.max(GimmickHistoryDB.start_date))
        .filter(
            GimmickHistoryDB.wrestler_id.in_(candidate_ids),
            GimmickHistoryDB.is_active.is_(True),
        )
        .group_by(GimmickHistoryDB.wrestler_id)
        .all()
    )
    fresh_ids: set[str] = set()
    max_age = timedelta(days=FRESH_GIMMICK_DAYS)
    for wrestler_id, start_date in rows:
        if not start_date:
            continue
        try:
            age = current_date - date.fromisoformat(start_date)
        except ValueError:
            continue
        if timedelta(0) <= age <= max_age:
            fresh_ids.add(wrestler_id)
    return fresh_ids


def appeal(wrestler: GameWrestlerDB, *, fresh: bool = False, champion: bool = False,
           worked: bool = False) -> float:
    """How much merch this wrestler moves, relative to the rest of the roster."""
    pop = max(0, min(100, wrestler.popularity if wrestler.popularity is not None else 50)) / 100
    value = pop * pop * ALIGNMENT_APPEAL.get(wrestler.alignment or "face", 1.0)
    if fresh:
        value *= FRESH_GIMMICK_BOOST
    if champion:
        value *= CHAMPION_BOOST
    if worked:
        value *= WORKED_SHOW_BOOST
    return value


def _roster(db: Session, federation_id: str) -> list[tuple[ContractDB, GameWrestlerDB]]:
    contracts = (db.query(ContractDB).join(GameWrestlerDB, GameWrestlerDB.id == ContractDB.wrestler_id)
                 .filter(ContractDB.federation_id == federation_id, ContractDB.status == "active",
                         GameWrestlerDB.is_active.is_(True))
                 .order_by(GameWrestlerDB.id).all())
    first: dict[str, ContractDB] = {}
    for contract in contracts:
        first.setdefault(contract.wrestler_id, contract)
    wrestlers = lookups.by_ids(db, GameWrestlerDB, first)
    return [(contract, wrestlers[wid]) for wid, contract in first.items()]


def _row(db: Session, fed: GameFederationDB, wrestler_id: str, month: str) -> MerchSalesDB:
    row = lookups.one(db, MerchSalesDB, federation_id=fed.id, wrestler_id=wrestler_id, month=month)
    if row is None:
        row = MerchSalesDB(world_id=fed.world_id, federation_id=fed.id, wrestler_id=wrestler_id, month=month,
                           revenue=0.0, cut=0.0, shows=0)
        db.add(row)
    return row


def after_show(db: Session, fed: GameFederationDB, game_date: str, merch_total: float,
               worked_ids: Iterable[str]) -> float:
    """Split a show's merch money across the roster. Returns the wrestlers' total cut."""
    if not merch_total or merch_total <= 0:
        return 0.0
    roster = _roster(db, fed.id)
    if not roster:
        return 0.0
    worked = set(worked_ids)
    champions = {c.current_holder_id for c in db.query(ChampionshipDB.current_holder_id).filter(
        ChampionshipDB.federation_id == fed.id, ChampionshipDB.is_active.is_(True),
        ChampionshipDB.current_holder_id.isnot(None))}
    fresh_ids = _fresh_wrestler_ids(db, (w for _, w in roster), game_date)
    weights = [(contract, w, appeal(w, fresh=w.id in fresh_ids, champion=w.id in champions,
                                    worked=w.id in worked)) for contract, w in roster]
    total_weight = sum(weight for _, _, weight in weights)
    if total_weight <= 0:
        return 0.0
    month = month_of(game_date)
    roster_ids = [w.id for _, w, _ in weights]
    existing_rows = {
        row.wrestler_id: row
        for row in db.query(MerchSalesDB).filter(
            MerchSalesDB.federation_id == fed.id,
            MerchSalesDB.month == month,
            MerchSalesDB.wrestler_id.in_(roster_ids),
        ).all()
    }
    new_rows: list[MerchSalesDB] = []
    total_cut = 0.0
    for contract, w, weight in weights:
        revenue = merch_total * weight / total_weight
        split = contract.merchandise_split if contract.merchandise_split is not None else DEFAULT_SPLIT
        cut = revenue * max(0.0, min(1.0, split))
        row = existing_rows.get(w.id)
        if row is None:
            row = MerchSalesDB(
                world_id=fed.world_id,
                federation_id=fed.id,
                wrestler_id=w.id,
                month=month,
                revenue=0.0,
                cut=0.0,
                shows=0,
            )
            existing_rows[w.id] = row
            new_rows.append(row)
        row.revenue = round((row.revenue or 0.0) + revenue, 2)
        row.cut = round((row.cut or 0.0) + cut, 2)
        if w.id in worked:
            row.shows = (row.shows or 0) + 1
        total_cut += cut
    if new_rows:
        db.add_all(new_rows)
    db.flush()
    return round(total_cut, 2)


def _rank_sellers(db: Session, rows: Iterable[MerchSalesDB]) -> list[dict]:
    totals: dict[str, dict] = {}
    for row in rows:
        t = totals.setdefault(row.wrestler_id, {"wrestler_id": row.wrestler_id, "revenue": 0.0, "cut": 0.0,
                                                "shows": 0})
        t["revenue"] += row.revenue or 0.0
        t["cut"] += row.cut or 0.0
        t["shows"] += row.shows or 0
    ranked = sorted(totals.values(), key=lambda t: (-t["revenue"], t["wrestler_id"]))
    grand = sum(t["revenue"] for t in ranked) or 1.0
    names = {w.id: w.name for w in db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(
        GameWrestlerDB.id.in_([t["wrestler_id"] for t in ranked]))} if ranked else {}
    for rank, t in enumerate(ranked, 1):
        t.update(rank=rank, wrestler=names.get(t["wrestler_id"], "Unknown"),
                 revenue=round(t["revenue"], 2), cut=round(t["cut"], 2),
                 share=round(t["revenue"] / grand, 3))
    return ranked


def sellers(db: Session, federation_id: str, months: list[str]) -> list[dict]:
    """The promotion's sellers over these months, best first."""
    rows = db.query(MerchSalesDB).filter(
        MerchSalesDB.federation_id == federation_id,
        MerchSalesDB.month.in_(months),
    ).all()
    return _rank_sellers(db, rows)


def seller_rank(db: Session, federation_id: str, wrestler_id: str, game_date: str) -> Optional[int]:
    """Where this wrestler ranks in their promotion's merch over the last few months."""
    for t in sellers(db, federation_id, _months_back(game_date, RENEWAL_WINDOW_MONTHS)):
        if t["wrestler_id"] == wrestler_id:
            return t["rank"]
    return None


def renewal_bonus(db: Session, federation_id: str, wrestler_id: str, game_date: Optional[str]) -> float:
    """How much more a top seller asks for at renewal (0.10 is ten percent)."""
    if not game_date:
        return 0.0
    rank = seller_rank(db, federation_id, wrestler_id, game_date)
    return RENEWAL_ASK_BONUS.get(rank, 0.0) if rank else 0.0


def report(db: Session, fed: GameFederationDB, game_date: str) -> dict:
    """The promotion's merch page: this month and the last three, with each wrestler's cut."""
    this_month = month_of(game_date)
    window = _months_back(game_date, RENEWAL_WINDOW_MONTHS)
    rows = db.query(MerchSalesDB).filter(
        MerchSalesDB.federation_id == fed.id,
        MerchSalesDB.month.in_(window),
    ).all()
    recent = _rank_sellers(db, rows)
    month_rows = [row for row in rows if row.month == this_month]
    return {
        "federation_id": fed.id,
        "month": this_month,
        "months": window,
        "this_month": {
            "revenue": round(sum(round(row.revenue or 0.0, 2) for row in month_rows), 2),
            "paid_to_talent": round(sum(round(row.cut or 0.0, 2) for row in month_rows), 2),
        },
        "top_sellers": recent[:10],
        "renewal_bonus": {str(k): v for k, v in RENEWAL_ASK_BONUS.items()},
    }


def monthly(db: Session, world, game_date: str, log_event: Callable) -> list[str]:
    """On the first of the month, last month's top sellers in each promotion get a morale lift."""
    if not game_date.endswith("-01"):
        return []
    last = month_of((date.fromisoformat(game_date) - timedelta(days=1)).isoformat())
    events = []
    feds = db.query(GameFederationDB).filter(GameFederationDB.world_id == world.id,
                                             GameFederationDB.is_active.is_(True)).order_by(GameFederationDB.id).all()
    for fed in feds:
        top = sellers(db, fed.id, [last])[:TOP_SELLERS_REWARDED]
        for t in top:
            w = db.get(GameWrestlerDB, t["wrestler_id"])
            if w is None or not w.is_active:
                continue
            w.morale = min(100, (w.morale if w.morale is not None else 50) + TOP_SELLERS_MORALE)
        if top:
            names = ", ".join(t["wrestler"] for t in top)
            log_event("merch_top_sellers", f"{fed.name}'s top merch sellers last month: {names}.",
                      [t["wrestler_id"] for t in top], 3)
            events.append(f"{fed.name} merch leaders: {names}")
    return events
