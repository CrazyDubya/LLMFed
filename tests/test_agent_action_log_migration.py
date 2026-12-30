"""A database built only from migrations can store agent actions."""

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from models.db_models import AgentActionLogDB

ROOT = Path(__file__).parents[1]


def test_migrated_database_stores_agent_actions(tmp_path):
    url = f"sqlite:///{tmp_path / 'migrated.db'}"
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, check=True,
                   env={**os.environ, "DATABASE_URL": url}, capture_output=True)
    engine = create_engine(url)
    try:
        with Session(engine) as db:
            db.add(AgentActionLogDB(event_id="e", agent_id="a", chosen_action_id="c"))
            db.commit()
            assert db.query(AgentActionLogDB).one().created_at is not None
        indexes = {index["name"] for index in inspect(engine).get_indexes("agent_action_log")}
        assert indexes == {index.name for index in AgentActionLogDB.__table__.indexes}
    finally:
        engine.dispose()
