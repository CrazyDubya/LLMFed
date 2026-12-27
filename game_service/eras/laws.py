"""The rules a world lives by, as data, and how it changes them itself.

A world's rules are a handful of numbers (:data:`RULES`), each with a floor and
a ceiling. Trouble builds up over generations: blood, boredom, greed, silence,
a new machine, forgotten customs. When one of them is too much to ignore, the
houses put changes to a vote, each by its own guidance and with as much say as
it has crowd. They can add a law, push one further, or strike one off.

They can also make up something new: a match, an office or a custom built from
the same numbers, with its own book of records. Nothing here can reach outside
the world: a law is a name, a reason and a few bounded numbers, never code.

Every law is watched for :data:`WATCH` seasons. If the world breaks under it,
the engine goes back to the season before and writes the failure down.
"""

from __future__ import annotations

import random
from typing import Any, Dict, List, Optional

from game_service.eras import wishes
from game_service.eras.state import STYLES, Era, State
from game_service.franchise.deciding import Option

# name: (floor, ceiling, where a new world starts, what it means)
RULES: Dict[str, tuple] = {
    "contest": (0.0, 1.0, 0.45, "how much the result is earned rather than written"),
    "danger": (0.0, 1.0, 0.35, "how much the ring is allowed to hurt"),
    "reach": (0.35, 2.4, 1.0, "how many people it can be shown to"),
    "screens": (0.0, 1.0, 0.5, "how much of the money comes from broadcasts"),
    "contracts": (0.0, 1.0, 0.5, "how tightly a wrestler belongs to a house"),
    "wages": (0.0, 1.0, 0.4, "how much of the takings goes to the wrestlers"),
    "roster": (10.0, 30.0, 17.0, "how many a house can carry"),
    "schooling": (0.0, 1.0, 0.5, "how much houses raise their own"),
    "ritual": (0.0, 1.0, 0.25, "how much is done because it always was"),
    "openness": (0.0, 1.0, 0.5, "how easily a new house can start"),
}
MOST = 0.45  # no single law moves a rule by more than this share of its range
WATCH = 8
FULL = 100.0  # when a trouble can't be put off any longer
MAX_LAWS = 24
TROUBLES = {
    "blood": "Too many careers were ending on stretchers.", "boredom": "People had seen it all before.",
    "greed": "A few houses had the money and the rest had the bills.", "silence": "The halls were emptying.",
    "machine": "A new way of showing it to the world had arrived.", "rootless": "Nobody could say what the belts were for.",
    "unrest": "The wrestlers had had enough.",
}

# key: (name, which trouble it answers, what it changes, what it offers a house)
LAWS: Dict[str, tuple] = {
    "soft_ring": ("The Padded Ring Act", "blood", {"danger": -0.25}, {"loyalty": 0.5, "money": 0.1, "quality": -0.2}),
    "no_blood": ("The Clean Mat", "blood", {"danger": -0.35, "contest": 0.1}, {"loyalty": 0.4, "prestige": 0.3, "stars": -0.15}),
    "doctors": ("The Ringside Doctor Rule", "blood", {"danger": -0.12, "wages": 0.05}, {"loyalty": 0.45, "money": -0.1, "tradition": 0.1}),
    "real": ("The Honest Contest", "boredom", {"contest": 0.35, "danger": 0.08}, {"quality": 0.55, "prestige": 0.3, "stars": -0.25}),
    "theatre": ("The Written Season", "boredom", {"contest": -0.35, "reach": 0.15}, {"stars": 0.5, "growth": 0.3, "quality": -0.1}),
    "risk": ("The Open Rope", "boredom", {"danger": 0.25, "reach": 0.12}, {"growth": 0.45, "stars": 0.25, "loyalty": -0.35}),
    "cap": ("The Common Purse", "greed", {"wages": 0.12, "openness": 0.15}, {"loyalty": 0.3, "tradition": 0.1, "money": -0.15}),
    "small": ("The Short Roster", "greed", {"roster": -4.0}, {"money": 0.45, "quality": 0.15, "youth": -0.3}),
    "hired": ("The Hired Hand", "greed", {"schooling": -0.3, "contracts": -0.1}, {"stars": 0.35, "money": 0.2, "youth": -0.45}),
    "doors": ("The Open Door", "greed", {"openness": 0.35, "contracts": -0.1}, {"growth": 0.35, "youth": 0.3, "money": -0.1}),
    "road": ("The Long Road", "silence", {"reach": 0.3, "screens": -0.2}, {"growth": 0.45, "loyalty": 0.2, "money": -0.05}),
    "free": ("The Free Gate", "silence", {"reach": 0.4, "wages": -0.08}, {"growth": 0.6, "money": -0.3}),
    "full": ("The Full Card", "silence", {"roster": 5.0, "reach": 0.1}, {"youth": 0.4, "growth": 0.35, "money": -0.25}),
    "youth": ("The Schools Charter", "silence", {"schooling": 0.35}, {"youth": 0.7, "tradition": 0.1}),
    "wire": ("The Great Broadcast", "machine", {"screens": 0.35, "reach": 0.35}, {"money": 0.5, "growth": 0.45, "tradition": -0.25}),
    "dream": ("The Shared Dream", "machine", {"screens": 0.25, "reach": 0.5, "danger": -0.15}, {"growth": 0.55, "stars": 0.2, "tradition": -0.35}),
    "refuse": ("The Refusal of the Machine", "machine", {"screens": -0.35, "ritual": 0.15}, {"tradition": 0.65, "prestige": 0.15, "money": -0.2}),
    "rite": ("The Rite of the Belt", "rootless", {"ritual": 0.35}, {"tradition": 0.7, "prestige": 0.25, "growth": -0.1}),
    "charter": ("The Charter of Houses", "rootless", {"openness": -0.3, "ritual": 0.12}, {"tradition": 0.5, "prestige": 0.4, "growth": -0.15}),
    "plain": ("The Plain Belt", "rootless", {"ritual": -0.25, "openness": 0.1}, {"quality": 0.3, "growth": 0.2, "tradition": -0.4}),
    "guild": ("The Wrestlers' Guild", "unrest", {"wages": 0.2, "contracts": -0.2}, {"loyalty": 0.7, "money": -0.35}),
    "bond": ("The House Bond", "unrest", {"contracts": 0.35, "wages": -0.05}, {"money": 0.4, "tradition": 0.25, "loyalty": -0.45}),
    "freedom": ("The End of Contracts", "unrest", {"contracts": -0.45, "wages": 0.1}, {"loyalty": 0.4, "youth": 0.2, "money": -0.15}),
}

# Making something new: a kind, a word, and a rule or two it leans on.
NEW_KINDS = {
    "match": (("Lantern", "Tidal", "Widow's", "Hundred-Step", "Glass", "Quiet", "Two-House", "Drowned", "Harvest", "Mirror"),
              ("Match", "Trial", "Gauntlet", "Exchange"), ("danger", "contest", "reach")),
    "office": (("Keeper", "Counter", "Speaker", "Warden", "Mender", "Witness"),
               ("of the Belt", "of the Gate", "of the Names", "of the Debt", "of the Road"), ("wages", "contracts", "ritual", "openness")),
    "custom": (("Night", "Vow", "Feast", "Walk", "Silence", "Bell"),
               ("of the Fallen", "of the First Hold", "of the Empty Chair", "of the Two Houses", "of the Last Card"),
               ("ritual", "schooling", "danger", "reach")),
}
BOOKS = {"match": ("crowned", ("who", "house")), "office": ("debt", ("house",)), "custom": ("retired", ("who", "house"))}


def first_rules() -> Dict[str, float]:
    return {k: r[2] for k, r in RULES.items()}


def bounded(rules: Dict[str, float], changes: Dict[str, float], times: float = 1.0) -> Dict[str, float]:
    """The rules with a change made to them, every number kept inside its limits."""
    out = dict(rules)
    for key, by in changes.items():
        floor, ceiling, _start, _means = RULES[key]
        most = (ceiling - floor) * MOST
        out[key] = round(max(floor, min(ceiling, out[key] + max(-most, min(most, by * times)))), 3)
    return out


def invent(rng: random.Random, trouble: str, year: int) -> Dict[str, Any]:
    """Something nobody has tried: a name, one to three bounded effects, and a book it keeps."""
    kind = rng.choice(sorted(NEW_KINDS))
    first, last, touches = NEW_KINDS[kind]
    name = f"The {rng.choice(first)} {rng.choice(last)}"
    changes = {}
    for key in rng.sample(touches, rng.randint(1, min(3, len(touches)))):
        floor, ceiling, *_ = RULES[key]
        changes[key] = round(rng.choice((-1, 1)) * rng.uniform(0.08, 0.3) * (ceiling - floor), 3)
    gives = {"growth": rng.uniform(0, 0.6), rng.choice(("quality", "stars", "tradition", "youth", "prestige")): rng.uniform(0.2, 0.7),
             rng.choice(("money", "loyalty")): rng.uniform(-0.4, 0.3)}
    when, what = BOOKS[kind]
    return {"key": f"new:{name}", "name": name, "kind": kind, "trouble": trouble, "changes": changes,
            "gives": {k: round(v, 2) for k, v in gives.items()}, "book": {"when": when, "fields": list(what)}, "invented": year}


def pressures(x: Any) -> None:
    """How much worse each trouble got this year."""
    s, rules, p = x.s, x.rules, x.s.pressure
    live = [h for h in s.houses if not h.fallen]
    hurt = sum(1 for marks in x.marks.values() for m in marks if m["kind"] == "hurt")
    rich = sorted((h.fans for h in live), reverse=True)
    share = rich[0] / (sum(rich) or 1) if rich else 0
    styles = {h.style for h in live}
    age = x.year - s.era.began
    grow = {
        "blood": hurt / max(1, len(live)) * 6.5 - 1.1, "boredom": 0.5 + age / 60 + (1.0 if len(styles) < 3 else 0),
        "greed": (share - 1.25 / max(2, len(live))) * 14 + (1.6 if sum(h.cash < 0 for h in live) * 4 > len(live) else 0.0)
        + (4 - rules["openness"] * 8 if len(live) > 7 else 0) * 0.15,
        "silence": (0.92 - s.audience * min(1.0, rules["reach"])) * 9 + (0.5 - rules["schooling"]) * 2 + 0.2, "machine": 0.3 + x.rng.random() * 1.1 - (0.4 if rules["screens"] > 0.85 else 0),
        "rootless": (0.5 - rules["ritual"]) * 3 + 0.1, "unrest": (0.5 - rules["wages"]) * 5 + (rules["contracts"] - 0.45) * 4,
    }
    for key, by in grow.items():
        p[key] = max(0.0, min(140.0, p.get(key, 0.0) + by))
    for style in STYLES:
        # Taste drifts, and tires of whatever everyone is doing.
        crowd = sum(h.style == style for h in live) / max(1, len(live))
        now = s.era.taste.get(style, 0.0)
        s.era.taste[style] = round(max(-0.3, min(0.35, now * 0.97 + x.rng.gauss(0, 0.02) - (crowd - 0.22) * 0.03)), 3)


def due(state: State) -> Optional[str]:
    worst = max(state.pressure, key=lambda k: (state.pressure[k], k), default=None)
    return worst if worst is not None and state.pressure[worst] >= FULL else None


def proposals(x: Any, trouble: str) -> List[Dict[str, Any]]:
    s = x.s
    here = {law["key"] for law in s.era.laws}
    out = []
    for key, (name, answers, changes, gives) in LAWS.items():
        if answers == trouble and key not in here and s.banned.get(key, 0) <= x.year:
            out.append({"act": "add", "key": key, "name": name, "trouble": trouble, "changes": changes, "gives": gives})
    if x.rng.random() < 0.6:
        new = invent(x.rng, trouble, x.year)
        if new["key"] not in here and s.banned.get(new["key"], 0) <= x.year:
            out.append({"act": "add", **new})
    for law in s.era.laws:
        # What answered this trouble before can be pushed further. What caused it can go.
        if law["trouble"] == trouble and law.get("times", 1.0) < 2.0:
            out.append({**law, "act": "extend"})
        elif law["year"] < x.year - 30 and x.rng.random() < 0.5:
            out.append({**law, "act": "strike", "gives": {k: -v * 0.8 for k, v in law["gives"].items()}})
    x.rng.shuffle(out)
    return out[:7]


SAY = {"add": "Make {name}", "extend": "Take {name} further", "strike": "Strike down {name}"}


def turning(x: Any, trouble: str) -> Optional[Dict[str, Any]]:
    """The houses meet. Returns the change they made, or None when they couldn't agree on one."""
    s = x.s
    rows = proposals(x, trouble)
    options = [Option(f"{i}", SAY[r["act"]].format(name=r["name"]), r["gives"], 0.25 if r["act"] == "add" else 0.1) for i, r in enumerate(rows)]
    options.append(Option("wait", "Leave things as they are", {"tradition": 0.55, "money": 0.1}))
    votes: Dict[str, float] = {}
    who: Dict[str, List[int]] = {}
    live = [h for h in s.houses if not h.fallen]
    for h in live:
        picked = x.decide(h, "law", options, weight=5, matters=True)
        votes[picked.key] = votes.get(picked.key, 0.0) + h.fans + 25
        who.setdefault(picked.key, []).append(h.id)
    won = max(votes, key=lambda k: (votes[k], k))
    s.pressure[trouble] = 55.0 if won == "wait" else 0.0
    wishes.note(s, trouble, x.year, None if won == "wait" else rows[int(won)])
    if won == "wait":
        x.say(f"{TROUBLES[trouble]} The houses met and did nothing.", 3)
        return None
    row = rows[int(won)]
    share = votes[won] / sum(votes.values())
    by = max((h for h in live if h.id in who[won]), key=lambda h: h.fans)
    law = {"key": row["key"], "name": row["name"], "trouble": trouble, "changes": row["changes"], "gives": row["gives"], "year": x.year,
           "by": by.name, "why": TROUBLES[trouble], "share": round(share, 2), "times": row.get("times", 1.0),
           **{k: row[k] for k in ("kind", "book", "invented") if k in row}}
    act = row["act"]
    if act == "add":
        s.era.rules = bounded(s.era.rules, law["changes"])
        s.era.laws.append(law)
    elif act == "extend":
        s.era.rules = bounded(s.era.rules, law["changes"], 0.5)
        next(w for w in s.era.laws if w["key"] == law["key"])["times"] = law["times"] = law["times"] + 0.5
    else:
        s.era.rules = bounded(s.era.rules, law["changes"], -law["times"])
        s.era.laws = [w for w in s.era.laws if w["key"] != law["key"]]
    del s.era.laws[:-MAX_LAWS]
    s.totals["laws"] = s.totals.get("laws", 0) + 1
    for h in live:
        # Losing a vote like this isn't forgotten.
        if h.id not in who[won] and h.id != by.id:
            h.relations[by.id] = max(-100.0, h.relations.get(by.id, 0.0) - 10)
    return {"act": act, **law}


NAMES = {
    "blood": ("the Long Bandage", "the Soft Years", "the Clean Mat"), "boredom": ("the New Wonders", "the Turning", "the Loud Years"),
    "greed": ("the Levelling", "the Lean Houses", "the Shared Purse"), "silence": ("the Empty Halls", "the Long Road", "the Return"),
    "machine": ("the Glass Eye", "the Great Signal", "the Bright Screens"), "rootless": ("the Vows", "the Old Songs", "the Belt and Bell"),
    "unrest": ("the Guild", "the Walkout", "the Open Hand"),
}
SHAPES = (("contest", 0.72, "the Contest"), ("ritual", 0.7, "the Rite"), ("danger", 0.7, "the Blood"), ("screens", 0.8, "the Signal"))


def new_era(x: Any, change: Dict[str, Any]) -> Dict[str, Any]:
    """Close the era and open the next. Returns the page about the one that ended."""
    s, old = x.s, x.s.era
    shape = next((word for rule, over, word in SHAPES if s.era.rules[rule] > over and x.rng.random() < 0.3), None)
    name = f"The Age of {x.rng.choice(NAMES[change['trouble']])[4:]}" if shape is None else f"The Age of {shape[4:]}"
    page = {"name": old.name, "from": old.began, "to": x.year, "rules": dict(old.rules), "laws": [w["name"] for w in old.laws],
            "ended_by": {k: change[k] for k in ("act", "name", "why", "by", "share", "changes")}, "next": name}
    s.era = Era(name, x.year + 1, dict(s.era.rules), s.era.laws, dict(s.era.taste))
    s.totals["eras"] = s.totals.get("eras", 0) + 1
    x.say(f"{name} begins. {change['why']} {SAY[change['act']].format(name=change['name'])}, said {change['by']}, and most agreed.", 5)
    return page


def refounding(state: State, year: int) -> Dict[str, Any]:
    """The rules themselves have worn the world out. The houses tear them all up and start from the first ones again."""
    old = state.era
    name = "The Age of the Refounding"
    page = {"name": old.name, "from": old.began, "to": year, "rules": dict(old.rules), "laws": [w["name"] for w in old.laws], "next": name,
            "ended_by": {"act": "refound", "name": "every law there was", "why": "The world kept breaking, and nothing they tried would hold.",
                         "by": "Everyone", "share": 1.0, "changes": {}}}
    state.era = Era(name, year + 1, first_rules(), [], dict(old.taste))
    state.pressure = {}
    state.totals["eras"] = state.totals.get("eras", 0) + 1
    state.totals["refounded"] = state.totals.get("refounded", 0) + 1
    return page


def keep_books(x: Any) -> None:
    """The records this world made up for itself, filled in as things happen."""
    for law in x.s.era.laws:
        book = law.get("book")
        if not book:
            continue
        kept = x.s.kinds.setdefault(law["name"], {"kind": law["kind"], "began": x.year, "fields": book["fields"], "count": 0, "last": []})
        for house_id, marks in x.marks.items():
            house = x.s.house(house_id)
            for m in marks if house is not None else ():
                if m["kind"] == book["when"]:
                    kept["count"] += 1
                    kept["last"] = [*kept["last"][-11:], {"year": x.year, "house": house.name, "who": m.get("who")}]
    if len(x.s.kinds) > 40:
        # Forgotten books: the ones nobody has written in for longest.
        oldest = sorted(x.s.kinds, key=lambda k: (x.s.kinds[k]["last"][-1]["year"] if x.s.kinds[k]["last"] else 0, k))
        for name in oldest[:len(x.s.kinds) - 40]:
            del x.s.kinds[name]


def health(state: State) -> Optional[str]:
    """What's broken, in plain words, or None. The engine checks this every season."""
    live = [h for h in state.houses if not h.fallen]
    if len(live) < 2:
        return "There were fewer than two houses left."
    counts: Dict[int, int] = {}
    for p in state.people:
        if p.house is not None:
            counts[p.house] = counts.get(p.house, 0) + 1
    if sum(counts.get(h.id, 0) for h in live) < 5 * len(live):
        return "The rosters emptied."
    if state.audience <= 0.26 and sum(h.fans for h in live) < 60:
        return "The audience was gone."
    if not all(abs(h.cash) < 1e7 and 0 <= h.prestige <= 100 and h.fans == h.fans for h in live):
        return "A house's numbers ran away."
    return None
