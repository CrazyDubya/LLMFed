"""Shared transaction and error-mapping helpers for API route handlers."""

from typing import Any, Callable, Dict, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from game_service.snapshot_service import get_world_lock
from game_service.world_service import lock_world_for_tick


def rollback_value_error(
    db: Session,
    exc: ValueError,
    *,
    not_found_404: bool = True,
    default_status: int = 409,
    rollback: bool = True,
) -> HTTPException:
    """Optionally roll back the session and map a domain ValueError to an HTTPException."""
    if rollback:
        db.rollback()
    text = str(exc)
    status_code = 404 if not_found_404 and "not found" in text.lower() else default_status
    return HTTPException(status_code=status_code, detail=text)


def run_route_action(
    db: Session,
    action: Callable[[], Any],
    *,
    view: Callable[[], Dict[str, Any]],
    lock_world_id: Optional[str] = None,
    not_found_404: bool = True,
    rollback_on_error: bool = True,
    rollback_after_view: bool = False,
) -> Dict[str, Any]:
    """Run a mutating route action, map ValueError to HTTPException, commit, and render its view."""
    def _execute() -> Dict[str, Any]:
        try:
            if lock_world_id is not None:
                # Share the tick's database lock, including across server workers.
                if lock_world_for_tick(db, lock_world_id) is None:
                    raise ValueError("World not found")
            action()
        except ValueError as exc:
            raise rollback_value_error(
                db,
                exc,
                not_found_404=not_found_404,
                rollback=rollback_on_error,
            ) from exc
        db.commit()
        result = view()
        if rollback_after_view:
            db.rollback()
        return result

    if lock_world_id is not None:
        with get_world_lock(lock_world_id):
            return _execute()
    return _execute()
