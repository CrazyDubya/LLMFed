"""Running order advisor: reorder a card's matches for the best flow, main event kept last.

Works from a forecast's mid star ratings and scores an order with the same
card-psychology bonus the show itself uses (a strong opener, the main event
the best match, a build through the middle, no flat card). The booker's main
event (the last match on the card) stays last. Promos and other segments keep
their slots; only matches move among the match slots. Matches without a
forecast rating stay where they are.

Up to ``EXACT_LIMIT`` movable matches every order is tried; above that each
movable match is tried as the opener with the rest rising toward the main
event. Among orders with the same bonus the stronger opener wins, then the
order closest to the current one.
"""

from __future__ import annotations

from itertools import permutations
from typing import Dict, List, Optional

from game_service.show_simulation_service import _calculate_card_psychology_bonus

EXACT_LIMIT = 7


def _displacement(order: List[str], index: Dict[str, int]) -> int:
    """How far an order moves the matches from where they are now (``index``: match -> place)."""
    return sum(abs(i - index[sid]) for i, sid in enumerate(order))


def advise(segments: List[Dict], forecast_rows: List[Dict]) -> Optional[Dict]:
    """``segments``: the card in order, each ``{"id", "is_match"}``. ``forecast_rows``: the forecast's matches."""
    rating = {r["segment_id"]: r["rating"]["mid"] for r in forecast_rows if r.get("rating")}
    names = {r["segment_id"]: " vs ".join(r.get("wrestlers") or []) for r in forecast_rows}
    match_slots = [i for i, s in enumerate(segments) if s["is_match"]]
    if len(match_slots) < 3:
        return None
    match_ids = [segments[i]["id"] for i in match_slots]
    main = match_ids[-1]
    fixed = {i for i, sid in enumerate(match_ids[:-1]) if sid not in rating}
    movable = [sid for i, sid in enumerate(match_ids[:-1]) if i not in fixed]
    if len(movable) < 2 or main not in rating:
        return None

    def build(order: List[str]) -> List[str]:
        it = iter(order)
        return [match_ids[i] if i in fixed else next(it) for i in range(len(match_ids) - 1)] + [main]

    def bonus(seq: List[str]) -> float:
        return _calculate_card_psychology_bonus([rating[s] for s in seq if s in rating])

    current = match_ids
    place = {sid: i for i, sid in enumerate(current)}

    def key(seq: List[str]):
        return (bonus(seq), rating.get(seq[0], 0.0), -_displacement(seq, place))

    if len(movable) <= EXACT_LIMIT:
        candidates = (build(list(p)) for p in permutations(movable))
    else:
        candidates = (build([o] + sorted((s for s in movable if s != o), key=lambda s: rating[s])) for o in movable)
    best = max(candidates, key=key)
    if key(current) >= key(best):
        best = current

    order = [s["id"] for s in segments]
    for slot, sid in zip(match_slots, best):
        order[slot] = sid
    return {"segment_order": order, "matches": [names.get(s, "?") for s in best],
            "flow_bonus_now": bonus(current), "flow_bonus_after": bonus(best), "changed": best != current}
