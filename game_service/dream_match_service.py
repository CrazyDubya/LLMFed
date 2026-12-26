"""Dream matches: wrestlers from any of your worlds or checkpoints, in one exhibition.

Pick each entrant from a source: a world you play in, as it stands now, or a
checkpoint saved in one of those worlds, as it stood then. So the 2026
champion can meet the 2030 one, or a timeline where the heel turn worked can
send its version of a wrestler against the one where it didn't.

An exhibition never touches canon. It books nothing on any card, changes no
record, popularity, morale, condition, relationship or title, and the
wrestlers are read, never written. Everyone comes in fresh: full condition,
no morale swing, no home crowd, no manager. The result is kept for the person
who ran it, listed in the world they ran it from, and checkpoints and
branches don't copy it.
"""

from __future__ import annotations

import gzip
import json
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session, defer

from core_engine import match_rules
from core_engine.match_engine import MatchParticipantState, MatchSimulator
from game_service import rng
from game_service.snapshot_service import build_wrestler_index
from models.core_models import SnapshotDB
from models.game_models import DreamMatchDB, GameWrestlerDB, PlayerDB, WorldDB, WrestlerStatsDB
from models.ids import stable_key

FORMATS = {
    "singles": {"label": "Singles", "sizes": (2,)},
    "triple_threat": {"label": "Triple threat", "sizes": (3,)},
    "fatal_four_way": {"label": "Fatal four-way", "sizes": (4,)},
    "tag_team": {"label": "Tag team", "sizes": (4,)},
    "i_quit": {"label": "I Quit", "sizes": (2,)},
    "last_man_standing": {"label": "Last Man Standing", "sizes": (2,)},
    "cage": {"label": "Steel cage", "sizes": (2,), "stipulation": "Steel Cage"},
}
STAT_KEYS = ("power", "technical", "aerial", "brawling", "submission", "stamina", "toughness", "speed",
             "charisma", "psychology", "selling")
PRONOUNS = {"female": "she/her", "male": "he/him", "nonbinary": "they/them"}
HISTORY = 30
MAX_ROSTER = 400


class DreamMatchError(ValueError):
    pass


# -- where entrants come from ---------------------------------------------------------------

def _worlds_for(db: Session, user_id: str) -> List[WorldDB]:
    return db.query(WorldDB).join(PlayerDB, PlayerDB.world_id == WorldDB.id).filter(
        PlayerDB.user_id == user_id).distinct().order_by(WorldDB.name, WorldDB.id).all()


def sources(db: Session, user_id: str, world_id: str) -> List[Dict[str, Any]]:
    """Every world the person plays in (this one first), each with its checkpoints."""
    worlds = _worlds_for(db, user_id)
    worlds.sort(key=lambda w: (w.id != world_id, w.name or "", w.id))
    ids = [w.id for w in worlds]
    snaps: Dict[str, List[SnapshotDB]] = {}
    if ids:
        for snap in db.query(SnapshotDB).options(
            defer(SnapshotDB.data), defer(SnapshotDB.wrestler_index),
        ).filter(
            SnapshotDB.world_id.in_(ids),
        ).order_by(SnapshotDB.game_date.desc(), SnapshotDB.created_at.desc()):
            snaps.setdefault(snap.world_id, []).append(snap)
    return [{
        "world_id": w.id,
        "name": w.name,
        "game_date": w.current_game_date,
        "this_world": w.id == world_id,
        "source": f"world:{w.id}",
        "checkpoints": [{
            "source": f"snapshot:{s.id}", "snapshot_id": s.id, "name": s.name or "Checkpoint",
            "game_date": s.game_date,
        } for s in snaps.get(w.id, [])],
    } for w in worlds]


def _parse(source: str) -> Tuple[str, str]:
    kind, _, ref = (source or "").partition(":")
    if kind not in ("world", "snapshot") or not ref:
        raise DreamMatchError("Pick each wrestler from one of your worlds or checkpoints.")
    return kind, ref


class _Source:
    """The wrestlers of one world or checkpoint, read-only."""

    def __init__(self, kind: str, world: WorldDB, label: str, as_of: Optional[str],
                 snapshot_id: Optional[str] = None,
                 wrestlers_by_id: Optional[Dict[str, Dict[str, Any]]] = None,
                 stats_by_id: Optional[Dict[str, Dict[str, Any]]] = None):
        self.kind, self.world, self.label, self.as_of = kind, world, label, as_of
        self.snapshot_id = snapshot_id
        self._wrestlers_by_id, self._stats_by_id = wrestlers_by_id, stats_by_id

    def wrestlers(self, db: Session) -> List[Dict[str, Any]]:
        if self._wrestlers_by_id is not None:
            return sorted(({"id": r["id"], "name": r.get("name") or "?", "gender": r.get("gender"),
                            "is_active": r.get("is_active", True)} for r in self._wrestlers_by_id.values()),
                          key=lambda r: (r["name"], r["id"]))
        rows = db.query(GameWrestlerDB.id, GameWrestlerDB.name, GameWrestlerDB.gender,
                        GameWrestlerDB.is_active).filter(GameWrestlerDB.world_id == self.world.id).order_by(
            GameWrestlerDB.name, GameWrestlerDB.id).limit(MAX_ROSTER)
        return [{"id": r.id, "name": r.name, "gender": r.gender, "is_active": r.is_active} for r in rows]

    def load(self, db: Session, wrestler_id: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """The wrestler and their stats, as plain dicts."""
        if self._wrestlers_by_id is not None:
            row = self._wrestlers_by_id.get(wrestler_id)
            stats = self._stats_by_id.get(wrestler_id) if self._stats_by_id is not None else None
        else:
            wrestler = db.get(GameWrestlerDB, wrestler_id)
            row = None
            if wrestler is not None and wrestler.world_id == self.world.id:
                row = {"id": wrestler.id, "name": wrestler.name, "gender": wrestler.gender,
                       "finisher_name": wrestler.finisher_name, "alignment": wrestler.alignment,
                       "popularity": wrestler.popularity,
                       "signature_moves": wrestler.signature_moves,
                       "personality_traits": wrestler.personality_traits}
            stats_row = db.query(WrestlerStatsDB).filter(WrestlerStatsDB.wrestler_id == wrestler_id).first()
            stats = {k: getattr(stats_row, k) for k in STAT_KEYS} if stats_row is not None and row else None
        if row is None:
            raise DreamMatchError(f"That wrestler isn't in {self.label}.")
        if stats is None:
            raise DreamMatchError(f"{row.get('name', 'That wrestler')} has no ring stats in {self.label}.")
        return row, stats


def _open(db: Session, user_id: str, source: str) -> _Source:
    kind, ref = _parse(source)
    if kind == "world":
        world = db.get(WorldDB, ref)
        snapshot = None
    else:
        snapshot = db.query(SnapshotDB).options(defer(SnapshotDB.data)).filter(
            SnapshotDB.id == ref,
        ).first()
        world = db.get(WorldDB, snapshot.world_id) if snapshot is not None else None
    allowed = world is not None and db.query(PlayerDB.id).filter(
        PlayerDB.user_id == user_id, PlayerDB.world_id == world.id).first() is not None
    if not allowed:
        raise LookupError("You can only pick wrestlers from worlds you play in and their checkpoints.")
    if snapshot is None:
        return _Source("world", world, f"{world.name} now", world.current_game_date)
    index = snapshot.wrestler_index
    if isinstance(index, dict) and isinstance(index.get("wrestlers"), dict) and isinstance(index.get("stats"), dict):
        wrestlers_by_id = index["wrestlers"]
        stats_by_id = index["stats"]
    else:
        try:
            state = json.loads(gzip.decompress(snapshot.data))
        except (OSError, ValueError) as e:
            raise DreamMatchError("That checkpoint couldn't be read.") from e
        if not isinstance(state, dict):
            raise DreamMatchError("That checkpoint couldn't be read.")
        built = build_wrestler_index(state.get("tables") or {})
        wrestlers_by_id = built["wrestlers"]
        stats_by_id = built["stats"]
    label = f"{world.name}, checkpoint “{snapshot.name or 'Checkpoint'}”"
    return _Source(
        "snapshot", world, label, snapshot.game_date, snapshot.id,
        wrestlers_by_id=wrestlers_by_id, stats_by_id=stats_by_id,
    )


def roster(db: Session, user_id: str, source: str) -> Dict[str, Any]:
    src = _open(db, user_id, source)
    return {"source": source, "label": src.label, "as_of": src.as_of, "wrestlers": src.wrestlers(db)}


# -- the match ------------------------------------------------------------------------------

def _year(day: Optional[str]) -> str:
    return (day or "")[:4]


def _names(entrants: List[Dict[str, Any]]) -> None:
    """Give two versions of the same name a year, or a source, so the call reads right."""
    by_name: Dict[str, List[Dict[str, Any]]] = {}
    for e in entrants:
        by_name.setdefault(e["base_name"], []).append(e)
    for name, same in by_name.items():
        if len(same) == 1:
            same[0]["name"] = name
            continue
        tags = [_year(e["as_of"]) or e["source_name"] for e in same]
        if len(set(tags)) < len(tags):
            tags = [e["source_name"] for e in same]
        if len(set(tags)) < len(tags):
            tags = [str(i + 1) for i in range(len(same))]
        for e, tag in zip(same, tags):
            e["name"] = f"{name} ({tag})"


def _state(entrant: Dict[str, Any], row: Dict[str, Any], stats: Dict[str, Any]) -> MatchParticipantState:
    sigs = [tuple(s) for s in (row.get("signature_moves") or []) if isinstance(s, (list, tuple)) and len(s) >= 3]
    personality = row.get("personality_traits") if isinstance(row.get("personality_traits"), dict) else {}
    return MatchParticipantState(
        wrestler_id=entrant["key"],
        name=entrant["name"],
        health=100.0,
        stats={k: int(stats.get(k) if stats.get(k) is not None else 50) for k in STAT_KEYS},
        finisher_name=row.get("finisher_name") or "Finisher",
        alignment=row.get("alignment") or "face",
        team=entrant["team"],
        signature_moves=sigs,
        charisma_style=personality.get("charisma_style", "humble"),
        pronouns=PRONOUNS.get(row.get("gender") or "male", "he/him"),
        weight_kg=row.get("weight_kg") or 100, height_cm=row.get("height_cm") or 185,
    )


def _check(match_type: str, count: int) -> None:
    if match_type not in FORMATS:
        raise DreamMatchError(f"Dream matches can be: {', '.join(f['label'] for f in FORMATS.values())}.")
    sizes = FORMATS[match_type]["sizes"]
    if count not in sizes:
        label = FORMATS[match_type]["label"]
        raise DreamMatchError(f"A {label.lower()} dream match takes {sizes[0]} wrestlers.")


def run(db: Session, user_id: str, world_id: str, match_type: str,
        picks: List[Dict[str, str]], position: str = "main_event") -> DreamMatchDB:
    """Run an exhibition. Reads the entrants' worlds and checkpoints; writes only the dream match itself."""
    world = db.get(WorldDB, world_id)
    if world is None:
        raise LookupError("World not found")
    _check(match_type, len(picks))
    seen = set()
    opened: Dict[str, _Source] = {}
    entrants, states_in = [], []
    teams = match_rules.team_numbers(match_type, len(picks))
    for i, pick in enumerate(picks):
        source, wrestler_id = pick.get("source") or "", pick.get("wrestler_id") or ""
        if (source, wrestler_id) in seen:
            raise DreamMatchError("Each wrestler can only be in the match once from the same world or checkpoint.")
        seen.add((source, wrestler_id))
        src = opened.get(source) or opened.setdefault(source, _open(db, user_id, source))
        row, stats = src.load(db, wrestler_id)
        entrant = {
            "key": f"e{i + 1}", "base_name": row.get("name") or "?", "source": source,
            "source_name": src.world.name, "label": src.label, "world_id": src.world.id,
            "snapshot_id": src.snapshot_id, "wrestler_id": wrestler_id, "as_of": src.as_of, "team": teams[i],
            "popularity": row.get("popularity") or 0,
        }
        entrants.append(entrant)
        states_in.append((row, stats))
    _names(entrants)
    states = [_state(e, row, stats) for e, (row, stats) in zip(entrants, states_in)]

    number = db.query(DreamMatchDB.id).filter(DreamMatchDB.world_id == world.id).count()
    label = "dream:{}:{}:{}".format(number, match_type, "|".join(
        f"{stable_key(e['world_id'])}/{e['snapshot_id'] or 'now'}/{stable_key(e['wrestler_id'])}" for e in entrants))
    with rng.seeded(rng.world_seed(world), label, world.id):
        stipulation = FORMATS[match_type].get("stipulation")
        engine_type = "singles" if stipulation else match_type
        result = MatchSimulator(card_position=position, match_type=engine_type,
                                stipulation=stipulation).simulate(states)

    if match_rules.wins_as_side(match_type) and result.winner_id:
        side = next((e["team"] for e in entrants if e["key"] == result.winner_id), None)
        winners = [e["key"] for e in entrants if e["team"] == side]
    else:
        winners = [result.winner_id] if result.winner_id else []
    row = DreamMatchDB(
        world_id=world.id, user_id=user_id, game_date=world.current_game_date, match_type=match_type,
        entrants=[{k: v for k, v in e.items() if k not in ("base_name", "source_name")} for e in entrants],
        winner_keys=winners, finish_type=result.finish_type, finish_description=result.finish_description,
        match_rating=result.match_rating, duration_minutes=result.duration_ticks,
        spots=[{
            "tick": s.tick, "attacker": s.attacker_id, "defender": s.defender_id, "move": s.move_name,
            "move_type": s.move_type, "damage": s.damage, "reversed": s.was_reversed,
            "is_near_fall": s.is_near_fall, "is_finisher": s.is_finisher, "is_finish": s.is_finish,
            "description": s.description,
        } for s in result.spots],
        bout_order=result.order,
    )
    db.add(row)
    db.flush()
    return row


# -- a whole card ---------------------------------------------------------------------------

CARD_MIN, CARD_MAX = 3, 8
STADIUM = 80_000


def run_card(db: Session, user_id: str, world_id: str, matches: List[Dict[str, Any]]) -> Dict[str, Any]:
    """A supercard of dream matches, opener first: each match, the show rating and the house.

    The show is rated the way real ones are: the average of its matches plus
    the bonus for how the card flows. The crowd is who these names would pull
    to a stadium, the main event counting for most.
    """
    from game_service.show_simulation_service import _calculate_card_psychology_bonus

    if not CARD_MIN <= len(matches) <= CARD_MAX:
        raise DreamMatchError(f"A supercard has {CARD_MIN} to {CARD_MAX} matches.")
    everyone = [(p.get("source"), p.get("wrestler_id")) for m in matches for p in m["entrants"]]
    if len(set(everyone)) != len(everyone):
        raise DreamMatchError("Nobody works twice on the same card.")
    last = len(matches) - 1
    rows = [run(db, user_id, world_id, m["match_type"], m["entrants"], "main_event" if i == last else "midcard")
            for i, m in enumerate(matches)]
    ratings = [r.match_rating or 0.0 for r in rows]
    flow = _calculate_card_psychology_bonus(ratings)
    pull = [sum(e.get("popularity", 0) for e in r.entrants) / len(r.entrants) for r in rows]
    draw = 0.6 * pull[-1] + 0.4 * sum(pull[:-1]) / len(pull[:-1])
    return {
        "rating": round(max(0.0, min(5.0, sum(ratings) / len(ratings) + flow)), 1), "flow": flow,
        "crowd": round(STADIUM * min(1.0, 0.05 + 0.95 * (draw / 100) ** 1.5), -2), "stadium": STADIUM,
        "matches": [serialize(r, spots=False) for r in rows],
    }


# -- reading --------------------------------------------------------------------------------

def result_line(row: DreamMatchDB) -> str:
    names = {e["key"]: e["name"] for e in row.entrants or []}
    if not row.winner_keys:
        return "No winner."
    winners = " and ".join(names.get(k, "?") for k in row.winner_keys)
    finish = (row.finish_type or "pinfall").replace("_", " ")
    return f"{winners} won by {finish}."


def serialize(row: DreamMatchDB, spots: bool = True) -> Dict[str, Any]:
    out = {
        "id": row.id, "world_id": row.world_id, "game_date": row.game_date, "match_type": row.match_type,
        "label": FORMATS.get(row.match_type, {}).get("label", row.match_type),
        "entrants": row.entrants or [], "winner_keys": row.winner_keys or [],
        "finish_type": row.finish_type, "finish_description": row.finish_description,
        "match_rating": row.match_rating, "duration_minutes": row.duration_minutes,
        "result": result_line(row), "order": row.bout_order,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }
    if spots:
        out["spots"] = row.spots or []
    return out


def history(db: Session, user_id: str, world_id: str) -> List[Dict[str, Any]]:
    rows = db.query(DreamMatchDB).filter(
        DreamMatchDB.world_id == world_id, DreamMatchDB.user_id == user_id,
    ).order_by(DreamMatchDB.created_at.desc(), DreamMatchDB.id.desc()).limit(HISTORY).all()
    return [serialize(r, spots=False) for r in rows]
