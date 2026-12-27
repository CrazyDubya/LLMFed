"""One stretch of a long run, done away from the web server.

:func:`stretch` takes plain data and gives plain data back, so it can run in
another process. It also decides what's worth keeping: every season for the
last :data:`SEASONS` years of the run, a page for each generation for the
:data:`GENERATIONS` years before that, and the eras for all of it.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from game_service.eras import engine
from game_service.eras.state import State, from_dict, to_dict

SEASONS = 1000
GENERATIONS = 10_000
STOPS = {
    "handover": "When my franchise changes hands",
    "fall": "When my franchise closes",
    "era": "When an era ends",
}


def grain(year: int, end: int) -> str:
    """How closely ``year`` is remembered by a run that ends at ``end``."""
    return "season" if year >= end - SEASONS else "generation" if year >= end - GENERATIONS else "era"


def condense(pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Twenty-five seasons in one page: what people still talk about."""
    first, last = pages[0], pages[-1]
    news = sorted(({"year": p["year"], **n} for p in pages for n in p["news"]), key=lambda n: (-n["weight"], n["year"]))[:12]
    tops: Dict[str, int] = {}
    for p in pages:
        if p["standings"]:
            tops[p["standings"][0]["name"]] = tops.get(p["standings"][0]["name"], 0) + 1
    big = sorted((d | {"year": p["year"], "options": []} for p in pages for d in p["decisions"]), key=lambda d: (-d["weight"], d["year"]))[:20]
    return {
        "kind": "generation", "year": first["year"], "to": last["year"], "era": last["era"], "news": sorted(news, key=lambda n: n["year"]),
        "on_top": max(tops, key=lambda n: (tops[n], n)) if tops else None, "standings": last["standings"], "champions": last["champions"],
        "handovers": [h for p in pages for h in p["handovers"]], "decisions": big, "decided": sum(p["decided"] for p in pages),
    }


def _stopper(stops: Dict[str, List[int]]) -> Any:
    def stop(state: State, page: Dict[str, Any]) -> Optional[str]:
        for h in page["handovers"]:
            if h["house"] in stops.get("handover", ()) and h["why"] != "came of age":
                return f"{h['house_name']} passes from {h['from']} to {h['to']}."
        for house in state.houses:
            if house.fallen == page["year"] and house.id in stops.get("fall", ()):
                return f"{house.name} has closed its doors."
        if stops.get("era") and page.get("change"):
            return f"{state.era.name} begins."
        return None
    return stop if any(stops.values()) else None


def stretch(raw: Dict[str, Any], end: int, seconds: float = 4.0, stops: Optional[Dict[str, List[int]]] = None,
            loose: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Play towards season ``end`` for about ``seconds``.

    ``loose`` holds the seasons of a generation the last stretch left unfinished. Returns the new state, the pages to
    keep, ``undo`` (drop kept pages from this year on, before adding these) and why it ended, if it did.
    """
    state, began, stop = from_dict(raw), time.monotonic(), _stopper(stops or {})
    keep: List[Dict[str, Any]] = []
    waiting = list(loose or [])
    out: Dict[str, Any] = {"undo": None, "stopped": None, "stuck": None}

    def bind(everything: bool) -> None:
        """Turn whole generations into pages, once no law is on trial that could still take them back."""
        nonlocal waiting
        while waiting:
            last = (waiting[0]["year"] + engine.GENERATION - 1) // engine.GENERATION * engine.GENERATION
            if waiting[-1]["year"] < last and not everything:
                return
            keep.append(condense([p for p in waiting if p["year"] <= last]))
            waiting = [p for p in waiting if p["year"] > last]

    try:
        while state.year < end and not out["stopped"]:
            for page in engine.run(state, 1, detail_from=end - engine.FULL_DETAIL, stop=stop):
                year, kind = page["year"], page["kind"]
                if kind == "season":
                    how = grain(year, end)
                    if how != "era":
                        (keep if how == "season" else waiting).append(page)
                    continue
                if kind == "stopped":
                    out["stopped"] = page["why"]
                    continue
                if kind == "undo":
                    keep = [p for p in keep if p.get("to", p["year"]) < year]
                    waiting = [p for p in waiting if p["year"] < year]
                    out["undo"] = year if out["undo"] is None else min(out["undo"], year)
                keep.append(page)
            if state.watch is None:
                bind(grain(state.year, end) == "season")
                if time.monotonic() - began > seconds:
                    break
    except engine.Stuck as stuck:
        out["stuck"] = {"year": stuck.year, "problem": stuck.problem, "tries": stuck.tries}
    if state.year >= end or out["stopped"] or out["stuck"]:
        bind(True)
    return {**out, "state": to_dict(state), "pages": keep, "loose": waiting}
