"""Compare two timelines of the same world.

A branch records its lineage when it is made (``snapshot_service``): its first
world and a map from that world's wrestler, federation and championship ids to
its own. Two worlds with the same first world are lined up by those ids.
Worlds with no recorded link (branches made before lineage existed) are lined
up by name instead, and the result says so, since names need not be unique.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from game_service.memory_service import DRAW_FINISHES
from game_service.snapshot_service import LINEAGE_KEY
from models.game_models import (
    ChampionshipDB,
    ChampionshipHistoryDB,
    GameFederationDB,
    GameNarrativeLogDB,
    GameWrestlerDB,
    MatchDB,
    MatchParticipantDB,
    PlayerDB,
    ShowDB,
    ShowSegmentDB,
    StorylineDB,
    StorylineParticipantDB,
    WorldDB,
)

MATCHED_BY_LINEAGE = "lineage"
MATCHED_BY_NAME = "name"
TOP_POPULAR = 10
MAX_RECORD_ROWS = 15
MAX_MOMENTS = 10
BIG_MOMENT = 8

_TABLE_MODELS = {
    "game_wrestlers": GameWrestlerDB,
    "game_federations": GameFederationDB,
    "championships": ChampionshipDB,
}


def lineage_of(world: WorldDB) -> Optional[Dict[str, Any]]:
    lineage = (world.world_config or {}).get(LINEAGE_KEY)
    return lineage if isinstance(lineage, dict) else None


def origin_of(world: WorldDB) -> str:
    return (lineage_of(world) or {}).get("origin_world_id") or world.id


@dataclass
class _Side:
    world: WorldDB
    names: Dict[str, Dict[str, str]] = field(default_factory=dict)  # table -> id -> name
    keys: Dict[str, Dict[str, str]] = field(default_factory=dict)  # table -> id -> key
    duplicates: int = 0

    def key(self, table: str, local_id: Optional[str]) -> Optional[str]:
        if local_id is None:
            return None
        return self.keys[table].get(local_id, f"id:{local_id}")

    def name(self, table: str, local_id: Optional[str], default: str = "unknown") -> str:
        return self.names[table].get(local_id, default) if local_id else default


def _load_side(db: Session, world: WorldDB, matched_by: str, origin_id: str) -> _Side:
    side = _Side(world)
    lineage = lineage_of(world)
    for table, model in _TABLE_MODELS.items():
        rows = db.query(model.id, model.name).filter(model.world_id == world.id).all()
        side.names[table] = {row_id: name for row_id, name in rows}
        if matched_by == MATCHED_BY_NAME:
            counts = Counter(name for _, name in rows)
            side.duplicates += sum(1 for n in counts.values() if n > 1)
            side.keys[table] = {row_id: f"name:{name}" for row_id, name in rows}
            continue
        if world.id == origin_id:
            side.keys[table] = {row_id: row_id for row_id, _ in rows}
            continue
        to_origin = {new: old for old, new in ((lineage or {}).get("id_map") or {}).get(table, {}).items()}
        # Born after the first world: no origin id, so line it up by name.
        side.keys[table] = {row_id: to_origin.get(row_id, f"name:{name}") for row_id, name in rows}
    return side


def _chain(world: WorldDB) -> Tuple[List[str], Dict[str, Optional[str]]]:
    """Worlds from the first one down to this one, and when this line left each."""
    lineage = lineage_of(world)
    if lineage is None:
        return [world.id], {}
    steps = [step for step in lineage.get("path") or [] if isinstance(step, dict)]
    if not steps:
        steps = [{"world_id": lineage.get("parent_world_id"),
                  "branched_at_date": lineage.get("branched_at_date")}]
    nodes = [step.get("world_id") for step in steps] + [world.id]
    return nodes, {step.get("world_id"): step.get("branched_at_date") for step in steps}


def split_date(a: WorldDB, b: WorldDB) -> Optional[str]:
    """The game date the two timelines stop sharing history, if known.

    That is the earlier of the dates each left the last world they share.
    """
    nodes_a, left_a = _chain(a)
    nodes_b, left_b = _chain(b)
    shared = next((node for node in reversed(nodes_a) if node in nodes_b), None)
    if shared is None:
        return None
    dates = [d for d in (left_a.get(shared), left_b.get(shared)) if d]
    return min(dates) if dates else None


def _since(query, column, since: Optional[str]):
    return query.filter(column >= since) if since else query


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------

def _champions(db: Session, a: _Side, b: _Side) -> List[Dict[str, Any]]:
    by_key: Dict[str, Dict[str, Any]] = {}
    for label, side in (("a", a), ("b", b)):
        for title in db.query(ChampionshipDB).filter(ChampionshipDB.world_id == side.world.id,
                                                     ChampionshipDB.is_active):
            row = by_key.setdefault(side.key("championships", title.id),
                                    {"title": title.name, "a": None, "b": None,
                                     "in_a": False, "in_b": False})
            row[f"in_{label}"] = True
            row[label] = side.name("game_wrestlers", title.current_holder_id, None)
    rows = []
    for row in by_key.values():
        row["same"] = row["in_a"] and row["in_b"] and row["a"] == row["b"]
        rows.append(row)
    return sorted(rows, key=lambda r: (r["same"], r["title"]))


def _title_changes(db: Session, side: _Side, since: Optional[str]) -> List[Dict[str, str]]:
    query = (db.query(ChampionshipHistoryDB, ChampionshipDB.name)
             .join(ChampionshipDB, ChampionshipDB.id == ChampionshipHistoryDB.championship_id)
             .filter(ChampionshipDB.world_id == side.world.id))
    query = _since(query, ChampionshipHistoryDB.reign_start, since)
    return [{"date": reign.reign_start, "title": title,
             "champion": side.name("game_wrestlers", reign.wrestler_id)}
            for reign, title in query.order_by(ChampionshipHistoryDB.reign_start,
                                               ChampionshipHistoryDB.id)]


def _most_popular(db: Session, side: _Side) -> List[Dict[str, Any]]:
    rows = (db.query(GameWrestlerDB.name, GameWrestlerDB.popularity)
            .filter(GameWrestlerDB.world_id == side.world.id, GameWrestlerDB.is_active)
            .order_by(GameWrestlerDB.popularity.desc(), GameWrestlerDB.name)
            .limit(TOP_POPULAR).all())
    return [{"name": name, "popularity": popularity or 0} for name, popularity in rows]


def _feuds(db: Session, side: _Side) -> List[Dict[str, Any]]:
    feuds = (db.query(StorylineDB)
             .filter(StorylineDB.world_id == side.world.id, StorylineDB.storyline_type == "feud",
                     StorylineDB.status == "active")
             .order_by(StorylineDB.heat.desc(), StorylineDB.name).all())
    if not feuds:
        return []
    people: Dict[str, List[str]] = defaultdict(list)
    for part in (db.query(StorylineParticipantDB)
                 .filter(StorylineParticipantDB.storyline_id.in_([f.id for f in feuds]),
                         StorylineParticipantDB.left_date.is_(None))
                 .order_by(StorylineParticipantDB.id)):
        people[part.storyline_id].append(side.name("game_wrestlers", part.wrestler_id))
    return [{"name": f.name, "heat": f.heat or 0, "wrestlers": people[f.id]} for f in feuds]


def _federations(db: Session, a: _Side, b: _Side) -> List[Dict[str, Any]]:
    by_key: Dict[str, Dict[str, Any]] = {}
    for label, side in (("a", a), ("b", b)):
        for fed in db.query(GameFederationDB).filter(GameFederationDB.world_id == side.world.id,
                                                      GameFederationDB.is_active):
            row = by_key.setdefault(side.key("game_federations", fed.id),
                                    {"name": fed.name, "a": None, "b": None})
            row[label] = {"budget": fed.budget or 0, "momentum": fed.momentum or 0,
                          "market_share": fed.market_share or 0}
    return sorted(by_key.values(), key=lambda r: r["name"])


@dataclass
class _Bout:
    date: str
    show: str
    show_key: Tuple[str, Optional[str]]
    order: Tuple[int, str]
    signature: frozenset  # who was in it, as keys
    winners: frozenset
    result: str  # "A beat B" / "A, B and C drew"


def _result(winners: List[str], losers: List[str]) -> str:
    def join(names: List[str]) -> str:
        return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    if not winners:
        return f"{join(losers)} had no winner"
    return f"{join(winners)} beat {join(losers)}" if losers else f"{join(winners)} won"


def _bouts(db: Session, side: _Side, since: Optional[str]) -> List[_Bout]:
    query = (db.query(MatchDB.id, MatchDB.finish_type,
                      MatchParticipantDB.wrestler_id, MatchParticipantDB.is_winner,
                      ShowDB.game_date, ShowDB.name, ShowDB.federation_id,
                      ShowSegmentDB.position)
             .join(MatchParticipantDB, MatchParticipantDB.match_id == MatchDB.id)
             .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
             .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
             .filter(MatchDB.world_id == side.world.id, MatchDB.is_completed,
                     MatchParticipantDB.role == "competitor"))
    query = _since(query, ShowDB.game_date, since)
    grouped: Dict[str, Tuple[Optional[str], str, str, Optional[str], int, List[Tuple[str, bool]]]] = {}
    for (match_id, finish_type, wrestler_id, is_winner,
         game_date, show_name, federation_id, position) in query.order_by(
             ShowDB.game_date, ShowSegmentDB.position, MatchDB.id, MatchParticipantDB.id):
        grouped.setdefault(
            match_id, (finish_type, game_date, show_name, federation_id, position or 0, [])
        )[5].append((wrestler_id, bool(is_winner)))
    bouts = []
    for match_id, (finish_type, game_date, show_name, federation_id, position, parts) in grouped.items():
        draw = (finish_type or "").lower() in DRAW_FINISHES or not any(is_winner for _, is_winner in parts)
        won = [wid for wid, is_winner in parts if is_winner and not draw]
        lost = [wid for wid, is_winner in parts if not (is_winner and not draw)]
        name = lambda wid: side.name("game_wrestlers", wid)  # noqa: E731
        bouts.append(_Bout(
            date=game_date, show=show_name,
            show_key=(game_date, side.key("game_federations", federation_id)),
            order=(position, match_id),
            signature=frozenset(side.key("game_wrestlers", wid) for wid, _ in parts),
            winners=frozenset(side.key("game_wrestlers", wid) for wid in won),
            result=_result([name(wid) for wid in won], [name(wid) for wid in lost]),
        ))
    return bouts


def _records(a: _Side, b: _Side, bouts_a: List[_Bout], bouts_b: List[_Bout]) -> List[Dict[str, Any]]:
    """Win/loss/draw since the split for each wrestler whose record differs."""
    tally: Dict[str, Dict[str, Any]] = {}
    for label, side, bouts in (("a", a, bouts_a), ("b", b, bouts_b)):
        names = {side.key("game_wrestlers", wid): name
                 for wid, name in side.names["game_wrestlers"].items()}
        for bout in bouts:
            for key in bout.signature:
                row = tally.setdefault(key, {"name": names.get(key, "unknown"),
                                             "a": {"wins": 0, "losses": 0, "draws": 0},
                                             "b": {"wins": 0, "losses": 0, "draws": 0}})
                if not bout.winners:
                    row[label]["draws"] += 1
                elif key in bout.winners:
                    row[label]["wins"] += 1
                else:
                    row[label]["losses"] += 1
    rows = [r for r in tally.values() if r["a"] != r["b"]]
    rows.sort(key=lambda r: (-abs(r["a"]["wins"] - r["b"]["wins"]),
                             -abs(r["a"]["losses"] - r["b"]["losses"]), r["name"]))
    return rows[:MAX_RECORD_ROWS]


def _first_divergence(bouts_a: List[_Bout], bouts_b: List[_Bout]) -> Optional[Dict[str, Any]]:
    """The first show whose results differ: a match with another winner, or another card.

    Shows are lined up by date and federation, matches by who was in them
    and when each occurrence of that matchup appeared on the card.
    ``kind`` is ``"winner"`` when the same match went the other way and
    ``"card"`` when one timeline had a match (or a show) the other did not;
    ``a`` and ``b`` say what happened in each, or are None where nothing did.
    """
    def by_signature(card: List[_Bout]) -> Dict[frozenset, List[_Bout]]:
        by_sig = defaultdict(list)
        for bout in card:
            by_sig[bout.signature].append(bout)
        return by_sig

    def unpaired(longer: List[_Bout], shorter: List[_Bout]) -> _Bout:
        first_extra = None
        matched = 0
        for bout in longer:
            if matched < len(shorter) and bout.winners == shorter[matched].winners:
                matched += 1
            elif first_extra is None:
                first_extra = bout
        # If the results cannot be aligned by removing bouts alone, show the positional excess.
        return first_extra if matched == len(shorter) and first_extra else longer[len(shorter)]

    shows_a: Dict[Tuple, List[_Bout]] = defaultdict(list)
    shows_b: Dict[Tuple, List[_Bout]] = defaultdict(list)
    for bouts, shows in ((bouts_a, shows_a), (bouts_b, shows_b)):
        for bout in sorted(bouts, key=lambda x: (x.date, x.order)):
            shows[bout.show_key].append(bout)
    for key in sorted(set(shows_a) | set(shows_b), key=lambda k: (k[0], str(k[1]))):
        card_a, card_b = shows_a.get(key, []), shows_b.get(key, [])
        show = (card_a or card_b)[0].show
        by_sig_a, by_sig_b = by_signature(card_a), by_signature(card_b)
        winner_change = None
        extra_a, extra_b = [], []
        for signature in by_sig_a.keys() | by_sig_b.keys():
            matches_a, matches_b = by_sig_a.get(signature, []), by_sig_b.get(signature, [])
            if len(matches_a) > len(matches_b):
                extra_a.append(unpaired(matches_a, matches_b))
            elif len(matches_b) > len(matches_a):
                extra_b.append(unpaired(matches_b, matches_a))
            else:
                for bout, other in zip(matches_a, matches_b):
                    if bout.winners != other.winners:
                        if winner_change is None or bout.order < winner_change[0].order:
                            winner_change = bout, other
                        break
        if winner_change:
            return {"date": key[0], "show": show, "kind": "winner",
                    "a": winner_change[0].result, "b": winner_change[1].result}
        only_a = min(extra_a, key=lambda bout: bout.order, default=None)
        only_b = min(extra_b, key=lambda bout: bout.order, default=None)
        if only_a or only_b:
            return {"date": key[0], "show": show, "kind": "card",
                    "a": only_a.result if only_a else None,
                    "b": only_b.result if only_b else None}
    return None


def _big_moments(db: Session, a: _Side, b: _Side, since: Optional[str]) -> Dict[str, List[Dict]]:
    def moments_only_in(side: _Side, other: _Side) -> List[Dict[str, Any]]:
        other_descriptions = (
            db.query(GameNarrativeLogDB.description)
            .filter(GameNarrativeLogDB.world_id == other.world.id,
                    GameNarrativeLogDB.importance >= BIG_MOMENT)
        )
        other_descriptions = _since(other_descriptions, GameNarrativeLogDB.game_date, since)
        query = (
            db.query(GameNarrativeLogDB.game_date, GameNarrativeLogDB.description)
            .filter(GameNarrativeLogDB.world_id == side.world.id,
                    GameNarrativeLogDB.importance >= BIG_MOMENT,
                    ~GameNarrativeLogDB.description.in_(other_descriptions.scalar_subquery()))
        )
        query = _since(query, GameNarrativeLogDB.game_date, since)
        rows = (query.order_by(GameNarrativeLogDB.game_date, GameNarrativeLogDB.id)
                .limit(MAX_MOMENTS)
                .all())
        return [{"date": day, "description": text} for day, text in rows]

    return {"only_in_a": moments_only_in(a, b),
            "only_in_b": moments_only_in(b, a)}


# ---------------------------------------------------------------------------
# Recap and entry points
# ---------------------------------------------------------------------------

def recap_text(result: Dict[str, Any]) -> str:
    """A plain-text summary someone can copy and paste."""
    a, b = result["world_a"]["name"], result["world_b"]["name"]
    lines = [f"How the timelines split: {a} and {b}"]
    lines.append(f"They split on {result['split_date']}." if result["split_date"]
                 else "No split date is recorded, so this covers their whole history.")
    first = result["first_divergence"]
    if first:
        lines.append(f"First different result: {first['date']}, {first['show']}. "
                     f"In {a}: {first['a'] or 'no such match'}. "
                     f"In {b}: {first['b'] or 'no such match'}.")
    else:
        lines.append("Every match since the split has gone the same way.")
    changed = [c for c in result["champions"] if not c["same"]]
    if changed:
        lines.append("Champions that differ:")
        lines.extend(f"- {c['title']}: {c['a'] or 'vacant'} in {a}, {c['b'] or 'vacant'} in {b}"
                     for c in changed)
    else:
        lines.append("Every champion is the same in both.")
    for label, name in (("a", a), ("b", b)):
        top = ", ".join(w["name"] for w in result["most_popular"][label][:3]) or "nobody"
        changes = len(result["title_changes"][label])
        lines.append(f"{name}: most popular {top}; {changes} title change"
                     f"{'' if changes == 1 else 's'} since the split.")
    for warning in result["warnings"]:
        lines.append(f"Note: {warning}")
    return "\n".join(lines)


def compare_worlds(db: Session, world_a_id: str, world_b_id: str) -> Dict[str, Any]:
    if world_a_id == world_b_id:
        raise ValueError("Pick two different worlds to compare")
    world_a = db.get(WorldDB, world_a_id)
    world_b = db.get(WorldDB, world_b_id)
    if world_a is None or world_b is None:
        raise LookupError("World not found")

    origin = origin_of(world_a)
    matched_by = MATCHED_BY_LINEAGE if origin == origin_of(world_b) else MATCHED_BY_NAME
    a = _load_side(db, world_a, matched_by, origin)
    b = _load_side(db, world_b, matched_by, origin)
    since = split_date(world_a, world_b)

    warnings = []
    if matched_by == MATCHED_BY_NAME:
        warnings.append("These worlds have no recorded link, so wrestlers, federations and "
                        "titles are matched by name.")
        if a.duplicates or b.duplicates:
            warnings.append("Some names are used more than once in a world, so those rows "
                            "may be matched to the wrong one.")

    bouts_a, bouts_b = _bouts(db, a, since), _bouts(db, b, since)
    result = {
        "world_a": {"id": world_a.id, "name": world_a.name, "game_date": world_a.current_game_date},
        "world_b": {"id": world_b.id, "name": world_b.name, "game_date": world_b.current_game_date},
        "origin_world_id": origin if matched_by == MATCHED_BY_LINEAGE else None,
        "matched_by": matched_by,
        "split_date": since,
        "warnings": warnings,
        "first_divergence": _first_divergence(bouts_a, bouts_b),
        "champions": _champions(db, a, b),
        "title_changes": {"a": _title_changes(db, a, since), "b": _title_changes(db, b, since)},
        "most_popular": {"a": _most_popular(db, a), "b": _most_popular(db, b)},
        "feuds": {"a": _feuds(db, a), "b": _feuds(db, b)},
        "federations": _federations(db, a, b),
        "records": _records(a, b, bouts_a, bouts_b),
        "big_moments": _big_moments(db, a, b, since),
    }
    result["recap"] = recap_text(result)
    return result


def related_timelines(db: Session, user_id: str, world_id: str) -> List[Dict[str, Any]]:
    """The user's other worlds, those sharing this world's first world first."""
    world = db.get(WorldDB, world_id)
    if world is None:
        raise LookupError("World not found")
    origin = origin_of(world)
    rows = (db.query(WorldDB).join(PlayerDB, PlayerDB.world_id == WorldDB.id)
            .filter(PlayerDB.user_id == user_id, WorldDB.id != world_id).distinct().all())
    out = []
    for other in rows:
        lineage = lineage_of(other) or {}
        out.append({
            "world_id": other.id,
            "name": other.name,
            "game_date": other.current_game_date,
            "related": origin_of(other) == origin,
            "branched_at_date": lineage.get("branched_at_date"),
            "split_date": split_date(world, other),
        })
    out.sort(key=lambda r: (not r["related"], r["name"]))
    return out
