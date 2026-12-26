"""Things nobody planned: a closed hall, a scandal, a crash, a generation of naturals.

Each one hits every house or one of them, and each house picks its own way
through, on its own guidance. What they pick is remembered long after the
trouble is gone, in their money, their crowd and the people who stayed.
"""

from __future__ import annotations

from typing import Any, Dict, List

from game_service.eras import season
from game_service.eras.state import House
from game_service.franchise.deciding import Option

# Answers: key: (label, what it offers, risk, {what it does}). Effects are shares of the house's own size, except mood and prestige.
SHOCKS: Dict[str, Dict[str, Any]] = {
    "closed": {"say": "The halls are ordered shut for the season.", "wide": True, "odds": 1.0, "answers": {
        "empty": ("Wrestle in an empty hall for the cameras", {"growth": 0.4, "quality": 0.3, "money": -0.15}, 0.2, {"cash": -0.1, "fans": -0.03}),
        "pay": ("Shut down and pay everyone anyway", {"loyalty": 0.9, "money": -0.55, "tradition": 0.2}, 0.1, {"cash": -0.3, "fans": -0.12, "mood": 18}),
        "cut": ("Shut down and let people go", {"money": 0.55, "loyalty": -0.7}, 0.1, {"cash": 0.02, "fans": -0.15, "mood": -16, "lose": 0.3})}},
    "crash": {"say": "Nobody has money to spend.", "wide": True, "odds": 1.2, "answers": {
        "cheap": ("Halve the price at the door", {"growth": 0.5, "loyalty": 0.3, "money": -0.35}, 0.1, {"cash": -0.18, "fans": 0.08}),
        "hold": ("Hold the price and wait it out", {"money": 0.15, "prestige": 0.35, "growth": -0.2}, 0.2, {"cash": -0.1, "fans": -0.12, "prestige": 1}),
        "small": ("Go back to small halls", {"tradition": 0.55, "money": 0.2, "stars": -0.3}, 0.05, {"cash": -0.02, "fans": -0.08, "mood": -3})}},
    "craze": {"say": "Everyone is watching something else this year.", "wide": True, "odds": 1.0, "answers": {
        "copy": ("Copy it", {"growth": 0.55, "stars": 0.2, "tradition": -0.6}, 0.45, {"fans": 0.06, "prestige": -4}),
        "join": ("Put on a show together with it", {"stars": 0.5, "money": 0.2, "tradition": -0.2}, 0.3, {"fans": 0.02, "cash": 0.03, "prestige": -1}),
        "ignore": ("Carry on as always", {"tradition": 0.6, "quality": 0.25, "growth": -0.25}, 0.0, {"fans": -0.1, "prestige": 2})}},
    "naturals": {"say": "A generation of naturals comes of age.", "wide": True, "odds": 0.9, "answers": {
        "scout": ("Send everyone out to find them", {"youth": 0.9, "money": -0.25}, 0.15, {"cash": -0.06, "gifts": 2}),
        "wait": ("Wait and buy the ones who make it", {"money": 0.35, "stars": 0.35, "youth": -0.2}, 0.1, {"gifts": 0}),
        "one": ("Look for one, and get it right", {"quality": 0.45, "youth": 0.45, "tradition": 0.15, "money": -0.1}, 0.05, {"cash": -0.03, "gifts": 1})}},
    "strike": {"say": "The wrestlers won't work without better pay.", "wide": True, "odds": 1.0, "answers": {
        "pay": ("Pay them", {"loyalty": 0.75, "money": -0.5}, 0.05, {"cash": -0.2, "mood": 16}),
        "break": ("Bring in people who will work", {"money": 0.45, "youth": 0.2, "loyalty": -0.9}, 0.4, {"cash": -0.03, "fans": -0.06, "mood": -22}),
        "wait": ("Wait for them to come back", {"money": 0.2, "tradition": 0.2, "growth": -0.4}, 0.2, {"cash": -0.12, "fans": -0.1, "mood": -4})}},
    "scandal": {"say": "Somebody talks about what goes on at {house}.", "wide": False, "odds": 2.2, "answers": {
        "clean": ("Tell all of it", {"loyalty": 0.55, "prestige": 0.2, "money": -0.2, "quality": 0.1}, 0.15, {"cash": -0.05, "fans": -0.05, "prestige": -2, "mood": 8}),
        "cover": ("Say nothing", {"money": 0.4, "stars": 0.25, "tradition": 0.2, "loyalty": -0.4}, 0.6, {"gamble": (0.55, {"fans": -0.2, "prestige": -12, "mood": -14})}),
        "blame": ("Blame somebody and let them go", {"prestige": 0.35, "money": 0.2, "loyalty": -0.65}, 0.3, {"fans": -0.03, "mood": -12, "lose": 0.08})}},
    "fire": {"say": "{house}'s home hall burns down.", "wide": False, "odds": 1.4, "answers": {
        "rebuild": ("Rebuild it the way it was", {"tradition": 0.9, "loyalty": 0.3, "money": -0.45}, 0.05, {"cash": -0.25, "prestige": 3, "mood": 6}),
        "bigger": ("Build something bigger", {"growth": 0.8, "prestige": 0.35, "money": -0.6}, 0.45, {"cash": -0.4, "fans": 0.12}),
        "road": ("Go on the road for good", {"money": 0.4, "growth": 0.25, "tradition": -0.65}, 0.2, {"cash": 0.05, "fans": -0.04, "mood": -5})}},
    "stolen": {"say": "{house}'s oldest belt is stolen.", "wide": False, "odds": 1.0, "answers": {
        "new": ("Have another made and say so", {"quality": 0.2, "growth": 0.2, "money": 0.05}, 0.05, {"cash": -0.01, "prestige": -2}),
        "hunt": ("Stop everything and find it", {"tradition": 0.95, "prestige": 0.3, "money": -0.3}, 0.3, {"cash": -0.08, "fans": 0.03, "prestige": 2}),
        "story": ("Make it the story of the year", {"stars": 0.55, "growth": 0.35, "tradition": -0.35}, 0.35, {"fans": 0.07, "prestige": -3})}},
}
ODDS = 0.075


def strike(x: Any, order: List[House]) -> None:
    """Maybe something happens this year. Every house it touches decides what to do."""
    rng = x.rng
    if not order or rng.random() > ODDS:
        return
    kinds = sorted(SHOCKS)
    kind = rng.choices(kinds, [SHOCKS[k]["odds"] for k in kinds])[0]
    shock = SHOCKS[kind]
    hit = order if shock["wide"] else [rng.choice(order)]
    x.say(shock["say"].format(house=hit[0].name), 5 if shock["wide"] else 4, [h.id for h in hit] if not shock["wide"] else [])
    x.s.totals["shocks"] = x.s.totals.get("shocks", 0) + 1
    chose: Dict[str, List[str]] = {}
    for h in hit:
        broke = h.cash < 0
        picked = x.decide(h, "shock", [Option(k, label, gives, risk, blocked="there isn't the money" if broke and does.get("cash", 0) <= -0.25 else None)
                                       for k, (label, gives, risk, does) in shock["answers"].items()], weight=5, matters=True)
        chose.setdefault(picked.label, []).append(h.name)
        effect(x, h, shock["answers"][picked.key][3])
    if shock["wide"]:
        words = "; ".join(f"{label.lower()}: {', '.join(names)}" for label, names in sorted(chose.items(), key=lambda i: -len(i[1])))
        x.say(f"How they met it: {words}.", 4)
    else:
        x.say(f"{hit[0].name}'s answer: {next(iter(chose)).lower()}.", 3, [hit[0].id])


def effect(x: Any, h: House, does: Dict[str, Any]) -> None:
    roster, year_money = x.rosters[h.id], h.fans * season.SPEND
    h.cash += does.get("cash", 0.0) * year_money
    h.fans = max(5.0, h.fans * (1 + does.get("fans", 0.0)))
    h.prestige = max(0.0, min(100.0, h.prestige + does.get("prestige", 0.0)))
    for p in roster:
        p.mood += does.get("mood", 0.0) * (1.3 if p.ego > 60 else 1.0)
    for p in sorted(roster, key=lambda p: (p.star, p.id))[:int(len(roster) * does.get("lose", 0.0))]:
        if len(roster) > 7:
            roster.remove(p)
            p.house, p.pay = None, 0.0
            p.grudge = h.id if p.ego > 55 else p.grudge
            x.free.append(p)
    for _ in range(does.get("gifts", 0)):
        found = season.new_person(x.s, x.rng, x.year, house=h)
        found.ceiling = min(99.0, max(found.ceiling, x.rng.uniform(82, 97)))
        x.s.people.append(found)
        x.by_id[found.id] = found
        roster.append(found)
    if "gamble" in does:
        odds, worse = does["gamble"]
        if x.rng.random() < odds:
            x.say(f"It comes out anyway, and {h.name} pays for keeping quiet.", 3, [h.id])
            effect(x, h, worse)
