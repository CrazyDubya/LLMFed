import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]


def _inspect_database_module(database_url: str) -> dict[str, str]:
    code = (
        "import json, agent_service.database as db; "
        "print(json.dumps({"
        "'async_url': db.DATABASE_URL, "
        "'sync_url': db.SYNC_DATABASE_URL, "
        "'async_driver': db.engine.dialect.driver, "
        "'sync_driver': db.sync_engine.dialect.driver"
        "}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": database_url},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)


@pytest.mark.parametrize(
    "raw_url",
    [
        "postgresql+asyncpg://llmfed:changeme@db:5432/llmfed",
        "postgresql://llmfed:changeme@db:5432/llmfed",
    ],
)
def test_postgres_sync_engine_uses_psycopg2(raw_url):
    info = _inspect_database_module(raw_url)

    assert info["async_url"] == "postgresql+asyncpg://llmfed:changeme@db:5432/llmfed"
    assert info["sync_url"] == "postgresql+psycopg2://llmfed:changeme@db:5432/llmfed"
    assert info["async_driver"] == "asyncpg"
    assert info["sync_driver"] == "psycopg2"


@pytest.mark.parametrize(
    "raw_url",
    [
        "sqlite:///./example.db",
        "sqlite+aiosqlite:///./example.db",
    ],
)
def test_sqlite_urls_keep_expected_drivers(raw_url):
    info = _inspect_database_module(raw_url)

    assert info["async_url"] == "sqlite+aiosqlite:///./example.db"
    assert info["sync_url"] == "sqlite:///./example.db"
    assert info["async_driver"] == "aiosqlite"
    assert info["sync_driver"] == "pysqlite"


def test_sqlite_engines_enable_wal_and_busy_timeout(tmp_path):
    db_file = tmp_path / "pragmas.db"
    code = """
import asyncio
import json
from sqlalchemy import text
import agent_service.database as db

with db.sync_engine.connect() as conn:
    sync_info = {
        "journal_mode": conn.execute(text("PRAGMA journal_mode")).scalar().lower(),
        "synchronous": conn.execute(text("PRAGMA synchronous")).scalar(),
        "busy_timeout": conn.execute(text("PRAGMA busy_timeout")).scalar(),
    }

async def check_async():
    async with db.engine.connect() as conn:
        jm = (await conn.execute(text("PRAGMA journal_mode"))).scalar().lower()
        syn = (await conn.execute(text("PRAGMA synchronous"))).scalar()
        bt = (await conn.execute(text("PRAGMA busy_timeout"))).scalar()
    await db.engine.dispose()
    return {"journal_mode": jm, "synchronous": syn, "busy_timeout": bt}

async_info = asyncio.run(check_async())
db.sync_engine.dispose()
print(json.dumps({"sync": sync_info, "async": async_info}))
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": f"sqlite:///{db_file}"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    info = json.loads(result.stdout)
    for key in ("sync", "async"):
        assert info[key]["journal_mode"] == "wal"
        assert info[key]["synchronous"] == 1  # NORMAL
        assert info[key]["busy_timeout"] == 30000
