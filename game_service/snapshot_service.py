"""
Snapshot Service — world state save/load and timeline branching.

Serializes a complete world state (all related tables) to a compressed JSON
blob, stores it as a SnapshotDB row, and can restore from it.
"""

import functools
import gzip
import io
import json
import logging
import threading
import uuid
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import groupby
from typing import Dict, Any, Iterable, List, Literal, Optional, Tuple

from sqlalchemy import DateTime, String, insert, inspect, select
from sqlalchemy.orm import Session, defer

from game_service import rng
from models import ids

logger = logging.getLogger(__name__)

SEED_REPLAY = "replay"
SEED_ALTERNATE = "alternate"
SEED_MODES = (SEED_REPLAY, SEED_ALTERNATE)

# world_config key holding where a branch came from (see _branch_lineage).
LINEAGE_KEY = "lineage"
# The rows a timeline comparison lines up across branches.
LINEAGE_TABLES = ("game_wrestlers", "game_federations", "championships")

# JSON columns that never store entity IDs and can skip recursive remapping.
_REMAP_SKIP_COLUMNS = frozenset({
    ("matches", "commentary"),
})

_world_locks_guard = threading.Lock()
_world_locks: Dict[str, threading.RLock] = {}


def get_world_lock(world_id: str) -> threading.RLock:
    """Return a per-world reentrant lock to serialize snapshots against ticks."""
    with _world_locks_guard:
        lock = _world_locks.get(world_id)
        if lock is None:
            lock = threading.RLock()
            _world_locks[world_id] = lock
        return lock


def _mint_federation_id(orig_id: str, used_ids: set) -> str:
    """Mint a fresh UUIDv4 whose crc32 % 7 matches orig_id's weekly show day.

    The ticker hashes a seeded (world-namespaced) id without its namespace,
    so the target day comes from the same stable key.
    """
    target_day = zlib.crc32(ids.stable_key(orig_id).encode()) % 7
    new_id = str(uuid.uuid4())
    if new_id not in used_ids and new_id != orig_id and zlib.crc32(new_id.encode()) % 7 == target_day:
        return new_id
    prefix = new_id[:-2]
    for suffix in range(256):
        candidate = f"{prefix}{suffix:02x}"
        if (
            candidate != orig_id
            and candidate not in used_ids
            and zlib.crc32(candidate.encode()) % 7 == target_day
        ):
            return candidate
    return new_id


def _utc_now():
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class _ModelColumnMetadata:
    columns: Tuple[Any, ...]
    column_keys: Tuple[str, ...]
    datetime_keys: frozenset[str]
    datetime_indices: Tuple[int, ...]
    key_to_name: Dict[str, str]
    use_orm_insert: bool


@functools.lru_cache(maxsize=None)
def _model_column_metadata(model_cls) -> _ModelColumnMetadata:
    """Return cached column and mapper metadata for an ORM model."""
    mapper = inspect(model_cls)
    columns = tuple(mapper.columns)
    column_keys = tuple(col.key for col in columns)
    datetime_keys = frozenset(
        col.key for col in columns if isinstance(col.type, DateTime)
    )
    datetime_indices = tuple(
        i for i, col in enumerate(columns) if isinstance(col.type, DateTime)
    )
    key_to_name = {col.key: col.name for col in columns}
    use_orm_insert = bool(mapper.validators or mapper.version_id_col is not None)
    return _ModelColumnMetadata(
        columns=columns,
        column_keys=column_keys,
        datetime_keys=datetime_keys,
        datetime_indices=datetime_indices,
        key_to_name=key_to_name,
        use_orm_insert=use_orm_insert,
    )


def _serialize_row(row) -> Dict[str, Any]:
    """Convert a SQLAlchemy ORM row to a plain dict (columns only)."""
    column_keys = _model_column_metadata(type(row)).column_keys
    data = {}
    for key in column_keys:
        val = getattr(row, key, None)
        if isinstance(val, datetime):
            val = val.isoformat()
        data[key] = val
    return data


class _Blob:
    """A gzip file made a piece at a time, so a big world is never held whole as text."""

    def __init__(self) -> None:
        self._out = io.BytesIO()
        # Level 7 packs a world within 4% of level 9's size in under half the time.
        self._zip = gzip.GzipFile(fileobj=self._out, mode="wb", compresslevel=7)
        self.raw_bytes = 0

    def write(self, text: str) -> None:
        self.raw_bytes += self._zip.write(text.encode("utf-8"))

    def done(self) -> bytes:
        self._zip.close()
        return self._out.getvalue()


def _write_table(
    db: Session,
    model_cls,
    world_id: str,
    blob: _Blob,
    collect: Optional[List[Dict[str, Any]]] = None,
) -> int:
    """Write a world's rows of one table as a JSON list, a batch at a time. Returns how many there were."""
    meta = _model_column_metadata(model_cls)
    keys = meta.column_keys
    dates = meta.datetime_indices
    found = db.execute(select(*meta.columns).where(_world_scope(model_cls.__table__, world_id)),
                       execution_options={"yield_per": 2000})
    count = 0
    blob.write("[")
    for batch in found.partitions():
        rows = []
        for values in batch:
            row = dict(zip(keys, values))
            for i in dates:
                if values[i] is not None:
                    row[keys[i]] = values[i].isoformat()
            rows.append(row)
        if collect is not None:
            collect.extend(rows)
        blob.write((", " if count else "") + json.dumps(rows, default=str)[1:-1])
        count += len(rows)
    blob.write("]")
    return count


def _world_scope(table, world_id: str):
    """Scope child tables through their owning parent, not incidental links."""
    if "world_id" in table.c:
        return table.c.world_id == world_id
    parent_columns = {
        "wrestler_stats": "wrestler_id", "wrestler_history": "wrestler_id",
        "wrestler_goals": "wrestler_id", "wrestler_backstories": "wrestler_id",
        "gimmick_history": "wrestler_id", "career_highlights": "wrestler_id",
        "show_segments": "show_id", "match_participants": "match_id",
        "match_events": "match_id", "championship_history": "championship_id",
        "storyline_participants": "storyline_id", "stable_members": "stable_id",
        "scouting_shortlist_entries": "federation_id",
        "tournament_bout_bookings": "tournament_id",
    }
    if table.name not in parent_columns:
        raise ValueError(f"No world-scoping parent configured for table '{table.name}'")
    column = table.c[parent_columns[table.name]]
    parent = next(iter(column.foreign_keys)).column
    return column.in_(select(parent).where(_world_scope(parent.table, world_id)))


# Fields persisted in SnapshotDB.wrestler_index for fast dream match lookups.
WRESTLER_INDEX_FIELDS = (
    "id",
    "name",
    "gender",
    "is_active",
    "finisher_name",
    "alignment",
    "popularity",
    "weight_kg",
    "height_cm",
    "signature_moves",
    "personality_traits",
)


def build_wrestler_index(tables: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """Build a compact id-indexed wrestler & stats summary from serialized snapshot tables."""
    from game_service.dream_match_service import STAT_KEYS

    wrestlers: Dict[str, Dict[str, Any]] = {}
    for row in tables.get("game_wrestlers", []):
        if not isinstance(row, dict):
            continue
        wid = row.get("id")
        if wid is None or wid in wrestlers:
            continue
        wrestlers[wid] = {field: row[field] for field in WRESTLER_INDEX_FIELDS if field in row}

    stats: Dict[str, Dict[str, Any]] = {}
    for row in tables.get("wrestler_stats", []):
        if not isinstance(row, dict):
            continue
        wid = row.get("wrestler_id")
        if wid is None or wid in stats:
            continue
        stats[wid] = {k: row.get(k) for k in STAT_KEYS}

    return {"wrestlers": wrestlers, "stats": stats}


def create_snapshot(
    db: Session,
    world_id: str,
    description: str = "",
    snapshot_type: str = "manual",
    name: str = "",
) -> Dict[str, Any]:
    """Serialize the entire world state into a compressed JSON snapshot.

    Returns a dict with snapshot metadata and the compressed data blob.
    """
    from models.game_models import WorldDB

    with get_world_lock(world_id):
        world_query = db.query(WorldDB).filter(WorldDB.id == world_id)
        if db.bind is not None and db.bind.dialect.name != "sqlite":
            world_query = world_query.with_for_update()
        world = world_query.first()
        if world is None:
            raise ValueError(f"World '{world_id}' not found")

        db.flush()  # the rows are read straight from the database
        blob, table_counts = _Blob(), {}
        index_tables: Dict[str, List[Dict[str, Any]]] = {"game_wrestlers": [], "wrestler_stats": []}
        blob.write(f'{{"world": {json.dumps(_serialize_row(world), default=str)}, "tables": {{')
        for model_cls in _model_classes_by_table().values():
            if model_cls is WorldDB:
                continue
            table_name = model_cls.__tablename__
            blob.write(f'{", " if table_counts else ""}"{table_name}": ')
            table_counts[table_name] = _write_table(
                db, model_cls, world_id, blob, collect=index_tables.get(table_name),
            )
        blob.write("}}")

        # Metadata
        snapshot_id = str(uuid.uuid4())
        meta = {
            "snapshot_id": snapshot_id,
            "world_id": world_id,
            "world_name": world.name,
            "name": name,
            "game_date": getattr(world, "current_game_date", "?"),
            "tick": getattr(world, "current_tick", 0),
            "description": description,
            "snapshot_type": snapshot_type,
            "created_at": _utc_now().isoformat(),
            "table_counts": table_counts,
        }

    wrestler_index = build_wrestler_index(index_tables)
    compressed = blob.done()

    logger.info(
        "Snapshot created: %s (%d bytes compressed from %d)",
        snapshot_id,
        len(compressed),
        blob.raw_bytes,
    )

    return {
        "metadata": meta,
        "wrestler_index": wrestler_index,
        "data": compressed,
        "size_bytes": len(compressed),
        "uncompressed_bytes": blob.raw_bytes,
    }


MAX_SNAPSHOTS_PER_WORLD = 20


class SnapshotLimitError(ValueError):
    """Raised when a world already has the maximum allowed checkpoints."""


class BranchPlayerMissingError(ValueError):
    """Raised when the branching player's entity did not exist in the checkpoint."""


class BranchRoleError(ValueError):
    """Raised when a requested branch role cannot be assigned."""


@dataclass(frozen=True)
class ExistingBranchRole:
    player_type: Literal["promoter", "wrestler"]
    entity_id: str


@dataclass(frozen=True)
class NewBranchRole:
    options: dict


def save_snapshot(
    db: Session,
    world_id: str,
    name: str = "",
    description: str = "",
    snapshot_type: str = "manual",
    created_by_user_id: Optional[str] = None,
    max_per_world: int = MAX_SNAPSHOTS_PER_WORLD,
):
    """Create a world snapshot and persist it in the world_snapshots table."""
    from models.core_models import SnapshotDB

    existing_count = (
        db.query(SnapshotDB.id)
        .filter(SnapshotDB.world_id == world_id)
        .count()
    )
    if existing_count >= max_per_world:
        raise SnapshotLimitError(
            f"Checkpoint limit reached ({max_per_world} per world). "
            "Delete an older checkpoint before saving a new one."
        )

    result = create_snapshot(
        db,
        world_id=world_id,
        description=description,
        snapshot_type=snapshot_type,
        name=name,
    )
    meta = result["metadata"]
    row = SnapshotDB(
        id=meta["snapshot_id"],
        world_id=world_id,
        created_by_user_id=created_by_user_id,
        name=name,
        description=description,
        snapshot_type=snapshot_type,
        world_name=meta.get("world_name", ""),
        game_date=str(meta.get("game_date", "")),
        tick=meta.get("tick", 0),
        size_bytes=result["size_bytes"],
        table_counts=meta.get("table_counts", {}),
        wrestler_index=result.get("wrestler_index"),
        data=result["data"],
        created_at=datetime.fromisoformat(meta["created_at"]),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def list_snapshots(db: Session, world_ids: Iterable[str]) -> List[Any]:
    """List persisted snapshots for the given worlds, newest first."""
    from models.core_models import SnapshotDB

    ids = list(dict.fromkeys(world_ids))
    if not ids:
        return []
    return (
        db.query(SnapshotDB)
        .options(defer(SnapshotDB.data), defer(SnapshotDB.wrestler_index))
        .filter(SnapshotDB.world_id.in_(ids))
        .order_by(SnapshotDB.created_at.desc(), SnapshotDB.id.desc())
        .all()
    )


def get_snapshot(db: Session, snapshot_id: str, include_data: bool = True):
    """Fetch a single persisted snapshot by id."""
    from models.core_models import SnapshotDB

    query = db.query(SnapshotDB)
    if not include_data:
        query = query.options(defer(SnapshotDB.data), defer(SnapshotDB.wrestler_index))
    return query.filter(SnapshotDB.id == snapshot_id).first()


def delete_snapshot(db: Session, snapshot_id: str) -> bool:
    """Delete a persisted snapshot by id. Returns True if a row was deleted."""
    from models.core_models import SnapshotDB

    deleted = db.query(SnapshotDB).filter(SnapshotDB.id == snapshot_id).delete(synchronize_session=False)
    if deleted:
        db.commit()
        return True
    return False


def _model_classes_by_table() -> Dict[str, Any]:
    """World-owned models in dependency order; exclude global users/legacy data."""
    from models.game_models import Base, WorldDB

    classes = {mapper.local_table.name: mapper.class_ for mapper in Base.registry.mappers}
    owned = {WorldDB.__tablename__}
    result = {}
    for table in Base.metadata.sorted_tables:
        # Who plays and who may join belong to the live world, not to a checkpoint.
        # The LLM tape outlives checkpoints and rewinds: replays read it (game_service.llm_tape).
        # Bot seats are seats, like players: the live world's, not a checkpoint's.
        # Alerts are a person's inbox, not world state: a rewind or a branch doesn't copy them.
        # Dream matches are the same: a person's exhibitions, never canon (game_service.dream_match_service).
        # So are the lists of what a person follows (game_service.follow_service, subject_follow_service).
        # A chat channel's address is a password for it (game_service.chat_channel_service).
        # A ghost is what a rewind threw away, so a rewind has to leave it (game_service.ghost_service).
        # A long run is its own copy of history, played from the world but never part of it (game_service.eras).
        if table.name in {"era_runs", "era_pages", "era_moments",
                          "players", "player_actions", "world_snapshots", "world_invites", "world_spectators",
                          "llm_tape", "bot_seats", "notifications", "push_subscriptions", "notification_prefs",
                          "dream_matches", "wrestler_follows", "subject_follows", "ghost_runs", "chat_channels"}:
            continue
        if (table.name in owned or "world_id" in table.c
                or any(fk.column.table.name in owned for fk in table.foreign_keys)):
            owned.add(table.name)
            result[table.name] = classes[table.name]
    return result


def restore_snapshot(
    db: Session,
    snapshot_data: bytes,
    target_world_id: Optional[str] = None,
    create_new_world: bool = True,
    branch_player: Optional[Any] = None,
    branch_name: Optional[str] = None,
    seed_mode: str = SEED_REPLAY,
    seed: Optional[int] = None,
    snapshot_id: Optional[str] = None,
    *,
    branch_role: ExistingBranchRole | NewBranchRole | None = None,
) -> Dict[str, Any]:
    """Restore a world state from a compressed snapshot blob.

    If create_new_world is True, creates a new world (timeline branch).
    Otherwise overwrites the target_world_id.

    ``seed_mode`` decides the restored world's seed: ``"replay"`` keeps the
    snapshot's seed, so the days after it play out as they did (LLM off,
    same player actions); ``"alternate"`` gives it ``seed`` (or a new one if
    None), so the days after it go differently. Ids minted from the source
    world's seed are moved into the new world's namespace in the same order,
    so a replaying branch also books, sorts and names things the same way.

    A branch records its lineage in ``world_config["lineage"]`` (see
    ``_branch_lineage``); ``snapshot_id`` is the checkpoint it came from.

    Returns metadata about the restored world.
    """
    if seed_mode not in SEED_MODES:
        raise ValueError(f"seed_mode must be one of {', '.join(SEED_MODES)}")
    if seed is not None and seed_mode != SEED_ALTERNATE:
        raise ValueError("A seed can only be given for an alternate branch")

    state = json.loads(gzip.decompress(snapshot_data))

    world_data = dict(state["world"])
    old_world_id = world_data.get("id")
    tables = state.get("tables", {})
    model_by_table = _model_classes_by_table()
    unknown_tables = tables.keys() - model_by_table.keys()
    if unknown_tables:
        raise ValueError(f"Unknown snapshot tables: {sorted(unknown_tables)}")

    if create_new_world:
        new_world_id = str(uuid.uuid4())
        custom_name = (branch_name or "").strip()
        if custom_name:
            world_data["name"] = custom_name[:100]
        else:
            world_data["name"] = (world_data.get("name", "Restored") + " (branch)")[:100]
    else:
        new_world_id = target_world_id or old_world_id

    # Build an old-id -> new-id map for every string-PK row (world included),
    # so foreign keys pointing to a remapped row can be rewritten too.
    # Same-world overwrites preserve original string PKs so repeated restores
    # of the same backup keep player links intact; branches and cross-world
    # overwrites mint fresh UUIDs to avoid colliding with the source world.
    # Integer-autoincrement PK tables (MatchParticipantDB, GameNarrativeLogDB,
    # WrestlerRelationshipDB) are left to the DB to assign — nothing else
    # references those rows by id.
    preserve_ids = not create_new_world and new_world_id == old_world_id
    id_map: Dict[str, str] = {old_world_id: new_world_id}
    used_ids = {new_world_id}
    for table_name, rows in tables.items():
        model_cls = model_by_table.get(table_name)
        if model_cls is None:
            continue
        pk_is_string = isinstance(model_cls.id.type, String)
        for row in rows:
            if pk_is_string and "id" in row and row["id"]:
                if preserve_ids:
                    minted_id = row["id"]
                elif ids.is_world_id(row["id"]):
                    # Same position in the new world's id stream: keeps sort
                    # order and stable_key (show day, booth, fan voice).
                    minted_id = ids.rebase(row["id"], new_world_id)
                    if minted_id in used_ids:
                        minted_id = (_mint_federation_id(row["id"], used_ids)
                                     if table_name == "game_federations" else str(uuid.uuid4()))
                elif table_name == "game_federations":
                    minted_id = _mint_federation_id(row["id"], used_ids)
                else:
                    minted_id = str(uuid.uuid4())
                id_map[row["id"]] = minted_id
                used_ids.add(minted_id)

    # Insert the (possibly-branched) world row first, then every table row,
    # rewriting ids/foreign keys and reviving ISO datetime strings back into
    # real datetime objects for DateTime-typed columns.
    if preserve_ids:
        world_data = {k: v for k, v in world_data.items() if k != "id"}
    else:
        world_data = {k: _remap_value(v, id_map) for k, v in world_data.items() if k != "id"}
    world_data["id"] = new_world_id
    config = dict(world_data.get("world_config") or {})
    if seed_mode == SEED_ALTERNATE:
        config[rng.SEED_KEY] = seed if seed is not None else rng.new_seed()
    world_data["world_config"] = config
    if create_new_world:
        # A branch is run by whoever opened it, not by the source world's host.
        world_data["host_user_id"] = branch_player.user_id if branch_player is not None else None
    else:
        # Rewinding a world in place keeps its current host.
        world_data.pop("host_user_id", None)
    player_links: List[tuple] = []
    follows: List[Dict[str, Any]] = []
    if not create_new_world:
        player_links = _detach_player_links(db, new_world_id)
        follows = _detach_follows(db, new_world_id)
        _delete_existing_world_data(db, new_world_id, model_by_table)
        _expunge_deleted_rows(db, model_by_table, new_world_id, set(id_map.values()) if preserve_ids else set())
    _upsert_world_row(db, model_by_table["worlds"], world_data)
    db.flush()

    world_scoped_tables = set(model_by_table.keys())

    for table_name, model_cls in model_by_table.items():
        rows = tables.get(table_name, [])
        if not rows:
            continue
        pk_is_string = isinstance(model_cls.id.type, String)
        world_fk_cols = (
            [
                col
                for col in model_cls.__table__.columns
                if any(fk.column.table.name in world_scoped_tables for fk in col.foreign_keys)
            ]
            if create_new_world
            else []
        )
        skip_remap_cols = (
            frozenset(col for tbl, col in _REMAP_SKIP_COLUMNS if tbl == table_name)
            if not preserve_ids
            else frozenset()
        )
        prepared_rows: List[Dict[str, Any]] = []
        for orig_row in rows:
            if preserve_ids:
                row = dict(orig_row)
            elif create_new_world and world_fk_cols:
                skip_row = False
                cleared_cols = set()
                for col in world_fk_cols:
                    orig_val = orig_row.get(col.name)
                    if orig_val is not None and orig_val not in id_map:
                        if not col.nullable or (
                            table_name == "show_segments"
                            and col.name in ("match_id", "promo_id")
                        ):
                            logger.warning(
                                "Skipping orphaned %s row during branch restore: "
                                "unmapped %s=%s",
                                table_name,
                                col.name,
                                orig_val,
                            )
                            skip_row = True
                            break
                        cleared_cols.add(col.name)
                if skip_row:
                    id_map.pop(orig_row.get("id"), None)
                    continue
                if skip_remap_cols:
                    row = {
                        k: (
                            None
                            if k in cleared_cols
                            else (v if k in skip_remap_cols else _remap_value(v, id_map))
                        )
                        for k, v in orig_row.items()
                    }
                else:
                    row = {
                        k: (None if k in cleared_cols else _remap_value(v, id_map))
                        for k, v in orig_row.items()
                    }
            else:
                if skip_remap_cols:
                    row = {
                        k: (v if k in skip_remap_cols else _remap_value(v, id_map))
                        for k, v in orig_row.items()
                    }
                else:
                    row = {k: _remap_value(v, id_map) for k, v in orig_row.items()}
            if table_name == "wrestler_relationships":
                w1, w2 = row.get("wrestler1_id"), row.get("wrestler2_id")
                if w1 and w2 and w1 > w2:
                    row["wrestler1_id"], row["wrestler2_id"] = w2, w1
            if not pk_is_string:
                row.pop("id", None)  # let autoincrement assign
            prepared_rows.append(_row_to_kwargs(model_cls, row))
        _bulk_insert_rows(db, model_cls, prepared_rows)

    if player_links:
        _reattach_player_links(db, player_links, tables, id_map)
    if follows:
        _reattach_follows(db, follows, new_world_id, tables, id_map)

    if create_new_world:
        lineage = _branch_lineage(state["world"], tables, id_map, snapshot_id)
        world_row = db.get(model_by_table["worlds"], new_world_id)
        world_row.world_config = {**(world_row.world_config or {}), LINEAGE_KEY: lineage}
        config[LINEAGE_KEY] = lineage
        db.flush()

    created_player_payload = None
    if create_new_world:
        try:
            created_player = _setup_branch_player_and_npcs(db, new_world_id, tables, id_map, branch_player, branch_role)
        except (BranchPlayerMissingError, BranchRoleError):
            db.rollback()
            raise
        if created_player is not None:
            created_player_payload = {
                "id": created_player.id,
                "user_id": created_player.user_id,
                "world_id": created_player.world_id,
                "player_type": created_player.player_type,
                "federation_id": created_player.federation_id,
                "wrestler_id": created_player.wrestler_id,
                "manager_id": created_player.manager_id,
            }

    db.commit()

    logger.info(
        "Snapshot restored as world %s (%d tables)",
        new_world_id,
        len(tables),
    )

    return {
        "world_id": new_world_id,
        "world_name": world_data.get("name", ""),
        "original_world_id": old_world_id,
        "game_date": world_data.get("current_game_date", "?"),
        "tables_restored": list(tables.keys()),
        "is_branch": create_new_world,
        "player": created_player_payload,
        "seed": rng.normalize_seed(config.get(rng.SEED_KEY)),
        "seed_mode": seed_mode,
    }


def _branch_lineage(source_world: dict, tables: dict, id_map: Dict[str, str],
                    snapshot_id: Optional[str]) -> Dict[str, Any]:
    """Where a new branch came from, so two timelines can be lined up later.

    ``origin_world_id`` is the first world in the chain (a branch of a branch
    keeps its grandparent's origin), ``path`` lists every world in the chain
    from the origin to the parent with the date this line left it, and
    ``id_map`` maps each origin
    wrestler, federation and championship id to its id in this branch.
    Rows that were born after the origin (a later signing, a new title) have
    no origin id and are left out; rows skipped as orphans on restore are
    left out too, since they are not in this world.
    """
    source_id = source_world.get("id")
    parent = (source_world.get("world_config") or {}).get(LINEAGE_KEY)
    parent = parent if isinstance(parent, dict) else None
    branch_map: Dict[str, Dict[str, str]] = {}
    for table_name in LINEAGE_TABLES:
        present = {row.get("id") for row in tables.get(table_name, [])}
        to_branch = {old: id_map[old] for old in present if old in id_map}
        if parent is None:
            branch_map[table_name] = to_branch
        else:
            parent_map = (parent.get("id_map") or {}).get(table_name) or {}
            branch_map[table_name] = {
                origin: to_branch[mid]
                for origin, mid in parent_map.items() if mid in to_branch
            }
    branched_at = source_world.get("current_game_date")
    path = [dict(step) for step in (parent or {}).get("path") or [] if isinstance(step, dict)]
    path.append({"world_id": source_id, "branched_at_date": branched_at})
    return {
        "origin_world_id": (parent or {}).get("origin_world_id") or source_id,
        "parent_world_id": source_id,
        "snapshot_id": snapshot_id,
        "branched_at_date": branched_at,
        "branched_at_tick": source_world.get("current_tick"),
        "path": path,
        "id_map": branch_map,
    }


def _remap_value(value: Any, id_map: Dict[str, str]) -> Any:
    """Recursively rewrite string entity IDs found in id_map."""
    if isinstance(value, str):
        return id_map.get(value, value)
    if isinstance(value, dict):
        return {
            _remap_value(key, id_map): _remap_value(item, id_map)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_remap_value(item, id_map) for item in value]
    return value


def _row_to_kwargs(model_cls, row: dict, datetime_type=None) -> dict:
    """Convert a plain (already-remapped) dict into column kwargs,
    reviving ISO datetime strings back into real datetime objects for
    DateTime-typed columns."""
    meta = _model_column_metadata(model_cls)
    kwargs = {}
    for key in meta.column_keys:
        if key not in row:
            continue
        val = row[key]
        if val is not None and key in meta.datetime_keys and isinstance(val, str):
            val = datetime.fromisoformat(val)
        kwargs[key] = val
    return kwargs


def _bulk_insert_rows(db: Session, model_cls, rows: List[Dict[str, Any]]) -> None:
    """Bulk-insert prepared row dicts into model_cls.__table__ via executemany.

    Consecutive rows with identical key sets are grouped together so legacy
    snapshots that omit newly added columns still receive SQLAlchemy column
    defaults while preserving row order. Models with ORM validators or a
    version_id_col fall back to ORM insertion so SQLAlchemy hooks still run.
    """
    if not rows:
        return
    meta = _model_column_metadata(model_cls)
    if meta.use_orm_insert:
        db.add_all([model_cls(**kwargs) for kwargs in rows])
        db.flush()
        return
    table = model_cls.__table__
    key_to_name = meta.key_to_name
    # One statement takes rows with the same columns. An older checkpoint's rows can differ.
    for names, batch in groupby(rows, key=tuple):
        if names:
            db.execute(
                insert(table),
                [{key_to_name[k]: v for k, v in kwargs.items()} for kwargs in batch],
            )
        else:
            for _ in batch:
                db.execute(insert(table))


def _upsert_world_row(db: Session, model_cls, row: dict, datetime_type=None) -> None:
    """Insert the restored world row, or update it in place if its id
    already exists (the overwrite path keeps the original world id, so a
    delete+insert here would collide with any already-loaded ORM object
    for that row still sitting in the session's identity map)."""
    kwargs = _row_to_kwargs(model_cls, row, datetime_type)
    existing = db.query(model_cls).filter(model_cls.id == kwargs["id"]).first()
    if existing:
        for key, val in kwargs.items():
            setattr(existing, key, val)
    else:
        db.add(model_cls(**kwargs))


def _detach_player_links(db: Session, world_id: str) -> List[tuple]:
    """Record and clear world players' federation/wrestler links before overwrite."""
    from models.core_models import PlayerDB

    players = db.query(PlayerDB).filter(PlayerDB.world_id == world_id).all()
    links = [(player, player.federation_id, player.wrestler_id, player.manager_id) for player in players]
    for player in players:
        player.federation_id = None
        player.wrestler_id = None
        player.manager_id = None
    if players:
        db.flush()
    return links


def _detach_follows(db: Session, world_id: str) -> List[Dict[str, Any]]:
    """Record and remove the world's wrestler follows before overwrite.

    Follows belong to people, not to checkpoints, but each one points at a
    wrestler row that the overwrite deletes and writes again. They are taken
    off first so the delete isn't blocked, then put back on the restored rows.
    """
    from models.notification_models import WrestlerFollowDB

    rows = db.query(WrestlerFollowDB).filter(WrestlerFollowDB.world_id == world_id).all()
    saved = [{"id": f.id, "user_id": f.user_id, "wrestler_id": f.wrestler_id, "created_at": f.created_at}
             for f in rows]
    if rows:
        db.query(WrestlerFollowDB).filter(WrestlerFollowDB.world_id == world_id).delete(synchronize_session=False)
        db.flush()
    return saved


def _reattach_follows(
    db: Session,
    follows: List[Dict[str, Any]],
    world_id: str,
    tables: Dict[str, List[Dict[str, Any]]],
    id_map: Dict[str, str],
) -> None:
    """Put follows back on the restored wrestlers.

    A wrestler the checkpoint doesn't have loses its follows. The last seen
    state is cleared, so the next daily check takes a fresh look instead of
    alerting on everything the rewind undid.
    """
    from models.notification_models import WrestlerFollowDB

    wrestler_ids = {
        row["id"]: id_map[row["id"]]
        for row in tables.get("game_wrestlers", [])
        if row.get("id") in id_map
    }
    for f in follows:
        new_id = wrestler_ids.get(f["wrestler_id"])
        if new_id is None:
            continue
        db.add(WrestlerFollowDB(id=f["id"], user_id=f["user_id"], world_id=world_id, wrestler_id=new_id,
                                last_state=None, created_at=f["created_at"]))
    db.flush()


def _reattach_player_links(
    db: Session,
    player_links: List[tuple],
    tables: Dict[str, List[Dict[str, Any]]],
    id_map: Dict[str, str],
) -> None:
    """Restore world players' federation/wrestler links to remapped snapshot rows."""
    fed_ids = {
        row["id"]: id_map[row["id"]]
        for row in tables.get("game_federations", [])
        if row.get("id") in id_map
    }
    wrestler_ids = {
        row["id"]: id_map[row["id"]]
        for row in tables.get("game_wrestlers", [])
        if row.get("id") in id_map
    }
    manager_ids = {row["id"]: id_map[row["id"]] for row in tables.get("managers", []) if row.get("id") in id_map}
    for player, old_fed_id, old_wrestler_id, old_manager_id in player_links:
        player.federation_id = fed_ids.get(old_fed_id) if old_fed_id else None
        player.wrestler_id = wrestler_ids.get(old_wrestler_id) if old_wrestler_id else None
        player.manager_id = manager_ids.get(old_manager_id) if old_manager_id else None
    db.flush()


def _setup_branch_player_and_npcs(
    db: Session,
    branch_world_id: str,
    tables: Dict[str, List[Dict[str, Any]]],
    id_map: Dict[str, str],
    branch_player: Optional[Any],
    branch_role: ExistingBranchRole | NewBranchRole | None,
):
    """Stage the branching caller's PlayerDB and revert unclaimed entities to NPC."""
    from models.core_models import PlayerDB
    from models.federation_models import GameFederationDB
    from models.wrestler_models import GameWrestlerDB

    fed_ids = {
        row["id"]: id_map[row["id"]]
        for row in tables.get("game_federations", [])
        if row.get("id") in id_map
    }
    wrestler_ids = {
        row["id"]: id_map[row["id"]]
        for row in tables.get("game_wrestlers", [])
        if row.get("id") in id_map
    }

    created_player = None
    if branch_player is not None and isinstance(branch_role, NewBranchRole):
        from game_service.world_service import stage_player

        try:
            created_player = stage_player(db, branch_player.user_id, branch_world_id, **branch_role.options)
        except ValueError as e:
            raise BranchRoleError("Cannot create a player in this branch") from e
    elif branch_player is not None:
        claimed_fed_id = claimed_wrestler_id = claimed_manager_id = None
        player_type = branch_player.player_type
        if isinstance(branch_role, ExistingBranchRole):
            player_type = branch_role.player_type
            if player_type == "promoter":
                claimed_fed_id = _claim_branch_entity(
                    db, branch_world_id, GameFederationDB, PlayerDB.federation_id, fed_ids.get(branch_role.entity_id),
                ).id
            else:
                wrestler = _claim_branch_entity(
                    db, branch_world_id, GameWrestlerDB, PlayerDB.wrestler_id, wrestler_ids.get(branch_role.entity_id),
                )
                if not wrestler.is_active:
                    raise BranchRoleError("Selected role is not available in the snapshot")
                traits = wrestler.personality_traits if isinstance(wrestler.personality_traits, dict) else {}
                wrestler.personality_traits = {**traits, "player_controlled": True}
                claimed_wrestler_id = wrestler.id
        elif player_type == "promoter" and branch_player.federation_id:
            claimed_fed_id = fed_ids.get(branch_player.federation_id)
            if claimed_fed_id is None:
                raise BranchPlayerMissingError(
                    "Cannot open this checkpoint as a branch: your federation "
                    "did not exist when this checkpoint was saved."
                )
        elif player_type == "wrestler" and branch_player.wrestler_id:
            claimed_wrestler_id = wrestler_ids.get(branch_player.wrestler_id)
            if claimed_wrestler_id is None:
                raise BranchPlayerMissingError(
                    "Cannot open this checkpoint as a branch: your wrestler "
                    "did not exist when this checkpoint was saved."
                )

        elif player_type == "manager" and branch_player.manager_id:
            claimed_manager_id = id_map.get(branch_player.manager_id)
            if claimed_manager_id is None:
                raise BranchPlayerMissingError(
                    "Cannot open this checkpoint as a branch: your manager "
                    "did not exist when this checkpoint was saved."
                )

        created_player = PlayerDB(
            user_id=branch_player.user_id,
            world_id=branch_world_id,
            player_type=player_type,
            federation_id=claimed_fed_id,
            wrestler_id=claimed_wrestler_id,
            manager_id=claimed_manager_id,
        )
        db.add(created_player)

    if created_player is not None:
        db.flush()
    claimed_fed_id = created_player.federation_id if created_player is not None else None
    claimed_wrestler_id = created_player.wrestler_id if created_player is not None else None

    for fed in db.query(GameFederationDB).filter(
        GameFederationDB.world_id == branch_world_id,
        GameFederationDB.is_npc.is_(False),
    ).all():
        if fed.id != claimed_fed_id:
            fed.is_npc = True

    for wrestler in db.query(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == branch_world_id,
        GameWrestlerDB.is_npc.is_(False),
    ).all():
        if wrestler.id != claimed_wrestler_id:
            wrestler.is_npc = True
            if isinstance(wrestler.personality_traits, dict) and wrestler.personality_traits.get("player_controlled"):
                traits = dict(wrestler.personality_traits)
                traits["player_controlled"] = False
                wrestler.personality_traits = traits

    db.flush()
    return created_player


def _claim_branch_entity(db: Session, world_id: str, model, player_link, entity_id: str | None):
    from models.core_models import PlayerDB

    entity = db.query(model).filter_by(world_id=world_id, id=entity_id).first() if entity_id is not None else None
    if entity is None:
        raise BranchRoleError("Selected role is not available in the snapshot")
    if db.query(PlayerDB.id).filter(PlayerDB.world_id == world_id, player_link == entity.id).first():
        raise BranchRoleError("Selected role is already controlled in this world")
    entity.is_npc = False
    return entity


def _expunge_deleted_rows(db: Session, model_by_table: dict, world_id: str, preserved_ids: set) -> None:
    """Evict the overwritten world's child-table ORM instances: their rows are gone, or about to be new ones."""
    from models.core_models import WorldDB

    child_classes = tuple(cls for cls in model_by_table.values() if cls is not WorldDB)
    for obj in list(db.identity_map.values()):
        if isinstance(obj, child_classes):
            state = inspect(obj)
            # An expired row is read again before it's used, so only what is still loaded can be out of date.
            its_world = state.dict.get("world_id") if "world_id" in state.mapper.columns else world_id
            if its_world == world_id or state.identity and state.identity[0] in preserved_ids:
                db.expunge(obj)


def _delete_existing_world_data(db: Session, world_id: str, model_by_table: dict) -> None:
    """Clear out a world's child-table rows before overwriting it in place.

    The world row itself is left alone here — see _upsert_world_row, which
    updates it rather than deleting and recreating it.
    """
    from models.core_models import WorldDB

    for model_cls in reversed(list(model_by_table.values())):
        if model_cls is WorldDB:
            continue
        db.query(model_cls).filter(_world_scope(model_cls.__table__, world_id)).delete(synchronize_session=False)
    db.flush()


def export_snapshot_to_file(snapshot: Dict[str, Any], filepath: str) -> str:
    """Write a snapshot's compressed data to a file."""
    with open(filepath, "wb") as f:
        f.write(snapshot["data"])
    logger.info("Snapshot exported to %s (%d bytes)", filepath, snapshot["size_bytes"])
    return filepath


def import_snapshot_from_file(filepath: str) -> bytes:
    """Read compressed snapshot data from a file."""
    with open(filepath, "rb") as f:
        data = f.read()
    logger.info("Snapshot imported from %s (%d bytes)", filepath, len(data))
    return data
