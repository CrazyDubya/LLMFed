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
SNAPSHOTS_REVISION = "f3a8c2d91045"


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
        assert db.execute("SELECT fan_base_snapshot FROM game_federations").fetchall() == []


@pytest.mark.parametrize("has_column", [False, True])
def test_upgrade_adds_fan_base_snapshot_once(tmp_path, has_column):
    db_path = tmp_path / "snapshots.db"
    db_url = f"sqlite:///{db_path}"
    alembic(db_url, "upgrade", SNAPSHOTS_REVISION)
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO worlds (id, name) VALUES ('world', 'World')")
        db.execute("INSERT INTO game_federations (id, world_id, name) VALUES ('fed', 'world', 'Fed')")
        if has_column:
            db.execute("ALTER TABLE game_federations ADD COLUMN fan_base_snapshot JSON")
            db.execute("UPDATE game_federations SET fan_base_snapshot = '{\"casual\": 1}'")

    alembic(db_url, "upgrade", "head")

    assert_at_single_head(db_url, db_path)
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT id, fan_base_snapshot FROM game_federations").fetchall() == [
            ("fed", '{"casual": 1}' if has_column else None)
        ]


def test_offline_upgrade_renders_fan_base_snapshot(tmp_path):
    db_path = tmp_path / "offline.db"
    sql = alembic(f"sqlite:///{db_path}", "upgrade", f"{SNAPSHOTS_REVISION}:head", "--sql")

    assert "ALTER TABLE game_federations ADD COLUMN fan_base_snapshot JSON;" in sql
    assert not db_path.exists()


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
        assert db.execute("SELECT fan_base_snapshot FROM game_federations").fetchall() == []
        win_streak = db.execute(
            "SELECT \"notnull\", dflt_value FROM pragma_table_info('game_wrestlers') WHERE name='win_streak'"
        ).fetchone()
        assert win_streak == (0, "'0'")
        if revision == LEGACY_HEAD:
            assert db.execute("SELECT id, win_streak FROM game_wrestlers ORDER BY id").fetchall() == [
                ("active", 3), ("legacy", 0)
            ]
