"""A promoter's orders for Draft my card, worked into the drafted card.

The booker drafts as usual, then the card is changed as little as it takes:

- ``keep_off``: not on this show at all;
- ``must_use``: on the card somewhere;
- ``keep_apart``: never in the same match;
- ``winners``: on the card, and booked to win;
- ``matches``: how many matches the show has.

Champions stay in their title matches and a request you granted stays as it
was asked. An order that can't be met is reported, never guessed at.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

MAX_MATCHES = 12


@dataclass
class Orders:
    must_use: List[str] = field(default_factory=list)
    keep_off: List[str] = field(default_factory=list)
    keep_apart: List[Tuple[str, str]] = field(default_factory=list)
    winners: List[str] = field(default_factory=list)
    matches: Optional[int] = None

    def __bool__(self) -> bool:
        return bool(self.must_use or self.keep_off or self.keep_apart or self.winners or self.matches)


class _Card:
    def __init__(self, segments: List[dict], orders: Orders, roster: Sequence, can_share: Callable, holders: Dict[str, str]):
        self.segments, self.orders, self.can_share, self.holders = segments, orders, can_share, holders
        self.people = {w.id: w for w in roster}
        self.wanted: Set[str] = {*orders.must_use, *orders.winners}
        self.missed: List[str] = []

    # -- looking at the card
    @property
    def matches(self) -> List[dict]:
        return [s for s in self.segments if s["kind"] == "match"]

    def ids(self, match: dict) -> List[str]:
        return [p["id"] for p in match["participants"]]

    def on_card(self) -> Set[str]:
        return {i for m in self.matches for i in self.ids(m)}

    def reserves(self) -> List[str]:
        used = {*self.on_card(), *self.orders.keep_off}
        return [i for i in self.people if i not in used]

    def name(self, wrestler_id: str) -> str:
        person = self.people.get(wrestler_id)
        return person.name if person else "Someone you named"

    def fits(self, ids: Sequence[str]) -> bool:
        """May these people share a match under the orders and the world's rules?"""
        group = set(ids)
        if any({a, b} <= group for a, b in self.orders.keep_apart) or len(group & set(self.orders.winners)) > 1:
            return False
        return len(group) == len(ids) and all(i in self.people for i in ids) and \
            self.can_share([self.people[i] for i in ids])

    def movable(self, match: dict, wrestler_id: str) -> bool:
        return not match.get("request_id") and self.holders.get(match.get("championship_id") or "") != wrestler_id

    # -- changing it
    def replace(self, match: dict, old: str, new: str) -> None:
        for i, person in enumerate(match["participants"]):
            if person["id"] == old:
                match["participants"][i] = {"id": new, "name": self.name(new)}
        if match["planned_winner_id"] == old:
            self.set_winner(match, new)
        match["reason"] = "Changed to follow your orders."

    def set_winner(self, match: dict, wrestler_id: str) -> None:
        match["planned_winner_id"], match["planned_winner_name"] = wrestler_id, self.name(wrestler_id)
        if match["planned_finish"] in ("disqualification", "count_out"):
            match["planned_finish"] = "pinfall"

    def with_new(self, match: dict, old: str, new: str) -> List[str]:
        return [new if i == old else i for i in self.ids(match)]

    def move_out(self, match: dict, person: str, reserves_only: bool = False) -> bool:
        """Get someone out of a match: for a reserve if one fits, or by trading places with another match."""
        for new in self.reserves():
            if self.fits(self.with_new(match, person, new)):
                self.replace(match, person, new)
                return True
        if reserves_only:
            return False
        for other in self.matches:
            if other is match:
                continue
            for swap in self.ids(other):
                if self.movable(other, swap) and self.fits(self.with_new(match, person, swap)) \
                        and self.fits(self.with_new(other, swap, person)):
                    self.replace(match, person, swap)
                    self.replace(other, swap, person)
                    return True
        return False

    def add_match(self, first: str) -> bool:
        foe = next((i for i in self.reserves() if i != first and self.fits([first, i])), None)
        if foe is None:
            return False
        best = max((first, foe), key=lambda i: self.people[i].popularity or 0)
        match = {
            "kind": "match", "participants": [{"id": i, "name": self.name(i)} for i in (first, foe)],
            "match_type": "singles", "stipulation": None, "is_title_match": False, "championship_id": None,
            "championship_name": None, "planned_winner_id": best, "planned_winner_name": self.name(best),
            "planned_finish": "pinfall", "request_id": None, "reason": "Added to follow your orders.",
        }
        self.segments.insert(0, match)
        return True

    # -- the orders, in turn
    def keep_off(self) -> None:
        off = set(self.orders.keep_off)
        self.segments[:] = [s for s in self.segments if s["kind"] == "match" or s["wrestler_id"] not in off]
        for match in self.matches:
            for person in [i for i in self.ids(match) if i in off]:
                if not self.move_out(match, person, reserves_only=True):
                    self.segments.remove(match)
                    break
                if self.holders.get(match.get("championship_id") or "") == person:
                    match.update(is_title_match=False, championship_id=None, championship_name=None)

    def length(self) -> None:
        want = self.orders.matches
        if not want:
            return
        while len(self.matches) > want:
            spare = next((m for m in self.matches if not m["is_title_match"] and not m.get("request_id")
                          and not self.wanted & set(self.ids(m))), None) or \
                next((m for m in self.matches if not self.wanted & set(self.ids(m))), None)
            if spare is None:
                break
            self.segments.remove(spare)
        while len(self.matches) < want:
            if not any(self.add_match(i) for i in self.reserves()):
                break
        if len(self.matches) != want:
            self.missed.append(f"You asked for {want} matches; this card has {len(self.matches)}.")

    def must_use(self) -> None:
        for person in [i for i in [*self.orders.winners, *self.orders.must_use] if i not in self.on_card()]:
            if person not in self.people or person in self.orders.keep_off:
                self.missed.append(f"{self.name(person)} can't wrestle on this show.")
                continue
            if not self.orders.matches and self.add_match(person):
                continue
            if not self._squeeze_in(person):
                self.missed.append(f"There was no match to put {self.name(person)} in.")

    def _squeeze_in(self, person: str) -> bool:
        for match in self.matches:
            for old in sorted(self.ids(match), key=lambda i: self.people[i].popularity or 0 if i in self.people else 0):
                if old not in self.wanted and self.movable(match, old) and self.fits(self.with_new(match, old, person)):
                    self.replace(match, old, person)
                    return True
        return False

    def keep_apart(self) -> None:
        pairs = [tuple(p) for p in self.orders.keep_apart]
        winners = self.orders.winners
        pairs += [(a, b) for i, a in enumerate(winners) for b in winners[i + 1:]]
        for a, b in pairs:
            for match in self.matches:
                if not {a, b} <= set(self.ids(match)):
                    continue
                if not any(self.movable(match, i) and self.move_out(match, i) for i in (b, a)):
                    self.missed.append(f"{self.name(a)} and {self.name(b)} are still in a match together.")

    def pick_winners(self) -> None:
        for person in self.orders.winners:
            for match in self.matches:
                if person in self.ids(match) and match["planned_winner_id"] not in \
                        [w for w in self.orders.winners if w != person and w in self.ids(match)]:
                    self.set_winner(match, person)


def apply(segments: List[dict], orders: Orders, roster: Sequence, can_share: Callable,
          holders: Optional[Dict[str, str]] = None) -> List[str]:
    """Work the orders into ``segments`` (changed in place). Returns what couldn't be done, in words.

    ``roster`` is everyone who could wrestle, best first; ``holders`` maps each title to its champion.
    """
    card = _Card(segments, orders, roster, can_share, holders or {})
    card.keep_off()
    card.keep_apart()
    card.must_use()
    card.length()
    card.keep_apart()
    card.pick_winners()
    return list(dict.fromkeys(card.missed))
