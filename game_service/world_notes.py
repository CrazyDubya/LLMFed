"""One JSON note per world and subject, kept in ``WorldStateDB``.

For small features whose state is a few lines: no table, no migration, and
checkpoints carry the note along (ids inside it are remapped in a branch).
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from models.core_models import WorldStateDB


def _row(db: Session, world_id: str, key: str) -> Optional[WorldStateDB]:
    return db.query(WorldStateDB).filter_by(world_id=world_id, key=key).first()


def load(db: Session, world_id: str, key: str) -> Dict[str, Any]:
    """A copy to change freely; pass it back to :func:`save`."""
    row = _row(db, world_id, key)
    return dict(row.value or {}) if row is not None else {}


def save(db: Session, world_id: str, key: str, value: Dict[str, Any]) -> None:
    row = _row(db, world_id, key)
    if row is None:
        db.add(WorldStateDB(world_id=world_id, key=key, value=value))
    else:
        row.value = dict(value)
    db.flush()
