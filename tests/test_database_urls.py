import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]


def _inspect_database_module(database_url: str) -> dict[str, object]:
    code = (
        "import json, agent_service.database as db; "
        "exports = sorted(name for name in dir(db) if not name.startswith('_')); "
        "print(json.dumps({"
        "'async_url': db.DATABASE_URL, "
        "'async_driver': db.engine.dialect.driver, "
        "'has_sync_export': any('sync' in name.lower() and 'async' not in name.lower() for name in exports)"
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
def test_postgres_async_engine_uses_asyncpg(raw_url):
    info = _inspect_database_module(raw_url)

    assert info["async_url"] == "postgresql+asyncpg://llmfed:changeme@db:5432/llmfed"
    assert info["async_driver"] == "asyncpg"
    assert info["has_sync_export"] is False


@pytest.mark.parametrize(
    "raw_url",
    [
        "sqlite:///./example.db",
        "sqlite+aiosqlite:///./example.db",
    ],
)
def test_sqlite_urls_keep_expected_async_driver(raw_url):
    info = _inspect_database_module(raw_url)

    assert info["async_url"] == "sqlite+aiosqlite:///./example.db"
    assert info["async_driver"] == "aiosqlite"
    assert info["has_sync_export"] is False
