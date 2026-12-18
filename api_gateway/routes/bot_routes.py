"""Bot seats: the host lets an outside AI agent play a promoter seat, and the agent's own view."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from agent_service.database import get_db
from api_gateway.security import TokenData, get_current_user
from game_service import bot_seat_service as bots
from game_service import invite_service
from models.game_models import BotSeatDB, WorldDB
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/game", tags=["game-bots"])


class BotCreate(BaseModel):
    name: str = Field(min_length=1, max_length=bots.NAME_MAX)
    federation_name: Optional[str] = Field(default=None, max_length=100)


class BotSettings(BaseModel):
    uses_world_ai: bool


async def _hosted(db: AsyncSession, user: TokenData, world_id: str) -> WorldDB:
    """The world, if this user hosts it (or is an admin). Anyone else, a bot included, gets 404."""
    world = await db.get(WorldDB, world_id)
    if world is None or user.bot_world_id is not None or (
            user.role != "admin" and not invite_service.is_host(world, user.user_id)):
        raise HTTPException(status_code=404, detail="World not found")
    return world


def _connect(world_id: str) -> Dict[str, Any]:
    return {
        "header": "X-Bot-Token",
        "state_path": "/game/bot/me",
        "mcp_command": "python scripts/llmfed_mcp.py",
        "mcp_env": {"LLMFED_URL": "<this server's address>", "LLMFED_BOT_TOKEN": "<the token>"},
        "world_id": world_id,
    }


@router.get("/worlds/{world_id}/bots")
async def api_list_bots(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """The world's bot seats. Its host only."""
    world = await _hosted(db, current_user, world_id)
    rows = list((await db.scalars(select(BotSeatDB).where(BotSeatDB.world_id == world_id).order_by(BotSeatDB.created_at))).all())
    return {
        "max_bots": bots.MAX_BOTS_PER_WORLD,
        "uses_world_ai": bots.uses_world_ai(world),
        "bots": [await bots.describe(db, s) for s in rows],
    }


@router.post("/worlds/{world_id}/bots", status_code=201)
async def api_create_bot(
    world_id: str,
    data: BotCreate,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Add a bot seat with its own promotion. The token comes back once and is never shown again."""
    world = await _hosted(db, current_user, world_id)
    try:
        seat, token = await bots.create_seat(db, world, current_user.user_id, data.name, data.federation_name)
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    await db.commit()
    return {"bot": await bots.describe(db, seat), "token": token, "connect": _connect(world_id)}


@router.post("/worlds/{world_id}/bots/{bot_id}/token")
async def api_rotate_bot_token(
    world_id: str,
    bot_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Issue a new token for a bot seat; the old one stops working at once."""
    await _hosted(db, current_user, world_id)
    try:
        seat = await bots.get_seat(db, world_id, bot_id)
        token = await bots.rotate_token(db, seat)
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=404 if "not found" in str(e) else 409, detail=str(e)) from e
    await db.commit()
    return {"bot": await bots.describe(db, seat), "token": token, "connect": _connect(world_id)}


@router.delete("/worlds/{world_id}/bots/{bot_id}")
async def api_remove_bot(
    world_id: str,
    bot_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Remove a bot: its token stops working and its promotion goes back to being AI-run."""
    await _hosted(db, current_user, world_id)
    try:
        seat = await bots.revoke_seat(db, await bots.get_seat(db, world_id, bot_id))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    await db.commit()
    return await bots.describe(db, seat)


@router.put("/worlds/{world_id}/bot-settings")
async def api_bot_settings(
    world_id: str,
    data: BotSettings,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Whether bots' moves may use this world's AI storytelling budget (off unless the host turns it on)."""
    world = await _hosted(db, current_user, world_id)
    bots.set_uses_world_ai(world, data.uses_world_ai)
    await db.commit()
    return {"uses_world_ai": bots.uses_world_ai(world)}


@router.get("/bot/me")
async def api_bot_me(
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """A bot seat's own view: its world, promotion, roster, shows, titles and what waits on it."""
    if current_user.bot_world_id is None:
        raise HTTPException(status_code=403, detail="Only a bot seat has this view")
    seat = (await db.scalars(select(BotSeatDB).where(BotSeatDB.user_id == current_user.user_id, BotSeatDB.revoked_at.is_(None)))).first()
    if seat is None:
        raise HTTPException(status_code=401, detail="Invalid bot token")
    return await bots.state(db, seat)
