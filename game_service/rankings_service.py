"""Division rankings and number-one contenders.

Each promotion ranks its singles wrestlers by division from the last 90 days
of completed matches. A match is worth 3 for a win, 1 for a draw and nothing
for a loss, scaled by how good it was (a 5-star win counts 1.5 times, an
unrated or 0-star win half) and by how recent it was (full value for the last
30 days, three quarters for 31-60, half for 61-90). Popularity adds a tenth
of its value, so a star who hasn't wrestled lately still shows up.

Divisions follow the world's rules (game_service.divisions): with intergender
off there is a men's list and a women's list, and a non-binary wrestler may
appear on both, since they may face anyone; with intergender on there is one
open list. Champions are shown above their division's list and not ranked.

Every singles title gets a number-one contender: the best-ranked wrestler on
the roster whom the title's division fits, who isn't the champion and isn't
injured. Movement compares today's list with the list a week ago.

Everything here is drawn from results anyone watching could see. Contracts,
morale and money stay out.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from game_service import divisions
from game_service.record_book import _matches
from models.game_models import ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, WorldDB

WINDOW_DAYS = 90
RECENT_BANDS = ((30, 1.0), (60, 0.75), (90, 0.5))
RESULT_POINTS = {"win": 3.0, "draw": 1.0, "loss": 0.0}
POPULARITY_WEIGHT = 0.1
LIST_SIZE = 10
MOVEMENT_DAYS = 7


def _parse(day: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat(day) if day else None
    except ValueError:
        return None


def _recency(age_days: int) -> float:
    for limit, weight in RECENT_BANDS:
        if age_days <= limit:
            return weight
    return 0.0


def _quality(rating: Optional[float]) -> float:
    return 0.5 + max(0.0, min(5.0, rating or 0.0)) / 5.0


async def roster(db: AsyncSession, federation_id: str) -> List[GameWrestlerDB]:
    """Active wrestlers under an active contract with the promotion, in id order."""
    ids = list((await db.scalars(
        select(ContractDB.wrestler_id)
        .where(ContractDB.federation_id == federation_id, ContractDB.status == "active")
    )).all())
    if not ids:
        return []
    return list((await db.scalars(
        select(GameWrestlerDB)
        .where(GameWrestlerDB.id.in_(ids), GameWrestlerDB.is_active.isnot(False))
        .order_by(GameWrestlerDB.id)
    )).all())


def _tally(rows: Iterable[dict], ids: set, today: date) -> Dict[str, dict]:
    """Points and record over the window for each wrestler in ``ids``."""
    out: Dict[str, dict] = defaultdict(lambda: {"points": 0.0, "wins": 0, "losses": 0, "draws": 0,
                                                "ratings": []})
    start = today - timedelta(days=WINDOW_DAYS)
    for row in rows:
        wid = row["wrestler_id"]
        if wid not in ids:
            continue
        day = _parse(row["date"])
        if day is None or day > today or day <= start:
            continue
        match = row["match"]
        result = row["result"]
        entry = out[wid]
        entry["points"] += RESULT_POINTS[result] * _quality(match.match_rating) * _recency((today - day).days)
        entry[{"win": "wins", "loss": "losses", "draw": "draws"}[result]] += 1
        if match.match_rating is not None:
            entry["ratings"].append(match.match_rating)
    return out


def _division_keys(world: Optional[WorldDB], wrestler) -> List[str]:
    if divisions.intergender(world):
        return [divisions.OPEN]
    g = divisions.gender_of(wrestler)
    if g == divisions.MALE:
        return [divisions.MEN]
    if g == divisions.FEMALE:
        return [divisions.WOMEN]
    return [divisions.MEN, divisions.WOMEN]


def _title_fits(title: ChampionshipDB, wrestler) -> bool:
    return divisions.fits_title(wrestler, title)


def _ranked(wrestlers: Sequence[GameWrestlerDB], tally: Dict[str, dict], champion_ids: set,
            world: Optional[WorldDB]) -> Dict[str, List[dict]]:
    lists: Dict[str, List[dict]] = defaultdict(list)
    for w in wrestlers:
        if w.id in champion_ids:
            continue
        t = tally.get(w.id) or {"points": 0.0, "wins": 0, "losses": 0, "draws": 0, "ratings": []}
        if not (t["wins"] or t["losses"] or t["draws"]):
            continue  # nobody is ranked on popularity alone
        score = round(t["points"] + (w.popularity or 0) * POPULARITY_WEIGHT, 1)
        avg = round(sum(t["ratings"]) / len(t["ratings"]), 2) if t["ratings"] else None
        row = {"wrestler_id": w.id, "name": w.name, "score": score, "wins": t["wins"], "losses": t["losses"],
               "draws": t["draws"], "avg_rating": avg, "injured": bool(w.is_injured)}
        for key in _division_keys(world, w):
            lists[key].append(dict(row))
    for key, rows in lists.items():
        rows.sort(key=lambda r: (-r["score"], -r["wins"], r["name"], r["wrestler_id"]))
        for i, r in enumerate(rows, 1):
            r["rank"] = i
    return lists


async def _snapshot(
    db: AsyncSession, world: Optional[WorldDB], fed: GameFederationDB, today: date,
    wrestlers: Sequence[GameWrestlerDB], titles: Sequence[ChampionshipDB],
) -> Dict[str, List[dict]]:
    ids = {w.id for w in wrestlers}
    tally = _tally(await _matches(db, fed.world_id), ids, today)
    champions = {t.current_holder_id for t in titles if t.current_holder_id}
    return _ranked(wrestlers, tally, champions, world)


DIVISION_LABELS = {divisions.MEN: "Men's division", divisions.WOMEN: "Women's division",
                   divisions.OPEN: "Open division"}


async def rankings(db: AsyncSession, fed: GameFederationDB, today_str: Optional[str]) -> Dict:
    """The promotion's division lists, champions and a contender for each singles title."""
    world = await db.get(WorldDB, fed.world_id)
    today = _parse(today_str) or _parse(getattr(world, "current_game_date", None)) or date.today()
    wrestlers = await roster(db, fed.id)
    titles = list((await db.scalars(
        select(ChampionshipDB)
        .where(
            ChampionshipDB.federation_id == fed.id,
            ChampionshipDB.is_active.isnot(False),
            ChampionshipDB.is_tag_team.isnot(True),
        )
        .order_by(ChampionshipDB.prestige.desc(), ChampionshipDB.name, ChampionshipDB.id)
    )).all())
    now = await _snapshot(db, world, fed, today, wrestlers, titles)
    before = await _snapshot(db, world, fed, today - timedelta(days=MOVEMENT_DAYS), wrestlers, titles)
    by_id = {w.id: w for w in wrestlers}

    out_divisions = []
    keys = [divisions.OPEN] if divisions.intergender(world) else [divisions.MEN, divisions.WOMEN]
    for key in keys:
        rows = now.get(key, [])
        old = {r["wrestler_id"]: r["rank"] for r in before.get(key, [])}
        for r in rows:
            prev = old.get(r["wrestler_id"])
            r["movement"] = None if prev is None else prev - r["rank"]
            r["new"] = prev is None
        champions = []
        for t in titles:
            holder = by_id.get(t.current_holder_id) if t.current_holder_id else None
            if holder is not None and key in _division_keys(world, holder) and _title_fits(t, holder):
                champions.append({"wrestler_id": holder.id, "name": holder.name,
                                  "championship_id": t.id, "title": t.name})
        out_divisions.append({"division": key, "label": DIVISION_LABELS[key], "champions": champions,
                              "ranked": rows[:LIST_SIZE], "total_ranked": len(rows)})

    contenders = []
    for t in titles:
        pool: Dict[str, dict] = {}
        for key in keys:
            for r in now.get(key, []):
                w = by_id.get(r["wrestler_id"])
                if w is None or r["injured"] or w.id == t.current_holder_id or not _title_fits(t, w):
                    continue
                if w.id not in pool or r["score"] > pool[w.id]["score"]:
                    pool[w.id] = r
        best = sorted(pool.values(), key=lambda r: (-r["score"], -r["wins"], r["name"], r["wrestler_id"]))
        top = best[0] if best else None
        contenders.append({
            "championship_id": t.id, "title": t.name, "division": divisions.division_of(t),
            "champion_id": t.current_holder_id,
            "champion": by_id[t.current_holder_id].name if t.current_holder_id in by_id else None,
            "contender_id": top["wrestler_id"] if top else None,
            "contender": top["name"] if top else None,
            "contender_score": top["score"] if top else None,
        })
    return {"federation_id": fed.id, "federation": fed.name, "as_of": today.isoformat(),
            "window_days": WINDOW_DAYS, "divisions": out_divisions, "contenders": contenders}


async def number_one_contender(
    db: AsyncSession, fed: GameFederationDB, championship_id: str,
    today_str: Optional[str],
) -> Optional[str]:
    """The contender's id for one title, or None."""
    for c in (await rankings(db, fed, today_str))["contenders"]:
        if c["championship_id"] == championship_id:
            return c["contender_id"]
    return None
