import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from alembic.migration import MigrationContext
from alembic.operations import Operations
import pytest
from sqlalchemy import create_engine


ROOT = Path(__file__).resolve().parents[1]
MASTER_HEAD = "3313c01b8b58"
LEGACY_HEAD = "9a7c5fdfaba6"
PRESETS_REVISION = "f06b2d4a761c"
CHECKPOINTS_REVISION = "f3a8c2d91045"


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


@pytest.mark.parametrize("driver", ["sqlite", "sqlite+aiosqlite"])
def test_upgrade_fresh_database(tmp_path, driver):
    db_path = tmp_path / "fresh.db"
    db_url = f"{driver}:///{db_path}"

    alembic(db_url, "upgrade", "head")

    assert_at_single_head(db_url, db_path)
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT id FROM audit_log").fetchall() == []
        assert db.execute("SELECT id FROM world_snapshots").fetchall() == []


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
        win_streak = db.execute(
            "SELECT \"notnull\", dflt_value FROM pragma_table_info('game_wrestlers') WHERE name='win_streak'"
        ).fetchone()
        assert win_streak == (0, "'0'")
        if revision == LEGACY_HEAD:
            assert db.execute("SELECT id, win_streak FROM game_wrestlers ORDER BY id").fetchall() == [
                ("active", 3), ("legacy", 0)
            ]


@pytest.mark.parametrize(
    ("revisions", "chained", "offline"),
    [
        ((PRESETS_REVISION,), False, False),
        ((CHECKPOINTS_REVISION,), False, False),
        ((PRESETS_REVISION, CHECKPOINTS_REVISION), False, False),
        ((PRESETS_REVISION, CHECKPOINTS_REVISION), True, False),
        ((PRESETS_REVISION, CHECKPOINTS_REVISION), True, True),
    ],
    ids=["presets", "checkpoints", "both", "chained", "chained-offline"],
)
def test_upgrade_from_presets_and_checkpoints(tmp_path, revisions, chained, offline):
    db_path = tmp_path / "integration.db"
    db_url = f"sqlite:///{db_path}"
    had_presets = PRESETS_REVISION in revisions
    had_checkpoints = CHECKPOINTS_REVISION in revisions
    slot = '{"match_type": "singles"}'
    preset_slots = '[{"segment_type": "match", "match_type": "singles"}]'
    table_counts, snapshot_data = '{"shows": 1}', b"\x01\x02"
    for revision in revisions:
        alembic(db_url, "upgrade", revision)
    if chained:
        alembic(db_url, "stamp", "--purge", PRESETS_REVISION)

    with sqlite3.connect(db_path) as db:
        heads = db.execute("SELECT version_num FROM alembic_version").fetchall()
        expected_heads = {PRESETS_REVISION} if chained else set(revisions)
        assert {revision for (revision,) in heads} == expected_heads
        tables = db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        installed_tables = {name for (name,) in tables.fetchall()}
        assert ("show_presets" in installed_tables) == had_presets
        assert ("world_snapshots" in installed_tables) == had_checkpoints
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
        if had_presets:
            db.execute(
                "INSERT INTO show_presets "
                "(id, world_id, federation_id, name, show_type, capacity, slots) "
                "VALUES ('preset', 'world', 'fed', 'Weekly', 'weekly', 1000, ?)",
                (preset_slots,),
            )
            db.execute(
                "UPDATE show_segments SET slot = ? WHERE id = 'segment'", (slot,)
            )
        if had_checkpoints:
            db.execute(
                "INSERT INTO world_snapshots "
                "(id, world_id, table_counts, data, created_at) "
                "VALUES ('snapshot', 'world', ?, ?, CURRENT_TIMESTAMP)",
                (table_counts, snapshot_data),
            )

    if offline:
        sql = alembic(db_url, "upgrade", f"{PRESETS_REVISION}:head", "--sql")
        with sqlite3.connect(db_path) as db:
            db.executescript(sql)
    else:
        alembic(db_url, "upgrade", "head")

    assert_at_single_head(db_url, db_path)
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT id, name, slots FROM show_presets").fetchall() == (
            [("preset", "Weekly", preset_slots)] if had_presets else []
        )
        snapshots = db.execute("SELECT id, table_counts, data FROM world_snapshots")
        assert snapshots.fetchall() == (
            [("snapshot", table_counts, snapshot_data)] if had_checkpoints else []
        )
        indexes = db.execute("SELECT name FROM pragma_index_list('world_snapshots')")
        assert {
            "ix_world_snapshots_created_at",
            "ix_world_snapshots_created_by_user_id",
            "ix_world_snapshots_world_id",
        } <= {name for (name,) in indexes}
        assert db.execute("SELECT id, slot FROM show_segments").fetchall() == [
            ("segment", slot if had_presets else None)
        ]
