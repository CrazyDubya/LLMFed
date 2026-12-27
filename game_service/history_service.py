"""
Legends: give a new world a past before play starts.

``chronicle`` writes 10 to 30 years of history in one quick pass, with the LLM
off: retired legends, title lineages for every championship that end with a
reigning champion, the feud of each year, a Hall of Fame class, and year
memories for today's wrestlers so they remember who took their title. It runs
inside world creation under the world seed, so the same seed gives the same
past.

The pass draws history straight into the tables the game already reads
(championship history, relationships, memories, the Hall of Fame, the narrative
log). It does not simulate matches: a 30-year day-by-day run would take far too
long at world creation.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from game_service import lookups
from models.defaults import unless_none
from models.game_models import (
    CareerHighlightDB, ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB,
    GameNarrativeLogDB, GameWrestlerDB, HallOfFameDB, PlayerDB, WorldDB, WrestlerMemoryDB,
    WrestlerRelationshipDB,
)

HISTORY_CHOICES = (0, 10, 20, 30)
CONFIG_KEY = "history"
WIN_WAYS = ("pinfall", "submission", "ladder match", "steel cage", "no disqualification", "count-out",
            "last man standing")
LOSE_WAYS = {"pinfall": "pinned", "submission": "tapped out", "ladder match": "lost a ladder match",
             "steel cage": "lost in the cage", "no disqualification": "lost with no rules",
             "count-out": "counted out", "last man standing": "stayed down for ten"}
FEUD_REASONS = ("over the {title}", "after a betrayal", "over who runs the locker room",
                "after a botched finish", "over a stolen win")


class _Career:
    """One wrestler's place in the past: when they worked and how big they were."""

    def __init__(self, wrestler: GameWrestlerDB, federation_id: Optional[str], first: int, last: int, star: int):
        self.wrestler, self.federation_id, self.first, self.last, self.star = (
            wrestler, federation_id, first, last, star)
        self.retire_date: Optional[str] = wrestler.retirement_date

    def working_in(self, year: int) -> bool:
        return self.first <= year <= self.last


def _day_in(year: int) -> str:
    return (date(year, 1, 1) + timedelta(days=random.randint(0, 364))).isoformat()


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _make_legends(db: Session, world: WorldDB, feds: list[GameFederationDB], start: int, today_year: int,
                  count: int) -> list[_Career]:
    from game_service import divisions, name_pool
    from game_service.world_service import _generate_npc_wrestler

    out = []
    taken = name_pool.taken_in_world(db, world.id)
    share = divisions.women_share(world)
    for _ in range(count):
        w, stats = _generate_npc_wrestler(world.id, start, women_share=share, taken=taken, world=world)
        first = random.randint(start - 8, max(start, today_year - 8))
        length = random.randint(8, 18)
        last = min(today_year - 1, first + length)
        if last <= start:
            last = start + random.randint(1, 4)
        retire_age = random.randint(34, 44)
        w.age = retire_age + (today_year - last)
        w.experience_years = last - first
        w.is_active = False
        w.retirement_date = _day_in(last)
        w.popularity = random.randint(45, 95)
        w.career_phase = "declining"
        db.add(w)
        db.flush()
        stats.wrestler_id = w.id
        db.add(stats)
        out.append(_Career(w, random.choice(feds).id if feds else None, first, last, w.popularity))
    return out


def _today_careers(db: Session, world: WorldDB, today_year: int) -> list[_Career]:
    contracts = {c.wrestler_id: c.federation_id for c in db.query(ContractDB).filter(
        ContractDB.world_id == world.id, ContractDB.status == "active").all()}
    out = []
    for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active).order_by(
            GameWrestlerDB.id).all():
        first = today_year - max(0, w.experience_years or 0)
        if first < today_year:
            out.append(_Career(w, contracts.get(w.id), first, today_year, unless_none(w.popularity, 50)))
    return out


def _pick(pool: list[_Career], exclude: Optional[_Career]) -> Optional[_Career]:
    choices = [c for c in pool if c is not exclude]
    if not choices:
        return None
    return random.choices(choices, weights=[max(5, c.star) ** 2 for c in choices])[0]


def _lineage(db: Session, title: ChampionshipDB, careers: list[_Career], start: int, today_year: int,
             world_start: str) -> list[dict]:
    """Every reign of one title from ``start`` to today, the last one still running if it can.

    Only people in the title's division and inside its weight limit ever hold it.
    """
    from game_service import divisions

    careers = [c for c in careers if divisions.fits_title(c.wrestler, title)]
    reigns: list[dict] = []
    holder: Optional[_Career] = None
    for year in range(start, today_year):
        home = [c for c in careers if c.working_in(year) and c.federation_id == title.federation_id]
        # One person can't trade a title back and forth, so then somebody comes in from elsewhere.
        pool = home if len(home) > 1 else [c for c in careers if c.working_in(year)]
        dates = sorted(_day_in(year) for _ in range(random.randint(1, 3)))
        for day in dates:
            if reigns and reigns[-1]["end"] is None and holder is not None and holder.retire_date \
                    and holder.retire_date < day:
                reigns[-1].update(end=holder.retire_date, how_lost="vacated on retirement")
                holder = None
            if reigns and reigns[-1]["end"] is None and reigns[-1]["start"] >= day:
                continue
            new = _pick([c for c in pool if not (c.retire_date and c.retire_date <= day)], holder)
            if new is None:
                continue
            way = random.choice(WIN_WAYS)
            if reigns and reigns[-1]["end"] is None:
                reigns[-1].update(end=day, how_lost=LOSE_WAYS[way], lost_to=new)
            reigns.append({"career": new, "start": day, "end": None, "how_won": way if holder else
                           ("tournament final" if reigns else "first champion"), "how_lost": None,
                           "lost_to": None, "beat": holder})
            holder = new
    # Today's champion has to be someone still working there.
    roster = [c for c in careers if c.last == today_year and c.federation_id == title.federation_id]
    last = reigns[-1] if reigns else None
    if last is not None and last["end"] is None and holder is not None and holder.retire_date:
        last.update(end=holder.retire_date, how_lost="vacated on retirement")
        holder = None
    if roster and (holder is None or holder not in roster):
        new = _pick(roster, None)
        day = _day_in(today_year - 1)
        if last is not None and last["end"] is None:
            day = max(day, last["start"])
            last.update(end=day, how_lost="stripped", lost_to=new)
        elif last is not None and last["end"] and last["end"] > day:
            day = last["end"]
        if day >= world_start:
            day = (date.fromisoformat(world_start) - timedelta(days=1)).isoformat()
        reigns.append({"career": new, "start": day, "end": None, "how_won": "tournament final",
                       "how_lost": None, "lost_to": None, "beat": None})
    elif not roster and reigns and reigns[-1]["end"] is None:
        reigns[-1].update(end=_day_in(today_year - 1) if reigns[-1]["start"] < f"{today_year - 1}-01-01"
                          else reigns[-1]["start"], how_lost="vacated")
    for r in reigns:
        end = r["end"] or world_start
        r["defenses"] = max(0, min(25, _days(r["start"], end) // 45 + random.randint(-1, 2)))
        db.add(ChampionshipHistoryDB(championship_id=title.id, wrestler_id=r["career"].wrestler.id,
                                     reign_start=r["start"], reign_end=r["end"], defenses=r["defenses"],
                                     how_won=r["how_won"], how_lost=r["how_lost"]))
        db.add(CareerHighlightDB(wrestler_id=r["career"].wrestler.id, highlight_type="title_win",
                                 description=f"Won the {title.name}", game_date=r["start"], significance=7))
    if reigns and reigns[-1]["end"] is None:
        title.current_holder_id = reigns[-1]["career"].wrestler.id
        title.current_reign_start = reigns[-1]["start"]
        title.defenses = reigns[-1]["defenses"]
    return reigns


def _log(db: Session, world: WorldDB, game_date: str, text: str, involved: list[str], importance: int = 6) -> None:
    db.add(GameNarrativeLogDB(world_id=world.id, game_date=game_date, tick=0, event_type="history",
                              description=text, involved_entities=involved, importance=importance))


def _relate(db: Session, world: WorldDB, a: GameWrestlerDB, b: GameWrestlerDB, heat: int, last: str) -> None:
    w1, w2 = sorted((a.id, b.id))
    rel = lookups.one(db, WrestlerRelationshipDB, world_id=world.id, wrestler1_id=w1, wrestler2_id=w2)
    matches = random.randint(4, 16)
    rating = round(random.uniform(2.8, 4.4), 2)
    if rel is None:
        rel = WrestlerRelationshipDB(world_id=world.id, wrestler1_id=w1, wrestler2_id=w2, matches_together=0,
                                     total_rating=0.0, rivalry_heat=0)
        db.add(rel)
    rel.matches_together = (rel.matches_together or 0) + matches
    rel.total_rating = (rel.total_rating or 0.0) + rating * matches
    rel.chemistry_score = rel.total_rating / rel.matches_together
    rel.rivalry_heat = max(rel.rivalry_heat or 0, heat)
    rel.kayfabe_alignment = "rivals"
    if random.random() < 0.3:
        rel.real_relationship = "enemies"
    rel.last_match_date = max(rel.last_match_date or "", last)


def _remember(memories: dict, career: _Career, year: int, line: str, key: str, value) -> None:
    if not career.wrestler.is_active:
        return
    entry = memories.setdefault((career.wrestler.id, year), {"lines": [], "titles_won": [], "titles_lost": [],
                                                             "opponents": {}, "notable": []})
    if line:
        entry["lines"].append(line)
    if key == "opponent":
        name, beat = value
        opp = entry["opponents"].setdefault(name, {"name": name, "matches": 0, "wins": 0, "losses": 0})
        opp["matches"] += 1
        opp["wins" if beat else "losses"] += 1
    elif key:
        entry[key].append(value)


def chronicle(db: Session, world: WorldDB, years: int) -> dict:
    """Write ``years`` of history into a freshly made world. Returns what was written, in counts."""
    if years not in HISTORY_CHOICES or years == 0:
        raise ValueError("History runs 10, 20 or 30 years.")
    world_start = world.current_game_date or "2026-01-01"
    today_year = int(world_start[:4])
    start = today_year - years
    player_feds = {p.federation_id for p in db.query(PlayerDB).filter(PlayerDB.world_id == world.id).all()
                   if p.federation_id}
    feds = [f for f in db.query(GameFederationDB).filter(GameFederationDB.world_id == world.id).order_by(
        GameFederationDB.id).all() if f.id not in player_feds]
    legends = _make_legends(db, world, feds, start, today_year, max(6, years * 2))
    careers = legends + _today_careers(db, world, today_year)
    titles = db.query(ChampionshipDB).filter(ChampionshipDB.world_id == world.id,
                                             ChampionshipDB.federation_id.in_([f.id for f in feds])).order_by(
        ChampionshipDB.id).all()

    memories: dict = {}
    feuds = 0
    reign_count = 0
    for title in titles:
        reigns = _lineage(db, title, careers, start, today_year, world_start)
        reign_count += len(reigns)
        for r in reigns:
            c, beat = r["career"], r["beat"]
            year = int(r["start"][:4])
            if beat is not None:
                _remember(memories, c, year, f"Won the {title.name} from {beat.wrestler.name} ({r['how_won']}).",
                          "opponent", (beat.wrestler.name, True))
                _remember(memories, c, year, "", "titles_won", title.name)
                _remember(memories, beat, year, f"Lost the {title.name} to {c.wrestler.name}.",
                          "opponent", (c.wrestler.name, False))
                _remember(memories, beat, year, "", "titles_lost", title.name)
            else:
                _remember(memories, c, year, f"Won the {title.name} ({r['how_won']}).", "titles_won", title.name)
    # The feud of each year in each promotion: the title change that stung most.
    for title in titles:
        rows = db.query(ChampionshipHistoryDB).filter(ChampionshipHistoryDB.championship_id == title.id).all()
        by_id = {c.wrestler.id: c for c in careers}
        by_year: dict = {}
        for prev, nxt in zip(sorted(rows, key=lambda r: r.reign_start), sorted(rows, key=lambda r: r.reign_start)[1:]):
            if prev.reign_end == nxt.reign_start and prev.wrestler_id != nxt.wrestler_id:
                by_year.setdefault(int(nxt.reign_start[:4]), []).append((prev, nxt))
        for year, swaps in sorted(by_year.items()):
            prev, nxt = random.choice(swaps)
            a, b = by_id.get(nxt.wrestler_id), by_id.get(prev.wrestler_id)
            if a is None or b is None:
                continue
            reason = random.choice(FEUD_REASONS).format(title=title.name)
            _log(db, world, nxt.reign_start, f"Feud of {year}: {a.wrestler.name} vs {b.wrestler.name}, {reason}.",
                 [a.wrestler.id, b.wrestler.id], importance=7)
            feuds += 1
            if a.wrestler.is_active and b.wrestler.is_active:
                _relate(db, world, a.wrestler, b.wrestler, random.randint(45, 85), nxt.reign_start)
                _remember(memories, a, year, f"Feuded with {b.wrestler.name} {reason}.", "notable",
                          f"Feud with {b.wrestler.name}")
                _remember(memories, b, year, f"Feuded with {a.wrestler.name} {reason}.", "notable",
                          f"Feud with {a.wrestler.name}")
    for c in legends:
        _log(db, world, c.retire_date, f"{c.wrestler.name} retires after {c.last - c.first} years.",
             [c.wrestler.id], importance=5)
    db.flush()

    # The Hall of Fame inducts one retired legend each April 1.
    from game_service.lifecycle_constants import HOF_MIN_LEGACY
    from game_service.wrestler_lifecycle_service import compute_legacy_score
    for c in legends:
        c.wrestler.legacy_score = compute_legacy_score(db, c.wrestler.id)
    inducted = []
    for year in range(start + 1, today_year + 1):
        day = f"{year}-04-01"
        if day >= world_start:
            break
        eligible = [c for c in legends if c.retire_date < day and c not in inducted
                    and (c.wrestler.legacy_score or 0) > HOF_MIN_LEGACY]
        if not eligible:
            continue
        best = max(eligible, key=lambda c: (c.wrestler.legacy_score, c.wrestler.id))
        inducted.append(best)
        best.wrestler.is_hall_of_famer = True
        db.add(HallOfFameDB(world_id=world.id, wrestler_id=best.wrestler.id, inducted_date=day,
                            legacy_score=best.wrestler.legacy_score))
        _log(db, world, day, f"HALL OF FAME: {best.wrestler.name} inducted (legacy score {best.wrestler.legacy_score}).",
             [best.wrestler.id], importance=8)

    # Today's wrestlers remember their past, a year at a time.
    for (wid, year), entry in sorted(memories.items()):
        wrestler = db.get(GameWrestlerDB, wid)
        if wrestler is None or not wrestler.is_active:
            continue
        db.add(WrestlerMemoryDB(
            world_id=world.id, wrestler_id=wid, tier=2, period_start=f"{year}-01-01", period_end=f"{year}-12-31",
            summary=" ".join(entry["lines"])[:1000],
            salient={"record": {"wins": 0, "losses": 0, "draws": 0}, "matches": 0,
                     "opponents": entry["opponents"], "titles_won": entry["titles_won"],
                     "titles_lost": entry["titles_lost"], "title_defenses": 0, "best_match": None,
                     "notable": entry["notable"], "goals": []},
            source="template", created_date=world_start,
        ))
    summary = {"years": years, "from": start, "legends": len(legends), "reigns": reign_count, "feuds": feuds,
               "hall_of_fame": len(inducted)}
    config = dict(world.world_config or {})
    config[CONFIG_KEY] = summary
    world.world_config = config
    db.flush()
    return summary


# ---------------------------------------------------------------------------
# Reading the past
# ---------------------------------------------------------------------------

def view(db: Session, world: WorldDB) -> dict:
    """The world's past: title lineages, legends, the Hall of Fame and the great feuds."""
    today = world.current_game_date or ""
    summary = (world.world_config or {}).get(CONFIG_KEY)
    names = {w.id: w for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.world_id == world.id).all()}
    lineages = []
    reigns_by: dict[str, int] = {}
    reigns_of: dict[str, list] = {}
    for r in db.query(ChampionshipHistoryDB).join(ChampionshipDB).filter(ChampionshipDB.world_id == world.id).order_by(
            ChampionshipHistoryDB.reign_start.desc(), ChampionshipHistoryDB.id.desc()).all():
        reigns_of.setdefault(r.championship_id, []).append(r)
        reigns_by[r.wrestler_id] = reigns_by.get(r.wrestler_id, 0) + 1
    for title in db.query(ChampionshipDB).filter(ChampionshipDB.world_id == world.id).order_by(
            ChampionshipDB.prestige.desc(), ChampionshipDB.name).all():
        rows = reigns_of.get(title.id)
        if not rows:
            continue
        lineages.append({
            "championship_id": title.id, "name": title.name, "reigns": len(rows),
            "recent": [{"wrestler_id": r.wrestler_id, "name": names[r.wrestler_id].name if r.wrestler_id in names
                        else "", "start": r.reign_start, "end": r.reign_end,
                        "days": _days(r.reign_start, r.reign_end or today) if today else None,
                        "how_won": r.how_won} for r in rows[:6]],
        })
    retired = sorted((w for w in names.values() if not w.is_active and w.retirement_date),
                     key=lambda w: (-(w.legacy_score or 0), w.name))
    hof = db.query(HallOfFameDB).filter(HallOfFameDB.world_id == world.id).order_by(
        HallOfFameDB.inducted_date.desc()).all()
    feuds = db.query(GameNarrativeLogDB).filter(
        GameNarrativeLogDB.world_id == world.id, GameNarrativeLogDB.event_type == "history",
        GameNarrativeLogDB.description.like("Feud of %"),
    ).order_by(GameNarrativeLogDB.game_date.desc()).limit(12).all()
    veterans = sorted(((w, reigns_by.get(w.id, 0)) for w in names.values() if w.is_active and reigns_by.get(w.id)),
                      key=lambda t: (-t[1], t[0].name))[:10]
    return {
        "summary": summary,
        "lineages": lineages,
        "legends": [{"id": w.id, "name": w.name, "retired": w.retirement_date, "years": w.experience_years or 0,
                     "reigns": reigns_by.get(w.id, 0), "legacy_score": w.legacy_score or 0,
                     "hall_of_famer": bool(w.is_hall_of_famer)} for w in retired[:15]],
        "hall_of_fame": [{"name": names[h.wrestler_id].name if h.wrestler_id in names else "", "date": h.inducted_date,
                          "legacy_score": h.legacy_score} for h in hof],
        "feuds": [{"date": f.game_date, "text": f.description} for f in feuds],
        "veterans": [{"id": w.id, "name": w.name, "reigns": n} for w, n in veterans],
    }
