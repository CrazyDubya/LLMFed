from fastapi import HTTPException, Request

from api_gateway.security import TokenData
from models.core_models import PlayerDB
from game_service.world_service import get_player_for_user, require_federation_owner
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def require_world_write_access(
    db: AsyncSession, user: TokenData, world_id: str, federation_id: str | None = None,
) -> None:
    """Require control of a world federation or membership for an unscoped write."""
    if federation_id:
        try:
            player = await require_federation_owner(db, user.user_id, federation_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        if player.world_id != world_id:
            raise HTTPException(status_code=403, detail="Federation does not belong to this world")
    elif user.role != "admin":
        try:
            await get_player_for_user(db, user.user_id, world_id)
        except ValueError as e:
            raise HTTPException(status_code=403, detail=str(e))


async def can_read_world(db: AsyncSession, user: TokenData, world_id: str | None) -> bool:
    """True for an admin or a player in the world."""
    if user.role == "admin":
        return True
    if world_id is None:
        return False
    try:
        await get_player_for_user(db, user.user_id, world_id)
    except ValueError:
        return False
    return True


async def require_world_read_access(db: AsyncSession, user: TokenData, world_id: str | None) -> None:
    """Private reads: a player in the world, or an admin. Anyone else gets 404, as if it weren't there."""
    if not await can_read_world(db, user, world_id):
        raise HTTPException(status_code=404, detail="World not found")


async def can_read_federation(db: AsyncSession, user: TokenData, world_id: str | None, federation_id: str | None) -> bool:
    """A federation's private reads: an admin, the player who runs it, or, for an AI-run federation,
    any player in the world. A rival promoter can't read another player's federation."""
    if user.role == "admin":
        return True
    if world_id is None or federation_id is None:
        return False
    owners = {user_id for (user_id,) in await db.execute(select(PlayerDB.user_id).where(PlayerDB.world_id == world_id, PlayerDB.federation_id == federation_id, PlayerDB.player_type == "promoter", PlayerDB.is_active.is_(True)))}
    if owners:
        return user.user_id in owners
    return await can_read_world(db, user, world_id)


async def require_federation_read_access(
    db: AsyncSession, user: TokenData, world_id: str | None, federation_id: str | None,
) -> None:
    """Anyone who can't read the federation gets 404, as if it weren't there."""
    if not await can_read_federation(db, user, world_id, federation_id):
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


async def require_host_if_shared(db: AsyncSession, user: TokenData, world_id: str, what: str) -> None:
    """In a multiplayer world, only the host (or an admin) may do this; elsewhere anyone in it may.

    Call after the usual membership check. ``what`` finishes "Only the host can ...".
    """
    from game_service import invite_service, turn_service
    from models.core_models import WorldDB

    if user.role == "admin":
        return
    world = await db.get(WorldDB, world_id)
    if world is None or not turn_service.is_shared(world):
        return
    if not invite_service.is_host(world, user.user_id):
        raise HTTPException(status_code=403, detail=f"Only the host can {what} in a shared world.")
