"""Which eight moves a wrestler uses.

Without a set of their own, they get one worked out from what they're good at, so it is the
same every time and shifts a move at a time as they learn. Someone in charge of them can
swap moves and rename them. The kind of move is what counts in the ring: it decides which
skill is used, how hard it lands, how easily it goes wrong and whether it is a lift. A new
name is only a name.
"""
from __future__ import annotations

import random
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy.orm import Session

from core_engine.match_data import MOVES
from game_service import world_notes
from models.defaults import unless_none
from models.game_models import GameWrestlerDB, PlayerDB, WrestlerStatsDB
from models.ids import stable_key

SIZE = 8
NAME_LENGTH = 40
KEY = "movesets"
KINDS = tuple(MOVES)
KIND_OF: Dict[str, str] = {name: kind for kind, moves in MOVES.items() for name, _damage, _kind in moves}

Move = Tuple[str, str, str]  # what it's called, which move it is, what kind


def _share(stats: Any) -> Dict[str, int]:
    """How many of the eight come from each kind, by how good they are at it."""
    weight = {k: max(1, unless_none(getattr(stats, k, None), 50)) for k in KINDS}
    total = sum(weight.values())
    exact = {k: SIZE * w / total for k, w in weight.items()}
    share = {k: int(v) for k, v in exact.items()}
    for k in sorted(KINDS, key=lambda k: (share[k] - exact[k], KINDS.index(k)))[:SIZE - sum(share.values())]:
        share[k] += 1
    return share


def usual(wrestler_id: str, stats: Any) -> List[Move]:
    """The eight they'd use left to themselves. Uses its own dice, so it never disturbs a match."""
    out: List[Move] = []
    for kind, count in _share(stats).items():
        names = [m[0] for m in MOVES[kind]]
        random.Random(f"{stable_key(wrestler_id)}|{kind}").shuffle(names)
        out += [(name, name, kind) for name in names[:count]]
    return out


def chosen(db: Session, world_id: str) -> Dict[str, List[List[str]]]:
    """Every set somebody has changed in this world, by wrestler."""
    return world_notes.load(db, world_id, KEY)


def of(wrestler_id: str, stats: Any, changed: Dict[str, List[List[str]]]) -> List[Move]:
    own = [(str(n), str(b), KIND_OF[b]) for n, b in changed.get(wrestler_id, []) if b in KIND_OF]
    return own or usual(wrestler_id, stats)


def can_change(db: Session, user_id: str, wrestler: GameWrestlerDB) -> bool:
    """The wrestler's own player. With no player, whoever runs the promotion they're signed to."""
    from game_service import intent_service

    played_by = db.query(PlayerDB.user_id).filter(
        PlayerDB.world_id == wrestler.world_id, PlayerDB.wrestler_id == wrestler.id, PlayerDB.is_active.is_(True),
        PlayerDB.player_type == "wrestler").first()
    if played_by:
        return played_by[0] == user_id
    fed_id = intent_service.active_federation_id(db, wrestler.world_id, wrestler.id)
    return bool(fed_id) and db.query(PlayerDB.id).filter(
        PlayerDB.world_id == wrestler.world_id, PlayerDB.federation_id == fed_id, PlayerDB.is_active.is_(True),
        PlayerDB.player_type == "promoter", PlayerDB.user_id == user_id).first() is not None


def view(db: Session, wrestler: GameWrestlerDB, user_id: str) -> Dict[str, Any]:
    changed = chosen(db, wrestler.world_id)
    stats = db.query(WrestlerStatsDB).filter_by(wrestler_id=wrestler.id).first()
    editable = can_change(db, user_id, wrestler)
    return {"moves": [{"name": n, "move": b, "kind": k} for n, b, k in of(wrestler.id, stats, changed)],
            "own": wrestler.id in changed, "can_change": editable,
            "choices": {k: sorted(m[0] for m in MOVES[k]) for k in KINDS} if editable else {}}


def change(db: Session, wrestler: GameWrestlerDB, moves: Optional[Iterable[Dict[str, str]]]) -> None:
    """Set all eight, or put them back to the usual with None."""
    changed = chosen(db, wrestler.world_id)
    if moves is None:
        changed.pop(wrestler.id, None)
    else:
        rows = [(" ".join((m.get("name") or m["move"]).split()), m["move"]) for m in moves]
        if len(rows) != SIZE:
            raise ValueError(f"A set is {SIZE} moves.")
        if any(base not in KIND_OF for _name, base in rows):
            raise ValueError("Pick each move from the list.")
        if len({base for _name, base in rows}) < SIZE:
            raise ValueError("Each move can be in the set once.")
        if len({name.lower() for name, _base in rows}) < SIZE:
            raise ValueError("Two moves can't share a name.")
        if any(len(name) > NAME_LENGTH for name, _base in rows):
            raise ValueError(f"Keep each name to {NAME_LENGTH} letters.")
        changed[wrestler.id] = [list(row) for row in rows]
    world_notes.save(db, wrestler.world_id, KEY, changed)
