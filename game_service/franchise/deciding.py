"""How a franchise decides. One small rule set for every choice, at every length of time.

A choice is a list of :class:`Option`. Each option says what it gives on the
eight things a promoter can care about (:data:`FACTORS`, from -1 to 1), how
risky it is, and whether something rules it out. :func:`decide` weighs them
with the franchise's :class:`Guidance` and returns the pick together with
everything it considered and a sentence saying why.

There is no database here on purpose: the day-by-day game and the season
engine both decide through this module, so the same guidance means the same
thing in both.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence

FACTORS = ("money", "quality", "stars", "prestige", "loyalty", "youth", "growth", "tradition")
FACTOR_WORDS = {
    "money": "money", "quality": "match quality", "stars": "star power", "prestige": "prestige",
    "loyalty": "the locker room", "youth": "young talent", "growth": "growth", "tradition": "tradition",
}
DEFAULT_WEIGHT = 5
MAX_WEIGHT = 10
# Two promoters with the same guidance shouldn't be clones: a little of every pick is taste.
TASTE = 0.12


@dataclass(frozen=True)
class Option:
    """One thing the franchise could do."""
    key: str
    label: str
    gives: Mapping[str, float] = field(default_factory=dict)
    risk: float = 0.0
    move: Optional[str] = None  # what carries it out (game_service.franchise.moves)
    params: Mapping[str, Any] = field(default_factory=dict)
    blocked: Optional[str] = None  # why it can't be picked, in plain words


@dataclass(frozen=True)
class Weighed:
    option: Option
    score: Optional[float]  # None when it was ruled out
    parts: Mapping[str, float]


@dataclass(frozen=True)
class Decision:
    kind: str
    chosen: Optional[Option]
    weighed: List[Weighed]  # best first, then the ones ruled out
    reason: str

    def considered(self, limit: int = 6) -> List[Dict[str, Any]]:
        """What was weighed, small enough to keep."""
        rows = []
        for w in self.weighed[:limit]:
            row: Dict[str, Any] = {"key": w.option.key, "label": w.option.label}
            if w.score is not None:
                row["score"] = round(w.score, 2)
                row["for"] = [f for f, v in sorted(w.parts.items(), key=lambda i: -i[1]) if v > 0.05][:2]
                row["against"] = [f for f, v in sorted(w.parts.items(), key=lambda i: i[1]) if v < -0.05][:2]
            else:
                row["blocked"] = w.option.blocked
            rows.append(row)
        return rows


def weigh(option: Option, weights: Mapping[str, float], boldness: float,
          lean: Optional[Mapping[str, float]] = None) -> Dict[str, float]:
    """What each factor adds to this option's score. ``lean`` multiplies a factor, for a season's plan."""
    parts = {}
    for factor, value in option.gives.items():
        weight = float(weights.get(factor, DEFAULT_WEIGHT)) / DEFAULT_WEIGHT
        parts[factor] = weight * float(value) * (float(lean.get(factor, 1.0)) if lean else 1.0)
    if option.risk:
        parts["risk"] = -float(option.risk) * (1.0 - float(boldness) / MAX_WEIGHT)
    return parts


def decide(kind: str, options: Sequence[Option], weights: Mapping[str, float], boldness: float,
           rng: random.Random, lean: Optional[Mapping[str, float]] = None, tell: bool = True) -> Decision:
    """Pick the best option that isn't ruled out. ``chosen`` is None when every one is.

    ``tell`` False makes the same pick and keeps nothing about it, for runs of a million seasons.
    """
    if not tell:
        return Decision(kind, _pick(options, weights, boldness, rng, lean), [], "")
    open_, shut = [], []
    for option in options:
        if option.blocked:
            shut.append(Weighed(option, None, {}))
            continue
        parts = weigh(option, weights, boldness, lean)
        open_.append(Weighed(option, sum(parts.values()) + rng.random() * TASTE, parts))
    open_.sort(key=lambda w: (-w.score, w.option.key))
    chosen = open_[0].option if open_ else None
    return Decision(kind, chosen, open_ + shut, explain(open_, shut))


def _pick(options: Sequence[Option], weights: Mapping[str, float], boldness: float, rng: random.Random,
          lean: Optional[Mapping[str, float]]) -> Optional[Option]:
    """What :func:`decide` would choose. The same sums in the same order, so the answer never differs."""
    best, top, care = None, 0.0, 1.0 - float(boldness) / MAX_WEIGHT
    for option in options:
        if option.blocked:
            continue
        score = 0
        for factor, value in option.gives.items():
            score += float(weights.get(factor, DEFAULT_WEIGHT)) / DEFAULT_WEIGHT * float(value) * (float(lean.get(factor, 1.0)) if lean else 1.0)
        if option.risk:
            score += -float(option.risk) * care
        score += rng.random() * TASTE
        if best is None or score > top or score == top and option.key < best.key:
            best, top = option, score
    return best


def _and(words: Sequence[str]) -> str:
    return " and ".join(words)


def explain(open_: Sequence[Weighed], shut: Sequence[Weighed]) -> str:
    """Why the first one won, in a sentence or two."""
    if not open_:
        return f"Nothing was possible: {shut[0].option.blocked}." if shut else "There was nothing to choose."
    best = open_[0]
    for_ = [FACTOR_WORDS[f] for f, v in sorted(best.parts.items(), key=lambda i: -i[1])
            if v > 0.05 and f in FACTOR_WORDS][:2]
    against = [FACTOR_WORDS[f] for f, v in sorted(best.parts.items(), key=lambda i: i[1])
               if v < -0.05 and f in FACTOR_WORDS][:1]
    if for_:
        text = f"Best for {_and(for_)}"
        if against:
            text += f", at some cost to {against[0]}"
    elif against:
        text = f"The least harm to {against[0]}" if len(open_) > 1 else f"It costs {against[0]}, but nothing else was open"
    else:
        text = "Nothing else was clearly better"
    if len(open_) > 1:
        text += f". Next best: {open_[1].option.label}"
    if shut:
        first = shut[0].option
        more = f" and {len(shut) - 1} more" if len(shut) > 1 else ""
        text += f". Ruled out: {first.label} ({first.blocked}){more}"
    return text + "."
