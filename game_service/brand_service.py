"""
Brands: one promotion, two or three weekly shows, separate rosters.

A promoter splits the roster into brands. Each brand has its own weekly show
on its own day, and a show tagged with a brand can only use that brand's
wrestlers (plus anyone signed since the last draft who has no brand yet).
Shows with no brand, such as PPVs, use the whole roster.

Once a year there is a draft. Draft week opens on April 8: the promoter may
protect a few wrestlers on each brand, move wrestlers between brands and trade
one for another. On April 15 everyone unprotected goes back into the pool and
the brands pick in a snake order, the weakest brand first. Tag teams are
picked together. AI promotions with a big enough roster split too.

A title can belong to one brand. A brand title is defended on that brand's
shows and on shows with no brand, never on another brand's show, and it moves
with its champion when the champion changes brands. A PPV can be brand-only:
its show then books only that brand's wrestlers and titles. AI promotions that
split give each brand the titles its champions hold, keeping their top title
in each division promotion-wide.

Every roll comes from the world seed, so replays match.
"""

from __future__ import annotations

import random
from datetime import date
from typing import Callable, Dict, List, Optional, Set

from sqlalchemy.orm import Session

from game_service import lookups, rng
from models.game_models import (
    BrandDB, BrandDraftDB, BrandRosterDB, ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB,
    PPVEventDB, ShowDB, ShowSegmentDB, TagTeamDB, WorldDB,
)
from models.ids import stable_key

MIN_BRANDS, MAX_BRANDS = 2, 3
MIN_PER_BRAND = 4  # a brand needs at least this many wrestlers at the split
PROTECT_PER_BRAND = 3
DRAFT_WEEK_OPENS = (4, 8)  # month, day
DRAFT_DAY = (4, 15)
SETTLE_DAYS = 30  # a split this close to draft day skips that year's draft
NPC_SPLIT_ROSTER = 16  # an AI promotion this big splits at draft week
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
NPC_BRAND_NAMES = ("Red", "Blue", "Gold")


def _day(year: int, month_day: tuple) -> str:
    return date(year, *month_day).isoformat()


def _year(game_date: str) -> int:
    return date.fromisoformat(game_date).year


def _weekday(game_date: str) -> int:
    return date.fromisoformat(game_date).weekday()


def _fed(db: Session, world: WorldDB, federation_id: str) -> GameFederationDB:
    fed = db.query(GameFederationDB).filter_by(id=federation_id, world_id=world.id).first()
    if fed is None:
        raise ValueError("Federation not found")
    return fed


def brands(db: Session, federation_id: str) -> List[BrandDB]:
    return db.query(BrandDB).filter(BrandDB.federation_id == federation_id).order_by(BrandDB.position).all()


def _signed(db: Session, federation_id: str) -> List[GameWrestlerDB]:
    """Active wrestlers on an active contract with this promotion, in a stable order."""
    return lookups.rows(db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == federation_id,
        ContractDB.status == "active",
        GameWrestlerDB.is_active.is_(True),
    ).order_by(GameWrestlerDB.id))


def _assignments(db: Session, federation_id: str) -> Dict[str, BrandRosterDB]:
    rows = db.query(BrandRosterDB).filter(BrandRosterDB.federation_id == federation_id).all()
    return {row.wrestler_id: row for row in rows}


def sync(db: Session, federation_id: str) -> None:
    """Drop the brand of anyone who has left: released, retired or gone elsewhere."""
    signed = {w.id for w in _signed(db, federation_id)}
    for wid, row in _assignments(db, federation_id).items():
        if wid not in signed:
            db.delete(row)
    db.flush()


def _value(w: GameWrestlerDB) -> float:
    return float(w.popularity or 0) * 0.6 + float(w.draw_rating or 0) * 0.4


def _champions(db: Session, federation_id: str) -> Set[str]:
    champs: Set[str] = set()
    for c in db.query(ChampionshipDB).filter(
        ChampionshipDB.federation_id == federation_id, ChampionshipDB.is_active.is_(True),
    ):
        champs.update(c.holder_ids)
    return champs


def _units(db: Session, world_id: str, pool: List[GameWrestlerDB]) -> List[List[GameWrestlerDB]]:
    """The draft pool as picks: a tag team whose partners are both in the pool goes as one pick."""
    by_id = {w.id: w for w in pool}
    taken: Set[str] = set()
    units = []
    for team in db.query(TagTeamDB).filter(TagTeamDB.world_id == world_id, TagTeamDB.is_active.is_(True)).order_by(
        TagTeamDB.id,
    ):
        a, b = by_id.get(team.wrestler1_id), by_id.get(team.wrestler2_id)
        if a and b and a.id not in taken and b.id not in taken:
            units.append([a, b])
            taken |= {a.id, b.id}
    units += [[w] for w in pool if w.id not in taken]
    return units


# Picking by need: on its turn a brand takes the best wrestler for what it lacks,
# not only the most popular one left.
NEED_PER_GENDER_GAP = 6.0     # per wrestler a brand is short of its fair share of a division
NEED_GENDER_CAP = 18.0
NEED_CHAMPION = 12.0          # a brand with no champion yet wants one
NEED_TAG_TEAM = 10.0          # a brand with no tag team yet wants one


def _need_bonus(unit: List[GameWrestlerDB], have: List[List[GameWrestlerDB]], fair: Dict[str, float],
                champions: Set[str]) -> float:
    """How much this brand needs this pick, beyond the pick's own value."""
    from game_service.divisions import gender_of
    bonus = 0.0
    held = [w for u in have for w in u]
    for gender in {gender_of(w) for w in unit}:
        gap = fair.get(gender, 0.0) - sum(1 for w in held if gender_of(w) == gender)
        bonus += min(NEED_GENDER_CAP, max(0.0, gap) * NEED_PER_GENDER_GAP)
    if any(w.id in champions for w in unit) and not any(w.id in champions for w in held):
        bonus += NEED_CHAMPION
    if len(unit) == 2 and not any(len(u) == 2 for u in have):
        bonus += NEED_TAG_TEAM
    return bonus


def plan_draft(db: Session, world: WorldDB, fed: GameFederationDB, label: str, pool: List[GameWrestlerDB],
               kept: Dict[str, List[GameWrestlerDB]]) -> List[dict]:
    """The picks a snake draft would make, without writing anything.

    The brand with the weakest kept roster picks first and the order reverses
    each round. Each brand takes the pick that is best for it: the pick's value
    (popularity and drawing power, with a little seeded noise) plus how much the
    brand needs it (its fair share of each division, a champion, a tag team).
    A tag team still goes as one pick, and every wrestler in the pool is picked
    exactly once.
    """
    from game_service.divisions import gender_of
    order = brands(db, fed.id)
    champions = _champions(db, fed.id)
    picks: List[dict] = []
    with rng.seeded(rng.world_seed(world), label, world.id):
        units = _units(db, world.id, pool)
        # A little noise so two drafts with the same roster don't land the same way.
        noise = {u[0].id: random.uniform(0, 8) for u in units}
    worth = {u[0].id: sum(_value(w) for w in u) / len(u) + noise[u[0].id] for u in units}
    remaining = sorted(units, key=lambda u: (-worth[u[0].id], u[0].id))
    everyone = [w for u in units for w in u] + [w for ws in kept.values() for w in ws]
    fair: Dict[str, float] = {}
    for w in everyone:
        fair[gender_of(w)] = fair.get(gender_of(w), 0.0) + 1.0 / max(1, len(order))
    have: Dict[str, List[List[GameWrestlerDB]]] = {b.id: [[w] for w in kept.get(b.id, [])] for b in order}
    order.sort(key=lambda b: (sum(_value(w) for w in kept.get(b.id, [])), b.position))
    counts = {b.id: len(kept.get(b.id, [])) for b in order}
    round_no, turn = 1, 0
    while remaining:
        sequence = order if round_no % 2 == 1 else list(reversed(order))
        for brand in sequence:
            if not remaining:
                break
            # Keep the brands within one or two wrestlers of each other: a full
            # brand passes while another trails by two.
            if counts[brand.id] - min(counts.values()) >= 2 and len(order) > 1:
                continue
            best = max(remaining, key=lambda u: (
                worth[u[0].id] + _need_bonus(u, have[brand.id], fair, champions), -remaining.index(u)))
            remaining.remove(best)
            turn += 1
            have[brand.id].append(best)
            for w in best:
                picks.append({"round": round_no, "pick": turn, "brand_id": brand.id, "wrestler_id": w.id})
            counts[brand.id] += len(best)
        round_no += 1
    return picks


def _snake_draft(db: Session, world: WorldDB, fed: GameFederationDB, label: str, pool: List[GameWrestlerDB],
                 kept: Dict[str, List[GameWrestlerDB]], how: str, game_date: str) -> List[dict]:
    """Deal the pool out to the brands. ``kept`` holds who each brand already has."""
    picks = plan_draft(db, world, fed, label, pool, kept)
    for p in picks:
        db.add(BrandRosterDB(world_id=world.id, federation_id=fed.id, brand_id=p["brand_id"],
                             wrestler_id=p["wrestler_id"], how=how, assigned_date=game_date))
    db.flush()
    return picks


def draft_preview(db: Session, world: WorldDB, fed: GameFederationDB, draft: BrandDraftDB) -> List[dict]:
    """What the draft would do if it ran today: protected wrestlers stay, everyone else is picked by need."""
    rows = _assignments(db, fed.id)
    kept: Dict[str, List[GameWrestlerDB]] = {}
    pool: List[GameWrestlerDB] = []
    for w in _signed(db, fed.id):
        row = rows.get(w.id)
        if row is not None and row.is_protected:
            kept.setdefault(row.brand_id, []).append(w)
        else:
            pool.append(w)
    return plan_draft(db, world, fed, f"brand-draft:{stable_key(fed.id)}:{draft.year}", pool, kept)


def split(db: Session, world: WorldDB, federation_id: str, plan: List[dict], log_event: Callable) -> List[BrandDB]:
    """Split the roster into brands. ``plan`` is a list of {name, show_name, show_day}."""
    fed = _fed(db, world, federation_id)
    if brands(db, fed.id):
        raise ValueError("This promotion is already split into brands.")
    if not MIN_BRANDS <= len(plan) <= MAX_BRANDS:
        raise ValueError("A split needs two or three brands.")
    names = [str(p.get("name", "")).strip() for p in plan]
    show_names = [str(p.get("show_name", "")).strip() for p in plan]
    days = [p.get("show_day") for p in plan]
    if any(not n for n in names) or any(not n for n in show_names):
        raise ValueError("Every brand needs a name and a show name.")
    if len({n.lower() for n in names}) != len(names):
        raise ValueError("Two brands can't share a name.")
    if any(not isinstance(d, int) or not 0 <= d <= 6 for d in days):
        raise ValueError("Show days run 0 (Monday) to 6 (Sunday).")
    if len(set(days)) != len(days):
        raise ValueError("Each brand needs its own show day.")
    roster = _signed(db, fed.id)
    need = MIN_PER_BRAND * len(plan)
    if len(roster) < need:
        raise ValueError(f"{len(plan)} brands need at least {need} signed wrestlers; you have {len(roster)}.")
    game_date = world.current_game_date
    made = []
    for i, (name, show_name, day) in enumerate(zip(names, show_names, days)):
        brand = BrandDB(world_id=world.id, federation_id=fed.id, name=name[:40], show_name=show_name[:60],
                        show_day=day, position=i, split_date=game_date)
        db.add(brand)
        made.append(brand)
    db.flush()
    _snake_draft(db, world, fed, f"brand-split:{stable_key(fed.id)}:{game_date}", roster, {}, "split", game_date)
    log_event("brands", f"{fed.short_name or fed.name} splits into brands: "
              + ", ".join(f"{b.name} ({b.show_name}, {DAY_NAMES[b.show_day]}s)" for b in made) + ".",
              [fed.id], 7)
    return made


def unify(db: Session, world: WorldDB, federation_id: str, log_event: Callable) -> None:
    """End the split: one roster again. Upcoming brand shows become whole-roster shows."""
    fed = _fed(db, world, federation_id)
    existing = brands(db, fed.id)
    if not existing:
        raise ValueError("This promotion has no brands.")
    ids = [b.id for b in existing]
    for show in db.query(ShowDB).filter(ShowDB.brand_id.in_(ids), ShowDB.is_completed.is_(False)):
        show.brand_id = None
    for title in db.query(ChampionshipDB).filter(ChampionshipDB.brand_id.in_(ids)):
        title.brand_id = None
    for event in db.query(PPVEventDB).filter(PPVEventDB.brand_id.in_(ids)):
        event.brand_id = None
    db.query(BrandRosterDB).filter(BrandRosterDB.federation_id == fed.id).delete(synchronize_session=False)
    db.query(BrandDraftDB).filter(BrandDraftDB.federation_id == fed.id).delete(synchronize_session=False)
    for b in existing:
        db.delete(b)
    db.flush()
    log_event("brands", f"{fed.short_name or fed.name} ends its brand split. One roster again.", [fed.id], 6)


def _brand(db: Session, fed: GameFederationDB, brand_id: str) -> BrandDB:
    brand = db.query(BrandDB).filter(BrandDB.id == brand_id, BrandDB.federation_id == fed.id).first()
    if brand is None:
        raise ValueError("Brand not found")
    return brand


def update(db: Session, world: WorldDB, federation_id: str, brand_id: str, *, name: Optional[str] = None,
           show_name: Optional[str] = None, show_day: Optional[int] = None) -> BrandDB:
    fed = _fed(db, world, federation_id)
    brand = _brand(db, fed, brand_id)
    others = [b for b in brands(db, fed.id) if b.id != brand.id]
    if name is not None:
        name = name.strip()
        if not name:
            raise ValueError("A brand needs a name.")
        if any(b.name.lower() == name.lower() for b in others):
            raise ValueError("Two brands can't share a name.")
        brand.name = name[:40]
    if show_name is not None:
        show_name = show_name.strip()
        if not show_name:
            raise ValueError("A brand needs a show name.")
        brand.show_name = show_name[:60]
    if show_day is not None:
        if not 0 <= show_day <= 6:
            raise ValueError("Show days run 0 (Monday) to 6 (Sunday).")
        if any(b.show_day == show_day for b in others):
            raise ValueError("Each brand needs its own show day.")
        brand.show_day = show_day
    db.flush()
    return brand


def open_draft(db: Session, federation_id: str) -> Optional[BrandDraftDB]:
    return db.query(BrandDraftDB).filter(
        BrandDraftDB.federation_id == federation_id, BrandDraftDB.status == "open",
    ).first()


def _signed_wrestler(db: Session, fed: GameFederationDB, wrestler_id: str) -> GameWrestlerDB:
    w = next((w for w in _signed(db, fed.id) if w.id == wrestler_id), None)
    if w is None:
        raise ValueError("Wrestler not found on your roster")
    return w


def assign(db: Session, world: WorldDB, federation_id: str, wrestler_id: str, brand_id: str) -> None:
    """Put a wrestler on a brand. A new signing any time; a move between brands only in draft week."""
    fed = _fed(db, world, federation_id)
    brand = _brand(db, fed, brand_id)
    w = _signed_wrestler(db, fed, wrestler_id)
    row = _assignments(db, fed.id).get(w.id)
    draft = open_draft(db, fed.id)
    if row is not None:
        if row.brand_id == brand.id:
            return
        if draft is None:
            raise ValueError(f"Moves between brands wait for draft week, which opens {next_draft_week(world)}.")
        row.brand_id, row.how, row.is_protected, row.assigned_date = brand.id, "trade", False, world.current_game_date
        draft.trades = list(draft.trades or []) + [
            {"date": world.current_game_date, "wrestler_ids": [w.id], "brand_ids": [brand.id]}]
    else:
        db.add(BrandRosterDB(world_id=world.id, federation_id=fed.id, brand_id=brand.id, wrestler_id=w.id,
                             how="assigned", assigned_date=world.current_game_date))
    db.flush()
    titles_follow_champions(db, fed.id)


def trade(db: Session, world: WorldDB, federation_id: str, wrestler_id: str, other_id: str) -> None:
    """Swap two wrestlers between their brands. Draft week only."""
    fed = _fed(db, world, federation_id)
    draft = open_draft(db, fed.id)
    if draft is None:
        raise ValueError(f"Trades between brands wait for draft week, which opens {next_draft_week(world)}.")
    rows = _assignments(db, fed.id)
    a, b = rows.get(wrestler_id), rows.get(other_id)
    if a is None or b is None:
        raise ValueError("Both wrestlers need a brand before they can be traded.")
    if a.brand_id == b.brand_id:
        raise ValueError("Those two are already on the same brand.")
    a.brand_id, b.brand_id = b.brand_id, a.brand_id
    for row in (a, b):
        row.how, row.is_protected, row.assigned_date = "trade", False, world.current_game_date
    draft.trades = list(draft.trades or []) + [
        {"date": world.current_game_date, "wrestler_ids": [a.wrestler_id, b.wrestler_id],
         "brand_ids": [a.brand_id, b.brand_id]}]
    db.flush()
    titles_follow_champions(db, fed.id)


def protect(db: Session, world: WorldDB, federation_id: str, wrestler_id: str, on: bool) -> None:
    """Keep a wrestler out of this year's draft. Draft week only, a few per brand."""
    fed = _fed(db, world, federation_id)
    if open_draft(db, fed.id) is None:
        raise ValueError(f"Protecting wrestlers waits for draft week, which opens {next_draft_week(world)}.")
    rows = _assignments(db, fed.id)
    row = rows.get(wrestler_id)
    if row is None:
        raise ValueError("Only a wrestler on a brand can be protected.")
    if on and not row.is_protected:
        held = sum(1 for r in rows.values() if r.brand_id == row.brand_id and r.is_protected)
        if held >= PROTECT_PER_BRAND:
            raise ValueError(f"Each brand can protect {PROTECT_PER_BRAND} wrestlers.")
    row.is_protected = bool(on)
    db.flush()


def next_draft_week(world: WorldDB) -> str:
    today = world.current_game_date
    opens = _day(_year(today), DRAFT_WEEK_OPENS)
    return opens if today <= _day(_year(today), DRAFT_DAY) else _day(_year(today) + 1, DRAFT_WEEK_OPENS)


def _eligible(fed_brands: List[BrandDB], year: int) -> bool:
    draft_day = date(year, *DRAFT_DAY)
    first = min(date.fromisoformat(b.split_date) for b in fed_brands)
    return (draft_day - first).days >= SETTLE_DAYS


def _auto_protect(db: Session, fed: GameFederationDB) -> None:
    """An AI booker keeps its champions and its biggest star on each brand."""
    rows = _assignments(db, fed.id)
    champs = _champions(db, fed.id)
    wrestlers = {w.id: w for w in _signed(db, fed.id)}
    for brand in brands(db, fed.id):
        mine = [r for r in rows.values() if r.brand_id == brand.id and r.wrestler_id in wrestlers]
        mine.sort(key=lambda r: (r.wrestler_id not in champs, -_value(wrestlers[r.wrestler_id]), r.wrestler_id))
        for r in mine[:PROTECT_PER_BRAND]:
            if r.wrestler_id in champs or r is mine[0]:
                r.is_protected = True
    db.flush()


def run_draft(db: Session, world: WorldDB, fed: GameFederationDB, draft: BrandDraftDB, game_date: str,
              log_event: Callable) -> List[dict]:
    sync(db, fed.id)
    rows = _assignments(db, fed.id)
    wrestlers = {w.id: w for w in _signed(db, fed.id)}
    kept: Dict[str, List[GameWrestlerDB]] = {}
    pool: List[GameWrestlerDB] = []
    for w in wrestlers.values():
        row = rows.get(w.id)
        if row is not None and row.is_protected:
            kept.setdefault(row.brand_id, []).append(w)
            row.is_protected = False
            row.how = "kept"
        else:
            pool.append(w)
            if row is not None:
                db.delete(row)
    db.flush()
    picks = _snake_draft(db, world, fed, f"brand-draft:{stable_key(fed.id)}:{draft.year}", pool, kept, "draft",
                         game_date)
    draft.picks, draft.status = picks, "done"
    db.flush()
    titles_follow_champions(db, fed.id)
    names = {b.id: b.name for b in brands(db, fed.id)}
    top = [p for p in picks if p["round"] == 1]
    if top:
        log_event("brands", f"{fed.short_name or fed.name} {draft.year} Draft: "
                  + "; ".join(f"{wrestlers[p['wrestler_id']].name} to {names.get(p['brand_id'], '?')}"
                              for p in top[:3])
                  + f" lead {len(picks)} picks.", [fed.id] + [p["wrestler_id"] for p in top[:3]], 7)
    return picks


def _npc_split(db: Session, world: WorldDB, fed: GameFederationDB, log_event: Callable) -> None:
    base = npc_show_day(fed.id)
    short = fed.short_name or fed.name
    days = [base, (base + 4) % 7]
    plan = [{"name": name, "show_name": f"{short} {DAY_NAMES[day]} Night"[:60], "show_day": day}
            for name, day in zip(NPC_BRAND_NAMES, days)]
    split(db, world, fed.id, plan, log_event)
    _npc_brand_titles(db, fed)


def _npc_brand_titles(db: Session, fed: GameFederationDB) -> None:
    """An AI promotion's brands each get the titles their champions hold; the top title per division stays shared."""
    rows = _assignments(db, fed.id)
    titles = db.query(ChampionshipDB).filter(
        ChampionshipDB.federation_id == fed.id, ChampionshipDB.is_active.is_(True),
    ).order_by(ChampionshipDB.prestige.desc(), ChampionshipDB.id).all()
    seen: Set[tuple] = set()
    for title in titles:
        group = (title.division or "open", bool(title.is_tag_team))
        if group not in seen:
            seen.add(group)  # the top title in each division stays promotion-wide
            continue
        row = rows.get(title.current_holder_id) if title.current_holder_id else None
        if row is not None:
            title.brand_id = row.brand_id
    db.flush()


def npc_show_day(federation_id: str) -> int:
    """The weekly show day an AI promotion uses (the same hash the ticker uses)."""
    import zlib
    return zlib.crc32(stable_key(federation_id).encode()) % 7


def tick(db: Session, world: WorldDB, game_date: str, log_event: Callable) -> List[str]:
    """The day's brand business: tidy rosters, open draft week, run the draft, AI splits."""
    events: List[str] = []
    year = _year(game_date)
    opens, draft_day = _day(year, DRAFT_WEEK_OPENS), _day(year, DRAFT_DAY)
    feds = db.query(GameFederationDB).filter(
        GameFederationDB.world_id == world.id, GameFederationDB.is_active.is_(True),
    ).order_by(GameFederationDB.id).all()
    for fed in feds:
        fed_brands = brands(db, fed.id)
        if not fed_brands:
            if fed.is_npc and game_date == opens and len(_signed(db, fed.id)) >= NPC_SPLIT_ROSTER:
                _npc_split(db, world, fed, log_event)
                events.append(f"{fed.short_name or fed.name} splits into two brands")
            continue
        sync(db, fed.id)
        titles_follow_champions(db, fed.id)  # a new champion from another brand takes the title home
        draft = db.query(BrandDraftDB).filter_by(federation_id=fed.id, year=year).first()
        if draft is None and opens <= game_date < draft_day and _eligible(fed_brands, year):
            draft = BrandDraftDB(world_id=world.id, federation_id=fed.id, year=year, status="open",
                                 opened_date=game_date, draft_date=draft_day, picks=[], trades=[])
            db.add(draft)
            db.flush()
            if fed.is_npc:
                _auto_protect(db, fed)
            log_event("brands", f"Draft week opens in {fed.short_name or fed.name}. The draft is {draft_day}.",
                      [fed.id], 5)
            events.append(f"{fed.short_name or fed.name} draft week opens")
        elif draft is not None and draft.status == "open" and game_date >= draft_day:
            picks = run_draft(db, world, fed, draft, game_date, log_event)
            events.append(f"{fed.short_name or fed.name} holds its {year} draft ({len(picks)} picks)")
    return events


def show_roster_ids(db: Session, show: ShowDB) -> Optional[Set[str]]:
    """Who may appear on ``show``: its brand plus anyone with no brand. None means anyone."""
    if not show.brand_id:
        return None
    rows = _assignments(db, show.federation_id)
    return {w.id for w in _signed(db, show.federation_id)
            if w.id not in rows or rows[w.id].brand_id == show.brand_id}


def check_booking(db: Session, show: ShowDB, wrestler_ids) -> None:
    """Refuse a wrestler who works for another of this promotion's brands."""
    if not show.brand_id:
        return
    rows = _assignments(db, show.federation_id)
    others = {b.id: b.name for b in brands(db, show.federation_id) if b.id != show.brand_id}
    for wid in wrestler_ids:
        row = rows.get(wid)
        if row is not None and row.brand_id in others:
            w = db.get(GameWrestlerDB, wid)
            raise ValueError(f"{w.name if w else 'That wrestler'} works for {others[row.brand_id]}. "
                             "Book them on that brand's show, or move them in draft week.")


def titles_follow_champions(db: Session, federation_id: str) -> List[str]:
    """A brand title goes where its champion goes. Returns the titles that moved."""
    rows = _assignments(db, federation_id)
    moved = []
    for title in db.query(ChampionshipDB).filter(
        ChampionshipDB.federation_id == federation_id, ChampionshipDB.brand_id.isnot(None),
        ChampionshipDB.current_holder_id.isnot(None),
    ):
        holder_brands = {
            rows[hid].brand_id for hid in title.holder_ids if hid in rows
        }
        if len(holder_brands) == 1:
            target_brand = next(iter(holder_brands))
            if target_brand != title.brand_id:
                title.brand_id = target_brand
                moved.append(title.id)
    if moved:
        db.flush()
    return moved


def check_title(db: Session, show: ShowDB, championship: Optional[ChampionshipDB]) -> None:
    """Refuse a brand title on another brand's show."""
    if championship is None or not championship.brand_id or not show.brand_id:
        return
    if championship.brand_id != show.brand_id:
        owner = db.get(BrandDB, championship.brand_id)
        raise ValueError(f"The {championship.name} belongs to {owner.name if owner else 'another brand'}. "
                         "Defend it on that brand's show or on a show with no brand.")


def titles_for_show(show: ShowDB, championships: List[ChampionshipDB]) -> List[ChampionshipDB]:
    """The titles a show may put on the line: its brand's and the promotion-wide ones."""
    if not show.brand_id:
        return list(championships)
    return [c for c in championships if not c.brand_id or c.brand_id == show.brand_id]


def set_title_brand(db: Session, world: WorldDB, federation_id: str, championship_id: str,
                    brand_id: Optional[str]) -> ChampionshipDB:
    """Make a title one brand's, or promotion-wide again with ``brand_id`` None."""
    fed = _fed(db, world, federation_id)
    title = db.query(ChampionshipDB).filter(
        ChampionshipDB.id == championship_id, ChampionshipDB.federation_id == fed.id,
        ChampionshipDB.is_active.is_(True),
    ).first()
    if title is None:
        raise ValueError("Title not found")
    from game_service import touring_title_service
    touring_title_service.check_free(db, title, "give a brand to")
    if brand_id is None:
        title.brand_id = None
        db.flush()
        return title
    brand = _brand(db, fed, brand_id)
    if title.holder_ids:
        assignments = _assignments(db, fed.id)
        for hid in title.holder_ids:
            row = assignments.get(hid)
            if row is not None and row.brand_id != brand.id:
                holder = db.get(GameWrestlerDB, hid)
                other = db.get(BrandDB, row.brand_id)
                raise ValueError(f"{holder.name if holder else 'The champion'} works for "
                                 f"{other.name if other else 'another brand'}. A title stays with its champion's brand.")
    booked = db.query(ShowDB.name).join(ShowSegmentDB, ShowSegmentDB.show_id == ShowDB.id).filter(
        ShowDB.federation_id == fed.id, ShowDB.is_completed.is_(False),
        ShowDB.brand_id.isnot(None), ShowDB.brand_id != brand.id,
        ShowSegmentDB.match_id.in_(_title_match_ids(db, title.id)),
    ).first()
    if booked is not None:
        raise ValueError(f"The {title.name} is booked on {booked[0]}, another brand's show. Change that match first.")
    title.brand_id = brand.id
    db.flush()
    return title


def _title_match_ids(db: Session, championship_id: str):
    from models.game_models import MatchDB
    return db.query(MatchDB.id).filter(MatchDB.championship_id == championship_id)


def set_ppv_brand(db: Session, world: WorldDB, federation_id: str, ppv_id: str,
                  brand_id: Optional[str]) -> PPVEventDB:
    """Make an upcoming PPV one brand's, or the whole roster's again with ``brand_id`` None."""
    fed = _fed(db, world, federation_id)
    event = db.query(PPVEventDB).filter(PPVEventDB.id == ppv_id, PPVEventDB.federation_id == fed.id).first()
    if event is None:
        raise ValueError("PPV not found")
    if event.is_completed or event.scheduled_date < world.current_game_date:
        raise ValueError("That PPV has already happened.")
    if brand_id is not None:
        _brand(db, fed, brand_id)
    show = db.get(ShowDB, event.show_id) if event.show_id else None
    if show is not None:
        if show.is_completed:
            raise ValueError("That PPV has already happened.")
        if show.brand_id != brand_id and db.query(ShowSegmentDB.id).filter_by(show_id=show.id).first():
            raise ValueError("The card for that PPV is already booked. Clear it first to change its brand.")
        show.brand_id = brand_id
    event.brand_id = brand_id
    db.flush()
    return event


def brand_for_today(db: Session, federation_id: str, game_date: str) -> List[BrandDB]:
    """The brands whose weekly show airs on ``game_date``."""
    day = _weekday(game_date)
    return [b for b in brands(db, federation_id) if b.show_day == day]


def view(db: Session, world: WorldDB, federation_id: str) -> dict:
    fed = _fed(db, world, federation_id)
    fed_brands = brands(db, fed.id)
    roster = _signed(db, fed.id)
    champs = _champions(db, fed.id)
    rows = _assignments(db, fed.id) if fed_brands else {}

    def card(w: GameWrestlerDB) -> dict:
        row = rows.get(w.id)
        return {"id": w.id, "name": w.name, "popularity": w.popularity, "gender": w.gender,
                "is_champion": w.id in champs, "protected": bool(row and row.is_protected),
                "how": row.how if row else None}

    by_name = sorted(roster, key=lambda w: (-(w.popularity or 0), w.name))
    draft = open_draft(db, fed.id)
    last = db.query(BrandDraftDB).filter(
        BrandDraftDB.federation_id == fed.id, BrandDraftDB.status == "done",
    ).order_by(BrandDraftDB.year.desc()).first()
    names = {w.id: w.name for w in roster}
    brand_names = {b.id: b.name for b in fed_brands}
    out = {
        "split": bool(fed_brands),
        "roster_size": len(roster),
        "min_per_brand": MIN_PER_BRAND,
        "max_brands": MAX_BRANDS,
        "can_split": not fed_brands and len(roster) >= MIN_PER_BRAND * MIN_BRANDS,
        "protect_per_brand": PROTECT_PER_BRAND,
        "next_draft_week": next_draft_week(world),
        "draft_day": _day(_year(next_draft_week(world)), DRAFT_DAY),
        "brands": [{
            "id": b.id, "name": b.name, "show_name": b.show_name, "show_day": b.show_day,
            "day_name": DAY_NAMES[b.show_day],
            "wrestlers": [card(w) for w in by_name if rows.get(w.id) and rows[w.id].brand_id == b.id],
        } for b in fed_brands],
        "unassigned": [card(w) for w in by_name if fed_brands and w.id not in rows],
        "draft_week": None,
        "last_draft": None,
        "titles": [],
        "ppvs": [],
    }
    if fed_brands:
        out["titles"] = [{
            "id": t.id, "name": t.name, "brand_id": t.brand_id,
            "holder": " & ".join(names[hid] for hid in t.holder_ids if hid in names) or None,
            "holder_brand_id": rows[t.current_holder_id].brand_id if t.current_holder_id in rows else None,
        } for t in db.query(ChampionshipDB).filter(
            ChampionshipDB.federation_id == fed.id, ChampionshipDB.is_active.is_(True),
        ).order_by(ChampionshipDB.prestige.desc(), ChampionshipDB.name)]
        out["ppvs"] = [{
            "id": e.id, "name": e.name, "date": e.scheduled_date, "brand_id": e.brand_id,
        } for e in db.query(PPVEventDB).filter(
            PPVEventDB.federation_id == fed.id, PPVEventDB.is_completed.is_(False),
            PPVEventDB.scheduled_date >= world.current_game_date,
        ).order_by(PPVEventDB.scheduled_date, PPVEventDB.id).limit(8)]
    if draft is not None:
        preview = draft_preview(db, world, fed, draft)
        out["draft_week"] = {"year": draft.year, "opened": draft.opened_date, "draft_day": draft.draft_date,
                             "trades": len(draft.trades or []),
                             "preview": [{"round": p["round"], "pick": p["pick"],
                                          "brand": brand_names.get(p["brand_id"], "?"),
                                          "wrestler": names.get(p["wrestler_id"], "?")} for p in preview][:24]}
    if last is not None:
        out["last_draft"] = {
            "year": last.year,
            "picks": [{"round": p["round"], "pick": p["pick"], "brand": brand_names.get(p["brand_id"], "?"),
                       "wrestler": names.get(p["wrestler_id"], "Gone")} for p in (last.picks or [])][:24],
            "total": len(last.picks or []),
        }
    return out
