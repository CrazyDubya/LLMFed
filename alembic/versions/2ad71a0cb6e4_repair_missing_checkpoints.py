"""Repair checkpoint schema skipped by the former presets migration graph."""

from alembic import op
from alembic.script import ScriptDirectory

revision = "2ad71a0cb6e4"
down_revision = "c5d18e2a7f34"
branch_labels = None
depends_on = None


def upgrade() -> None:
    scripts = ScriptDirectory.from_config(op.get_context().config)
    checkpoints = scripts.get_revision("f3a8c2d91045")
    checkpoints.module.upgrade()


def downgrade() -> None:
    # Checkpoints belong to the previous release, even if it skipped their DDL.
    pass
