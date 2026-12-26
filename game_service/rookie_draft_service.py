"""The rookie draft: once a year a league's promoters pick new prospects in turn, worst record first.

On January 1 a class of newcomers is announced in every shared world with
league rules and two or more promotions run by people. Everybody gets the same
scouting report: a range for how good each one is today, what they're best at
and how they come across. The truth is somewhere in the range.

Each promoter puts the class in the order they like. On January 15 the draft
runs by itself, so nobody has to be there: last year's league table upside
down, the same order in each of the :data:`ROUNDS` rounds. Your pick is the
highest name left on your list, or the best report left if your list runs out.
A pick signs for two years on a rookie wage and counts under the league's cap
and roster limit; if there's no room, the pick passes. Whoever is left becomes
a free agent. The host can switch it off with the other league rules.
"""

from __future__ import annotations

import random
from typing import Any, Callable, Dict, List

from sqlalchemy.orm import Session

from game_service import league_rules, rng, world_notes
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, WorldDB, WrestlerStatsDB
from models.ids import stable_key

KEY = "rookie_draft"
ANNOUNCED, NIGHT = "01-01", "01-15"
ROUNDS, SPARE = 2, 2
QUALITY = (34, 60)  # how good a rookie can be on their first day
MISS = 6  # how far off a report can be, either way
SALARY, YEARS = 500.0, 2
RING = ("power", "speed", "technical", "aerial", "brawling", "submission", "stamina", "toughness", "psychology", "selling")
STYLES = {
    "powerhouse": ("power", "toughness"), "high flyer": ("aerial", "speed"), "technician": ("technical", "submission"),
    "brawler": ("brawling", "stamina"), "storyteller": ("psychology", "selling"),
}


class RookieDraftError(ValueError):
    """Can't be done; the text says why."""


def on(world: WorldDB) -> bool:
    r = league_rules.rules(world)
    return bool(r["on"] and r["rookie_draft"])


def _state(db: Session, world_id: str) -> Dict[str, Any]:
    return {"year": None, "class": [], "boards": {}, "last": None, **world_notes.load(db, world_id, KEY)}


def order(db: Session, world: WorldDB, year: int) -> List[GameFederationDB]:
    """Last year's table upside down. Level promotions, or a first season, are drawn by lot."""
    from game_service import league_season_service

    feds = league_season_service.league_feds(db, world)
    points = {row["federation_id"]: row["points"] for row in league_season_service.standings(db, world, year - 1)["table"]}
    with rng.seeded(rng.world_seed(world), f"rookie_order:{year}", world.id):
        lots = {f.id: random.random() for f in sorted(feds, key=lambda f: stable_key(f.id))}
    return sorted(feds, key=lambda f: (points.get(f.id, 0), lots[f.id]))


def tick(db: Session, world: WorldDB, today: str, log_event: Callable, private: Callable) -> List[str]:
    """Announce the class on January 1 and run the draft two weeks later."""
    state = _state(db, world.id)
    if state["class"] and (today[5:] >= NIGHT or int(today[:4]) != state["year"]):
        return _run(db, world, state, today, log_event, private)
    if today[5:] == ANNOUNCED and not state["class"] and on(world):
        return _announce(db, world, state, today, log_event)
    return []


def rating(stats: WrestlerStatsDB) -> int:
    """How good somebody is in the ring today, the number a report tries to guess."""
    return round(sum(getattr(stats, name) or 0 for name in RING) / len(RING))


def newcomer(db: Session, world: WorldDB, year: int, taken: set) -> Dict[str, Any]:
    from game_service import divisions
    from game_service.world_service import _generate_npc_wrestler

    w, stats = _generate_npc_wrestler(world.id, year, women_share=divisions.women_share(world), taken=taken, world=world)
    quality, style = random.randint(*QUALITY), random.choice(sorted(STYLES))
    w.age = random.randint(19, 23)
    w.birth_date = f"{year - w.age}-{random.randint(1, 12):02d}-{random.randint(1, 28):02d}"
    w.experience_years, w.popularity, w.career_phase, w.is_active = 0, random.randint(6, 16), "rookie", False
    for name in RING:
        setattr(stats, name, max(15, min(80, quality + random.randint(-6, 6) + (12 if name in STYLES[style] else -3))))
    stats.charisma, stats.mic_skill = random.randint(25, 80), random.randint(20, 60)
    db.add(w)
    db.flush()
    stats.wrestler_id = w.id
    db.add(stats)
    off = random.randint(-MISS, MISS)
    true = rating(stats)
    return {"id": w.id, "name": w.name, "age": w.age, "gender": w.gender, "style": style,
            "low": true + off - MISS, "high": true + off + MISS,
            "talks": "a natural" if stats.charisma >= 65 else "fine" if stats.charisma >= 45 else "shy"}


def _announce(db: Session, world: WorldDB, state: Dict[str, Any], today: str, log_event: Callable) -> List[str]:
    from game_service import league_season_service, name_pool, notification_service

    feds = league_season_service.league_feds(db, world)
    if not feds:
        return []
    year = int(today[:4])
    with rng.seeded(rng.world_seed(world), f"rookie_class:{year}", world.id):
        taken = name_pool.taken_in_world(db, world.id)
        rookies = [newcomer(db, world, year, taken) for _ in range(len(feds) * ROUNDS + SPARE)]
    rookies.sort(key=lambda r: (-(r["low"] + r["high"]), r["name"]))
    state.update(year=year, boards={}, **{"class": rookies})
    world_notes.save(db, world.id, KEY, state)
    line = f"{len(rookies)} rookies enter this year's draft. The picks are on {year}-{NIGHT}, worst record first."
    log_event("rookie_draft", line, [r["id"] for r in rookies], 6)
    notification_service.safely(
        notification_service.notify_players, db, world.id, "offer", "The rookie draft class is in",
        f"Put them in your order before {year}-{NIGHT}.", federation_ids=[f.id for f in feds], key=f"rookies:{year}")
    return [line]


def _run(db: Session, world: WorldDB, state: Dict[str, Any], today: str, log_event: Callable, private: Callable) -> List[str]:
    from game_service.inter_federation_service import advance_game_date

    year = int(state["year"])
    left = {r["id"]: r for r in state["class"]}
    people = {w.id: w for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(left))}
    left = {k: r for k, r in left.items() if k in people}
    turns = order(db, world, year) if on(world) else []
    picks: List[Dict[str, Any]] = []
    for number, fed in enumerate(turns * ROUNDS, 1):
        if not left:
            break
        try:
            league_rules.check(db, world, fed.id, add_wrestlers=1, add_salary=SALARY)
        except league_rules.LeagueRuleError as e:
            private(f"You had to pass on pick {number} in the rookie draft. {e}", federation_ids=[fed.id])
            picks.append({"pick": number, "federation": fed.name, "name": None, "wrestler_id": None})
            continue
        wid = next((i for i in state["boards"].get(fed.id, []) if i in left), None) or next(iter(left))
        rookie, w = left.pop(wid), people[wid]
        w.is_active, w.debut_date = True, today
        db.add(ContractDB(world_id=world.id, wrestler_id=wid, federation_id=fed.id, salary_weekly=SALARY, start_date=today,
                          end_date=advance_game_date(today, 365 * YEARS), is_exclusive=True))
        db.flush()
        log_event("talent_signing", f"Rookie draft, pick {number}: {fed.name} takes {rookie['name']}, a {rookie['style']}.",
                  [wid, fed.id], 6)
        picks.append({"pick": number, "federation": fed.name, "name": rookie["name"], "wrestler_id": wid})
    for wid in left:
        people[wid].is_active, people[wid].debut_date = True, today
    state.update(boards={}, last={"year": year, "picks": picks, "undrafted": [r["name"] for r in left.values()]}, **{"class": []})
    world_notes.save(db, world.id, KEY, state)
    first = next((p for p in picks if p["name"]), None)
    return [f"Rookie draft: {first['federation']} take {first['name']} with pick {first['pick']}."] if first else []


def rank(db: Session, world: WorldDB, federation_id: str, wrestler_ids: List[str]) -> None:
    """Your order for the class. Names you leave out come after the ones you ranked."""
    state = _state(db, world.id)
    if not state["class"]:
        raise RookieDraftError("There's no draft class right now. The next one is announced on January 1.")
    if federation_id not in {f.id for f in order(db, world, int(state["year"]))}:
        raise RookieDraftError("Only the league's promoters pick in the draft.")
    ids = {r["id"] for r in state["class"]}
    if len(set(wrestler_ids)) != len(wrestler_ids) or not set(wrestler_ids) <= ids:
        raise RookieDraftError("Rank each rookie in this class once.")
    state["boards"] = {**state["boards"], federation_id: list(wrestler_ids)}
    world_notes.save(db, world.id, KEY, state)


def view(db: Session, world: WorldDB, federation_id: str) -> Dict[str, Any]:
    """The class with its reports in your order, who picks when, and last year's picks."""
    state = _state(db, world.id)
    turns = order(db, world, int(state["year"])) if state["class"] else []
    mine = state["boards"].get(federation_id, [])
    place = {wid: i for i, wid in enumerate(mine)}
    return {
        "on": on(world), "rounds": ROUNDS, "salary": SALARY, "years": YEARS,
        "night": f"{state['year']}-{NIGHT}" if state["class"] else None,
        "class": sorted(state["class"], key=lambda r: place.get(r["id"], len(place))),
        "ranked": bool(mine), "in_it": federation_id in {f.id for f in turns},
        "order": [f.name for f in turns], "last": state["last"],
    }
