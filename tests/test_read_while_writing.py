"""Pages open while a week is being saved to a SQLite file, and a running game can be backed up."""

import asyncio
import importlib.util
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import create_async_engine

from agent_service.database import SQLITE_CONNECT_ARGS, queue_sqlite_writers, read_while_writing

_spec = importlib.util.spec_from_file_location(
    "backup_sqlite", Path(__file__).resolve().parents[1] / "scripts" / "backup_sqlite.py")
backup_sqlite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backup_sqlite)


@pytest.fixture
def game(tmp_path):
    path = tmp_path / "game.db"
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False, **SQLITE_CONNECT_ARGS, "timeout": 0.2})
    queue_sqlite_writers(engine)
    read_while_writing(engine)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE weeks (n INTEGER, notes TEXT)"))
        conn.execute(text("INSERT INTO weeks VALUES (1, 'first')"))
    yield path, engine
    engine.dispose()


def _weeks(conn):
    return conn.execute(text("SELECT count(*) FROM weeks")).scalar()


def test_a_page_reads_the_old_world_while_a_big_week_is_saved(game):
    _, engine = game
    with engine.connect() as week, engine.connect() as page:
        week.execute(text("PRAGMA cache_size = 5"))  # so the week spills to the file before it's done
        for n in range(200):
            week.execute(text("INSERT INTO weeks VALUES (:n, :notes)"), {"n": n, "notes": "x" * 2000})
        assert _weeks(page) == 1
        page.rollback()
        week.commit()
        assert _weeks(page) == 201


def test_the_async_engine_reads_the_same_way(tmp_path):
    async def go():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'game.db'}")
        read_while_writing(engine.sync_engine)
        async with engine.connect() as conn:
            found = [(await conn.execute(text(f"PRAGMA {name}"))).scalar() for name in ("journal_mode", "synchronous")]
        await engine.dispose()
        return found

    assert asyncio.run(go()) == ["wal", 1]


def test_a_database_in_memory_is_left_alone():
    engine = create_engine("sqlite://")
    read_while_writing(engine)
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "memory"


def test_a_backup_of_a_running_game_has_the_latest_week(game, tmp_path, monkeypatch, capsys):
    path, engine = game
    with engine.connect() as page, engine.begin() as conn:
        assert _weeks(page) == 1  # somebody is reading, so the log can't be folded in yet
        conn.execute(text("INSERT INTO weeks VALUES (2, 'second')"))
    target = tmp_path / "backups" / "copy.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{path}")
    backup_sqlite.main([str(target)])
    assert "Copied" in capsys.readouterr().out
    assert sorted(p.name for p in target.parent.iterdir()) == ["copy.db"]
    copy = sqlite3.connect(target)
    assert copy.execute("SELECT n FROM weeks ORDER BY n").fetchall() == [(1,), (2,)]
    copy.close()


@pytest.mark.parametrize(("url", "says"), [
    ("postgresql://u:p@db/llmfed", "pg_dump"), ("sqlite://", "isn't a SQLite file"), ("sqlite:////nowhere/game.db", "no database"),
])
def test_a_backup_says_why_it_cannot(tmp_path, monkeypatch, url, says):
    monkeypatch.setenv("DATABASE_URL", url)
    with pytest.raises(SystemExit, match=says):
        backup_sqlite.main([str(tmp_path / "copy.db")])


def test_a_backup_never_lands_on_the_game_itself(game):
    path, _ = game
    with pytest.raises(SystemExit, match="another file"):
        backup_sqlite.main(["--from", str(path), str(path)])
