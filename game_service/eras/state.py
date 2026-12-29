"""What a long run remembers. Plain objects, no database, small enough to save every era.

Money is in thousands of dollars a season and fans in thousands of people.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from typing import Any, Dict, List, Optional

from game_service.franchise.deciding import DEFAULT_WEIGHT, FACTORS

STYLES = ("sport", "spectacle", "story", "danger", "comedy")
CULTURES = ("balanced", "strict", "family", "cutthroat")


@dataclass(slots=True)
class Person:
    """A wrestler, for one career."""
    id: int
    name: str
    gender: str
    born: int
    skill: float
    ceiling: float
    mic: float
    star: float
    loyalty: float = 50.0
    ego: float = 50.0
    wear: float = 0.0
    mood: float = 60.0
    turn: str = "face"
    house: Optional[int] = None
    pay: float = 0.0
    until: int = 0
    push: int = 1  # 0 featured, 1 middle, 2 undercard
    debut: int = 0
    wins: int = 0
    losses: int = 0
    reigns: int = 0
    defenses: int = 0
    peak: float = 0.0
    seasons: int = 0
    school: Optional[int] = None  # the house that trained them
    family: Optional[int] = None  # shared by relatives
    parent: Optional[str] = None
    grudge: Optional[int] = None  # a house they won't forgive
    out: int = 0  # hurt: misses the season
    ref: Optional[str] = None  # the wrestler's id in the full game, if they came from one


@dataclass(slots=True)
class Title:
    id: int
    name: str
    house: int
    division: str
    prestige: float = 50.0
    holder: Optional[int] = None
    since: int = 0
    lineage: int = 0  # how many champions
    founded: int = 0
    idle: int = 0
    claimed_by: Optional[int] = None  # another house that says it is theirs


@dataclass(slots=True)
class Owner:
    """Whoever holds the book. Their life (``game_service.eras.lives``) explains how they decide."""
    id: int
    name: str
    gender: str
    born: int
    since: int
    life: Dict[str, Any] = field(default_factory=dict)
    until_age: int = 72


@dataclass(slots=True)
class House:
    """A franchise, over all the people who ever ran it."""
    id: int
    name: str
    short: str
    region: str
    founded: int
    cash: float
    prestige: float
    fans: float
    style: str
    owner: Owner
    guidance: Dict[str, Any] = field(default_factory=dict)
    culture: str = "balanced"
    tickets: str = "standard"
    production: str = "standard"
    medical: int = 1
    school: int = 0
    tv: float = 0.0
    tv_until: int = 0
    plan: str = "steady"
    plan_worked: float = 0.0  # how the last plan turned out, remembered when the next is picked
    relations: Dict[int, float] = field(default_factory=dict)
    truce: Dict[int, int] = field(default_factory=dict)  # house -> last season it holds
    customs: List[str] = field(default_factory=list)  # house traditions, oldest first
    brand2: Optional[str] = None
    event: Optional[str] = None  # its signature show
    union: bool = False
    hall: int = 0
    generation: int = 1
    player: bool = False  # someone's seat: it can fall, never die
    fallen: int = 0  # the season it went dark, or 0
    regent: Optional[Dict[str, Any]] = None
    will: Optional[Dict[str, Any]] = None  # the public will waiting to be read
    note: Optional[Dict[str, Any]] = None  # the private note waiting for the heir
    read: Optional[Dict[str, Any]] = None  # the note this owner was left, and what they made of it. Theirs alone
    bound: List[Dict[str, Any]] = field(default_factory=list)  # the last will's conditions, still in force
    broke: int = 0  # seasons in a row it couldn't pay
    heirs: List[Dict[str, Any]] = field(default_factory=list)
    past: List[Dict[str, Any]] = field(default_factory=list)  # the last seasons in brief, for lives to be made from
    ref: Optional[str] = None  # the promotion's id in the full game, if it came from one
    look: Optional[str] = None  # and the exact style it had there


@dataclass(slots=True)
class Era:
    name: str
    began: int
    rules: Dict[str, float]
    laws: List[Dict[str, Any]] = field(default_factory=list)  # changes in force, with who wanted each and why
    taste: Dict[str, float] = field(default_factory=dict)


@dataclass(slots=True)
class State:
    """One world between two seasons."""
    seed: int
    year: int  # the next season to play
    began: int
    era: Era
    houses: List[House] = field(default_factory=list)
    people: List[Person] = field(default_factory=list)
    titles: List[Title] = field(default_factory=list)
    next_id: int = 1
    wage: float = 1.0  # what a point of talent costs, moved by what houses can pay
    audience: float = 1.0
    pressure: Dict[str, float] = field(default_factory=dict)
    banned: Dict[str, int] = field(default_factory=dict)  # laws that failed, and until when nobody tries them again
    records: Dict[str, Any] = field(default_factory=dict)  # the all-time record book
    legends: List[Dict[str, Any]] = field(default_factory=list)
    kinds: Dict[str, Any] = field(default_factory=dict)  # records this world invented for itself
    lost: List[Dict[str, Any]] = field(default_factory=list)  # houses that closed, whose names can come back
    totals: Dict[str, int] = field(default_factory=dict)
    # The newest law while the engine is still watching it, with the world as it was before: {"law", "year", "before"}.
    watch: Optional[Dict[str, Any]] = None
    mended: List[List[Any]] = field(default_factory=list)  # [year, problem] lately
    refounded: Optional[int] = None  # when every law was last torn up
    tried: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)  # trouble -> what was done about it, until it becomes a wish
    wishes: List[Dict[str, Any]] = field(default_factory=list)  # what this world needs that its rules can't give it (eras.wishes)

    def new_id(self) -> int:
        self.next_id += 1
        return self.next_id - 1

    def house(self, house_id: Optional[int]) -> Optional[House]:
        return next((h for h in self.houses if h.id == house_id), None)

    def person(self, person_id: Optional[int]) -> Optional[Person]:
        return next((p for p in self.people if p.id == person_id), None)


_NAMES = {cls: tuple(f.name for f in fields(cls)) for cls in (Person, Title, Owner, House, Era, State)}
_ATOMS = frozenset((str, int, float, bool, type(None)))


def say_year(year: int) -> str:
    """2146, and 1,000,026."""
    return str(year) if year < 10_000 else f"{year:,}"


def default_guidance() -> Dict[str, Any]:
    return {"priorities": {f: float(DEFAULT_WEIGHT) for f in FACTORS}, "boldness": 5.0}


def to_dict(state: State) -> Dict[str, Any]:
    return _plain(state)


def _plain(value: Any) -> Any:
    """``dataclasses.asdict`` for what a state holds: rows, lists, dicts and plain values."""
    kind = type(value)
    if kind in _ATOMS:
        return value
    if kind is dict:
        return {key: item if type(item) in _ATOMS else _plain(item) for key, item in value.items()}
    if kind is list:
        return [item if type(item) in _ATOMS else _plain(item) for item in value]
    names = _NAMES.get(kind)
    if names is not None:
        row = {}
        for name in names:
            item = getattr(value, name)
            row[name] = item if type(item) in _ATOMS else _plain(item)
        return row
    return asdict(value) if is_dataclass(value) and not isinstance(value, type) else deepcopy(value)


def copy_into(state: State, other: State) -> None:
    """Make ``state`` hold what ``other`` holds, keeping the object everyone already has."""
    for f in fields(State):
        setattr(state, f.name, getattr(other, f.name))


def _build(cls: Any, raw: Dict[str, Any], **parts: Any) -> Any:
    known = _NAMES[cls]
    return cls(**{**{k: v for k, v in raw.items() if k in known}, **parts})


def _ints(raw: Optional[Dict[Any, Any]]) -> Dict[int, Any]:
    return {int(k): v for k, v in (raw or {}).items()}  # JSON turns house ids into text


def from_dict(raw: Dict[str, Any]) -> State:
    """A state of its own: nothing in it is shared with ``raw``, so playing on never changes what was saved."""
    raw = _plain(raw)
    return _build(
        State, raw, era=_build(Era, raw["era"]),
        houses=[_build(House, h, owner=_build(Owner, h["owner"]), relations=_ints(h.get("relations")),
                       truce=_ints(h.get("truce"))) for h in raw["houses"]],
        people=[_build(Person, p) for p in raw["people"]], titles=[_build(Title, t) for t in raw["titles"]])
