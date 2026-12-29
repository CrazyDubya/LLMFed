"""Handing a house to the next person: heirs, the will everyone hears and the note only the heir reads.

The will is public. It says who gets the book, how the shares are split, what
must be kept, and who gets nothing. It is read out at the handover, it moves
money and people, and those it hurts can fight it.

The note is private. Only the heir ever has it. They follow it, misread it or
defy it, depending on how they grew up, and that shapes how the house decides
from then on. :func:`public` is what everyone else may see: nothing about a
note, not even that there was one.
"""

from __future__ import annotations

import random
from typing import Any, Dict, List, Optional

from game_service import name_pool
from game_service.eras import lives
from game_service.eras.state import STYLES, House, Owner, default_guidance
from game_service.franchise.deciding import FACTOR_WORDS, FACTORS, Option, decide

GROWN = 20
MOST_HEIRS = 4
TERMS = ("style", "title", "school", "enemy", "person")
MAX_TERMS = 3
MAX_TEXT = 2000
NEAR = {"money": "tradition", "quality": "prestige", "stars": "money", "prestige": "stars", "loyalty": "tradition", "youth": "growth",
        "growth": "money", "tradition": "loyalty"}  # what a note about one thing gets mistaken for


# -- before ------------------------------------------------------------------

def raise_heirs(x: Any, h: House) -> None:
    """Children, relatives and protégés arrive while the owner is still working."""
    rng, owner = x.rng, h.owner
    age = x.year - owner.born
    if len(h.heirs) >= MOST_HEIRS or not 24 <= age <= 62 or rng.random() > 0.075:
        return
    roll = rng.random()
    relation = "child" if roll < 0.66 and age < 48 else "niece or nephew" if roll < 0.8 else "protégé"
    born = x.year if relation == "child" else x.year - rng.randint(4, 16)
    gender = "female" if rng.random() < 0.5 else "male"
    name = name_pool.pick(gender, None, rng)
    if relation != "protégé":
        name = f"{name.split()[0]} {owner.name.split()[-1]}"
    h.heirs.append({"name": name, "gender": gender, "born": born, "relation": relation})


def bound(h: House, kind: str, what: Any = None) -> bool:
    """Whether the last will forbids this."""
    return bool(h.bound) and any(t["kind"] == kind and (what is None or t["what"] == what) for t in h.bound)


def lives_of(x: Any, h: House) -> List[Dict[str, Any]]:
    """Each heir's life so far, made from the seasons the house really had."""
    parent = h.owner.life.get("traits")
    out = []
    for heir in h.heirs:
        if heir.get("events") is None:
            rng = random.Random(f"{x.s.seed}:heir:{h.id}:{heir['name']}:{heir['born']}")
            heir = lives.sketch(rng, heir["name"], heir["gender"], heir["born"], x.year, heir["relation"], h.past, h.owner.name, parent)
        out.append(heir)
    return out


# -- writing it --------------------------------------------------------------

def write_will(x: Any, h: House, family: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The will this owner would write. Who gets the book is a real choice, made on their own guidance."""
    grown = [f for f in family if x.year - f["born"] >= 14] or family
    options = []
    for i, f in enumerate(grown):
        same = 1 - sum(abs(f["values"][k] - h.guidance["priorities"].get(k, 5.0)) for k in FACTORS) / 40
        first = f["born"] == min(g["born"] for g in grown)
        options.append(Option(f["name"], f"Leave the book to {f['name']}", {
            "loyalty": f["close"] * 0.8, "quality": f["skill"] * 0.7, "prestige": same * 0.5,
            "tradition": (0.45 if f["relation"] == "child" else 0) + (0.2 if first else 0) + f["traits"]["dutiful"] * 0.2,
            "growth": f["traits"]["curious"] * 0.3}, 0.3 if x.year - f["born"] < GROWN else 0.05))
    picked = x.decide(h, "heir", options, weight=5, matters=True)
    heir = next(f for f in family if f["name"] == picked.key)
    shares, others = {}, [f for f in family if f is not heir]
    cut = [f["name"] for f in others if f["close"] < 0.22]
    split = x.decide(h, "shares", [
        Option("whole", "Keep the house whole", {"tradition": 0.4, "money": 0.35, "loyalty": -0.3}),
        Option("fair", "Give everyone a part", {"loyalty": 0.65, "money": -0.3}),
        Option("most", "Most to the one with the book, something for the rest", {"loyalty": 0.3, "tradition": 0.2, "money": 0.05}),
    ], weight=3, matters=True).key if others else "whole"
    heard = [f for f in others if f["name"] not in cut]
    each = {"whole": 0.0, "fair": 1.0 / (len(heard) + 1), "most": 0.3 / max(1, len(heard))}[split]
    for f in heard:
        shares[f["name"]] = round(each, 3)
    shares[heir["name"]] = round(1 - each * len(heard), 3)
    return {"by": h.owner.name, "year": x.year, "heir": heir["name"], "shares": shares, "cut": cut, "terms": write_terms(x, h),
            "words": "", "written": "for them"}


def write_terms(x: Any, h: House) -> List[Dict[str, Any]]:
    g, out = h.guidance["priorities"], []
    if g.get("tradition", 5) > 5.5:
        out.append({"kind": "style", "what": h.style, "say": f"{h.name} stays a house of {h.style}."})
    belts = [t for t in x.s.titles if t.house == h.id and t.prestige > 55]
    if belts and g.get("prestige", 5) > 5:
        belt = max(belts, key=lambda t: t.prestige)
        out.append({"kind": "title", "what": belt.id, "say": f"The {belt.name} is never retired."})
    if h.school and g.get("youth", 5) > 5:
        out.append({"kind": "school", "what": None, "say": "The school stays open."})
    enemy = min(h.relations, key=lambda o: (h.relations[o], o), default=None)
    if enemy is not None and h.relations[enemy] < -60 and x.s.house(enemy) is not None:
        out.append({"kind": "enemy", "what": enemy, "say": f"No deals with {x.s.house(enemy).name}, ever."})
    return out[:MAX_TERMS]


def write_note(x: Any, h: House, heir: Dict[str, Any]) -> Dict[str, Any]:
    """What this owner would tell the heir and nobody else: the one thing they learned, and one thing to watch."""
    learned = max((f for f in FACTORS), key=lambda f: (h.guidance["priorities"].get(f, 5) + (2 if h.cash < 0 and f == "money" else 0), f))
    lines = [f"Look after {FACTOR_WORDS[learned]} first. Everything I got wrong, I got wrong by forgetting it."]
    worst = min(h.relations, key=lambda o: (h.relations[o], o), default=None)
    if worst is not None and h.relations[worst] < -30 and x.s.house(worst) is not None:
        lines.append(f"What happened with {x.s.house(worst).name} was more my fault than theirs. You could end it.")
    else:
        worst = None
    if heir["close"] < 0.4:
        lines.append("I should have come home more.")
    return {"by": h.owner.name, "to": heir["name"], "year": x.year, "text": " ".join(lines), "lean": {learned: 2.0}, "forgive": worst,
            "written": "for them"}


# -- the handover ------------------------------------------------------------

def leaving(x: Any, h: House) -> Optional[str]:
    age = x.year - h.owner.born
    if age >= h.owner.until_age:
        return "died" if x.rng.random() < 0.6 else "stepped down"
    if age > 45 and x.rng.random() < (age - 45) * 0.0012:
        return "died suddenly"
    return None


def hand_over(x: Any, h: House, why: str) -> Dict[str, Any]:
    """Read the will, settle the estate, seat the heir. Returns the public account of it."""
    s, old = x.s, h.owner
    family = lives_of(x, h)
    page: Dict[str, Any] = {"year": x.year, "house": h.id, "house_name": h.name, "from": old.name, "why": why, "generation": h.generation,
                            "steps": []}
    say = page["steps"].append
    if not family:
        return no_heir(x, h, why, page)
    will = h.will if h.will is not None and any(f["name"] == h.will["heir"] for f in family) else write_will(x, h, family)
    heir = next(f for f in family if f["name"] == will["heir"])
    note = h.note if h.note is not None else write_note(x, h, heir)
    page["will"] = {k: will[k] for k in ("by", "year", "heir", "shares", "cut", "terms", "words", "written")}
    say(f"{old.name} {why}. The will leaves the book to {heir['name']}.")
    settle(x, h, say)
    paid = sum(v for n, v in will["shares"].items() if n != heir["name"])
    if paid and h.cash > 0:
        out = h.cash * paid * 0.6
        h.cash -= out
        say(f"The others are paid their part, about ${round(out):,} thousand.")
    rival = contest(x, h, will, heir, family, say)
    if rival is not None:
        heir, page["disputed"] = rival, True
    seat(x, h, heir, note if heir["name"] == will["heir"] else None, old)
    h.bound = list(will["terms"])
    h.heirs = [{k: f[k] for k in ("name", "gender", "born")} | {"relation": "sibling" if f["relation"] == "child" else "niece or nephew"}
               for f in family if f is not heir and x.year - f["born"] < 30 and f["name"] not in will["cut"]][:2]
    page["to"] = heir["name"]
    page["life"], page["private"] = tell_life(heir)
    x.say(f"{heir['name']} takes over {h.name} from {old.name}.", 4, [h.id])
    s.totals["handovers"] = s.totals.get("handovers", 0) + 1
    if x.year - heir["born"] < GROWN:
        regency(x, h, say)
    for p in x.rosters.get(h.id, ()):
        # They signed for the old boss.
        p.mood += (heir["traits"]["warm"] - 0.5) * 24 - p.loyalty / 14
    # What's left waiting belongs to the next one.
    h.will = h.note = None
    return page


def tell_life(life: Dict[str, Any]) -> tuple:
    """What everyone knows of this person, and what only their own seat may read."""
    mine = {k: life[k] for k in ("traits", "values", "memories", "close")}
    known = {k: life[k] for k in ("name", "born", "relation")}
    if life.get("from_sheet"):
        return known | {"events": []}, mine | {"events": life["events"]}  # someone wrote this life down somewhere private
    return known | {"events": life["events"]}, mine


def seat(x: Any, h: House, life: Dict[str, Any], note: Optional[Dict[str, Any]], old: Owner) -> None:
    """Put this person in charge. How they decide comes from their life, what they were handed, and the note."""
    rng, before = x.rng, h.guidance["priorities"]
    values = {f: life["values"][f] * 0.6 + before.get(f, 5.0) * 0.25 + 5.0 * 0.15 for f in FACTORS}
    h.read = None
    if note is not None:
        how = read_note(rng, note, life)
        for factor, by in how["lean"].items():
            values[factor] += by
        if how["treated"] == "followed" and note.get("forgive") in h.relations:
            h.relations[note["forgive"]] = max(h.relations[note["forgive"]], -25.0)
        h.read = {**{k: note[k] for k in ("by", "to", "year", "text")}, "treated": how["treated"], "why": how["why"], "lean": how["lean"]}
    h.guidance = {"priorities": {f: round(max(0.0, min(10.0, v)), 2) for f, v in values.items()},
                  "boldness": round(max(0.5, min(9.5, 5 + (life["traits"]["proud"] + life["traits"]["curious"]
                                                          - 2 * life["traits"]["careful"]) * 5)), 2)}
    h.owner = Owner(x.s.new_id(), life["name"], life["gender"], life["born"], x.year,
                    {k: v for k, v in life.items() if k not in ("name", "gender", "born")}, rng.randint(58, 84))
    h.generation += 1
    h.plan_worked = 0.0
    for who in life.get("grudges", ()):
        # An heir who blames a wrestler for leaving blames where they went.
        gone = next((p for p in x.s.people if p.name == who and p.house not in (None, h.id)), None)
        if gone is not None:
            h.relations[gone.house] = max(-100.0, h.relations.get(gone.house, 0.0) - 20)


def read_note(rng: random.Random, note: Dict[str, Any], life: Dict[str, Any]) -> Dict[str, Any]:
    """What the heir makes of the note: closeness and duty follow it, distance misreads it, pride defies it."""
    t, close = life["traits"], life["close"]
    follow, misread, defy = 0.25 + close * 0.7 + t["dutiful"] * 0.5, 0.2 + (1 - close) * 0.55, 0.1 + t["proud"] * 0.45 + (0.35 if close < 0.3 else 0)
    roll = rng.random() * (follow + misread + defy)
    lean = {f: float(v) for f, v in note.get("lean", {}).items() if f in FACTORS}
    if roll < follow:
        return {"treated": "followed", "lean": lean, "why": f"{life['name']} was close enough to hear what it meant."}
    if roll < follow + misread:
        wrong = {NEAR[f]: v for f, v in lean.items()}
        first = next(iter(lean), None)
        why = f"{life['name']} thought it was about {FACTOR_WORDS[NEAR[first]]}." if first else f"{life['name']} read it as a complaint."
        return {"treated": "misread", "lean": wrong, "why": why}
    return {"treated": "defied", "lean": {f: -v * 0.75 for f, v in lean.items()}, "why": f"{life['name']} did the opposite, on purpose."}


def settle(x: Any, h: House, say: Any) -> None:
    """Debts come out of the estate before anyone inherits anything."""
    if h.cash >= 0:
        h.cash *= 0.9
        return
    roster = x.rosters.get(h.id, [])
    best = max((p for p in roster if p.push == 0), key=lambda p: p.star, default=None)
    picked = x.decide(h, "debts", [
        Option("star", f"Let {best.name if best else 'the star'} go to pay them", {"money": 0.7, "stars": -0.6, "loyalty": -0.3},
               blocked=None if best is not None and len(roster) > 8 else "there's no star to sell"),
        Option("shares", "Sell part of the house", {"money": 0.6, "tradition": -0.5, "prestige": -0.3}),
        Option("carry", "Carry them into the next generation", {"money": -0.6, "tradition": 0.3, "stars": 0.1}, 0.4),
    ], weight=3, matters=True).key
    owed = round(-h.cash)
    if picked == "star":
        roster.remove(best)
        best.house, best.pay = None, 0.0
        x.free.insert(0, best)
        h.cash *= 0.25
        say(f"The house owed ${owed:,} thousand. {best.name}'s contract was sold to pay most of it.")
    elif picked == "shares":
        h.cash, h.prestige, h.fans = 0.0, h.prestige * 0.88, h.fans * 0.95
        say(f"The house owed ${owed:,} thousand. Part of it was sold to clear that.")
    else:
        say(f"The house owes ${owed:,} thousand, and the heir inherits that too.")


def contest(x: Any, h: House, will: Dict[str, Any], heir: Dict[str, Any], family: List[Dict[str, Any]], say: Any) -> Optional[Dict[str, Any]]:
    """Somebody may fight the will. Returns a different heir only when they win the book."""
    hurt = [(1.2 if f["name"] in will["cut"] else 0.6 - will["shares"].get(f["name"], 0), f) for f in family
            if f is not heir and x.year - f["born"] >= GROWN]
    for sore, f in sorted(hurt, key=lambda t: (-t[0], t[1]["name"])):
        t = f["traits"]
        picked = decide("contest", [
            Option("accept", "Accept it", {"loyalty": 0.5, "tradition": 0.4 + t["dutiful"] * 0.3}),
            Option("fight", "Fight it", {"prestige": sore * t["proud"] * 1.3, "money": sore * 0.55, "loyalty": -0.3}, 0.35),
            Option("leave", "Leave and start again", {"growth": sore * t["curious"] * 1.2, "prestige": sore * 0.4, "tradition": -0.4}, 0.45),
        ], f["values"], 3 + t["proud"] * 6, x.rng).chosen.key
        if picked == "accept":
            continue
        x.s.totals["contests"] = x.s.totals.get("contests", 0) + 1
        if picked == "leave":
            say(f"{f['name']} walks out to build a house of their own.")
            x.founders.append({"life": f, "from": h.id, "take": 3})
            return None
        # The court looks at blood, age and how clear the will was. The locker room picks a side too.
        case = 0.18 + sore * 0.2 + (0.12 if f["relation"] == "child" and heir["relation"] != "child" else 0) + (0.12 if f["born"] < heir["born"] else 0)
        h.prestige *= 0.95
        h.cash -= 150 + abs(h.cash) * 0.05
        for p in x.rosters.get(h.id, ()):
            p.mood -= 6
        if x.rng.random() < case:
            say(f"{f['name']} fights the will and wins. {heir['name']} loses the book.")
            x.say(f"The will of {will['by']} is overturned.", 4, [h.id])
            return f
        if x.rng.random() < 0.4:
            belt = next((b for b in x.s.titles if b.house == h.id), None)
            if belt is not None:
                belt.prestige *= 0.8
            say(f"{f['name']} fights the will, loses, and leaves with some of the locker room.")
            x.founders.append({"life": f, "from": h.id, "take": 5})
        else:
            h.cash -= 200
            say(f"{f['name']} fights the will and settles for money.")
        return None
    return None


def regency(x: Any, h: House, say: Any) -> None:
    """The heir is a child. Somebody runs the house until they're grown, in their own way."""
    veterans = sorted((p for p in x.rosters.get(h.id, ()) if x.year - p.born > 34), key=lambda p: -(p.loyalty + p.star / 2))
    who = veterans[0].name if veterans else name_pool.pick("female" if x.rng.random() < 0.5 else "male", None, x.rng)
    honest = veterans[0].loyalty / 100 if veterans else x.rng.uniform(0.2, 0.8)
    grown = h.owner.born + GROWN
    own = default_guidance()
    own["priorities"]["money"], own["priorities"]["loyalty"], own["boldness"] = 5 + (1 - honest) * 5, 5 + honest * 3, 4.0
    h.regent = {"name": who, "honest": round(honest, 2), "until": grown, "own": h.guidance}
    h.guidance = own
    say(f"{h.owner.name} is {x.year - h.owner.born}. {who} runs the house until {grown}.")


def end_regency(x: Any, h: House) -> Optional[Dict[str, Any]]:
    r = h.regent
    if r is None or x.year < r["until"]:
        return None
    page = {"year": x.year, "house": h.id, "house_name": h.name, "from": r["name"], "to": h.owner.name, "why": "came of age",
            "generation": h.generation, "steps": []}
    h.guidance, h.regent = r["own"], None
    if r["honest"] < 0.4 and x.rng.random() < 0.6:
        taken = max(0.0, h.cash) * 0.35
        h.cash -= taken
        h.prestige *= 0.95
        page["steps"].append(f"{r['name']} wouldn't hand it back, and took ${round(taken):,} thousand on the way out.")
        h.owner.life["traits"]["warm"] = round(max(0.0, h.owner.life["traits"].get("warm", 0.5) - 0.1), 2)
    else:
        page["steps"].append(f"{r['name']} hands the book to {h.owner.name}, as promised.")
    x.say(f"{h.owner.name} comes of age and takes over {h.name}.", 3, [h.id])
    return page


def no_heir(x: Any, h: House, why: str, page: Dict[str, Any]) -> Dict[str, Any]:
    """Nobody to leave it to. The house picks who it becomes."""
    s, rng, old = x.s, x.rng, h.owner
    roster = x.rosters.get(h.id, [])
    veteran = max((p for p in roster if x.year - p.born > 30), key=lambda p: p.mic + p.loyalty, default=None)
    picked = x.decide(h, "no_heir", [
        Option("veteran", f"Give the book to {veteran.name if veteran else 'a veteran'}", {"loyalty": 0.6, "tradition": 0.5, "quality": 0.2},
               blocked=None if veteran is not None else "nobody has been here long enough"),
        Option("locker", "Leave it to the whole locker room", {"loyalty": 0.9, "tradition": -0.1, "money": -0.2}, 0.35),
        Option("sell", "Sell to an outsider", {"money": 0.8, "growth": 0.3, "tradition": -0.5}, 0.2),
    ], weight=5, matters=True).key
    gender = veteran.gender if picked == "veteran" else "female" if rng.random() < 0.5 else "male"
    name = veteran.name if picked == "veteran" else name_pool.pick(gender, None, rng)
    born = veteran.born if picked == "veteran" else x.year - rng.randint(32, 50)
    relation = "protégé" if picked != "sell" else "outsider"
    life = lives.sketch(rng, name, gender, born, x.year, relation, h.past if picked != "sell" else [], old.name)
    if picked == "veteran":
        roster.remove(veteran)
        s.people = [p for p in s.people if p.id != veteran.id]
        for t in s.titles:
            if t.holder == veteran.id:
                t.holder = None
    settle(x, h, page["steps"].append)
    if picked == "sell":
        h.cash += 400
    h.union = picked == "locker" or h.union and picked != "sell"
    seat(x, h, life, None, old)  # a note meant for an heir stays shut
    h.bound, h.will, h.note, h.heirs = [], None, None, []
    how = {"veteran": f"{name}, who wrestled there, takes the book.", "locker": f"The wrestlers own it now. They pick {name} to speak for them.",
           "sell": f"It's sold to {name}."}[picked]
    page["steps"].insert(0, f"{old.name} {why} with no heir. {how}")
    page["to"] = name
    page["life"], page["private"] = tell_life(life)
    x.say(f"{old.name} leaves no heir. {how}", 4, [h.id])
    s.totals["handovers"] = s.totals.get("handovers", 0) + 1
    return page


def audit(x: Any, h: House) -> None:
    """Were the will's terms kept this year? Breaking one costs the family's faith and the crowd's."""
    kept = []
    for t in h.bound:
        broken = t["kind"] == "style" and h.style != t["what"] or t["kind"] == "school" and h.school == 0 \
            or t["kind"] == "title" and not any(b.id == t["what"] for b in x.s.titles) \
            or t["kind"] == "enemy" and h.truce.get(t["what"], 0) >= x.year or t["kind"] == "person" and not any(
                p.id == t["what"] and p.house == h.id for p in x.s.people)
        if t["kind"] == "person" and broken and not any(p.id == t["what"] for p in x.s.people):
            continue  # retired: nothing left to keep
        if broken:
            h.prestige *= 0.93
            for p in x.rosters.get(h.id, ()):
                p.mood -= p.loyalty / 12
            x.say(f"{h.owner.name} breaks the will: \"{t['say']}\"", 3, [h.id])
            x.s.totals["broken_terms"] = x.s.totals.get("broken_terms", 0) + 1
        else:
            kept.append(t)
    # A dead hand loosens in time.
    h.bound = kept if x.year - h.owner.since < 40 else []


# -- a player's own will -----------------------------------------------------

def clean_will(raw: Dict[str, Any], heirs: List[str], owner: str, year: int) -> Dict[str, Any]:
    """A will a player wrote, checked. Raises ValueError with what's wrong in plain words."""
    heir = str(raw.get("heir") or "").strip()
    if heir not in heirs:
        raise ValueError("Pick who gets the book from the heirs you have.")
    shares = raw.get("shares") if isinstance(raw.get("shares"), dict) else {}
    clean: Dict[str, float] = {}
    for name, part in shares.items():
        if name not in heirs or isinstance(part, bool) or not isinstance(part, (int, float)) or not 0 <= part <= 1:
            raise ValueError("Shares are a part from 0 to 1 for each heir.")
        clean[name] = round(float(part), 3)
    if sum(clean.values()) > 1.001:
        raise ValueError("The shares add up to more than the whole house.")
    cut = [n for n in raw.get("cut") or [] if n in heirs and n != heir]
    clean = {n: v for n, v in clean.items() if n not in cut}
    clean[heir] = round(1 - sum(v for n, v in clean.items() if n != heir), 3)
    terms = []
    for t in (raw.get("terms") or [])[:MAX_TERMS]:
        if not isinstance(t, dict) or t.get("kind") not in TERMS or t["kind"] == "style" and t.get("what") not in STYLES:
            raise ValueError("One of the terms isn't something a will can ask for.")
        terms.append({"kind": t["kind"], "what": t.get("what"), "say": str(t.get("say") or "")[:160] or "A term of the will."})
    return {"by": owner, "year": year, "heir": heir, "shares": clean, "cut": cut, "terms": terms,
            "words": str(raw.get("words") or "")[:MAX_TEXT], "written": "by them"}


def clean_note(raw: Dict[str, Any], heir: str, owner: str, year: int) -> Dict[str, Any]:
    text = str(raw.get("text") or "").strip()[:MAX_TEXT]
    if not text:
        raise ValueError("Write something in the note, or leave it out.")
    lean = {}
    for factor in list(raw.get("about") or [])[:2]:
        if factor not in FACTORS:
            raise ValueError("A note can be about one or two of the things a promoter cares about.")
        lean[factor] = 2.0
    return {"by": owner, "to": heir, "year": year, "text": text, "lean": lean, "forgive": None, "written": "by them"}


def public(house: Dict[str, Any]) -> Dict[str, Any]:
    """A house as anyone else may see it. A sealed will stays sealed, and a note is never mentioned."""
    out = {k: v for k, v in house.items() if k not in ("note", "read", "will", "guidance", "past", "regent")}
    if house.get("regent"):
        out["regent"] = {k: house["regent"][k] for k in ("name", "until")}
    return out
