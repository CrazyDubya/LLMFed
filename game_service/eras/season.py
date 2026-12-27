"""One season for every house: what each decides, what happens in the ring, and what it does to the years after.

Every choice goes through ``franchise.deciding.decide`` with the house's own
guidance, the same as in the day-by-day game. What a house decides changes its
money, people, crowd, rivals and reputation, and those are what it decides from
the next year.
"""

from __future__ import annotations

import math
import random
from typing import Any, Dict, List, Optional, Sequence

from game_service import name_pool
from game_service.eras.state import CULTURES, STYLES, House, Person, State, Title
from game_service.eras.succession import bound
from game_service.franchise.deciding import Option, decide, pick, scaled
from game_service.franchise.plans import PLANS

SPEND = 12.0  # what a fan is worth in a season, at standard prices
FIXED = 130.0  # keeping the doors open, before the size of the place
ROOM = 1.3  # and what each fan costs to seat
SCHOOL_COST = 160.0
PRODUCTION = {"lean": (90.0, -0.18), "standard": (240.0, 0.0), "lavish": (520.0, 0.2)}
TICKETS = {"cheap": (0.8, 0.09), "standard": (1.0, 0.0), "premium": (1.22, -0.09)}
CULTURE = {"balanced": (0.0, 0.0), "strict": (0.08, -3.0), "family": (-0.04, 5.0), "cutthroat": (0.12, -7.0)}
BIG_MATCHES = 10
BUSY = 40  # decisions a season worth writing down in full


class Season:
    """The season being played. Collects what happened for the page that's kept."""

    def __init__(self, state: State, rng: random.Random, detail: bool) -> None:
        self.s, self.rng, self.detail = state, rng, detail
        self.year, self.rules = state.year, state.era.rules
        self.decisions: List[Dict[str, Any]] = []
        self.news: List[Dict[str, Any]] = []
        self.count = 0
        self.rosters: Dict[int, List[Person]] = {h.id: [] for h in state.houses}
        self.by_id: Dict[int, Person] = {}
        self.free: List[Person] = []
        for p in state.people:
            self.by_id[p.id] = p
            (self.rosters[p.house] if p.house in self.rosters else self.free).append(p)
        self.quality: Dict[int, float] = {}
        self.founders: List[Dict[str, Any]] = []  # people walking out to start a house of their own
        self.marks: Dict[int, List[Dict[str, Any]]] = {h.id: [] for h in state.houses}
        self.cares: Dict[int, tuple] = {}  # house id -> its priorities, and what each factor counts for
        self.boom = 0.14 * math.sin(self.year / 7.3) + 0.06 * math.sin(self.year / 31.0)

    def decide(self, h: House, kind: str, options: Sequence[Option], weight: int = 1, matters: bool = False) -> Optional[Option]:
        g, self.count = h.guidance, self.count + 1
        weights, lean = g["priorities"], PLANS[h.plan]["lean"]
        if not self.detail and not matters:
            known = self.cares.get(h.id)
            if known is None or known[0] is not weights:
                known = self.cares[h.id] = (weights, scaled(weights))
            return pick(options, known[1], g["boldness"], self.rng, lean)
        made = decide(kind, options, weights, g["boldness"], self.rng, lean)
        if made.chosen is not None and (matters or len(options) > 1):
            self.decisions.append({
                "house": h.id, "kind": kind, "pick": made.chosen.label, "why": made.reason, "weight": weight,
                "options": made.considered(5) if self.detail else []})
        return made.chosen

    def say(self, text: str, weight: int = 1, houses: Sequence[int] = ()) -> None:
        self.news.append({"text": text, "weight": weight, "houses": list(houses)})

    def mark(self, h: House, kind: str, **facts: Any) -> None:
        """Something a child of this house would remember."""
        self.marks[h.id].append({"kind": kind, **facts})


def draw(p: Person, contest: float) -> float:
    """What a wrestler is worth on a card: their work, and how much this era cares about it, and their name."""
    return p.star * 0.5 + p.skill * (0.2 + 0.3 * contest) + p.mic * (0.3 - 0.3 * contest)


def new_person(s: State, rng: random.Random, year: int, *, house: Optional[House] = None, parent: Optional[Person] = None) -> Person:
    gender = "female" if rng.random() < 0.42 else "male"
    age = rng.randint(18, 23)
    ceiling = rng.gauss(60, 12) + (2.0 * house.school if house is not None else 0) + (4 if parent is not None else 0)
    if parent is not None:
        ceiling = ceiling * 0.7 + parent.ceiling * 0.3
    ceiling = max(30.0, min(99.0, ceiling))
    name = name_pool.pick(gender, None, rng)
    if parent is not None:
        name = f"{name.split()[0]} {parent.name.split()[-1]}"
    star = rng.uniform(4, 14) + (min(18.0, parent.peak * 0.18) if parent is not None else 0)
    return Person(
        id=s.new_id(), name=name, gender=gender, born=year - age, skill=ceiling * rng.uniform(0.42, 0.58), ceiling=ceiling,
        mic=max(8.0, min(99.0, rng.gauss(48, 16))), star=star, peak=star, loyalty=max(5.0, min(95.0, rng.gauss(50, 18))),
        ego=max(5.0, min(95.0, rng.gauss(50, 18))), turn=rng.choice(("face", "heel")), debut=year,
        school=house.id if house is not None else None, house=house.id if house is not None else None,
        until=year + 3 if house is not None else 0, pay=4.0 if house is not None else 0.0,
        family=(parent.family or parent.id) if parent is not None else None, parent=parent.name if parent is not None else None)


def ask(s: State, p: Person, contest: float) -> float:
    worth = draw(p, contest)
    return s.wage * worth * worth / 22.0


# -- the office --------------------------------------------------------------

_PLAN_AS_IS = {key: Option(key, plan["label"], plan["gives"], plan["risk"]) for key, plan in PLANS.items()}


def plan_year(x: Season, h: House, roster: List[Person]) -> None:
    broke, options = h.cash < 0, []
    for key, plan in PLANS.items():
        if not broke and key != h.plan:
            options.append(_PLAN_AS_IS[key])
            continue
        gives = dict(plan["gives"])
        if broke:
            gives["money"] = gives.get("money", 0) * (2.0 if gives.get("money", 0) < 0 else 1.8)
        if key == h.plan:
            # Staying the course is easy when it worked and hard when it didn't.
            gives["tradition"] = gives.get("tradition", 0) + 0.25 + h.plan_worked
        options.append(Option(key, plan["label"], gives, plan["risk"]))
    picked = x.decide(h, "season_plan", options, weight=3)
    h.plan = picked.key


_TICKETS = [Option(k, f"{k.capitalize()} tickets", {"money": (f - 1) * 1.6, "growth": g * 4, "loyalty": g * 2},
                   0.1 if k == "premium" else 0.0) for k, (f, g) in TICKETS.items()]
_TV = [
    Option("take", "Take the network's offer", {"money": 0.45, "growth": 0.35}),
    Option("hold", "Hold out for more", {"money": 0.72, "growth": 0.35, "prestige": 0.1}, 0.5),
    Option("none", "Stay off the air", {"tradition": 0.5, "loyalty": 0.15}),
]


def business(x: Season, h: House) -> None:
    means = max(600.0, h.cash + h.fans * SPEND)
    h.tickets = x.decide(h, "tickets", _TICKETS).key
    options = [Option(k, f"{k.capitalize()} shows", {"money": -c / means * 1.4, "quality": q * 2.2, "prestige": q},
                      blocked="there isn't the money" if c > 300 and h.cash < 0 else None) for k, (c, q) in PRODUCTION.items()]
    h.production = x.decide(h, "production", options).key
    danger = x.rules["danger"]
    h.medical = int(x.decide(h, "medical", [
        Option(str(n), ("No doctors", "A doctor", "A medical team")[n], {"loyalty": 0.22 * n * (0.5 + danger), "quality": 0.08 * n,
                                                                       "money": -60.0 * n * n / means}) for n in range(3)]).key)
    if x.rules["screens"] > 0.08 and h.tv_until < x.year:
        value = (120 + h.fans * 2.1 + h.prestige * 3) * x.rules["screens"] * 2 * (1 + x.boom)
        take = x.decide(h, "tv", _TV, weight=2)
        won = take.key == "take" or take.key == "hold" and x.rng.random() < 0.3 + h.prestige / 200
        h.tv, h.tv_until = (value * (1.3 if take.key == "hold" else 1.0), x.year + 3) if won else (0.0, x.year)
    elif h.tv_until < x.year:
        h.tv = 0.0


def character(x: Season, h: House) -> None:
    """Style and culture: what sort of house this is. Slow to change, and it shapes everyone in it."""
    taste, rng = x.s.era.taste, x.rng
    options = [Option("stay", f"Stay a house of {h.style}", {"tradition": 0.5, "growth": taste.get(h.style, 0.0), "loyalty": 0.1})]
    held = bound(h, "style")
    if x.year % 3 == h.id % 3 or h.fans < 40:
        for style in rng.sample(STYLES, 2):
            if style != h.style:
                options.append(Option(style, f"Become a house of {style}", {"growth": 0.15 + taste.get(style, 0.0), "tradition": -0.35 - 0.6 * held,
                                                                            "prestige": -0.5 * held, "quality": 0.1}, 0.4))
    if len(options) > 1:
        picked = x.decide(h, "style", options, weight=3)
        if picked.key != "stay":
            x.say(f"{h.name} becomes a house of {picked.key}.", 3, [h.id])
            h.style, h.fans = picked.key, h.fans * 0.94
            h.customs = h.customs[:3]
    if (x.year + h.id) % 4 == 0:
        gives = {"balanced": {"tradition": 0.15}, "strict": {"quality": 0.35, "loyalty": -0.25},
                 "family": {"loyalty": 0.6, "quality": -0.15}, "cutthroat": {"quality": 0.45, "loyalty": -0.55, "money": 0.15}}
        options = [Option(c, f"Run the locker room {c}", {**gives[c], "tradition": 0.35 if c == h.culture else 0.0},
                          0.3 if c == "cutthroat" else 0.0) for c in CULTURES]
        h.culture = x.decide(h, "culture", options, weight=2).key


# -- the roster --------------------------------------------------------------

def _gives(p: Person, year: int, contest: float) -> Dict[str, float]:
    age = year - p.born
    return {"stars": p.star / 100, "quality": (p.skill * (0.5 + contest / 2) + p.mic * (0.5 - contest / 2)) / 100,
            "youth": max(-0.6, min(0.6, (29 - age) / 14)), "prestige": p.star / 260}


def renewals(x: Season, h: House, roster: List[Person]) -> None:
    contest, room = x.rules["contest"], int(x.rules["roster"])
    due = sorted((p for p in roster if p.until <= x.year), key=lambda p: -draw(p, contest))
    means = max(500.0, h.cash + h.fans * SPEND * 0.8)
    for p in due:
        want = ask(x.s, p, contest) * (0.92 if p.loyalty > 65 or h.culture == "family" else 1.0) * (1.1 if p.mood < 35 else 1.0)
        gives = _gives(p, x.year, contest)
        gives["loyalty"], gives["money"] = 0.25, -want / means * 3
        home = (0.3 if p.school == h.id else 0.0) + (0.8 if bound(h, "person", p.id) else 0.0)
        picked = x.decide(h, "renewal", [
            Option("long", f"Keep {p.name} for four years", {**gives, "tradition": home}, 0.22 if x.year - p.born > 34 else 0.08,
                   blocked="contracts are banned" if x.rules["contracts"] < 0.15 else None),
            Option("short", f"Keep {p.name} for one", {"stars": gives["stars"] * 0.8, "quality": gives["quality"] * 0.8, "youth": gives["youth"] * 0.8,
                                                         "prestige": gives["prestige"] * 0.8, "loyalty": gives["loyalty"] * 0.8,
                                                         "money": gives["money"] * 0.75}, 0.03),
            Option("go", f"Let {p.name} go", {"money": want / means * 2.2, "loyalty": -0.22, "stars": 0.28, "quality": 0.3},
                   blocked="there'd be nobody left" if len(roster) <= 6 else None),
        ], weight=2 if p.star > 70 else 1)
        # They have a say. The unhappy, the proud and the badly paid look elsewhere.
        stays = picked.key != "go" and x.rng.random() < 0.55 + p.mood / 220 + p.loyalty / 500 - (0.18 if want > means * 0.3 else 0)
        if stays:
            p.pay, p.until = want, x.year + (4 if picked.key == "long" else 1)
            continue
        if picked.key != "go" and p.star > 60:
            x.say(f"{p.name} walks out on {h.name}.", 2, [h.id])
            x.mark(h, "lost_star", who=p.name)
            if p.mood < 40:
                p.grudge = h.id
        elif picked.key == "go" and p.school == h.id and p.ego > 60:
            p.grudge = h.id
        p.house, p.pay = None, 0.0
        roster.remove(p)
        x.free.append(p)
    # Somebody has to be told, when there are more names than places.
    while len(roster) > room + 6:
        worst = min(roster, key=lambda p: draw(p, contest) + (15 if p.school == h.id else 0))
        roster.remove(worst)
        worst.house, worst.pay = None, 0.0
        x.free.append(worst)


def rescue(x: Season, h: House, roster: List[Person]) -> None:
    """In debt. Every way out costs something else."""
    if h.cash > -200 or len(roster) < 7:
        return
    star = max(roster, key=lambda p: (p.pay, p.id))
    wages = sum(p.pay for p in roster)
    buyer = max((o for o in x.s.houses if o.id != h.id and not o.fallen and o.cash > star.pay * 1.5 and o.id != star.grudge),
                key=lambda o: (o.cash, o.id), default=None)
    picked = x.decide(h, "rescue", [
        Option("sell", f"Sell {star.name}'s contract", {"money": 0.6, "stars": -star.star / 130, "loyalty": -0.15},
               blocked=None if buyer is not None else "nobody can afford it"),
        Option("cuts", "Ask everyone to take less", {"money": 0.45, "loyalty": -0.55, "tradition": 0.2}, 0.15),
        Option("small", "Let the bottom of the roster go", {"money": 0.4, "youth": -0.45, "quality": 0.05, "loyalty": -0.2},
               blocked=None if len(roster) > 9 else "there's nobody to spare"),
        Option("owe", "Borrow and keep going", {"money": -0.4, "stars": 0.25, "growth": 0.2, "tradition": 0.1}, 0.6),
    ], weight=3).key
    if picked == "sell":
        roster.remove(star)
        x.rosters[buyer.id].append(star)
        fee = min(buyer.cash * 0.5, star.pay * 1.2 + 80)
        h.cash, buyer.cash, star.house, star.until = h.cash + fee, buyer.cash - fee, buyer.id, x.year + 2
        x.mark(h, "lost_star", who=star.name)
        x.say(f"{h.name} sells {star.name} to {buyer.name} to pay its debts.", 3, [h.id, buyer.id])
    elif picked == "cuts":
        for p in roster:
            p.pay *= 0.75
            p.mood -= 7 + (0 if p.loyalty > 60 else 7)
        x.say(f"Everyone at {h.name} takes a quarter less.", 2, [h.id])
    elif picked == "small":
        for p in sorted(roster, key=lambda p: (draw(p, 0.5), p.id))[:len(roster) // 4]:
            roster.remove(p)
            p.house, p.pay = None, 0.0
            x.free.append(p)
    else:
        h.cash -= wages * 0.04


def signings(x: Season, h: House, roster: List[Person]) -> None:
    contest, room = x.rules["contest"], int(x.rules["roster"])
    means = max(500.0, h.cash + h.fans * SPEND * 0.8)
    for _ in range(4):
        short = len(roster) < room * 0.6
        if len(roster) >= room or not x.free:
            return
        women = sum(p.gender == "female" for p in roster)
        options = []
        look = x.free[:5] + x.rng.sample(x.free, min(3, len(x.free)))
        for p in dict.fromkeys(p.id for p in look):
            p = x.by_id[p]
            want = ask(x.s, p, contest)
            gives = _gives(p, x.year, contest)
            gives["money"] = -want / means * 3
            if p.gender == "female" and women < 4 or p.gender != "female" and len(roster) - women < 4:
                gives["quality"] += 0.3
            options.append(Option(str(p.id), f"Sign {p.name}", gives, 0.12 + p.wear / 400,
                                  blocked=f"{p.name} won't work for {h.name}" if p.grudge == h.id else
                                  "there isn't the money" if h.cash < 0 and want > means * 0.12 and not short else None))
        options.append(Option("none", "Sign nobody", {"money": 0.2, "tradition": 0.35, "stars": 0.3, "quality": 0.3},
                              blocked="the roster is too thin" if short and any(not o.blocked for o in options) else None))
        picked = x.decide(h, "signing", options)
        if picked is None or picked.key == "none":
            return
        p = x.by_id[int(picked.key)]
        x.free.remove(p)
        p.house, p.pay, p.until, p.mood = h.id, ask(x.s, p, contest), x.year + 2, 62.0
        roster.append(p)
        if p.star > 78:
            x.say(f"{h.name} signs {p.name}.", 2, [h.id])


def school(x: Season, h: House, roster: List[Person]) -> None:
    weight, means = x.rules["schooling"], max(500.0, h.cash + h.fans * SPEND * 0.5)
    cost = SCHOOL_COST * (h.school + 1)
    picked = x.decide(h, "school", [
        Option("grow", "Build up the school", {"youth": 0.55 + weight * 0.4, "tradition": 0.1, "money": -cost / means * 1.6}, 0.1,
               blocked="there isn't the money" if h.cash < cost else "it's as big as it gets" if h.school >= 3 else None),
        Option("hold", "Leave the school as it is", {"money": 0.12, "tradition": 0.25, "youth": 0.1 * h.school}),
        Option("cut", "Cut the school back", {"money": SCHOOL_COST / means * 2.2, "youth": -0.5, "prestige": -0.8 * (h.school == 1 and bound(h, "school"))},
               blocked=None if h.school else "there isn't one"),
    ])
    h.school += {"grow": 1, "cut": -1}.get(picked.key, 0)
    if picked.key == "grow" and h.school == 1:
        x.mark(h, "school")
    for _ in range(h.school):
        if x.rng.random() < 0.4 * (0.6 + weight) and len(roster) < x.rules["roster"] + 4:
            veterans = [p for p in roster if p.star > 60 and x.year - p.born > 36]
            parent = x.rng.choice(veterans) if veterans and x.rng.random() < 0.25 else None
            rookie = new_person(x.s, x.rng, x.year, house=h, parent=parent)
            x.s.people.append(rookie)
            x.by_id[rookie.id] = rookie
            roster.append(rookie)


# -- in the ring -------------------------------------------------------------

def creative(x: Season, h: House, roster: List[Person], titles: List[Title]) -> Optional[tuple]:
    """Champions, pushes, turns and the feud of the year. Returns the feud's two, if there is one."""
    contest, ritual = x.rules["contest"], x.rules["ritual"]
    fit = [p for p in roster if not p.out]
    fit.sort(key=lambda p: -draw(p, contest))
    for i, p in enumerate(fit):
        p.push = 0 if i < 3 else 1 if i < 9 else 2
    young = [p for p in fit[3:] if x.year - p.born < 29 and p.ceiling > 62][:4]
    if young:
        options = [Option(str(p.id), f"Get behind {p.name}", {"youth": 0.55, "stars": p.ceiling / 220, "quality": p.skill / 300,
                                                              "loyalty": -0.12 * p.ego / 50}, 0.25) for p in young]
        options.append(Option("none", "Keep to the names people know", {"stars": 0.45, "tradition": 0.35, "money": 0.1}))
        picked = x.decide(h, "push", options, weight=2)
        if picked.key != "none":
            chosen = x.by_id[int(picked.key)]
            chosen.push, chosen.star = 0, min(100.0, chosen.star + 5)
    for t in titles:
        pool = [p for p in fit if t.division != "women" or p.gender == "female"]
        pool = [p for p in pool if t.division != "men" or p.gender != "female"][:5]
        holder = x.by_id.get(t.holder) if t.holder is not None else None
        if holder is not None and (holder.house != h.id or holder.out):
            x.say(f"The {t.name} is vacant.", 1, [h.id])
            t.holder, holder = None, None
        if not pool:
            t.idle += 1
            continue
        options = []
        for p in pool:
            gives = _gives(p, x.year, contest)
            if p is holder:
                reign = x.year - t.since
                gives["tradition"] = 0.45 + ritual * 0.7 + min(0.3, reign * 0.05)
                gives["quality"] -= 0.05 * max(0, reign - 3) * (1.2 - ritual)
            else:
                gives["growth"] = 0.15
            options.append(Option(str(p.id), f"{p.name} {'stays' if p is holder else 'becomes'} champion", gives,
                                  0.0 if p is holder else 0.12))
        if t.idle > 3 or len(titles) > 3:
            options.append(Option("retire", f"Retire the {t.name}", {"tradition": -0.7, "money": 0.1, "quality": 0.55, "prestige": 0.2 - 0.9 * bound(h, "title", t.id)}, 0.1))
        picked = x.decide(h, "champion", options, weight=2)
        if picked.key == "retire":
            x.say(f"{h.name} retires the {t.name} after {t.lineage} champions.", 3, [h.id])
            x.s.titles.remove(t)
            continue
        champion = x.by_id[int(picked.key)]
        t.idle = 0
        if champion is holder:
            champion.defenses += 4
        else:
            if holder is not None:
                holder.mood -= 6 + holder.ego / 12
            t.holder, t.since, t.lineage = champion.id, x.year, t.lineage + 1
            champion.reigns += 1
            champion.star = min(100.0, champion.star + 4 + t.prestige / 25)
            x.mark(h, "crowned", who=champion.name, title=t.name)
            x.say(f"{champion.name} wins the {t.name}.", 2 if t.prestige > 55 else 1, [h.id])
        t.prestige += (champion.star * 0.6 + h.prestige * 0.4 - t.prestige) * 0.12
    if len(titles) < 3 and len(roster) > 12 and x.rng.random() < 0.05:
        picked = x.decide(h, "new_title", [
            Option("make", "Make a new title", {"growth": 0.4, "stars": 0.2, "tradition": -0.2}, 0.2),
            Option("none", "Leave the titles alone", {"tradition": 0.4, "prestige": 0.15})], weight=3)
        if picked.key == "make":
            word = x.rng.choice(("Television", "Heritage", "Iron", "Open", "Rising", "Tag", "Coast", "Midnight"))
            division = x.rng.choice(("open", "women", "men"))
            x.s.titles.append(Title(x.s.new_id(), f"{h.short} {word} Championship", h.id, division, 25.0, founded=x.year))
            x.say(f"{h.name} makes the {h.short} {word} Championship.", 2, [h.id])
    return feud(x, h, fit)


def feud(x: Season, h: House, fit: List[Person]) -> Optional[tuple]:
    top = fit[:7]
    pairs = []
    draws = [draw(p, 0.5) for p in top]
    for i, a in enumerate(top):
        for j, b in enumerate(top[i + 1:], i + 1):
            if (a.gender == "female") != (b.gender == "female"):
                continue
            heat = 0.25 * (a.turn != b.turn) + (0.2 if a.family is not None and a.family == b.family else 0) \
                + (0.15 if a.school == b.school and a.school is not None else 0)
            pairs.append((draws[i] + draws[j] + heat * 80, a, b, heat))
    if not pairs:
        return None
    pairs.sort(key=lambda t: -t[0])
    options = [Option(f"{a.id}:{b.id}", f"{a.name} against {b.name}",
                      {"stars": (a.star + b.star) / 220, "quality": (a.skill + b.skill) / 240 + heat,
                       "youth": (58 - (2 * x.year - a.born - b.born)) / 40}, 0.05) for _t, a, b, heat in pairs[:5]]
    picked = x.decide(h, "feud", options, weight=2)
    a, b = (x.by_id[int(i)] for i in picked.key.split(":"))
    if a.turn == b.turn:
        turn = x.decide(h, "turn", [
            Option("a", f"Turn {a.name}", {"stars": 0.3, "quality": 0.2, "loyalty": -a.ego / 300}, 0.2),
            Option("b", f"Turn {b.name}", {"stars": 0.3, "quality": 0.2, "loyalty": -b.ego / 300}, 0.2),
            Option("none", "Let it be a matter of respect", {"tradition": 0.35, "quality": 0.25, "loyalty": 0.1})])
        if turn.key != "none":
            who = a if turn.key == "a" else b
            who.turn = "heel" if who.turn == "face" else "face"
    return a, b


def wrestle(x: Season, h: House, roster: List[Person], pair: Optional[tuple]) -> None:
    """The year's big matches, and what they do to the people in them."""
    rules, rng = x.rules, x.rng
    contest, danger = rules["contest"], rules["danger"]
    fit = [p for p in roster if not p.out]
    if len(fit) < 2:
        x.quality[h.id] = 0.5
        return
    edge, mood = CULTURE[h.culture]
    lift = PRODUCTION[h.production][1] + edge + (0.12 if h.style == "danger" else 0) * danger
    cards = [pair] * 3 if pair is not None else []
    featured = [p for p in fit if p.push < 2]
    pool = featured if len(featured) > 3 else fit
    women, others = [p for p in pool if p.gender == "female"], [p for p in pool if p.gender != "female"]
    total, best, best_say = 0.0, -1.0, ""
    for i in range(BIG_MATCHES):
        if i < len(cards):
            a, b = cards[i]
        else:
            a = rng.choice(pool)
            b = rng.choice([p for p in (women if a.gender == "female" else others) if p is not a] or [p for p in pool if p is not a])
        work = (a.skill + b.skill) / 200 * (0.45 + contest * 0.55) + (a.mic + b.mic) / 200 * (0.55 - contest * 0.55)
        score = 0.7 + work * 3.6 + lift + (0.35 if i < len(cards) else 0) + rng.gauss(0, 0.35) - (a.wear + b.wear) / 420
        score = max(0.2, min(5.0, score))
        total += score
        odds = 0.5 + (a.star - b.star) / 260 * (1 - contest) + (a.skill - b.skill) / 200 * contest + (b.push - a.push) * 0.08
        won, lost = (a, b) if rng.random() < odds else (b, a)
        won.wins += 1
        lost.losses += 1
        won.star = min(100.0, won.star + (score - 2.2) * 0.9 + 0.5)
        lost.star = max(1.0, lost.star + (score - 2.9) * 0.7)
        if score > best:
            best, best_say = score, f"{won.name} beat {lost.name}"
        hurt = 0.012 + danger * 0.045 + (a.wear + b.wear) / 9000 - h.medical * 0.008
        if rng.random() < hurt:
            who = a if rng.random() < 0.5 else b
            who.out, who.wear, who.star = 1, who.wear + 14, max(1.0, who.star - 5)
            x.mark(h, "hurt", who=who.name)
            if who.star > 70:
                x.say(f"{who.name} is badly hurt.", 2, [h.id])
    x.quality[h.id] = total / BIG_MATCHES
    record = x.s.records.get("match")
    if record is None or best > record["rating"]:
        x.s.records["match"] = {"rating": round(best, 2), "what": best_say, "house": h.name, "year": x.year}
    for p in roster:
        p.mood += (58 + mood + (6 if p.push == 0 else -4 if p.push == 2 and p.ego > 60 else 0) + h.medical * 2
                   + (5 if h.union else 0) - p.mood) * 0.35


# -- between houses ----------------------------------------------------------

def rivals(x: Season, h: House, roster: List[Person]) -> None:
    """What to do about the house that matters most to this one, this year."""
    others = [o for o in x.s.houses if o.id != h.id and not o.fallen]
    if not others:
        return
    for key in h.relations:
        h.relations[key] = round(h.relations[key] * 0.95, 2)  # love and hate both fade when nobody feeds them
    o = max(others, key=lambda o: abs(h.relations.get(o.id, 0.0)) + o.fans / 25 + x.rng.random() * 14)
    feeling = h.relations.get(o.id, 0.0)
    held = h.truce.get(o.id, 0) >= x.year
    prize = max((p for p in x.rosters[o.id] if p.mood < 48 and p.loyalty < 60), key=lambda p: p.star, default=None)
    want = ask(x.s, prize, x.rules["contest"]) * 1.25 if prize is not None else 0.0
    bitter = max(0.0, -feeling) / 100
    options = [
        Option("leave", f"Leave {o.name} be", {"tradition": 0.2, "loyalty": 0.2, "money": 0.12}),
        Option("truce", f"Make peace with {o.name}", {"money": 0.25, "loyalty": 0.2, "growth": -0.1, "prestige": -0.4 * bitter - 0.7 * bound(h, "enemy", o.id)}, 0.05,
               blocked="there's a truce already" if held else None),
        Option("show", f"Run a show together with {o.name}", {"growth": 0.4, "stars": 0.25, "money": 0.2, "tradition": -0.1 - bitter * 0.5}, 0.2,
               blocked="there's too much bad blood" if feeling < -45 else None),
        Option("war", f"Go to war with {o.name}", {"stars": 0.25, "growth": 0.3, "prestige": 0.2 + bitter * 0.5, "money": -0.3, "loyalty": -0.1}, 0.55,
               blocked="there's a truce" if held else None),
    ]
    if prize is not None:
        options.append(Option("raid", f"Take {prize.name} from {o.name}", {"stars": prize.star / 95, "quality": prize.skill / 220,
                                                                           "money": -want / max(400.0, h.cash + h.fans * 6) * 2, "loyalty": -0.15},
                              0.35, blocked="there's a truce" if held else "there isn't the money" if h.cash < want * 2 else None))
    picked = x.decide(h, "rival", options, weight=3 if feeling < -40 else 2).key

    def feel(by: float) -> None:
        for one, two in ((h, o), (o, h)):
            one.relations[two.id] = max(-100.0, min(100.0, one.relations.get(two.id, 0.0) + by))

    if picked == "truce":
        h.truce[o.id] = o.truce[h.id] = x.year + 4
        feel(16)
        x.say(f"{h.name} and {o.name} agree a truce.", 2, [h.id, o.id])
    elif picked == "show":
        feel(9)
        h.fans, o.fans = h.fans * 1.02, o.fans * 1.02
        h.cash, o.cash = h.cash + 60, o.cash + 60
    elif picked == "war":
        feel(-22)
        ahead = x.rng.random() < 0.5 + (h.prestige - o.prestige) / 200
        won, lost = (h, o) if ahead else (o, h)
        won.fans, lost.fans, won.prestige = won.fans * 1.05, lost.fans * 0.94, min(100.0, won.prestige + 2)
        h.cash -= 120
        for one, two in ((h, o), (o, h)):
            x.mark(one, "feud", rival=two.name)
        x.say(f"{h.name} goes to war with {o.name}. {won.name} comes out ahead.", 3, [h.id, o.id])
    elif picked == "raid":
        feel(-28)
        x.rosters[o.id].remove(prize)
        roster.append(prize)
        prize.house, prize.pay, prize.until, prize.mood = h.id, want, x.year + 3, 66.0
        h.cash -= want
        o.cash += want * 0.5
        x.mark(o, "lost_star", who=prize.name)
        x.say(f"{h.name} takes {prize.name} from {o.name}.", 3, [h.id, o.id])


# -- the year's end ----------------------------------------------------------

def count_up(x: Season) -> None:
    """Crowds and money, all at once, because houses share one audience."""
    s, rules = x.s, x.rules
    live = [h for h in s.houses if not h.fallen]
    pull = {}
    for h in live:
        roster = x.rosters[h.id]
        names = sorted((p.star for p in roster if not p.out), reverse=True)[:6]
        stars = sum(names) / 6
        pull[h.id] = max(0.05, (x.quality.get(h.id, 1.0) ** 1.6 * 4 + stars * 0.32 + h.prestige * 0.22)
                         * (1 + s.era.taste.get(h.style, 0.0) + TICKETS[h.tickets][1]) * (1.04 if h.event else 1.0))
    everyone = 1000.0 * s.audience * rules["reach"] * (1 + x.boom)
    away = 60.0  # what else people could do with an evening
    whole = sum(pull.values()) + away
    paid = 0.0
    for h in live:
        roster, before, had = x.rosters[h.id], h.cash, h.fans
        h.fans += (everyone * pull[h.id] / whole - h.fans) * 0.32
        h.prestige += (x.quality.get(h.id, 1.0) * 14 + h.fans / 12 - h.prestige) * 0.1
        h.prestige = max(0.0, min(100.0, h.prestige))
        wages = sum(p.pay for p in roster)
        paid += wages
        income = h.fans * SPEND * TICKETS[h.tickets][0] * (1.15 if h.brand2 else 1.0) + h.tv
        size = 0.35 + h.fans / 300
        h.cash += income - wages - FIXED - ROOM * h.fans - PRODUCTION[h.production][0] * size - (60 * h.medical ** 2 + SCHOOL_COST * h.school) * 0.6 * size
        if h.brand2:
            h.cash -= 260
        ceiling = income * 1.5
        if h.cash > ceiling:
            h.cash -= (h.cash - ceiling) * 0.4  # the family, the taxman and a new roof
        better = (h.fans - had) / max(20.0, had) * 2 + (h.cash - before) / 4000
        h.plan_worked = max(-0.35, min(0.35, better))
        if h.cash < -300 and before >= -300:
            x.mark(h, "debt")
            x.say(f"{h.name} is in serious debt.", 2, [h.id])
        if h.fans > had * 1.15 and h.fans > 120:
            x.mark(h, "boom")
        elif h.fans < had * 0.86:
            x.mark(h, "slump")
        h.past.append({"year": x.year, "cash": round(h.cash), "fans": round(h.fans, 1), "prestige": round(h.prestige), "plan": h.plan,
                       "marks": x.marks[h.id]})
        del h.past[:-60]
    # Wages follow what houses can pay, so neither side can run away with it for long.
    takings = sum(h.fans * SPEND + h.tv for h in live) or 1.0
    # When most houses are in debt nobody can ask for much, whatever share of the takings they get.
    broke = sum(h.cash < 0 for h in live) / max(1, len(live))
    s.wage = max(0.02, min(8.0, s.wage * (1 + max(-0.12, min(0.12, (0.42 + rules["wages"] * 0.2 - paid / takings) * 0.5)) - 0.1 * broke)))
    good = sum(x.quality.get(h.id, 0.0) for h in live) / max(1, len(live))
    s.audience = max(0.25, min(2.2, s.audience * (1 + (good - 3.1) * 0.012 + x.rng.gauss(0, 0.012)) + (1 - s.audience) * 0.025))


def grow_old(x: Season) -> None:
    """Everyone is a year older. Some get better, some get hurt, and some go home."""
    s, rng = x.s, x.rng
    stay = []
    danger = x.rules["danger"]
    for p in s.people:
        age = x.year - p.born + 1
        p.seasons += 1
        p.peak = max(p.peak, p.star)
        if p.out:
            p.out = 0
        elif p.house is not None:
            p.wear += 1.1 + danger * 1.6 + (0.6 if p.push == 0 else 0)
        if age < 29:
            p.skill += (p.ceiling - p.skill) * 0.17
        elif age > 35:
            p.skill -= 0.8 + p.wear / 90
            p.star -= 0.6
        p.star += (p.skill * 0.7 - p.star) * 0.035
        if p.house is None:
            p.star -= 3.0
            p.mood = 50.0
        leaving = age > 33 and rng.random() < (age - 32) * 0.022 + p.wear / 900 or p.house is None and (
            p.star < 12 and p.seasons > 3 or rng.random() < 0.12) or age > 54
        if leaving:
            farewell(x, p)
        else:
            stay.append(p)
    s.people = stay
    want = int(sum(1 for h in s.houses if not h.fallen) * x.rules["roster"] * 1.25)
    for _ in range(max(1, min(12, want - len(stay)))):
        s.people.append(new_person(s, rng, x.year + 1))
    s.people.sort(key=lambda p: -p.star)  # next year's free agents are seen best first


def farewell(x: Season, p: Person) -> None:
    from game_service.eras import legends
    s = x.s
    s.totals["careers"] = s.totals.get("careers", 0) + 1
    for t in s.titles:
        if t.holder == p.id:
            t.holder = None
    for key, value, words in (("wins", p.wins, "big matches won"), ("reigns", p.reigns, "titles won"), ("seasons", p.seasons, "seasons wrestled")):
        best = s.records.get(key)
        if best is None or value > best["value"]:
            s.records[key] = {"value": value, "what": words, "who": p.name, "year": x.year}
    if p.peak >= 88 and p.reigns >= 2 or p.reigns >= 5:
        legends.enshrine(x, p)
