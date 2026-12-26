"""Ring names for generated wrestlers.

The old pool (24 first words x 24 last words) borrowed famous real names
(Hart, Austin, Rock, Edge, Kane, Mysterio) and repeated quickly in a 40-person
world. This pool is invented: given names by gender, and surnames chosen not to
belong to well-known wrestlers. ``pick`` never hands out a name already taken
in the world.
"""

from __future__ import annotations

import random
from typing import Dict, Iterable, List, Optional, Set

from game_service.divisions import FEMALE, MALE, NON_BINARY

MALE_NAMES = (
    "Dario", "Silas", "Bram", "Tobin", "Nico", "Augie", "Ruben", "Malik", "Teo", "Ivo",
    "Lucan", "Marek", "Osei", "Jonah", "Elian", "Rocco", "Hollis", "Thane", "Callum", "Ezra",
    "Desmond", "Abel", "Tavi", "Royce", "Garrett", "Benny", "Quentin", "Wes", "Odell", "Felix",
    "Hugo", "Anton", "Kenji", "Rafa", "Lonnie", "Cyrus", "Mateo", "Idris", "Bastian", "Levi",
    "Otis", "Sergio", "Tadeo", "Viktor", "Wyatt", "Yusuf", "Zane", "Arlo", "Barrett", "Dmitri",
)

FEMALE_NAMES = (
    "Marisol", "Petra", "Nadia", "Juno", "Sloane", "Tamsin", "Lena", "Ines", "Kaia", "Rhiannon",
    "Yara", "Odette", "Greta", "Imani", "Selene", "Vivian", "Delphine", "Rosalind", "Maeve", "Camila",
    "Noor", "Hana", "Elsa", "Brielle", "Tessa", "Freya", "Ottilie", "Adaeze", "Signe", "Calla",
    "Wren", "Esme", "Paloma", "Zora", "Mina", "Ada", "Bea", "Nell", "Thea", "Lucia",
    "Margo", "Ingrid", "Farah", "Daria", "Celeste", "Anouk", "Pilar", "Saoirse", "Talia", "Vesna",
)

NEUTRAL_NAMES = (
    "Rory", "Jules", "Quinn", "Ash", "Remy", "Sage", "Kit", "Ellis", "Avery", "Robin",
    "Marlowe", "Emery", "Sparrow", "Shay", "Arden", "Lennox", "Rain", "Tate", "Briar", "Onyx",
)

SURNAMES = (
    "Okonkwo", "Marchetti", "Vale", "Thorne", "Ashby", "Quill", "Brannigan", "Delacroix", "Holloway",
    "Kestrel", "Marrow", "Ondine", "Petrakis", "Ravel", "Salazar", "Tolliver", "Underhill", "Vossberg",
    "Whitlock", "Yarrow", "Zamora", "Blackwood", "Corrigan", "Dunmore", "Everly", "Fairweather",
    "Hargrove", "Ironside", "Jessup", "Kincaid", "Lomax", "Mercer", "Novak", "Oakes", "Pryce",
    "Quarry", "Redding", "Sorensen", "Tarrant", "Ulloa", "Varga", "Wilde", "Yeager", "Zeller",
    "Moreno", "Castellan", "Draycott", "Embry", "Fontaine", "Grimsby", "Halvorsen", "Ingram",
    "Jaramillo", "Kovacs", "Lindqvist", "Navarre", "Ostrander", "Pemberton", "Quintero", "Rasmussen",
    "Varden", "Wexley", "Ashgrove", "Bellweather", "Carrow", "Dragomir", "Esposito", "Farrell",
    "Gallardo", "Hawthorne", "Ivers", "Kade", "Larkspur", "Montague", "Larousse", "Orsini",
)

MONIKERS = (
    "Iron", "Midnight", "Wildfire", "Granite", "Velvet", "Storm-Eye", "Copperhead", "Saint",
    "Hurricane", "Ghost", "Brass", "Lucky", "Static", "Northern", "Silent", "Atomic",
)


def given_names(gender: str) -> tuple:
    if gender == FEMALE:
        return FEMALE_NAMES
    if gender == NON_BINARY:
        return NEUTRAL_NAMES
    return MALE_NAMES


def pick(gender: str = MALE, taken: Optional[Set[str]] = None, rnd: random.Random = None,
         own: Optional[Dict[str, List[str]]] = None) -> str:
    """A fresh ring name for a wrestler of ``gender``, not already in ``taken`` (which it updates).

    ``own`` is a content pack's names (game_service.content_pack_service), used where it has any.
    """
    r = rnd or random
    taken = taken if taken is not None else set()
    own = own or {}
    firsts = own.get({MALE: "male", FEMALE: "female"}.get(gender, "neutral")) or given_names(gender)
    surnames = own.get("surnames") or SURNAMES
    for _ in range(40):
        name = f"{r.choice(firsts)} {r.choice(surnames)}"
        if name not in taken:
            taken.add(name)
            return name
    # A crowded world: add a ring moniker in front until the name is new.
    for _ in range(200):
        name = f"{r.choice(MONIKERS)} {r.choice(firsts)} {r.choice(surnames)}"
        if name not in taken:
            taken.add(name)
            return name
    n = 2
    base = f"{r.choice(firsts)} {r.choice(surnames)}"
    while f"{base} {n}" in taken:
        n += 1
    taken.add(f"{base} {n}")
    return f"{base} {n}"


def taken_in_world(db, world_id: str) -> Set[str]:
    from models.game_models import GameWrestlerDB
    return {n for (n,) in db.query(GameWrestlerDB.name).filter(GameWrestlerDB.world_id == world_id).all()}


def all_names() -> Iterable[str]:
    return MALE_NAMES + FEMALE_NAMES + NEUTRAL_NAMES + SURNAMES
