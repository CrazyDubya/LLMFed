"""The people who run houses: how they grew up, what they value and what they remember.

A life is made dated events first. Those come from what really happened to the
house while the child was growing up: the year the money ran out, the year the
belt was won, the wrestler who left. Events move their temperament and what
they value. Who mattered follows from time spent together. What they remember
comes last and is allowed to be wrong, but what happened is kept beside it.

:func:`sketch` is quick enough for every heir in a million seasons.
:func:`fill_in` adds to a sketch for an heir someone plays or meets, and never
contradicts it. :func:`from_sheet` takes a life written elsewhere (by hand, or
by another program on the same computer) in one small open format.
"""

from __future__ import annotations

import random
from typing import Any, Dict, List, Optional

from game_service.franchise.deciding import FACTORS

TRAITS = ("warm", "proud", "careful", "curious", "dutiful")
RELATIONS = ("child", "sibling", "niece or nephew", "protégé", "rival by marriage", "outsider")

# What a season did to a child who lived through it: (what they value, how it changed them, the event).
SCARS: Dict[str, Dict[str, Any]] = {
    "debt": {"value": ("money", 1.6), "trait": ("careful", 0.12), "say": "The house nearly lost everything. People came about the debts."},
    "fell": {"value": ("tradition", 1.4), "trait": ("proud", 0.12), "say": "The doors closed. The name came off the building."},
    "crowned": {"value": ("prestige", 1.2), "trait": ("proud", 0.08), "say": "Carried the {title} down the hall on the night {who} won it."},
    "boom": {"value": ("growth", 1.1), "trait": ("curious", 0.06), "say": "The biggest crowd anyone had seen. Sat on the ring steps."},
    "slump": {"value": ("loyalty", 1.0), "trait": ("careful", 0.06), "say": "Half the seats were empty. The ones who stayed were family after that."},
    "lost_star": {"value": ("loyalty", 1.5), "trait": ("warm", -0.08), "say": "{who} left without a word. Had taught them their first hold."},
    "hurt": {"value": ("quality", 0.9), "trait": ("careful", 0.08), "say": "Saw {who} carried out."},
    "feud": {"value": ("stars", 0.8), "trait": ("proud", 0.05), "say": "Not allowed to say the name {rival} at the table."},
    "school": {"value": ("youth", 1.3), "trait": ("warm", 0.07), "say": "Slept in the back of the school and learned to fall."},
}
ORDINARY = (
    ("away", "The founder was on the road for most of the year.", "warm", -0.06, ("tradition", -0.6)),
    ("kind", "The founder came home early and stayed the summer.", "warm", 0.08, ("loyalty", 0.7)),
    ("books", "Did the house's accounts at the kitchen table.", "careful", 0.07, ("money", 0.8)),
    ("fan", "Queued with the crowd and heard what they really said.", "curious", 0.07, ("growth", 0.8)),
    ("fight", "Was beaten badly in front of everyone, and got up.", "proud", 0.08, ("quality", 0.7)),
    ("quarrel", "Said something to the founder that was never taken back.", "dutiful", -0.12, ("tradition", -1.0)),
    ("promise", "Made the founder a promise at a graveside.", "dutiful", 0.12, ("tradition", 1.0)),
)
TWISTS = (
    ("bigger", "They remember it as worse than it was."), ("kinder", "They remember the founder as kinder than they were."),
    ("blame", "They blame the wrong person for it."), ("lost", "They have forgotten why it happened."),
)


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def temperament(rng: random.Random, parent: Optional[Dict[str, float]] = None) -> Dict[str, float]:
    out = {}
    for t in TRAITS:
        base = rng.gauss(0.5, 0.17)
        out[t] = round(_clamp(base * 0.65 + parent[t] * 0.35 if parent else base), 2)
    return out


def sketch(rng: random.Random, name: str, gender: str, born: int, now: int, relation: str,
           past: List[Dict[str, Any]], founder: str, parent_traits: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """A life in brief, from the seasons the house actually had while they were growing up."""
    traits = temperament(rng, parent_traits if relation in ("child", "sibling", "niece or nephew") else None)
    values = {f: 5.0 for f in FACTORS}
    events: List[Dict[str, Any]] = []
    inside = relation in ("child", "sibling", "niece or nephew", "protégé")
    for season in past if inside else ():
        age = season["year"] - born
        if not 5 <= age <= 24:
            continue
        for mark in season.get("marks", ()):
            scar = SCARS.get(mark["kind"])
            if scar is None or rng.random() > (0.75 if age < 16 else 0.45):
                continue
            weight = 1.3 if 8 <= age <= 16 else 0.8
            factor, by = scar["value"]
            values[factor] += by * weight
            trait, step = scar["trait"]
            traits[trait] = round(_clamp(traits[trait] + step * weight), 2)
            events.append({"year": season["year"], "age": age, "what": scar["say"].format(
                who=mark.get("who") or "the champion", title=mark.get("title") or "belt", rival=mark.get("rival") or "of the other house"),
                "kind": mark["kind"], "who": mark.get("who"), "true": True})
    for kind, say, trait, step, (factor, by) in rng.sample(ORDINARY, 2 if inside else 1):
        year = born + rng.randint(7, 20)
        if year >= now:
            continue
        traits[trait] = round(_clamp(traits[trait] + step), 2)
        values[factor] += by
        events.append({"year": year, "age": year - born, "what": say, "kind": kind, "who": founder, "true": True})
    events.sort(key=lambda e: (e["year"], e["kind"]))
    values["loyalty"] += (traits["warm"] - 0.5) * 3
    values["prestige"] += (traits["proud"] - 0.5) * 3
    values["money"] += (traits["careful"] - 0.5) * 3
    values["growth"] += (traits["curious"] - 0.5) * 3
    values["tradition"] += (traits["dutiful"] - 0.5) * 3
    close = 0.35 + (traits["warm"] - 0.5) * 0.4 + {"child": 0.3, "sibling": 0.2, "protégé": 0.35, "niece or nephew": 0.1}.get(
        relation, -0.15) - 0.35 * any(e["kind"] in ("quarrel", "away") for e in events) + 0.15 * any(
        e["kind"] in ("kind", "promise") for e in events)
    grudges = sorted({e["who"] for e in events if e["kind"] == "lost_star" and e.get("who")})
    life = {
        "name": name, "gender": gender, "born": born, "relation": relation, "traits": traits,
        "values": {f: round(_clamp(v, 0, 10), 1) for f, v in values.items()}, "close": round(_clamp(close), 2),
        "skill": round(_clamp(rng.gauss(0.5, 0.15) + 0.02 * len(events)), 2), "events": events[-8:], "grudges": grudges[:3],
    }
    life["memories"] = remember(rng, life)
    return life


def remember(rng: random.Random, life: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What they'd tell you, which isn't always what happened."""
    out = []
    for event in life["events"]:
        if event["age"] < 5 or rng.random() < 0.25:
            continue  # gone
        memory = {"year": event["year"], "about": event["what"]}
        # The young, and the ones who never talked it over, get it wrong most.
        if rng.random() < (0.45 if event["age"] < 11 else 0.2) + (0.15 if life["close"] < 0.35 else 0.0):
            memory["twist"], memory["wrong"] = rng.choice(TWISTS)
        out.append(memory)
    return out


PEOPLE = (("aunt", "ran the ticket window"), ("trainer", "taught them to take a fall"), ("friend", "wanted to be champion first"),
          ("teacher", "said there was more to life than the ring"), ("cousin", "knew where the money went"),
          ("old champion", "told them the stories, with the dull parts left out"), ("first love", "left town with a rival show"))
SMALL = ("Broke an arm on the practice ring and told nobody until supper.", "Won a school prize and the founder missed it.",
         "Drove the ring truck two states at sixteen.", "Kept a scrapbook of every card for four years.",
         "Refereed a match nobody else would.", "Quit for one summer and came back without explaining.",
         "Learned to tape ankles before learning to read a contract.", "Was booed by accident and rather liked it.")


def fill_in(life: Dict[str, Any], seed: int, names: List[str]) -> Dict[str, Any]:
    """A fuller life for someone who'll be played or met. Everything already in the sketch stays as it was."""
    if life.get("full"):
        return life
    rng = random.Random(f"{seed}:{life['name']}:{life['born']}")
    taken = {e["year"] for e in life["events"]}
    people = [{"name": name, "is": what, "why": f"{name.split()[0]} {why}", "hours": rng.randint(150, 2600)}
              for name, (what, why) in zip(names, rng.sample(PEOPLE, min(4, len(names), len(PEOPLE))))]
    # Closeness comes from the hours, not the title.
    for p in people:
        p["close"] = "one of their own" if p["hours"] > 1800 else "close" if p["hours"] > 700 else "known"
    small = []
    for say in rng.sample(SMALL, 4):
        year = life["born"] + rng.randint(8, 21)
        if year not in taken:
            taken.add(year)
            small.append({"year": year, "age": year - life["born"], "what": say, "kind": "small", "who": None, "true": True})
    return {**life, "events": sorted(life["events"] + small, key=lambda e: (e["year"], e["kind"])), "people": people, "full": True}


SHEET_VERSION = 1


def from_sheet(sheet: Dict[str, Any], now: int) -> Dict[str, Any]:
    """A life written elsewhere, checked and put in our shape. Raises ValueError saying what's wrong.

    ``{"version": 1, "name": ..., "born": ..., "relation": ..., "traits": {...}, "values": {...}, "events":
    [{"year", "what"}], "people": [{"name", "is", "hours"}], "memories": [{"year", "about", "wrong"?}]}``
    """
    if not isinstance(sheet, dict) or sheet.get("version") != SHEET_VERSION:
        raise ValueError(f"An heir sheet is version {SHEET_VERSION}.")
    name, born = str(sheet.get("name") or "").strip()[:80], sheet.get("born")
    if not name or not isinstance(born, int) or not now - 100 <= born <= now:
        raise ValueError("An heir needs a name and the year they were born.")
    relation = sheet.get("relation") if sheet.get("relation") in RELATIONS else "child"

    def numbers(raw: Any, keys: Any, default: float, high: float) -> Dict[str, float]:
        raw = raw if isinstance(raw, dict) else {}
        return {k: round(_clamp(float(raw[k]), 0, high), 2) if isinstance(raw.get(k), (int, float)) and not isinstance(
            raw.get(k), bool) else default for k in keys}

    def rows(raw: Any, limit: int) -> List[Dict[str, Any]]:
        return [r for r in raw if isinstance(r, dict)][:limit] if isinstance(raw, list) else []

    events = [{"year": e["year"], "age": e["year"] - born, "what": str(e.get("what") or "")[:240], "kind": "told", "who": None,
               "true": True} for e in rows(sheet.get("events"), 40) if isinstance(e.get("year"), int) and born <= e["year"] <= now]
    traits = numbers(sheet.get("traits"), TRAITS, 0.5, 1.0)
    return {
        "name": name, "gender": sheet.get("gender") if sheet.get("gender") in ("male", "female", "non_binary") else "non_binary",
        "born": born, "relation": relation, "traits": traits, "values": numbers(sheet.get("values"), FACTORS, 5.0, 10.0),
        "close": round(_clamp(float(sheet["close"])), 2) if isinstance(sheet.get("close"), (int, float)) else 0.6, "skill": 0.55,
        "events": sorted(events, key=lambda e: e["year"]), "grudges": [], "full": True, "from_sheet": True,
        "people": [{"name": str(p.get("name") or "")[:80], "is": str(p.get("is") or "someone")[:60], "why": "",
                    "hours": int(p["hours"]) if isinstance(p.get("hours"), int) else 0, "close": "close"} for p in rows(sheet.get("people"), 20)],
        "memories": [{"year": m.get("year") if isinstance(m.get("year"), int) else born, "about": str(m.get("about") or "")[:240],
                      **({"twist": "told", "wrong": str(m["wrong"])[:240]} if m.get("wrong") else {})}
                     for m in rows(sheet.get("memories"), 40)],
    }
