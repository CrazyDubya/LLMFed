#!/usr/bin/env python3
"""Copy a game's SQLite file while the server is running.

    python scripts/backup_sqlite.py backups/llmfed-2026-12-27.db
    python scripts/backup_sqlite.py --from llmfed.db backups/llmfed.db

Copying the file by hand while the game runs can miss the latest weeks, which wait in
``llmfed.db-wal`` for a while. This asks SQLite for a complete copy, checks it, and only then
puts it in place. Without ``--from`` it copies the database in ``DATABASE_URL``.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

from sqlalchemy.engine import make_url


def source_file(url: str) -> Path:
    parsed = make_url(url)
    if not parsed.drivername.startswith("sqlite") or not parsed.database or parsed.database == ":memory:":
        raise SystemExit("DATABASE_URL isn't a SQLite file. For Postgres, use pg_dump.")
    return Path(parsed.database)


def back_up(source: Path, target: Path) -> None:
    if not source.is_file():
        raise SystemExit(f"There's no database at {source}.")
    if target.exists() and target.samefile(source):
        raise SystemExit("Back up to another file than the game's own.")
    target.parent.mkdir(parents=True, exist_ok=True)
    unfinished = target.with_name(target.name + ".part")
    unfinished.unlink(missing_ok=True)
    game, copy = sqlite3.connect(source, timeout=60), sqlite3.connect(unfinished)
    try:
        game.backup(copy)
        copy.execute("PRAGMA journal_mode = DELETE")  # one file, nothing beside it
        found = copy.execute("PRAGMA quick_check").fetchone()[0]
    finally:
        copy.close()
        game.close()
    if found != "ok":
        unfinished.unlink()
        raise SystemExit(f"The copy didn't check out: {found}")
    unfinished.replace(target)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Copy a game's SQLite file while the server is running.")
    parser.add_argument("target", type=Path, help="where to put the copy")
    parser.add_argument("--from", dest="source", type=Path, help="the file to copy; DATABASE_URL's when left out")
    args = parser.parse_args(argv)
    source = args.source or source_file(os.getenv("DATABASE_URL", "sqlite:///./llmfed.db"))
    back_up(source, args.target)
    print(f"Copied {source} to {args.target} ({args.target.stat().st_size / 1e6:.1f} MB).")


if __name__ == "__main__":
    sys.exit(main())
