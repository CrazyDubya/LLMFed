"""What a world needs that its own rules can't give it.

A world can change its laws all it likes (:mod:`game_service.eras.laws`), but
only within the numbers the game has. When it has voted on the same trouble
:data:`ENOUGH` times and the trouble still comes back, or a law broke the world,
or nothing would mend it, that's worth a person's attention: maybe the game is
missing something. It's written down here as a wish.

A wish is words, never code. Nothing in a running world can change the
program, the server, its budget or its safeguards. The host can copy a wish
out as a request, and what becomes of it is decided the way any other change
to the game is: as a draft someone reads first.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from game_service.eras.state import State, say_year

ENOUGH = 5
KEEP = 12

# trouble: (what to call it, what the game could grow)
MISSING = {
    "blood": ("Safer ways to be spectacular", "Match kinds that thrill without hurting anyone, or doctors with a say in who wrestles."),
    "boredom": ("Something nobody has seen", "New match kinds, new kinds of show, or a style of wrestling the game doesn't have."),
    "greed": ("A way to share what the big houses earn", "Shared gates, a common fund, or a draft that gives the weakest first pick."),
    "silence": ("New places to find an audience", "Tours, new regions, or a second crowd that wants something different."),
    "machine": ("A new way to reach people", "A broadcast the game doesn't have, with its own money, tastes and dangers."),
    "rootless": ("Titles and customs that mean more", "Ceremonies, eras for each belt, or a museum the living can visit."),
    "unrest": ("A real voice for the wrestlers", "A union that bargains, strikes with terms, or wrestlers who own their house."),
}


def _add(state: State, wish: Dict[str, Any]) -> None:
    old = next((w for w in state.wishes if w["title"] == wish["title"]), None)
    if old is not None:
        # The same wish again: stronger, not another one.
        old.update(year=wish["year"], tried=wish["tried"], times=old["times"] + 1)
        return
    state.wishes.append({"times": 1, "first": wish["year"], **wish})
    del state.wishes[:-KEEP]


def note(state: State, trouble: str, year: int, change: Optional[Dict[str, Any]]) -> None:
    """The houses voted on this trouble. After enough times it becomes a wish."""
    tried = state.tried.setdefault(trouble, [])
    tried.append({"year": year, "did": "nothing" if change is None else f"{SAID[change['act']]} {change['name']}"})
    if len(tried) >= ENOUGH and trouble in MISSING:
        title, could = MISSING[trouble]
        _add(state, {"title": title, "trouble": trouble, "year": year, "could": could, "tried": tried[-ENOUGH:],
                     "why": f"The houses met about this {ENOUGH} times since {say_year(tried[0]['year'])}, and it keeps coming back."})
        state.tried[trouble] = []


SAID = {"add": "made", "extend": "went further with", "strike": "struck down"}


def undone(state: State, watch: Dict[str, Any], problem: str) -> None:
    law = watch["law"]["name"]
    _add(state, {"title": f"A way for {law} to work", "trouble": "law", "year": watch["year"], "tried": [{"year": watch["year"], "did": f"made {law}"}],
                 "why": f"The houses wanted it and it broke the world. {problem}",
                 "could": "Look at what the law changes, and whether the game needs a limit or a cushion there."})


def stuck(state: State, year: int, problem: str) -> None:
    _add(state, {"title": "This world can't go on", "trouble": "stuck", "year": year, "tried": [{"year": year, "did": "tore up every law and started again"}],
                 "why": f"{problem} Nothing it could do about it held.", "could": "Look at the seasons just before it stopped."})


def request(wish: Dict[str, Any], run_name: str) -> str:
    """The wish as plain text, to hand to whoever changes the game."""
    tried: List[str] = [f"- {say_year(t['year'])}: they {'did nothing' if t['did'] == 'nothing' else t['did']}" for t in wish["tried"]]
    return "\n".join([
        wish["title"], "", f"From \"{run_name}\", {say_year(wish['year'])}. Asked {wish['times']} time{'' if wish['times'] == 1 else 's'} since {say_year(wish['first'])}.", "",
        wish["why"], "", "What they tried:", *tried, "", f"What might help: {wish['could']}", "",
        "Any change should come as a draft for a person to read, with tests, and should leave worlds that don't use it exactly as they are.",
    ])
