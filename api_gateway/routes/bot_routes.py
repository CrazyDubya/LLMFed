"""Bot seats: the host lets an outside AI agent play a promoter seat, and the agent's own view."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.security import TokenData, get_current_user
from game_service import bot_seat_service as bots
from game_service import invite_service
from models.game_models import BotSeatDB, PlayerDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-bots"])


class BotCreate(BaseModel):
    name: str = Field(min_length=1, max_length=bots.NAME_MAX)
    federation_name: Optional[str] = Field(default=None, max_length=100)


class BotNotes(BaseModel):
    notes: str = Field(max_length=bots.NOTES_MAX)


class BotSettings(BaseModel):
    uses_world_ai: bool


def _hosted(db: Session, user: TokenData, world_id: str) -> WorldDB:
    """The world, if this user hosts it (or is an admin). Anyone else, a bot included, gets 404."""
    world = db.get(WorldDB, world_id)
    if world is None or user.bot_world_id is not None or (
            user.role != "admin" and not invite_service.is_host(world, user.user_id)):
        raise HTTPException(status_code=404, detail="World not found")
    return world


def _connect(world_id: str) -> Dict[str, Any]:
    return {
        "header": "X-Bot-Token",
        "state_path": "/game/bot/me",
        "mcp_path": "/mcp",
        "mcp_command": "python scripts/llmfed_mcp.py",
        "mcp_env": {"LLMFED_URL": "<this server's address>", "LLMFED_BOT_TOKEN": "<the token>"},
        "world_id": world_id,
    }


@router.get("/worlds/{world_id}/bots")
def api_list_bots(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """The world's bot seats. Its host only."""
    world = _hosted(db, current_user, world_id)
    rows = db.query(BotSeatDB).filter(BotSeatDB.world_id == world_id).order_by(BotSeatDB.created_at).all()
    return {
        "max_bots": bots.MAX_BOTS_PER_WORLD,
        "uses_world_ai": bots.uses_world_ai(world),
        "bots": [bots.describe(db, s) for s in rows],
    }


@router.post("/worlds/{world_id}/bots", status_code=201)
def api_create_bot(
    world_id: str,
    data: BotCreate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Add a bot seat with its own promotion. The token comes back once and is never shown again."""
    world = _hosted(db, current_user, world_id)
    try:
        seat, token = bots.create_seat(db, world, current_user.user_id, data.name, data.federation_name)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return {"bot": bots.describe(db, seat), "token": token, "connect": _connect(world_id)}


@router.post("/worlds/{world_id}/bots/{bot_id}/token")
def api_rotate_bot_token(
    world_id: str,
    bot_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Issue a new token for a bot seat; the old one stops working at once."""
    _hosted(db, current_user, world_id)
    try:
        seat = bots.get_seat(db, world_id, bot_id)
        token = bots.rotate_token(db, seat)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=404 if "not found" in str(e) else 409, detail=str(e)) from e
    db.commit()
    return {"bot": bots.describe(db, seat), "token": token, "connect": _connect(world_id)}


@router.delete("/worlds/{world_id}/bots/{bot_id}")
def api_remove_bot(
    world_id: str,
    bot_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Remove a bot: its token stops working and its promotion goes back to being AI-run."""
    _hosted(db, current_user, world_id)
    try:
        seat = bots.revoke_seat(db, bots.get_seat(db, world_id, bot_id))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    db.commit()
    return bots.describe(db, seat)


@router.put("/worlds/{world_id}/bot-settings")
def api_bot_settings(
    world_id: str,
    data: BotSettings,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Whether bots' moves may use this world's AI storytelling budget (off unless the host turns it on)."""
    world = _hosted(db, current_user, world_id)
    bots.set_uses_world_ai(world, data.uses_world_ai)
    db.commit()
    return {"uses_world_ai": bots.uses_world_ai(world)}


def _own_seat(db: Session, user: TokenData) -> BotSeatDB:
    if user.bot_world_id is None:
        raise HTTPException(status_code=403, detail="Only a bot seat has this view")
    seat = db.query(BotSeatDB).filter(BotSeatDB.user_id == user.user_id, BotSeatDB.revoked_at.is_(None)).first()
    if seat is None:
        raise HTTPException(status_code=401, detail="Invalid bot token")
    return seat


@router.get("/bot/me")
def api_bot_me(
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """A bot seat's own view: its world, promotion, roster, shows, titles, notes and what waits on it."""
    return bots.state(db, _own_seat(db, current_user))


@router.put("/bot/notes")
def api_bot_notes(
    data: BotNotes,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Replace a bot seat's private notes, which come back in its own view."""
    saved = bots.save_notes(db, _own_seat(db, current_user), data.notes)
    db.commit()
    return {"saved": True, "characters": len(saved), "limit": bots.NOTES_MAX}


@router.get("/bot/moves")
def api_bot_moves(
    request: Request,
    search: str = Query("", max_length=60),
    reads: bool = False,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """The moves (or, with reads, the lookups) a bot seat's token may make, with its own ids filled in."""
    seat = _own_seat(db, current_user)
    player = db.get(PlayerDB, seat.player_id)
    found = bots.moves(request.app.openapi(), seat.world_id, player.federation_id if player else None,
                       reads=reads, search=search)
    return {"moves": found}
