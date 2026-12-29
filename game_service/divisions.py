"""Men's, women's and open divisions.

Every wrestler has a gender (``male``, ``female`` or ``non_binary``) and every
championship a division (``men``, ``women`` or ``open``). A world's
``intergender`` setting decides who may share a match:

* intergender off (the default): men face men and women face women; a
  non-binary wrestler may face anyone, since the open division is theirs;
* intergender on: anyone may face anyone.

A title only goes to someone its division fits: ``open`` titles to anyone,
``men`` titles to men, ``women`` titles to women. A title can also have a weight
limit (``weights``). Worlds made before divisions
existed keep every title ``open`` and every wrestler ``male``, so nothing
changes for them.
"""

from __future__ import annotations

from typing import Iterable, List, Optional, Sequence

from game_service import weights

MALE, FEMALE, NON_BINARY = "male", "female", "non_binary"
GENDERS = (MALE, FEMALE, NON_BINARY)

MEN, WOMEN, OPEN = "men", "women", "open"
DIVISIONS = (MEN, WOMEN, OPEN)

INTERGENDER_KEY = "intergender"
WOMEN_SHARE_KEY = "women_share"
DEFAULT_INTERGENDER = False
DEFAULT_WOMEN_SHARE = 0.4

PRONOUNS = {MALE: "he/him", FEMALE: "she/her", NON_BINARY: "they/them"}


class DivisionError(ValueError):
    """A booking that the world's division rules do not allow."""


def gender_of(wrestler) -> str:
    g = (getattr(wrestler, "gender", None) or MALE).lower()
    return g if g in GENDERS else MALE


def pronouns(wrestler) -> str:
    return PRONOUNS[gender_of(wrestler)]


def division_of(championship) -> str:
    d = (getattr(championship, "division", None) or OPEN).lower()
    return d if d in DIVISIONS else OPEN


def intergender(world) -> bool:
    config = (getattr(world, "world_config", None) or {}) if world is not None else {}
    value = config.get(INTERGENDER_KEY)
    return DEFAULT_INTERGENDER if value is None else bool(value)


def women_share(world) -> float:
    config = (getattr(world, "world_config", None) or {}) if world is not None else {}
    try:
        value = float(config.get(WOMEN_SHARE_KEY, DEFAULT_WOMEN_SHARE))
    except (TypeError, ValueError):
        value = DEFAULT_WOMEN_SHARE
    return max(0.0, min(1.0, value))


def can_face(a, b, mixed: bool) -> bool:
    """May wrestlers ``a`` and ``b`` be in the same match?"""
    if mixed:
        return True
    ga, gb = gender_of(a), gender_of(b)
    return ga == gb or NON_BINARY in (ga, gb)


def can_share_match(wrestlers: Sequence, mixed: bool) -> bool:
    if mixed:
        return True
    binary = {gender_of(w) for w in wrestlers} - {NON_BINARY}
    return len(binary) <= 1


def fits_title(wrestler, championship) -> bool:
    """The right division and inside the title's weight limit."""
    return _in_division(wrestler, championship) and weights.fits(wrestler, championship)


def _in_division(wrestler, championship) -> bool:
    division = division_of(championship)
    if division == OPEN:
        return True
    return gender_of(wrestler) == (MALE if division == MEN else FEMALE)


def title_open_to(championship, wrestlers: Iterable) -> bool:
    """Could any of ``wrestlers`` win this title (and all of them compete for it)?"""
    return all(fits_title(w, championship) for w in wrestlers)


def check_match(wrestlers: Sequence, mixed: bool, championship=None) -> None:
    """Raise DivisionError when the division rules do not allow this match."""
    if not can_share_match(wrestlers, mixed):
        raise DivisionError(
            "This world keeps men's and women's matches separate; turn on intergender matches to mix them"
        )
    if championship is not None:
        bad = [w for w in wrestlers if not _in_division(w, championship)]
        if bad:
            label = {MEN: "men's", WOMEN: "women's"}.get(division_of(championship), "")
            names = ", ".join(getattr(w, "name", "?") for w in bad)
            raise DivisionError(f"The {championship.name} is a {label} title, so {names} cannot compete for it")
        out = [w for w in wrestlers if not weights.fits(w, championship)]
        if out:
            names = ", ".join(f"{getattr(w, 'name', '?')} ({round((weights.weight_of(w) or 0) * weights.LB)} lbs)"
                              for w in out)
            raise DivisionError(f"The {championship.name} is for wrestlers {weights.limit_text(championship.weight_class)}, "
                                f"so {names} cannot compete for it")


def check_mixed_tag(wrestlers: Sequence) -> None:
    """A mixed tag match pairs a man with a woman on each side.

    ``wrestlers`` come in booking order: the first two are one team, the last
    two the other. A non-binary wrestler can fill either spot on a team.
    """
    if len(wrestlers) != 4:
        raise DivisionError("A mixed tag match takes four wrestlers: two teams of a man and a woman")
    for team in (wrestlers[:2], wrestlers[2:]):
        binary = [gender_of(w) for w in team if gender_of(w) != NON_BINARY]
        if len(binary) == 2 and binary[0] == binary[1]:
            names = " and ".join(getattr(w, "name", "?") for w in team)
            raise DivisionError(
                f"In a mixed tag match each team is a man and a woman, so {names} can't team up"
            )


def first_opponent(wrestler, candidates: Iterable, mixed: bool) -> Optional[object]:
    return next((c for c in candidates if can_face(wrestler, c, mixed)), None)


def compatible(wrestler, candidates: Iterable, mixed: bool) -> List:
    return [c for c in candidates if can_face(wrestler, c, mixed)]


def largest_group(wrestlers: Sequence, mixed: bool) -> List:
    """The biggest set of wrestlers who may all share one match (order kept)."""
    if mixed:
        return list(wrestlers)
    nb = [w for w in wrestlers if gender_of(w) == NON_BINARY]
    men = [w for w in wrestlers if gender_of(w) == MALE]
    women = [w for w in wrestlers if gender_of(w) == FEMALE]
    side = men if len(men) >= len(women) else women
    keep = {id(w) for w in side + nb}
    return [w for w in wrestlers if id(w) in keep]
