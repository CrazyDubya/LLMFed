import hashlib
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
import pytest
from sqlalchemy import create_engine, inspect


ROOT = Path(__file__).resolve().parents[1]
MASTER_HEAD = "3313c01b8b58"
LEGACY_HEAD = "9a7c5fdfaba6"
SHOW_CANCELLATION_REVISION = "e713ca167b92"
AUDIENCE_REVISION = "d5ab620ee17a"
PRESETS_REVISION = "f06b2d4a761c"
CHECKPOINTS_REVISION = "f3a8c2d91045"
CHAINED_HEAD = "a4c7e2f19b83"
MEMORY_REVISION = "c5d18e2a7f34"
REPAIR_REVISION = "2ad71a0cb6e4"
DREAM_MATCHES_REVISION = "e3b8f1a6c2d9"
HASH_API_KEYS_REVISION = "f9a4c7e2b1d8"


def alembic(db_url, *args):
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": db_url},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def assert_at_single_head(db_url, db_path):
    heads = alembic(db_url, "heads").splitlines()
    assert len(heads) == 1, heads
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchall() == [
            (heads[0].split()[0],)
        ]


@pytest.mark.parametrize(
    ("start", "has_presets", "has_checkpoints", "offline"),
    [
        (PRESETS_REVISION, True, False, False),
        (CHECKPOINTS_REVISION, False, True, False),
        (None, True, True, False),
        (CHAINED_HEAD, True, False, False),
        (CHAINED_HEAD, True, True, False),
        (CHAINED_HEAD, True, True, True),
        (MEMORY_REVISION, True, False, False),
    ],
    ids=[
        "presets-only", "checkpoints-only", "both-original-heads",
        "already-upgraded-without-checkpoints", "already-upgraded",
        "already-upgraded-offline", "character-memory-without-checkpoints",
    ],
)
def test_upgrade_from_presets_and_checkpoints(
    tmp_path, start, has_presets, has_checkpoints, offline,
):
    db_path = tmp_path / "integration.db"
    db_url = f"sqlite:///{db_path}"
    initial = CHECKPOINTS_REVISION if has_checkpoints else SHOW_CANCELLATION_REVISION
    alembic(db_url, "upgrade", initial)
    if has_presets:
        presets = ScriptDirectory(str(ROOT / "alembic")).get_revision(PRESETS_REVISION)
        engine = create_engine(db_url)
        with engine.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                presets.module.upgrade()
        engine.dispose()
        if start is None:
            with sqlite3.connect(db_path) as db:
                db.execute(
                    "INSERT INTO alembic_version VALUES (?)", (PRESETS_REVISION,)
                )
        else:
            alembic(db_url, "stamp", "--purge", PRESETS_REVISION)
    if start in (CHAINED_HEAD, MEMORY_REVISION):
        alembic(db_url, "upgrade", start)
        if not has_checkpoints:
            # The previous graph could reach this revision without this table.
            with sqlite3.connect(db_path) as db:
                db.execute("DROP TABLE world_snapshots")

    slot = '{"match_type": "singles"}'
    preset_slots = '[{"segment_type": "match", "match_type": "singles"}]'
    table_counts, snapshot_data = '{"shows": 1}', b"\x01\x02"
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO worlds (id, name) VALUES ('world', 'World')")
        db.execute(
            "INSERT INTO game_federations (id, world_id, name) "
            "VALUES ('fed', 'world', 'Fed')"
        )
        db.execute(
            "INSERT INTO shows (id, world_id, federation_id, name, game_date) "
            "VALUES ('show', 'world', 'fed', 'Weekly', '2026-01-02')"
        )
        db.execute(
            "INSERT INTO show_segments (id, show_id, position, segment_type) "
            "VALUES ('segment', 'show', 1, 'match')"
        )
        if has_presets:
            db.execute(
                "INSERT INTO show_presets "
                "(id, world_id, federation_id, name, show_type, capacity, slots) "
                "VALUES ('preset', 'world', 'fed', 'Weekly', 'weekly', 1000, ?)",
                (preset_slots,),
            )
            db.execute(
                "UPDATE show_segments SET slot = ? WHERE id = 'segment'", (slot,)
            )
        if has_checkpoints:
            db.execute(
                "INSERT INTO world_snapshots "
                "(id, world_id, table_counts, data, created_at) "
                "VALUES ('snapshot', 'world', ?, ?, CURRENT_TIMESTAMP)",
                (table_counts, snapshot_data),
            )

    if offline:
        sql = alembic(db_url, "upgrade", f"{start}:head", "--sql")
        with sqlite3.connect(db_path) as db:
            db.executescript(sql)
    else:
        alembic(db_url, "upgrade", "head")

    assert_at_single_head(db_url, db_path)
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT id, name, slots FROM show_presets").fetchall() == (
            [("preset", "Weekly", preset_slots)] if has_presets else []
        )
        snapshots = db.execute("SELECT id, table_counts, data FROM world_snapshots")
        assert snapshots.fetchall() == (
            [("snapshot", table_counts, snapshot_data)] if has_checkpoints else []
        )
        indexes = db.execute("SELECT name FROM pragma_index_list('world_snapshots')")
        assert {
            "ix_world_snapshots_created_at",
            "ix_world_snapshots_created_by_user_id",
            "ix_world_snapshots_world_id",
        } <= {name for (name,) in indexes}
        assert db.execute("SELECT id, slot FROM show_segments").fetchall() == [
            ("segment", slot if has_presets else None)
        ]


@pytest.mark.parametrize("driver", ["sqlite", "sqlite+aiosqlite"])
def test_upgrade_fresh_database(tmp_path, driver):
    db_path = tmp_path / "fresh.db"
    db_url = f"{driver}:///{db_path}"

    alembic(db_url, "upgrade", "head")

    assert_at_single_head(db_url, db_path)
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT id FROM audit_log").fetchall() == []
        assert db.execute("SELECT id, wrestler_index FROM world_snapshots").fetchall() == []
        assert db.execute("SELECT audience_impact FROM shows").fetchall() == []
        assert db.execute("SELECT fan_base_snapshot FROM game_federations").fetchall() == []
        assert db.execute("SELECT federation_id, wrestler_id FROM scouting_shortlist_entries").fetchall() == []
        assert db.execute("SELECT id FROM promoter_tournaments").fetchall() == []
        assert db.execute("SELECT id FROM tournament_bout_bookings").fetchall() == []
        assert db.execute("SELECT id, intent_type, status FROM wrestler_intents").fetchall() == []
        assert db.execute("SELECT id FROM wrestler_memories").fetchall() == []
        assert db.execute("SELECT id, code, uses FROM world_invites").fetchall() == []
        assert db.execute("SELECT host_user_id FROM worlds").fetchall() == []
        assert db.execute("SELECT role FROM world_invites").fetchall() == []
        assert db.execute("SELECT world_id, user_id FROM world_spectators").fetchall() == []


def test_existing_worlds_are_hosted_by_whoever_joined_first(tmp_path):
    db_path = tmp_path / "hosts.db"
    db_url = f"sqlite:///{db_path}"
    alembic(db_url, "upgrade", REPAIR_REVISION)
    with sqlite3.connect(db_path) as db:
        for uid in ("first", "second"):
            db.execute(
                "INSERT INTO users (id, email, username, password_hash) VALUES (?, ?, ?, 'x')",
                (uid, f"{uid}@example.test", uid),
            )
        db.execute("INSERT INTO worlds (id, name) VALUES ('played', 'Played'), ('empty', 'Empty')")
        db.execute(
            "INSERT INTO players (id, user_id, world_id, player_type, created_at) VALUES "
            "('p2', 'second', 'played', 'promoter', '2026-01-02 00:00:00'), "
            "('p1', 'first', 'played', 'promoter', '2026-01-01 00:00:00')"
        )

    alembic(db_url, "upgrade", "head")

    with sqlite3.connect(db_path) as db:
        hosts = dict(db.execute("SELECT id, host_user_id FROM worlds").fetchall())
    assert hosts == {"played": "first", "empty": None}

    alembic(db_url, "downgrade", REPAIR_REVISION)
    with sqlite3.connect(db_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(worlds)")}
        assert "host_user_id" not in columns
        assert db.execute("SELECT count(*) FROM worlds").fetchone() == (2,)


def test_offline_audience_upgrade_renders_both_columns(tmp_path):
    db_path = tmp_path / "offline.db"
    sql = alembic(f"sqlite:///{db_path}", "upgrade", f"{SHOW_CANCELLATION_REVISION}:{AUDIENCE_REVISION}", "--sql")

    assert "ALTER TABLE shows ADD COLUMN audience_impact JSON;" in sql
    assert "ALTER TABLE game_federations ADD COLUMN fan_base_snapshot JSON;" in sql
    assert not db_path.exists()


@pytest.mark.parametrize("previous_head", [CHAINED_HEAD, MEMORY_REVISION])
def test_downgrade_to_previous_release_preserves_checkpoints(tmp_path, previous_head):
    db_path = tmp_path / "previous-release.db"
    db_url = f"sqlite:///{db_path}"
    alembic(db_url, "upgrade", "head")
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO worlds (id, name) VALUES ('world', 'World')")
        db.execute(
            "INSERT INTO world_snapshots "
            "(id, world_id, table_counts, data, created_at) "
            "VALUES ('keep-me', 'world', '{}', X'FF', CURRENT_TIMESTAMP)"
        )

    alembic(db_url, "downgrade", previous_head)

    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchall() == [
            (previous_head,)
        ]
        assert db.execute("SELECT id, data FROM world_snapshots").fetchall() == [
            ("keep-me", b"\xff")
        ]


@pytest.mark.parametrize("revision", [MASTER_HEAD, LEGACY_HEAD, "heads"])
def test_upgrade_master_database(tmp_path, revision):
    db_path = tmp_path / "existing.db"
    db_url = f"sqlite:///{db_path}"
    alembic(db_url, "upgrade", MASTER_HEAD)
    if revision == LEGACY_HEAD:
        # The original sibling revision had a nullable win_streak without a server default.
        engine = create_engine(db_url)
        with engine.begin() as connection:
            ops = Operations(MigrationContext.configure(connection))
            with ops.batch_alter_table("game_wrestlers") as batch:
                batch.alter_column("win_streak", server_default=None)
        engine.dispose()
    if revision != MASTER_HEAD:
        targets = (MASTER_HEAD, LEGACY_HEAD) if revision == "heads" else (revision,)
        alembic(db_url, "stamp", "--purge", *targets)

    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO audit_log (id, timestamp, entity_type, entity_id, field_name, action) "
            "VALUES ('keep-me', CURRENT_TIMESTAMP, 'wrestler', 'w1', 'name', 'update')"
        )
        if revision == LEGACY_HEAD:
            db.execute("INSERT INTO worlds (id, name) VALUES ('world', 'World')")
            db.execute(
                "INSERT INTO game_wrestlers (id, world_id, name, win_streak) "
                "VALUES ('legacy', 'world', 'Legacy', NULL), ('active', 'world', 'Active', 3)"
            )

    alembic(db_url, "upgrade", "head")

    assert_at_single_head(db_url, db_path)
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT id FROM audit_log").fetchall() == [("keep-me",)]
        assert db.execute("SELECT id FROM world_snapshots").fetchall() == []
        assert db.execute("SELECT federation_id, wrestler_id FROM scouting_shortlist_entries").fetchall() == []
        win_streak = db.execute(
            "SELECT \"notnull\", dflt_value FROM pragma_table_info('game_wrestlers') WHERE name='win_streak'"
        ).fetchone()
        assert win_streak == (0, "'0'")
        if revision == LEGACY_HEAD:
            assert db.execute("SELECT id, win_streak FROM game_wrestlers ORDER BY id").fetchall() == [
                ("active", 3), ("legacy", 0)
            ]


def test_existing_plaintext_api_keys_are_hashed_in_place(tmp_path):
    db_path = tmp_path / "api-keys.db"
    db_url = f"sqlite:///{db_path}"
    alembic(db_url, "upgrade", DREAM_MATCHES_REVISION)

    raw_key = "aB3dE5fG7hI9jK1lM3nO5pQ7rS9tU1vW3xY5zA7bC9dE1fG3"
    expected_digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    already_hashed = hashlib.sha256(b"already-hashed-key").hexdigest()

    with sqlite3.connect(db_path) as db:
        db.executemany(
            "INSERT INTO users (id, email, username, password_hash, api_key) VALUES (?, ?, ?, 'x', ?)",
            [
                ("u_plain", "plain@example.test", "plain", raw_key),
                ("u_hashed", "hashed@example.test", "hashed", already_hashed),
                ("u_none", "none@example.test", "none", None),
                ("u_blank", "blank@example.test", "blank", "   "),
            ],
        )

    alembic(db_url, "upgrade", "head")
    assert_at_single_head(db_url, db_path)

    with sqlite3.connect(db_path) as db:
        stored = dict(db.execute("SELECT id, api_key FROM users").fetchall())

    assert stored == {
        "u_plain": expected_digest,
        "u_hashed": already_hashed,
        "u_none": None,
        "u_blank": None,
    }


def test_snapshot_wrestler_index_upgrade_and_downgrade(tmp_path):
    db_path = tmp_path / "wrestler-index.db"
    db_url = f"sqlite:///{db_path}"
    alembic(db_url, "upgrade", HASH_API_KEYS_REVISION)
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO worlds (id, name) VALUES ('world', 'World')")
        db.execute(
            "INSERT INTO world_snapshots "
            "(id, world_id, table_counts, data, created_at) "
            "VALUES ('legacy-snap', 'world', '{}', X'AB', CURRENT_TIMESTAMP)"
        )

    alembic(db_url, "upgrade", "head")
    assert_at_single_head(db_url, db_path)
    with sqlite3.connect(db_path) as db:
        assert db.execute(
            "SELECT id, wrestler_index, data FROM world_snapshots WHERE id = 'legacy-snap'"
        ).fetchall() == [("legacy-snap", None, b"\xab")]
        db.execute(
            "UPDATE world_snapshots SET wrestler_index = ? WHERE id = 'legacy-snap'",
            ('{"wrestlers": {}, "stats": {}}',),
        )

    alembic(db_url, "downgrade", HASH_API_KEYS_REVISION)
    with sqlite3.connect(db_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(world_snapshots)")}
        assert "wrestler_index" not in columns
        assert db.execute("SELECT id, data FROM world_snapshots").fetchall() == [
            ("legacy-snap", b"\xab")
        ]


LEGACY_V1_TABLES = ("reigns", "titles", "venues", "tier9_immutables", "card_revenue")


PRE_V1_CLEANUP_REVISION = "f9a4c7e2b1d8"


def _create_legacy_v1_tables(db_path: Path) -> None:
    with sqlite3.connect(db_path) as db:
        db.executescript(
            """
            CREATE TABLE titles (
                title_id VARCHAR NOT NULL PRIMARY KEY,
                federation_id VARCHAR NOT NULL REFERENCES federations(federation_id),
                name VARCHAR NOT NULL,
                tier VARCHAR NOT NULL,
                prestige INTEGER,
                created_at DATETIME,
                updated_at DATETIME
            );
            CREATE TABLE reigns (
                reign_id VARCHAR NOT NULL PRIMARY KEY,
                title_id VARCHAR NOT NULL REFERENCES titles(title_id),
                champion_id VARCHAR NOT NULL REFERENCES agents(agent_id),
                start_date DATETIME NOT NULL,
                end_date DATETIME,
                end_reason VARCHAR,
                created_at DATETIME
            );
            CREATE TABLE venues (
                venue_id VARCHAR NOT NULL PRIMARY KEY,
                federation_id VARCHAR NOT NULL REFERENCES federations(federation_id),
                name VARCHAR NOT NULL,
                location VARCHAR,
                capacity INTEGER,
                venue_type VARCHAR,
                concessions_available BOOLEAN,
                ppv_capable BOOLEAN,
                created_at DATETIME,
                updated_at DATETIME
            );
            CREATE TABLE tier9_immutables (
                id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                federation_id VARCHAR NOT NULL REFERENCES federations(federation_id),
                card_id VARCHAR NOT NULL,
                card_date DATETIME NOT NULL,
                card_name VARCHAR,
                attendance INTEGER,
                match_records_json JSON NOT NULL,
                title_changes_json JSON NOT NULL,
                recorded_at DATETIME
            );
            CREATE TABLE card_revenue (
                id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                card_id VARCHAR NOT NULL,
                federation_id VARCHAR NOT NULL REFERENCES federations(federation_id),
                gate_revenue INTEGER,
                ppv_revenue INTEGER,
                concession_revenue INTEGER,
                attendance INTEGER,
                total_revenue INTEGER,
                metadata_json JSON,
                created_at DATETIME
            );
            """
        )


def test_drop_legacy_v1_tables_drops_empty_tables_and_is_idempotent(tmp_path):
    db_path = tmp_path / "legacy_empty.db"
    db_url = f"sqlite:///{db_path}"
    alembic(db_url, "upgrade", PRE_V1_CLEANUP_REVISION)
    _create_legacy_v1_tables(db_path)

    alembic(db_url, "upgrade", "head")
    assert_at_single_head(db_url, db_path)

    with sqlite3.connect(db_path) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table_name in LEGACY_V1_TABLES:
        assert table_name not in tables

    # Downgrade is an explicit no-op and does not recreate retired v1 tables.
    alembic(db_url, "downgrade", PRE_V1_CLEANUP_REVISION)
    with sqlite3.connect(db_path) as db:
        tables_after_downgrade = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table_name in LEGACY_V1_TABLES:
        assert table_name not in tables_after_downgrade

    # Re-upgrading when tables are absent is a safe no-op.
    alembic(db_url, "upgrade", "head")
    assert_at_single_head(db_url, db_path)


def test_drop_legacy_v1_tables_preserves_non_empty_tables(tmp_path):
    db_path = tmp_path / "legacy_populated.db"
    db_url = f"sqlite:///{db_path}"
    alembic(db_url, "upgrade", PRE_V1_CLEANUP_REVISION)
    _create_legacy_v1_tables(db_path)

    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO federations (federation_id, name, description, tier, owner_user_id) "
            "VALUES ('f1', 'Fed One', 'Desc', 'indie', 'u1')"
        )
        db.execute(
            "INSERT INTO agents (agent_id, user_id, name, role, gimmick_description, llm_config) "
            "VALUES ('a1', 'u1', 'Champ', 'participant', 'Gimmick', '{}')"
        )
        db.execute(
            "INSERT INTO venues (venue_id, federation_id, name) VALUES ('v1', 'f1', 'Garden')"
        )
        db.execute(
            "INSERT INTO titles (title_id, federation_id, name, tier) VALUES ('t1', 'f1', 'World', 'main')"
        )
        db.execute(
            "INSERT INTO reigns (reign_id, title_id, champion_id, start_date) "
            "VALUES ('r1', 't1', 'a1', '2026-01-01 00:00:00')"
        )

    alembic(db_url, "upgrade", "head")
    assert_at_single_head(db_url, db_path)

    with sqlite3.connect(db_path) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "venues" in tables
        assert "titles" in tables
        assert "reigns" in tables
        assert "tier9_immutables" not in tables
        assert "card_revenue" not in tables
        assert db.execute("SELECT venue_id FROM venues").fetchall() == [("v1",)]
        assert db.execute("SELECT title_id FROM titles").fetchall() == [("t1",)]
        assert db.execute("SELECT reign_id FROM reigns").fetchall() == [("r1",)]


def test_v1_tables_removed_from_metadata_with_zero_drift(tmp_path):
    from alembic.autogenerate import compare_metadata
    import models  # noqa: F401
    from models.db_models import Base

    for table_name in LEGACY_V1_TABLES:
        assert table_name not in Base.metadata.tables

    db_path = tmp_path / "drift_check.db"
    db_url = f"sqlite:///{db_path}"
    alembic(db_url, "upgrade", "head")

    engine = create_engine(db_url)
    try:
        with engine.connect() as conn:
            mc = MigrationContext.configure(conn)
            diffs = compare_metadata(mc, Base.metadata)
    finally:
        engine.dispose()

    v1_diffs = [
        d for d in diffs
        if any(table_name in str(d) for table_name in LEGACY_V1_TABLES)
    ]
    assert v1_diffs == []


PRE_FK_INDEXES_REVISION = "f9a4c7e2b1d8"


FK_INDEXES_TABLES = (
    "show_segments",
    "matches",
    "championships",
    "storylines",
    "players",
)


EXPECTED_FK_INDEXES = {
    "show_segments": {
        "ix_show_segments_promo_id": ("promo_id",),
    },
    "matches": {
        "ix_matches_winner_id": ("winner_id",),
    },
    "championships": {
        "ix_championships_current_holder_id": ("current_holder_id",),
    },
    "storylines": {
        "ix_storylines_federation_id": ("federation_id",),
    },
    "players": {
        "ix_players_federation_id": ("federation_id",),
        "ix_players_wrestler_id": ("wrestler_id",),
    },
}


def _table_indexes(db_path: Path, table_name: str) -> dict[str, tuple[str, ...]]:
    engine = create_engine(f"sqlite:///{db_path}")
    try:
        inspector = inspect(engine)
        return {
            idx["name"]: tuple(idx["column_names"])
            for idx in inspector.get_indexes(table_name)
        }
    finally:
        engine.dispose()


@pytest.mark.parametrize("driver", ["sqlite", "sqlite+aiosqlite"])
def test_foreign_key_indexes_parity_with_models(tmp_path, driver):
    import models.game_models  # noqa: F401
    from models.db_models import Base

    migrated_path = tmp_path / "migrated.db"
    migrated_url = f"{driver}:///{migrated_path}"
    alembic(migrated_url, "upgrade", "head")
    assert_at_single_head(migrated_url, migrated_path)

    model_path = tmp_path / "models.db"
    model_engine = create_engine(f"sqlite:///{model_path}")
    try:
        Base.metadata.create_all(model_engine)
    finally:
        model_engine.dispose()

    for table in FK_INDEXES_TABLES:
        migrated_indexes = _table_indexes(migrated_path, table)
        model_indexes = _table_indexes(model_path, table)
        assert migrated_indexes == model_indexes, (table, migrated_indexes, model_indexes)
        for index_name, cols in EXPECTED_FK_INDEXES[table].items():
            assert migrated_indexes.get(index_name) == cols


@pytest.mark.parametrize(
    "db_url",
    [
        "sqlite:///{path}",
        "postgresql+psycopg2://user:pass@localhost/llmfed",
    ],
    ids=["sqlite", "postgresql"],
)
def test_offline_foreign_key_indexes_sql(tmp_path, db_url):
    db_path = tmp_path / "offline-fk.db"
    url = db_url.format(path=db_path)
    sql = alembic(url, "upgrade", f"{PRE_FK_INDEXES_REVISION}:head", "--sql")

    for table, indexes in EXPECTED_FK_INDEXES.items():
        for index_name, (col,) in indexes.items():
            assert f"CREATE INDEX IF NOT EXISTS {index_name} ON {table} ({col});" in sql
    assert not db_path.exists()


def test_downgrade_foreign_key_indexes_preserves_rows(tmp_path):
    db_path = tmp_path / "downgrade-fk.db"
    db_url = f"sqlite:///{db_path}"
    alembic(db_url, "upgrade", "head")

    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO worlds (id, name) VALUES ('w1', 'World')")
        db.execute(
            "INSERT INTO users (id, email, username, password_hash, role) "
            "VALUES ('u1', 'u1@example.test', 'u1', 'x', 'player')"
        )
        db.execute(
            "INSERT INTO game_federations (id, world_id, name) "
            "VALUES ('f1', 'w1', 'Fed')"
        )
        db.execute(
            "INSERT INTO game_wrestlers (id, world_id, name) "
            "VALUES ('wr1', 'w1', 'Wrestler')"
        )
        db.execute(
            "INSERT INTO shows (id, world_id, federation_id, name, game_date) "
            "VALUES ('sh1', 'w1', 'f1', 'Show', '2026-01-01')"
        )
        db.execute(
            "INSERT INTO championships (id, world_id, federation_id, name, current_holder_id) "
            "VALUES ('c1', 'w1', 'f1', 'World Title', 'wr1')"
        )
        db.execute(
            "INSERT INTO matches (id, world_id, championship_id, winner_id) "
            "VALUES ('m1', 'w1', 'c1', 'wr1')"
        )
        db.execute(
            "INSERT INTO promos (id, world_id, wrestler_id, content) "
            "VALUES ('p1', 'w1', 'wr1', 'Promo')"
        )
        db.execute(
            "INSERT INTO show_segments (id, show_id, position, segment_type, match_id, promo_id) "
            "VALUES ('s1', 'sh1', 1, 'match', 'm1', 'p1')"
        )
        db.execute(
            "INSERT INTO storylines (id, world_id, federation_id, name) "
            "VALUES ('sl1', 'w1', 'f1', 'Feud')"
        )
        db.execute(
            "INSERT INTO players (id, user_id, world_id, player_type, federation_id, wrestler_id) "
            "VALUES ('pl1', 'u1', 'w1', 'promoter', 'f1', 'wr1')"
        )

    alembic(db_url, "downgrade", PRE_FK_INDEXES_REVISION)

    for table, indexes in EXPECTED_FK_INDEXES.items():
        remaining = _table_indexes(db_path, table)
        for index_name in indexes:
            assert index_name not in remaining

    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchall() == [
            (PRE_FK_INDEXES_REVISION,)
        ]
        assert db.execute("SELECT id, match_id, promo_id FROM show_segments").fetchall() == [
            ("s1", "m1", "p1")
        ]
        assert db.execute("SELECT id, championship_id, winner_id FROM matches").fetchall() == [
            ("m1", "c1", "wr1")
        ]
        assert db.execute("SELECT id, current_holder_id FROM championships").fetchall() == [
            ("c1", "wr1")
        ]
        assert db.execute("SELECT id, federation_id FROM storylines").fetchall() == [
            ("sl1", "f1")
        ]
        assert db.execute("SELECT id, federation_id, wrestler_id FROM players").fetchall() == [
            ("pl1", "f1", "wr1")
        ]
