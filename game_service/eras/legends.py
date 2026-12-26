"""The Hall of Fame, and what happens to its stories over a thousand years.

Every legend is kept twice: what happened, and what people say. The second one
drifts. The numbers grow, houses get swapped, two people become one. The first
one never changes, so the gap can always be seen.
"""

from __future__ import annotations

import random
from typing import Any, Dict

MAX_LEGENDS = 120
# How a story is told as it ages. Which of the tellings a legend gets never changes: it follows from who they were.
STAGES = (
    (0, ("{name} won {reigns} titles for {house}.",)),
    (120, ("{name} won {reigns} titles for {house}, and nobody ever saw them lose clean.",
           "{name} had {reigns} titles and a bad knee, and {house} never told anyone about the knee.",
           "At {house} they still say {name} won {reigns} titles, and add one every winter.")),
    (500, ("They say {name} held every belt there was, for {house} or against it.",
           "{name} is what they shout at {house} when somebody won't stay down.",
           "There's a hold called the {last}. Nobody at {house} agrees on how it went.")),
    (2000, ("{name} was the first champion. Houses still argue over whose.",
            "{name} gave the referee their name, some say, and that's why there is one.",
            "Children are told {name} is still under the ring, holding it up.")),
    (10000, ("Before there were houses there was {name}, who wrestled the dark and won.",
             "{name} drew the first square and stood in it.",
             "The four posts have names. {name} is the one nobody leans on.")),
)


def enshrine(x: Any, p: Any) -> None:
    house = x.s.house(p.house)
    if house is None and p.school is not None:
        house = x.s.house(p.school)
    name = house.name if house is not None else "no house at all"
    if house is not None:
        house.hall += 1
    row = {
        "id": p.id, "name": p.name, "year": x.year, "worth": round(p.peak + p.reigns * 6 + p.wins / 10, 1),
        "true": {"debut": p.debut, "retired": x.year, "reigns": p.reigns, "wins": p.wins, "peak": round(p.peak), "house": name,
                 "parent": p.parent},
        "told": {"reigns": p.reigns, "house": name, "with": None},
    }
    row["tale"] = tell(row, x.year)
    x.s.legends.append(row)
    x.s.totals["legends"] = x.s.totals.get("legends", 0) + 1
    x.say(f"{p.name} goes into the Hall of Fame.", 2, [house.id] if house is not None else [])
    if len(x.s.legends) > MAX_LEGENDS:
        # The great are remembered longest. Age costs a name a little every year.
        x.s.legends.remove(min(x.s.legends, key=lambda r: (r["worth"] - (x.year - r["year"]) ** 0.5 * 0.9, r["id"])))


def tell(row: Dict[str, Any], year: int) -> str:
    age = year - row["year"]
    tellings = [texts for since, texts in STAGES if age >= since][-1]
    line = tellings[row["id"] % len(tellings)].format(name=row["name"], last=row["name"].split()[-1],
                                                      **{k: row["told"][k] for k in ("reigns", "house")})
    return f"{line} Some say {row['told']['with']} was the same person." if row["told"]["with"] else line


def drift(state: Any, rng: random.Random) -> None:
    """A generation passes, and the stories move a little further from what happened."""
    names = [h.name for h in state.houses]
    for row in state.legends:
        told = row["told"]
        roll = rng.random()
        if roll < 0.16:
            told["reigns"] = min(99, told["reigns"] + rng.randint(1, 2))
        elif roll < 0.2 and state.year - row["year"] > 100:
            told["house"] = rng.choice(names)
        elif roll < 0.215 and state.year - row["year"] > 300 and told["with"] is None and len(state.legends) > 1:
            told["with"] = rng.choice([r["name"] for r in state.legends if r is not row])
        row["tale"] = tell(row, state.year)
