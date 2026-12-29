"""Plays seasons by the thousand.

:func:`run` takes a :class:`~game_service.eras.state.State` and yields a page
for every season, handover and era as it goes. The same state and the same
number of seasons always give the same history: each season's dice come from the
world's seed and the year, never from the run.

It looks after itself. After every new law it keeps the season before to hand,
and if the world breaks within :data:`laws.WATCH` seasons it goes back, bans
that law for a lifetime and plays on without it. Trouble no law caused is
mended from inside the world (new houses, new faces). If the same trouble keeps
coming back, the houses tear up every law and start from the first ones. If even
that doesn't hold, the run stops and says so, for a person to decide.
"""

from __future__ import annotations

import pickle
import random
from dataclasses import fields
from operator import attrgetter
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from game_service import name_pool
from game_service.eras import laws, legends, lives, season, shocks, succession, wishes
from game_service.eras.state import (
    CULTURES, STYLES, Era, House, Owner, Person, State, Title, copy_into, default_guidance, from_dict, to_dict,
)
from game_service.franchise.deciding import FACTORS, Option

GENERATION = 25
FEWEST, FULLEST = 4, 8
BROKE = -900.0
BAN = 80
GIVE_UP = 3  # the same trouble this many times within a generation stops the run
FULL_DETAIL = 25  # the last seasons of a run keep every option that was weighed

FIRST = ("Iron", "Harbor", "Golden", "Northern", "Empire", "Cardinal", "Granite", "Lakeside", "Red River", "Sterling", "Summit", "Crescent",
         "Union", "Thunder", "Capital", "Frontier", "Liberty", "Silver", "Black Oak", "Delta", "Prairie", "Beacon", "Copper", "Winter",
         "Orchard", "Tidewater", "Stonegate", "Highland", "Lantern", "Meridian")
LAST = ("Wrestling", "Championship Wrestling", "Wrestling Alliance", "Pro", "Grappling Club", "Wrestling Federation", "Athletic Club", "Ring Company")
REGIONS = ("East", "South", "Midwest", "West", "North", "Coast", "Plains", "Islands")


def house_name(state: State, rng: random.Random) -> str:
    taken = {h.name for h in state.houses} | {r["name"] for r in state.lost}
    for _ in range(40):
        name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        if name not in taken:
            return name
    return f"{rng.choice(REGIONS)} {rng.choice(FIRST)} {rng.choice(LAST)}"


def short_name(name: str) -> str:
    return "".join(w[0] for w in name.split())[:4].upper()


def add_house(state: State, rng: random.Random, name: str, owner: Owner, *, cash: float = 900.0, fans: float = 45.0, prestige: float = 22.0,
              style: Optional[str] = None, guidance: Optional[Dict[str, Any]] = None, player: bool = False) -> House:
    short = short_name(name)
    if any(h.short == short for h in state.houses):
        short = f"{short[:3]}{state.next_id % 10}"
    house = House(state.new_id(), name, short, rng.choice(REGIONS), state.year, cash, prestige, fans, style or rng.choice(STYLES), owner,
                  guidance or guidance_for(rng, owner.life), rng.choice(CULTURES), player=player)
    state.houses.append(house)
    state.titles.append(Title(state.new_id(), f"{short} World Championship", house.id, "open", 40.0, founded=state.year))
    return house


def guidance_for(rng: random.Random, life: Dict[str, Any]) -> Dict[str, Any]:
    out, values = default_guidance(), life.get("values") or {}
    out["priorities"] = {f: round(max(0.0, min(10.0, values.get(f, 5.0) + rng.gauss(0, 1.4))), 2) for f in FACTORS}
    out["boldness"] = round(max(0.5, min(9.5, rng.gauss(5, 2))), 2)
    return out


def new_owner(state: State, rng: random.Random, *, age: Optional[int] = None, name: Optional[str] = None) -> Owner:
    gender = "female" if rng.random() < 0.45 else "male"
    born = state.year - (age if age is not None else rng.randint(28, 46))
    life = lives.sketch(rng, name or name_pool.pick(gender, None, rng), gender, born, state.year, "outsider", [], "their first promoter")
    return Owner(state.new_id(), life["name"], gender, born, state.year, {k: v for k, v in life.items() if k not in ("name", "gender", "born")},
                 rng.randint(58, 84))


def new_world(seed: int, *, houses: int = 6, year: int = 1) -> State:
    """A world from nothing, for tests and for anyone who wants to start at year one."""
    rng = random.Random(f"{seed}:new")
    state = State(seed, year, year, Era("The First Age", year, laws.first_rules(), [], {s: round(rng.gauss(0, 0.06), 3) for s in STYLES}))
    for _ in range(houses):
        house = add_house(state, rng, house_name(state, rng), new_owner(state, rng), cash=rng.uniform(700, 1800), fans=rng.uniform(45, 130),
                          prestige=rng.uniform(25, 50))
        for _ in range(14):
            p = season.new_person(state, rng, year)
            p.born -= rng.randint(0, 14)
            p.house, p.until, p.debut = house.id, year + rng.randint(0, 3), p.born + 20
            p.skill = min(p.ceiling, p.skill * rng.uniform(1.0, 1.6))
            p.star = rng.uniform(12, 70)
            p.pay = season.ask(state, p, 0.45)
            state.people.append(p)
    return state


# -- houses that fall and rise -----------------------------------------------

def downfall(x: season.Season, pages: List[Dict[str, Any]]) -> None:
    s = x.s
    for h in list(s.houses):
        if h.fallen:
            if x.year - h.fallen >= 2:
                raise_again(x, h, pages)
            continue
        h.broke = h.broke + 1 if h.cash < BROKE else 0
        if h.broke < 3:
            continue
        for p in x.rosters[h.id]:
            p.house, p.pay = None, 0.0
            if p.loyalty > 75:
                p.grudge = None
        x.free.extend(x.rosters[h.id])
        x.rosters[h.id] = []
        s.totals["fallen"] = s.totals.get("fallen", 0) + 1
        x.say(f"{h.name} closes its doors after {x.year - h.founded + 1} seasons.", 4, [h.id])
        x.mark(h, "fell")
        if h.past:
            h.past[-1]["marks"] = x.marks[h.id]
        if h.player:
            # Someone's seat. It can lose everything, but there's always a way back.
            h.fallen, h.cash, h.broke, h.tv, h.brand2 = x.year, 0.0, 0, 0.0, None
            continue
        belts = [t for t in s.titles if t.house == h.id]
        s.lost.append({"name": h.name, "style": h.style, "fell": x.year, "founded": h.founded, "hall": h.hall,
                       "belt": max(belts, key=lambda t: t.prestige).name if belts else None})
        del s.lost[:-40]
        s.titles = [t for t in s.titles if t.house != h.id]
        s.houses.remove(h)
        for o in s.houses:
            o.relations.pop(h.id, None)
            o.truce.pop(h.id, None)
            o.fans += h.fans * 0.6 / max(1, len(s.houses))


def raise_again(x: season.Season, h: House, pages: List[Dict[str, Any]]) -> None:
    h.fallen, h.cash, h.fans, h.prestige = 0, 700.0, max(30.0, h.fans * 0.4), h.prestige * 0.6
    h.plan, h.school, h.production, h.medical = "steady", 0, "lean", 1
    x.s.totals["returns"] = x.s.totals.get("returns", 0) + 1
    x.say(f"{h.name} opens its doors again.", 4, [h.id])


def foundings(x: season.Season) -> None:
    s, rng = x.s, x.rng
    live = len(s.houses)
    for f in x.founders:
        if live >= FULLEST + 2:
            break
        life = f["life"]
        owner = Owner(s.new_id(), life["name"], life["gender"], life["born"], x.year,
                      {k: v for k, v in life.items() if k not in ("name", "gender", "born")}, rng.randint(60, 84))
        house = add_house(s, rng, house_name(s, rng), owner, cash=1000.0, fans=50.0)
        home = s.house(f["from"])
        if home is not None:
            home.relations[house.id] = house.relations[home.id] = -65.0
            unhappy = sorted((p for p in x.rosters.get(home.id, ())), key=lambda p: (p.mood, p.id))[:f["take"]]
            for p in unhappy:
                x.rosters[home.id].remove(p)
                p.house, p.until, p.mood = house.id, x.year + 2, 70.0
        x.say(f"{owner.name} founds {house.name}, across the road from {home.name if home else 'nobody'}.", 4, [house.id, f["from"]])
        live += 1
    openness = s.era.rules["openness"]
    if live < FEWEST or live < FULLEST and rng.random() < 0.05 * (0.3 + openness) * (FULLEST - live) / 3:
        old = rng.choice(s.lost) if s.lost and rng.random() < 0.35 else None
        star = max((p for p in x.free if x.year - p.born > 32), key=lambda p: p.peak, default=None)
        if star is not None and star.peak < 70:
            star = None
        owner = new_owner(s, rng, name=star.name if star else None)
        house = add_house(s, rng, old["name"] if old else house_name(s, rng), owner, cash=rng.uniform(900, 1700), fans=rng.uniform(40, 80),
                          style=old["style"] if old else None)
        if old:
            s.lost.remove(old)
            house.prestige += 12
            x.say(f"{owner.name} brings back the name {house.name}, gone since {old['fell']}.", 4, [house.id])
        else:
            x.say(f"{owner.name} founds {house.name}.", 3, [house.id])
        s.totals["founded"] = s.totals.get("founded", 0) + 1


def customs(x: season.Season, h: House) -> None:
    """Habits that become traditions, a second brand, a signature show, a co-op. Small doors that change big rooms."""
    rng = x.rng
    if len(h.customs) < 5 and rng.random() < 0.015 + x.rules["ritual"] * 0.02:
        habit = rng.choice(("The champion walks in last, always.", "No match is booked on the founder's birthday.", "Every rookie carries the bell.",
                            "Losers buy supper.", "The first hold of the year is a headlock.", "The oldest wrestler opens the season.",
                            "Nobody sits in the front row's empty chair.", "The belt spends the winter in the school."))
        if habit not in h.customs:
            h.customs.append(habit)
            x.say(f"A custom takes hold at {h.name}: \"{habit}\"", 2, [h.id])
    if h.event is None and h.fans > 110 and rng.random() < 0.12:
        picked = x.decide(h, "event", [Option("make", "Build one big show the year is about", {"prestige": 0.5, "growth": 0.4, "money": -0.25}, 0.25),
                                       Option("none", "Spread it over the year", {"tradition": 0.3, "money": 0.2})], weight=3)
        if picked.key == "make":
            h.event = f"{rng.choice(FIRST)} {rng.choice(('Night', 'Classic', 'Reckoning', 'Festival', 'Crown', 'Homecoming'))}"
            h.cash -= 200
            x.say(f"{h.name} stages the first {h.event}.", 3, [h.id])
    if h.brand2 is None and h.fans > 230 and h.cash > 1200 and rng.random() < 0.2 or h.brand2 and (h.cash < 0 or h.fans < 120):
        options = [Option("two", "Run two rosters", {"growth": 0.6, "youth": 0.3, "money": -0.35, "quality": -0.1}, 0.4,
                          blocked="there isn't the money" if h.cash < 0 else None),
                   Option("one", "Keep it to one", {"quality": 0.35, "tradition": 0.35, "money": 0.15})]
        two = x.decide(h, "brands", options, weight=3).key == "two"
        if two != bool(h.brand2):
            h.brand2 = f"{h.short} {rng.choice(('Rising', 'South', 'After Dark', 'Vanguard'))}" if two else None
            x.say(f"{h.name} {'opens a second roster, ' + h.brand2 if two else 'folds its second roster'}.", 3, [h.id])


# -- one season --------------------------------------------------------------

def play(state: State, detail: bool) -> Dict[str, Any]:
    """Play the state's next season. Changes the state, and returns the season's page."""
    x = season.Season(state, random.Random(f"{state.seed}:season:{state.year}"), detail)
    # The strongest has first call on some things and last on others, and it changes with the year.
    order = [h for h in state.houses if not h.fallen]
    x.rng.shuffle(order)
    page: Dict[str, Any] = {"kind": "season", "year": x.year, "era": state.era.name, "handovers": []}
    for h in order:
        season.plan_year(x, h, x.rosters[h.id])
        season.business(x, h)
        season.character(x, h)
        customs(x, h)
        season.renewals(x, h, x.rosters[h.id])
        season.rescue(x, h, x.rosters[h.id])
    x.free.sort(key=lambda p: (-p.star, p.id))
    shocks.strike(x, order)
    for h in order:
        season.signings(x, h, x.rosters[h.id])
        season.school(x, h, x.rosters[h.id])
    for h in order:
        season.rivals(x, h, x.rosters[h.id])
    belts: Dict[int, List[Title]] = {}
    for t in state.titles:
        belts.setdefault(t.house, []).append(t)
    for h in order:
        pair = season.creative(x, h, x.rosters[h.id], belts.get(h.id, []))
        season.wrestle(x, h, x.rosters[h.id], pair)
    season.count_up(x)
    page["standings"] = [{"id": h.id, "name": h.name, "fans": round(h.fans, 1), "prestige": round(h.prestige), "cash": round(h.cash),
                          "owner": h.owner.name, "style": h.style, "plan": h.plan, "rating": round(x.quality.get(h.id, 0.0), 2)}
                         for h in sorted(order, key=lambda h: (-h.fans, h.id))]
    for h in order:
        succession.audit(x, h)
        back = succession.end_regency(x, h)
        if back is not None:
            page["handovers"].append(back)
        succession.raise_heirs(x, h)
        why = succession.leaving(x, h) if h.regent is None else None
        if why is not None:
            page["handovers"].append(succession.hand_over(x, h, why))
    downfall(x, page["handovers"])
    foundings(x)
    laws.keep_books(x)
    laws.pressures(x)
    trouble = laws.due(state)
    if trouble is not None:
        change = laws.turning(x, trouble)
        if change is not None:
            page["change"] = change
            page["era_page"] = laws.new_era(x, change)
    season.grow_old(x)
    if x.year % GENERATION == 0:
        legends.drift(state, random.Random(f"{state.seed}:tales:{x.year}"))
    x.news.sort(key=lambda n: -n["weight"])
    page["news"] = x.news[:14]
    page["decisions"] = sorted(x.decisions, key=lambda d: -d["weight"])[:season.BUSY * 4]
    page["decided"] = x.count
    page["champions"] = [{"title": t.name, "house": t.house, "who": x.by_id[t.holder].name} for t in state.titles if t.holder in x.by_id]
    state.totals["seasons"] = state.totals.get("seasons", 0) + 1
    state.totals["decisions"] = state.totals.get("decisions", 0) + x.count
    state.year += 1
    return page


def mend(state: State, problem: str) -> str:
    """Trouble no law caused. The world mends itself, the way worlds do: new people turn up."""
    rng = random.Random(f"{state.seed}:mend:{state.year}")
    while len([h for h in state.houses if not h.fallen]) < 3:
        add_house(state, rng, house_name(state, rng), new_owner(state, rng), cash=1600.0, fans=80.0, prestige=35.0)
    for h in state.houses:
        h.cash = max(-2000.0, min(200000.0, h.cash if h.cash == h.cash else 0.0))
        h.fans = max(20.0, min(5000.0, h.fans if h.fans == h.fans else 40.0))
        h.prestige = max(0.0, min(100.0, h.prestige if h.prestige == h.prestige else 20.0))
    state.audience, state.wage = max(0.7, state.audience), max(0.05, min(4.0, state.wage))
    for _ in range(max(0, 12 * len(state.houses) - len(state.people))):
        state.people.append(season.new_person(state, rng, state.year))
    return f"{problem} New people came, and it started again."


class Stuck(Exception):
    """The run stopped because the same trouble kept coming back. Carries what a person would need to decide."""

    def __init__(self, year: int, problem: str, tries: int) -> None:
        super().__init__(problem)
        self.year, self.problem, self.tries = year, problem, tries


Held = Tuple[bytes, List[tuple], List[tuple], List[List[Dict[str, Any]]]]
_person_row, _title_row = (attrgetter(*(f.name for f in fields(cls))) for cls in (Person, Title))


def hold(state: State) -> Held:
    """The world as it stands, to go back to if this season's law breaks it.

    It never leaves this process, so pickling it is safe and quick. People and titles hold plain values only,
    which are quicker still to copy. What a house did in earlier seasons is never changed again, so those rows
    are kept as they are.
    """
    watch, people, titles, pasts = state.watch, state.people, state.titles, [house.past for house in state.houses]
    state.watch, state.people, state.titles = None, [], []
    try:
        for house in state.houses:
            house.past = []
        rest = pickle.dumps(state, pickle.HIGHEST_PROTOCOL)
    finally:
        state.watch, state.people, state.titles = watch, people, titles
        for house, past in zip(state.houses, pasts):
            house.past = past
    return rest, [_person_row(p) for p in people], [_title_row(t) for t in titles], [list(past) for past in pasts]


def let_go(held: Held) -> State:
    rest, people, titles, pasts = held
    state = pickle.loads(rest)
    state.people, state.titles = [Person(*row) for row in people], [Title(*row) for row in titles]
    for house, past in zip(state.houses, pasts):
        house.past = past
    return state


def run(state: State, seasons: int, *, detail_from: Optional[int] = None,
        stop: Optional[Callable[[State, Dict[str, Any]], Optional[str]]] = None) -> Iterator[Dict[str, Any]]:
    """Play ``seasons`` seasons, yielding pages. The caller's ``state`` is changed in place.

    A page's ``kind`` is season, era, undo (forget everything from ``year`` on), mended or stopped. Seasons from
    ``detail_from`` on (by default the last :data:`FULL_DETAIL`) keep every option that was weighed. ``stop`` is asked
    after each season and ends the run by saying why. Everything the engine needs to carry on is in the state, so a
    long run can be cut anywhere and gives the same history.
    """
    end = state.year + seasons
    detail_from = end - FULL_DETAIL if detail_from is None else detail_from
    while state.year < end:
        year = state.year
        # A copy is only needed in a season when a law could pass.
        held: Optional[Held] = None
        if state.pressure and max(state.pressure.values()) > laws.FULL - 8:
            held = hold(state)
        page = play(state, year >= detail_from)
        era = page.pop("era_page", None)
        if page.get("change"):
            state.watch = {"law": {k: page["change"][k] for k in ("key", "name")}, "year": year,
                           "before": to_dict(let_go(held)) if held else None}
        yield page
        if era is not None:
            yield {"kind": "era", "year": year, **era}
        problem = laws.health(state)
        watch = state.watch
        if problem is None:
            if watch is not None and year - watch["year"] >= laws.WATCH:
                state.watch = None
            why = stop(state, page) if stop is not None else None
            if why:
                yield {"kind": "stopped", "year": year, "why": why}
                return
        elif watch is not None and watch["before"] is not None:
            again = from_dict(watch["before"])
            again.banned[watch["law"]["key"]] = watch["year"] + BAN
            again.totals["undone"] = again.totals.get("undone", 0) + 1
            wishes.undone(again, watch, problem)
            copy_into(state, again)
            yield {"kind": "undo", "year": watch["year"], "law": watch["law"]["name"], "why": problem}
        else:
            state.mended = [m for m in state.mended if m[0] > year - GENERATION] + [[year, problem]]
            if sum(1 for m in state.mended if m[1] == problem) >= GIVE_UP:
                if state.refounded is not None and year - state.refounded < 4 * GENERATION:
                    wishes.stuck(state, year, problem)
                    raise Stuck(year, problem, GIVE_UP)
                state.refounded, state.mended = year, []
                yield {"kind": "era", "year": year, **laws.refounding(state, year)}
            yield {"kind": "mended", "year": year, "what": mend(state, problem)}
