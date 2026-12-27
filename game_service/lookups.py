"""Rows found by a key that never changes, asked for once per session.

A game day asks for the same few rows hundreds of times: a wrestler's stats, a promotion's office, the
note a feature keeps on the world. Each ask was its own SELECT, and building and running a SELECT costs far
more than using the row. ``one`` runs the SELECT the first time and hands back the same object after that.

That is the object the SELECT would have given anyway: a session keeps one object per row, and a query never
overwrites what an object already holds. Two rules keep it so:

* only for keys that are unique and never change (a stats row's wrestler, a note's world and name), never for
  something that moves, like a status;
* "not there" isn't remembered, so a row made later in the day is found.

An object that was deleted is no longer the session's, and is looked up again. When a savepoint is undone,
what was read inside it is forgotten: a row found there may never have existed.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple, Type, TypeVar

from sqlalchemy import Select, bindparam, event, inspect, select
from sqlalchemy.orm import Query, Session, SessionTransaction

T = TypeVar("T")

_INFO = "lookups"
_HELD = "lookups_held"
_NOTHING = (None, None)
_statements: Dict[Tuple[type, Tuple[str, ...]], Select] = {}


def _statement(model: type, names: Tuple[str, ...]) -> Select:
    """The SELECT for a key, built once: SQLAlchemy keeps its compiled form with it."""
    found = _statements.get((model, names))
    if found is None:
        found = select(model).where(*(getattr(model, name) == bindparam(f"k_{name}") for name in names)).limit(1)
        _statements[(model, names)] = found
    return found


def one(db: Session, model: Type[T], **key: Any) -> Optional[T]:
    """The row with this unique key, or None."""
    names = tuple(key)
    kept = db.info.setdefault(_INFO, {})
    place = (model, names, *key.values())
    row, _ = kept.get(place, _NOTHING)
    if row is not None:
        state = inspect(row)
        if state.persistent and state.session is db and not state.expired:
            return row
        del kept[place]
    row = db.scalars(_statement(model, names), {f"k_{name}": value for name, value in key.items()}).first()
    if row is not None:
        kept[place] = row, db.get_nested_transaction()
    return row


def by_id(db: Session, model: Type[T], key: Optional[str]) -> Optional[T]:
    """The row with this id, or None. No SELECT when the session already has it."""
    return db.get(model, key) if key is not None else None


def by_ids(db: Session, model: Type[T], keys: Iterable[str]) -> Dict[str, T]:
    """id -> row, in id order, for each of these that exists. Only rows the session doesn't have are read."""
    found: Dict[str, Any] = {}
    missing = []
    for key in sorted({key for key in keys if key is not None}):
        found[key] = row = _in_session(db, model, key)
        if row is None:
            missing.append(key)
    if missing:
        for row in db.query(model).filter(model.id.in_(missing)):  # type: ignore[attr-defined]
            found[row.id] = row
        return {key: row for key, row in found.items() if row is not None}
    return found


def rows(query: "Query[T]") -> List[T]:
    """``query.all()`` for whole rows the session mostly holds already, such as a world's wrestlers.

    Reading a row a session already has still fetches, decodes and then drops every column of it. This asks
    the query for ids only, and reads whole rows just for the ones the session doesn't have. Where nobody
    held rows of this kind (see ``hold``), it is the plain query.
    """
    model = query.column_descriptions[0]["entity"]
    if not any(model is type(row) for kept, _ in query.session.info.get(_HELD, {}).values() for row in kept[:1]):
        return query.all()
    ids = [key for (key,) in query.with_entities(model.id)]
    found = by_ids(query.session, model, ids)
    return [found[key] for key in ids]


def _in_session(db: Session, model: Type[T], key: str) -> Optional[T]:
    row = db.identity_map.get((model, (key,), None))
    return None if row is None or inspect(row).expired else row


def hold(db: Session, name: str, found: Iterable[Any]) -> None:
    """Keep these rows in the session until ``name`` is held again.

    A session drops a row nobody is using, and the next ask reads it from the database again.
    """
    db.info.setdefault(_HELD, {})[name] = list(found), db.get_nested_transaction()


@event.listens_for(Session, "after_soft_rollback")
def _forget(db: Session, undone: SessionTransaction) -> None:
    for name in (_INFO, _HELD):
        kept = db.info.get(name)
        if kept and undone.nested:
            for place in [place for place, (_, read_in) in kept.items() if _inside(read_in, undone)]:
                del kept[place]
        elif kept and undone.parent is None:
            kept.clear()


def _inside(step: Optional[SessionTransaction], undone: SessionTransaction) -> bool:
    while step is not None and step is not undone:
        step = step.parent
    return step is not None


__all__ = ["by_id", "by_ids", "hold", "one", "rows"]
