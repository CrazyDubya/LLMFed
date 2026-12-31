"""A database built only from migrations can be queried by the agent service models."""

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from models.db_models import AgentDB, FederationDB

ROOT = Path(__file__).parents[1]


def test_migrated_database_has_webhook_url(tmp_path):
    url = f"sqlite:///{tmp_path / 'migrated.db'}"
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, check=True,
                   env={**os.environ, "DATABASE_URL": url}, capture_output=True)
    engine = create_engine(url)
    try:
        with Session(engine) as db:
            assert db.query(AgentDB).all() == []
            assert db.query(FederationDB).all() == []
    finally:
        engine.dispose()
