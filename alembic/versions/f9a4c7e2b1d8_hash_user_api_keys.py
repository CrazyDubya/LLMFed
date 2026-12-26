"""Hash existing plaintext user API keys with SHA-256 in place.

Revision ID: f9a4c7e2b1d8
Revises: c4e8a1d7b530
"""

import hashlib
import re

from alembic import context, op
import sqlalchemy as sa

revision = "f9a4c7e2b1d8"
down_revision = "c4e8a1d7b530"
branch_labels = None
depends_on = None

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


def upgrade() -> None:
    if context.is_offline_mode():
        return

    bind = op.get_bind()
    users = sa.table(
        "users",
        sa.column("id", sa.String()),
        sa.column("api_key", sa.String(64)),
    )
    rows = bind.execute(
        sa.select(users.c.id, users.c.api_key).where(users.c.api_key.is_not(None))
    ).fetchall()

    for user_id, api_key in rows:
        if not isinstance(api_key, str) or not api_key.strip():
            bind.execute(
                users.update().where(users.c.id == user_id).values(api_key=None)
            )
            continue
        if _SHA256_HEX_RE.fullmatch(api_key):
            continue
        digest = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
        bind.execute(
            users.update().where(users.c.id == user_id).values(api_key=digest)
        )


def downgrade() -> None:
    # SHA-256 hashing is one-way; original plaintext API keys cannot be recovered.
    pass
