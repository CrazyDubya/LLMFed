"""World routes: world creation, world state, player creation, world tick, narrative, news."""

import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway import websocket_hub
from api_gateway.security import get_current_user, TokenData
from models.game_schemas import (
    WorldCreate, WorldResponse,
    NewGameCreate, PlayerCreate, PlayerResponse,
    PlayerActionSubmit, PlayerActionResponse,
    NarrativeLogResponse, WorldNewsResponse, WorldTickStatus,
    PromoRequest, PromoResponse,
    WorldInviteCreate, WorldInviteResponse,
)
from models.game_models import (
    PlayerActionDB, GameNarrativeLogDB, WorldNewsDB,
)
from game_service import invite_service, llm_policy
from game_service.player_action_handler import get_signing_salary
from game_service.world_service import (
    create_new_game, create_world, join_world, get_world, get_player_for_user,
)
from game_service.world_ticker import WorldTicker
from game_service.player_action_handler import PlayerActionHandler
from game_service.promo_service import PromoWrestlerNotFoundError, generate_promo as svc_generate_promo

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game", tags=["game-world"])

# How many recent articles an entity filter looks through.
NEWS_ENTITY_SCAN = 500


def _handle_value_error(e: ValueError):
    raise HTTPException(status_code=400, detail=str(e))


# ---------------------------------------------------------------------------
# World endpoints
# ---------------------------------------------------------------------------

@router.post("/new-game", response_model=PlayerResponse, status_code=201)
def api_create_new_game(
    data: NewGameCreate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Create a world and the current user's first player."""
    try:
        player = create_new_game(
            db, current_user.user_id, data.world.model_dump(), data.player.model_dump(exclude_none=True),
        )
        return PlayerResponse.model_validate(player)
    except ValueError as e:
        _handle_value_error(e)


@router.post("/worlds", response_model=WorldResponse, status_code=201)
def api_create_world(
    data: WorldCreate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Create a new game world."""
    world = create_world(
        db, data.name, data.description, data.is_multiplayer,
        data.max_players, data.world_config, host_user_id=current_user.user_id,
    )
    return WorldResponse.model_validate(world)


@router.get("/worlds/{world_id}", response_model=WorldResponse)
def api_get_world(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get world details."""
    try:
        world = get_world(db, world_id)
        return WorldResponse.model_validate(world)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/worlds/{world_id}/my-player", response_model=PlayerResponse)
def api_get_my_player(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get the current user's player in a world."""
    try:
        player = get_player_for_user(db, current_user.user_id, world_id)
        return PlayerResponse.model_validate(player)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


# ---------------------------------------------------------------------------
# Player endpoints
# ---------------------------------------------------------------------------

@router.post("/players", response_model=PlayerResponse, status_code=201)
def api_create_player(
    data: PlayerCreate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Join a world as a promoter or wrestler. Anyone but its host needs an invite code."""
    try:
        player = join_world(
            db, current_user.user_id, data.world_id, data.player_type,
            invite_code=data.invite_code,
            federation_name=data.federation_name,
            federation_description=data.federation_description,
            wrestler_name=data.wrestler_name,
            wrestler_gimmick=data.wrestler_gimmick,
            wrestler_alignment=data.wrestler_alignment,
            wrestler_style=data.wrestler_style,
        )
        return PlayerResponse.model_validate(player)
    except invite_service.InviteError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        _handle_value_error(e)


# ---------------------------------------------------------------------------
# Invites: the host hands out codes so others can join
# ---------------------------------------------------------------------------

def _hosted_world(db: Session, user: TokenData, world_id: str):
    """The world, if this user hosts it (or is an admin). Anyone else gets 404."""
    try:
        world = get_world(db, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="World not found")
    if user.role != "admin" and not invite_service.is_host(world, user.user_id):
        raise HTTPException(status_code=404, detail="World not found")
    return world


def _invite_view(invite) -> WorldInviteResponse:
    return WorldInviteResponse(
        id=invite.id, world_id=invite.world_id, code=invite.code,
        expires_at=invite.expires_at, max_uses=invite.max_uses, uses=invite.uses,
        revoked_at=invite.revoked_at, created_at=invite.created_at,
        state=invite_service.invite_state(invite),
    )


@router.post("/worlds/{world_id}/invites", response_model=WorldInviteResponse, status_code=201)
def api_create_invite(
    world_id: str,
    data: WorldInviteCreate = WorldInviteCreate(),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Make an invite code for this world. Its host only."""
    world = _hosted_world(db, current_user, world_id)
    invite = invite_service.create_invite(
        db, world, current_user.user_id, data.expires_in_days, data.max_uses,
    )
    db.commit()
    return _invite_view(invite)


@router.get("/worlds/{world_id}/invites", response_model=List[WorldInviteResponse])
def api_list_invites(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """This world's invite codes, newest first. Its host only."""
    _hosted_world(db, current_user, world_id)
    return [_invite_view(i) for i in invite_service.list_invites(db, world_id)]


@router.delete("/worlds/{world_id}/invites/{invite_id}", response_model=WorldInviteResponse)
def api_revoke_invite(
    world_id: str,
    invite_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Cancel an invite so nobody else can use it. Players who already joined stay."""
    _hosted_world(db, current_user, world_id)
    try:
        invite = invite_service.revoke_invite(db, world_id, invite_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    db.commit()
    return _invite_view(invite)


# ---------------------------------------------------------------------------
# Player action endpoints
# ---------------------------------------------------------------------------

@router.post("/worlds/{world_id}/actions", response_model=PlayerActionResponse, status_code=202)
def api_submit_action(
    world_id: str,
    data: PlayerActionSubmit,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Submit a player action to the world's action queue."""
    try:
        player = get_player_for_user(db, current_user.user_id, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="No player in this world")

    if data.action_type == "sign_wrestler":
        try:
            get_signing_salary(data.action_data)
        except ValueError as e:
            _handle_value_error(e)

    action = PlayerActionDB(
        world_id=world_id,
        player_id=player.id,
        action_type=data.action_type,
        action_data=data.action_data,
    )
    try:
        PlayerActionHandler(db, get_world(db, world_id), lambda *args, **kwargs: None).validate(action)
    except ValueError as e:
        _handle_value_error(e)
    db.add(action)
    db.commit()
    db.refresh(action)
    return PlayerActionResponse.model_validate(action)


@router.get("/worlds/{world_id}/actions", response_model=List[PlayerActionResponse])
def api_list_actions(
    world_id: str,
    status: Optional[str] = None,
    limit: int = 50,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List player actions in a world."""
    try:
        player = get_player_for_user(db, current_user.user_id, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="No player in this world")

    query = db.query(PlayerActionDB).filter(
        PlayerActionDB.player_id == player.id,
    )
    if status:
        query = query.filter(PlayerActionDB.status == status)
    actions = query.order_by(PlayerActionDB.submitted_at.desc()).limit(limit).all()
    return [PlayerActionResponse.model_validate(a) for a in actions]


# ---------------------------------------------------------------------------
# World tick (advance game)
# ---------------------------------------------------------------------------

@router.post("/worlds/{world_id}/tick", response_model=WorldTickStatus)
async def api_advance_world(
    world_id: str,
    days: int = 1,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Advance the world by N game days."""
    result, response = await run_in_threadpool(_advance_world, db, world_id, days, current_user.user_id)
    await websocket_hub.publish_tick(world_id, result, auto=False)
    return response


def _advance_world(db: Session, world_id: str, days: int, user_id: str) -> tuple[dict, WorldTickStatus]:
    try:
        get_player_for_user(db, user_id, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="No player in this world")

    if days < 1 or days > 30:
        raise HTTPException(status_code=400, detail="days must be 1-30")

    try:
        from game_service.snapshot_service import get_world_lock

        with get_world_lock(world_id):
            result = WorldTicker(db, world_id).tick(days)

        world = get_world(db, world_id)
        pending = db.query(PlayerActionDB).filter(
            PlayerActionDB.world_id == world_id,
            PlayerActionDB.status == "pending",
        ).count()

        events_today = result["day_results"][-1]["events"] if result["day_results"] else []

        return result, WorldTickStatus(
            world_id=world_id,
            current_game_date=world.current_game_date,
            current_tick=world.current_tick,
            events_today=events_today,
            pending_actions=pending,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


# ---------------------------------------------------------------------------
# Narrative & News
# ---------------------------------------------------------------------------

@router.get("/worlds/{world_id}/narrative", response_model=List[NarrativeLogResponse])
def api_get_narrative(
    world_id: str,
    limit: int = 50,
    min_importance: int = 1,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get recent narrative events for a world."""
    logs = db.query(GameNarrativeLogDB).filter(
        GameNarrativeLogDB.world_id == world_id,
        GameNarrativeLogDB.importance >= min_importance,
    ).order_by(GameNarrativeLogDB.created_at.desc()).limit(limit).all()
    return [NarrativeLogResponse.model_validate(log) for log in logs]


@router.get("/worlds/{world_id}/news", response_model=List[WorldNewsResponse])
def api_get_news(
    world_id: str,
    limit: int = Query(20, ge=1, le=200),
    category: Optional[str] = None,
    entity_id: Optional[str] = None,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get world news articles, newest first.

    ``category`` keeps one kind of article. Without it, fan mail (letters to
    one wrestler) is left out. ``entity_id`` keeps articles about that
    wrestler, show, federation or match.
    """
    query = db.query(WorldNewsDB).filter(WorldNewsDB.world_id == world_id)
    if category:
        query = query.filter(WorldNewsDB.category == category)
    else:
        query = query.filter(WorldNewsDB.category != "fan_mail")
    query = query.order_by(WorldNewsDB.created_at.desc())
    if entity_id:
        # related_entities is a JSON list; filter in Python over a bounded window.
        news = [n for n in query.limit(NEWS_ENTITY_SCAN).all() if entity_id in (n.related_entities or [])][:limit]
    else:
        news = query.limit(limit).all()
    return [WorldNewsResponse.model_validate(n) for n in news]


# ---------------------------------------------------------------------------
# Promo endpoints
# ---------------------------------------------------------------------------

@router.post("/worlds/{world_id}/promos", response_model=PromoResponse, status_code=201)
def api_generate_promo(
    world_id: str,
    data: PromoRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Generate or submit a promo for a wrestler."""
    try:
        world = get_world(db, world_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_write_access(db, current_user, world_id)

    try:
        with llm_policy.world_scope(db, world):
            promo = svc_generate_promo(
                db, world_id, data.wrestler_id,
                target_wrestler_id=data.target_wrestler_id,
                promo_type=data.promo_type,
                player_direction=data.player_direction,
                game_date=world.current_game_date,
                is_player_written=bool(data.player_content),
                player_content=data.player_content,
            )
        db.commit()
        db.refresh(promo)
        return PromoResponse.model_validate(promo)
    except PromoWrestlerNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        _handle_value_error(e)
