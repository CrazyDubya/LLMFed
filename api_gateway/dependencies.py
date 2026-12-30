from contextlib import contextmanager
from typing import Dict, Iterable, Iterator, Set

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from api_gateway.security import TokenData
from models.core_models import PlayerDB
from models.game_models import ContractDB, GameFederationDB
from game_service.world_service import get_player_for_user, require_federation_owner


def require_world_write_access(
    db: Session, user: TokenData, world_id: str, federation_id: str | None = None,
) -> None:
    """Require control of a world federation or membership for an unscoped write."""
    if federation_id:
        try:
            player = require_federation_owner(db, user.user_id, federation_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        if player.world_id != world_id:
            raise HTTPException(status_code=403, detail="Federation does not belong to this world")
    elif user.role != "admin":
        try:
            get_player_for_user(db, user.user_id, world_id)
        except ValueError as e:
            raise HTTPException(status_code=403, detail=str(e))


def require_federation_write_access(
    db: Session,
    user: TokenData,
    world_id: str,
    federation_id: str | None = None,
    *,
    allow_default: bool = False,
) -> str | None:
    """Require control of a non-null federation in world_id, preserving admin override.

    When ``federation_id`` is omitted:
    - Admins are allowed and receive ``None``.
    - Non-admins with ``allow_default=True`` default to their promoter ``federation_id``.
    - Non-admins without a promoter federation (or with ``allow_default=False``) get HTTP 403.
    """
    if federation_id:
        if user.role == "admin":
            fed = db.get(GameFederationDB, federation_id)
            if fed is None:
                raise HTTPException(status_code=404, detail="Federation not found")
            if fed.world_id != world_id:
                raise HTTPException(status_code=403, detail="Federation does not belong to this world")
            return federation_id
        require_world_write_access(db, user, world_id, federation_id)
        return federation_id

    if user.role == "admin":
        return None

    try:
        player = get_player_for_user(db, user.user_id, world_id)
    except ValueError as e:
        raise HTTPException(status_code=403, detail=str(e))

    if allow_default and player.player_type == "promoter" and player.federation_id:
        return player.federation_id

    raise HTTPException(status_code=403, detail="Federation scope is required for this action")


def require_wrestlers_in_federation(
    db: Session,
    user: TokenData,
    world_id: str,
    federation_id: str | None,
    wrestler_ids: Iterable[str],
    *,
    allow_free_agents_for_admin: bool = True,
) -> None:
    """Verify every referenced wrestler in world_id has an active contract in federation_id."""
    ids = {wid for wid in wrestler_ids if wid}
    if not ids:
        return
    if user.role == "admin" and federation_id is None:
        return

    contracts = db.query(ContractDB).filter(
        ContractDB.world_id == world_id,
        ContractDB.wrestler_id.in_(ids),
        ContractDB.status == "active",
    ).all()
    by_wrestler: dict[str, set[str]] = {}
    for contract in contracts:
        by_wrestler.setdefault(contract.wrestler_id, set()).add(contract.federation_id)

    for wid in ids:
        feds = by_wrestler.get(wid, set())
        if not feds:
            if user.role == "admin" and allow_free_agents_for_admin:
                continue
            raise HTTPException(
                status_code=403,
                detail="Wrestler is not actively contracted to this federation",
            )
        if federation_id is None or any(fed != federation_id for fed in feds):
            raise HTTPException(
                status_code=403,
                detail="Wrestler belongs to another federation",
            )


def can_read_world(db: Session, user: TokenData, world_id: str | None) -> bool:
    """True for an admin or a player in the world."""
    if user.role == "admin":
        return True
    if world_id is None:
        return False
    try:
        get_player_for_user(db, user.user_id, world_id)
    except ValueError:
        return False
    return True


def require_world_read_access(
    db: Session, user: TokenData, world_id: str | None, *, allow_spectator: bool = False,
) -> None:
    """World reads: a player in the world, an admin, or (when watchable) an invited spectator. Anyone else gets 404."""
    if can_read_world(db, user, world_id):
        return
    if allow_spectator and world_id is not None:
        from game_service import invite_service
        if invite_service.is_watching(db, world_id, user.user_id):
            return
    raise HTTPException(status_code=404, detail="World not found")


def can_read_federation(db: Session, user: TokenData, world_id: str | None, federation_id: str | None) -> bool:
    """A federation's private reads: an admin, the player who runs it, or, for an AI-run federation,
    any player in the world. A rival promoter can't read another player's federation."""
    if user.role == "admin":
        return True
    if world_id is None or federation_id is None:
        return False
    return federation_id in readable_federations(db, user, world_id, [federation_id])


def readable_federations(db: Session, user: TokenData, world_id: str, federation_ids: Iterable[str]) -> Set[str]:
    """Which of a world's federations ``can_read_federation`` would allow, asked together."""
    ids = set(federation_ids)
    if user.role == "admin" or not ids:
        return ids
    owners: Dict[str, Set[str]] = {}
    for federation_id, user_id in db.query(PlayerDB.federation_id, PlayerDB.user_id).filter(
        PlayerDB.world_id == world_id,
        PlayerDB.federation_id.in_(ids),
        PlayerDB.player_type == "promoter",
        PlayerDB.is_active.is_(True),
    ):
        owners.setdefault(federation_id, set()).add(user_id)
    readable = {federation_id for federation_id, users in owners.items() if user.user_id in users}
    unowned = ids - owners.keys()
    if unowned and can_read_world(db, user, world_id):
        readable |= unowned
    return readable


def require_federation_read_access(
    db: Session, user: TokenData, world_id: str | None, federation_id: str | None,
) -> None:
    """Anyone who can't read the federation gets 404, as if it weren't there."""
    if not can_read_federation(db, user, world_id, federation_id):
        raise HTTPException(status_code=404, detail="Federation not found")


def get_engine_dependency(request: Request):
    """
    Dependency to get the core engine from the application state instead of
    a global singleton.
    """
    return request.app.state.engine


def get_llm_dependency(request: Request):
    """
    Dependency to get the LLM abstraction from the application state.
    """
    return getattr(request.app.state, 'llm', None)


def require_host_if_shared(db: Session, user: TokenData, world_id: str, what: str) -> None:
    """In a multiplayer world, only the host (or an admin) may do this; elsewhere anyone in it may.

    Call after the usual membership check. ``what`` finishes "Only the host can ...".
    """
    from game_service import invite_service, turn_service
    from models.core_models import WorldDB

    if user.role == "admin":
        return
    world = db.get(WorldDB, world_id)
    if world is None or not turn_service.is_shared(world):
        return
    if not invite_service.is_host(world, user.user_id):
        raise HTTPException(status_code=403, detail=f"Only the host can {what} in a shared world.")


def own_promotion(db: Session, user: TokenData, federation_id: str):
    """(world, federation) for the promoter who runs it. Nobody else gets past."""
    from models.game_models import GameFederationDB, WorldDB

    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    require_world_write_access(db, user, fed.world_id, fed.id)
    return db.get(WorldDB, fed.world_id), fed


@contextmanager
def changing(db: Session) -> Iterator[None]:
    """Commit what the block did. A ValueError undoes it and becomes a 409 with its own words."""
    try:
        yield
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
