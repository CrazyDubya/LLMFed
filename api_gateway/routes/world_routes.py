"""World routes: world creation, world state, player creation, world tick, narrative, news."""

import logging
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query

from agent_service.database import get_db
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
    TurnStatus, TurnSettings, LeagueClockSettings, ReadyRequest, ReadyResult, PromotionWarResponse,
    LeagueRulesUpdate, LeagueView,
    WatchRequest, SpectatorResponse, WatchedWorld, InvitePreview,
)
from models.core_models import UserDB, WorldDB, WorldSpectatorDB
from models.game_models import (
    PlayerActionDB, GameNarrativeLogDB, WorldNewsDB,
)
from game_service import (
    advance_jobs, away_digest_service, invite_service, llm_policy, promotion_war_service, tick_feed, turn_service,
)
from game_service.player_action_handler import get_signing_salary
from game_service.world_service import (
    create_new_game, create_world, join_world, get_world, get_player_for_user,
)
from game_service.world_ticker import WorldTicker
from game_service.player_action_handler import PlayerActionHandler
from game_service.promo_service import PromoWrestlerNotFoundError, generate_promo as svc_generate_promo
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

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
async def api_create_new_game(
    data: NewGameCreate,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a world and the current user's first player."""
    try:
        player = await create_new_game(
            db, current_user.user_id, data.world.model_dump(), data.player.model_dump(exclude_none=True),
        )
        await db.refresh(player)
        return PlayerResponse.model_validate(player)
    except ValueError as e:
        _handle_value_error(e)


@router.post("/worlds", response_model=WorldResponse, status_code=201)
async def api_create_world(
    data: WorldCreate,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a new game world."""
    try:
        world = await create_world(
            db, data.name, data.description, data.is_multiplayer,
            data.max_players, data.world_config, host_user_id=current_user.user_id,
            premise=data.premise, scenario=data.scenario, history_years=data.history_years,
        )
    except ValueError as e:
        await db.rollback()
        _handle_value_error(e)
    return WorldResponse.model_validate(world)


@router.get("/scenarios")
def api_list_scenarios(current_user: TokenData = Depends(get_current_user)) -> List[Dict[str, Any]]:
    """The hand-made scenarios a new world can start from."""
    from game_service import scenario_service

    return scenario_service.catalog()


@router.get("/worlds/{world_id}/scenario")
async def api_world_scenario(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """The world's scenario: its goal, the deadline and how close the host's promotion is."""
    from api_gateway.dependencies import require_world_read_access
    from game_service import scenario_service

    world = await db.get(WorldDB, world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    await require_world_read_access(db, current_user, world_id)
    found = await scenario_service.progress(db, world)
    return {"scenario": found}


@router.get("/worlds/{world_id}", response_model=WorldResponse)
async def api_get_world(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get world details."""
    try:
        world = await get_world(db, world_id)
        return WorldResponse.model_validate(world)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/worlds/{world_id}/my-player", response_model=PlayerResponse)
async def api_get_my_player(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get the current user's player in a world."""
    try:
        player = await get_player_for_user(db, current_user.user_id, world_id)
        return PlayerResponse.model_validate(player)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


# ---------------------------------------------------------------------------
# Player endpoints
# ---------------------------------------------------------------------------

@router.post("/players", response_model=PlayerResponse, status_code=201)
async def api_create_player(
    data: PlayerCreate,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Join a world as a promoter or wrestler. Anyone but its host needs an invite code."""
    try:
        player = await join_world(
            db, current_user.user_id, data.world_id, data.player_type,
            invite_code=data.invite_code,
            federation_name=data.federation_name,
            federation_description=data.federation_description,
            wrestler_name=data.wrestler_name,
            wrestler_gimmick=data.wrestler_gimmick,
            wrestler_alignment=data.wrestler_alignment,
            wrestler_style=data.wrestler_style,
            wrestler_gender=data.wrestler_gender,
        )
        return PlayerResponse.model_validate(player)
    except invite_service.InviteError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        _handle_value_error(e)


# ---------------------------------------------------------------------------
# Invites: the host hands out codes so others can join
# ---------------------------------------------------------------------------

async def _hosted_world(db: AsyncSession, user: TokenData, world_id: str):
    """The world, if this user hosts it (or is an admin). Anyone else gets 404."""
    try:
        world = await get_world(db, world_id)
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
        state=invite_service.invite_state(invite), role=invite.role or invite_service.PLAY,
    )


@router.post("/worlds/{world_id}/invites", response_model=WorldInviteResponse, status_code=201)
async def api_create_invite(
    world_id: str,
    data: WorldInviteCreate = WorldInviteCreate(),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Make an invite code for this world. Its host only."""
    world = await _hosted_world(db, current_user, world_id)
    invite = await invite_service.create_invite(
        db, world, current_user.user_id, data.expires_in_days, data.max_uses, data.role,
    )
    await db.commit()
    return _invite_view(invite)


@router.get("/worlds/{world_id}/invites", response_model=List[WorldInviteResponse])
async def api_list_invites(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """This world's invite codes, newest first. Its host only."""
    await _hosted_world(db, current_user, world_id)
    return [_invite_view(i) for i in await invite_service.list_invites(db, world_id)]


@router.delete("/worlds/{world_id}/invites/{invite_id}", response_model=WorldInviteResponse)
async def api_revoke_invite(
    world_id: str,
    invite_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Cancel an invite so nobody else can use it. Players who already joined stay."""
    await _hosted_world(db, current_user, world_id)
    try:
        invite = await invite_service.revoke_invite(db, world_id, invite_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    await db.commit()
    return _invite_view(invite)


# ---------------------------------------------------------------------------
# Spectators: people who watch a world without playing in it
# ---------------------------------------------------------------------------

async def _spectator_view(db: AsyncSession, spectator, viewer_id: str) -> SpectatorResponse:
    user = await db.get(UserDB, spectator.user_id)
    return SpectatorResponse(
        user_id=spectator.user_id, username=user.username if user else None,
        since=spectator.created_at, is_you=spectator.user_id == viewer_id,
    )


@router.post("/worlds/{world_id}/spectators", response_model=SpectatorResponse, status_code=201)
async def api_watch_world(
    world_id: str,
    data: WatchRequest,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Start watching a world with a watch invite from its host. Watchers play no part in it."""
    try:
        world = await get_world(db, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="World not found")
    try:
        spectator = await invite_service.watch(db, world, current_user.user_id, data.invite_code)
    except invite_service.InviteError as e:
        await db.rollback()
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    await db.commit()
    return await _spectator_view(db, spectator, current_user.user_id)


@router.get("/worlds/{world_id}/spectators", response_model=List[SpectatorResponse])
async def api_list_spectators(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Who is watching this world. Its host only."""
    await _hosted_world(db, current_user, world_id)
    return [await _spectator_view(db, s, current_user.user_id) for s in await invite_service.spectators(db, world_id)]


@router.delete("/worlds/{world_id}/spectators/{spectator_user_id}", status_code=204)
async def api_stop_watching(
    world_id: str,
    spectator_user_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Stop watching (yourself), or remove a watcher (the host)."""
    if spectator_user_id != current_user.user_id:
        await _hosted_world(db, current_user, world_id)
    if not await invite_service.stop_watching(db, world_id, spectator_user_id):
        raise HTTPException(status_code=404, detail="Not watching this world")
    await db.commit()


@router.get("/invites/{code}", response_model=InvitePreview)
async def api_preview_invite(
    code: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """What an invite link opens: the world, whether it's to play or watch, and whether it still works.

    Looking does not use the invite up. Joining or watching still goes through the usual calls.
    """
    invite = await invite_service.find_by_code(db, code)
    world = await db.get(WorldDB, invite.world_id) if invite else None
    if invite is None or world is None:
        raise HTTPException(status_code=404, detail="That invite link doesn't match any world.")
    return InvitePreview(
        code=invite.code, world_id=world.id, world_name=world.name,
        current_game_date=world.current_game_date,
        role=invite.role or invite_service.PLAY, state=invite_service.invite_state(invite),
        expires_at=invite.expires_at, you=await invite_service.standing(db, world, current_user.user_id),
    )


@router.get("/watching", response_model=List[WatchedWorld])
async def api_worlds_watched(
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """The worlds you watch, oldest first."""
    rows = list((await db.execute(select(WorldSpectatorDB, WorldDB).join(WorldDB, WorldDB.id == WorldSpectatorDB.world_id).where(WorldSpectatorDB.user_id == current_user.user_id).order_by(WorldSpectatorDB.created_at, WorldSpectatorDB.id))).all())
    return [
        WatchedWorld(world_id=w.id, name=w.name, current_game_date=w.current_game_date, since=s.created_at)
        for s, w in rows
    ]


# ---------------------------------------------------------------------------
# Player action endpoints
# ---------------------------------------------------------------------------

@router.post("/worlds/{world_id}/actions", response_model=PlayerActionResponse, status_code=202)
async def api_submit_action(
    world_id: str,
    data: PlayerActionSubmit,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Submit a player action to the world's action queue."""
    try:
        player = await get_player_for_user(db, current_user.user_id, world_id)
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
        await PlayerActionHandler(db, await get_world(db, world_id), lambda *args, **kwargs: None).validate(action)
    except ValueError as e:
        _handle_value_error(e)
    db.add(action)
    await db.commit()
    await db.refresh(action)
    return PlayerActionResponse.model_validate(action)


@router.get("/worlds/{world_id}/actions", response_model=List[PlayerActionResponse])
async def api_list_actions(
    world_id: str,
    status: Optional[str] = None,
    limit: int = 50,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List player actions in a world."""
    try:
        player = await get_player_for_user(db, current_user.user_id, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="No player in this world")

    stmt = select(PlayerActionDB).where(
        PlayerActionDB.player_id == player.id,
    )
    if status:
        stmt = stmt.where(PlayerActionDB.status == status)
    actions = list((await db.scalars(stmt.order_by(PlayerActionDB.submitted_at.desc()).limit(limit))).all())
    return [PlayerActionResponse.model_validate(a) for a in actions]


@router.get("/worlds/{world_id}/actions/{action_id}", response_model=PlayerActionResponse)
async def api_get_action(
    world_id: str,
    action_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Look up one of the current player's actions by ID."""
    try:
        player = await get_player_for_user(db, current_user.user_id, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="No player in this world")

    action = (await db.scalars(select(PlayerActionDB).filter_by(id=action_id, world_id=world_id, player_id=player.id))).one_or_none()
    if action is None:
        raise HTTPException(status_code=404, detail="Action not found")
    return PlayerActionResponse.model_validate(action)


# ---------------------------------------------------------------------------
# World tick (advance game)
# ---------------------------------------------------------------------------

@router.post("/worlds/{world_id}/tick", response_model=WorldTickStatus)
async def api_advance_world(
    world_id: str,
    days: int = 1,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Advance the world by N game days. In a shared world, only its host may."""
    result, response = await _advance_world(db, world_id, days, current_user)
    await websocket_hub.publish_tick(world_id, result, auto=False)
    return response


async def _advance_world(db: AsyncSession, world_id: str, days: int, user: TokenData) -> tuple[dict, WorldTickStatus]:
    try:
        await get_player_for_user(db, user.user_id, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="No player in this world")

    if days < 1 or days > 30:
        raise HTTPException(status_code=400, detail="days must be 1-30")

    if advance_jobs.is_busy(world_id):
        raise HTTPException(status_code=409, detail=BUSY)
    world = await get_world(db, world_id)
    if not turn_service.may_advance(world, user.user_id, user.role == "admin"):
        hint = " Mark yourself ready instead." if turn_service.tick_mode(world) == turn_service.READY else ""
        raise HTTPException(status_code=403, detail="Only the host can advance this world." + hint)
    return await _run_tick(db, world_id, days, user)


BUSY = "The world is already advancing. Wait for it to finish, or stop it."


async def _run_tick(db: AsyncSession, world_id: str, days: int, user: TokenData) -> tuple[dict, WorldTickStatus]:
    try:
        from game_service.snapshot_service import get_world_lock

        async with get_world_lock(world_id):
            if advance_jobs.is_busy(world_id):
                raise HTTPException(status_code=409, detail=BUSY)
            result = await WorldTicker(db, world_id).tick(days)

        world = await get_world(db, world_id)
        # They moved the day themselves, so these days aren't news to them.
        await away_digest_service.mark_seen_for(db, world_id, result["new_tick"], user.user_id)
        await db.commit()
        pending = (await db.scalar(select(func.count()).select_from(PlayerActionDB).where(PlayerActionDB.world_id == world_id, PlayerActionDB.status == "pending")) or 0)

        # Only the lines this player may see: a rival's own plans stay with them.
        events_today = tick_feed.events_for(
            result["day_results"][-1], user.user_id, user.role == "admin",
        ) if result["day_results"] else []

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
# Turns: who advances the day in a shared world
# ---------------------------------------------------------------------------

async def _world_player(db: AsyncSession, user: TokenData, world_id: str):
    try:
        world = await get_world(db, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="World not found")
    try:
        player = await get_player_for_user(db, user.user_id, world_id)
    except ValueError:
        if user.role != "admin":
            raise HTTPException(status_code=404, detail="No player in this world")
        player = None
    return world, player


@router.get("/worlds/{world_id}/promotion-war", response_model=PromotionWarResponse)
async def api_promotion_war(
    world_id: str,
    weeks: int = Query(promotion_war_service.DEFAULT_WEEKS, ge=1, le=52),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """How the promotions stack up: market share, show ratings and weeks won. Public, like the ratings."""
    try:
        world = await get_world(db, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="World not found")
    return await promotion_war_service.scoreboard(db, world, current_user.user_id, weeks)


@router.get("/worlds/{world_id}/turn", response_model=TurnStatus)
async def api_get_turn(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Who advances the day here, and who is ready. Players in the world only."""
    world, player = await _world_player(db, current_user, world_id)
    return await turn_service.status(db, world, player, current_user.role == "admin")


@router.put("/worlds/{world_id}/turn", response_model=TurnStatus)
async def api_set_turn_mode(
    world_id: str,
    data: TurnSettings,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Choose host-only advancing or a ready check. The host of a shared world only."""
    world, player = await _world_player(db, current_user, world_id)
    if not turn_service.is_shared(world):
        raise HTTPException(status_code=400, detail="Only a multiplayer world has turns to set.")
    if current_user.role != "admin" and not invite_service.is_host(world, current_user.user_id):
        raise HTTPException(status_code=403, detail="Only the host can change how the day advances.")
    turn_service.set_tick_mode(world, data.tick_mode)
    await db.commit()
    return await turn_service.status(db, world, player, current_user.role == "admin")


@router.put("/worlds/{world_id}/league-clock", response_model=TurnStatus)
async def api_set_league_clock(
    world_id: str,
    data: LeagueClockSettings,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Turn the league clock on or off: the world moves on by itself after ``every_hours``
    of real time if nobody has moved it, with autopilot covering absent promoters.
    The host of a shared world only."""
    from game_service import league_clock

    world, player = await _world_player(db, current_user, world_id)
    if not turn_service.is_shared(world):
        raise HTTPException(status_code=400, detail="The league clock is for multiplayer worlds.")
    if current_user.role != "admin" and not invite_service.is_host(world, current_user.user_id):
        raise HTTPException(status_code=403, detail="Only the host can set the league clock.")
    try:
        league_clock.configure(world, on=data.on, every_hours=data.every_hours, days=data.days)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    await db.commit()
    return await turn_service.status(db, world, player, current_user.role == "admin")


async def _league_view(db: AsyncSession, world, player, user: TokenData) -> dict:
    from game_service import league_rules
    federation_id = player.federation_id if player is not None and player.player_type == "promoter" else None
    host = user.role == "admin" or invite_service.is_host(world, user.user_id)
    return await league_rules.view(db, world, federation_id, host)


@router.get("/worlds/{world_id}/league", response_model=LeagueView)
async def api_get_league(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """League rules, where each player promotion stands (your payroll only), the signings and
    deals log, and for the host the trades and loans waiting on them. Players in the world only."""
    world, player = await _world_player(db, current_user, world_id)
    return await _league_view(db, world, player, current_user)


@router.put("/worlds/{world_id}/league", response_model=LeagueView)
async def api_set_league_rules(
    world_id: str,
    data: LeagueRulesUpdate,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Change the league rules: salary cap, roster limits, trade deadline, host veto. The host only."""
    from game_service import league_rules

    world, player = await _world_player(db, current_user, world_id)
    if not turn_service.is_shared(world):
        raise HTTPException(status_code=400, detail="League rules are for multiplayer worlds.")
    if current_user.role != "admin" and not invite_service.is_host(world, current_user.user_id):
        raise HTTPException(status_code=403, detail="Only the host can change the league rules.")
    try:
        league_rules.configure(world, **data.model_dump(exclude_unset=True))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    await db.commit()
    return await _league_view(db, world, player, current_user)


@router.post("/worlds/{world_id}/ready", response_model=ReadyResult)
async def api_mark_ready(
    world_id: str,
    data: ReadyRequest = ReadyRequest(),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Say you're ready for the day to move on. When everyone is, the world advances
    by the fewest days anyone asked for."""
    result, response = await _mark_ready(db, world_id, data.days, current_user)
    if result is not None:
        await websocket_hub.publish_tick(world_id, result, auto=False)
    return response


async def _mark_ready(db: AsyncSession, world_id: str, days: int, user: TokenData) -> tuple[dict | None, ReadyResult]:
    from game_service.snapshot_service import get_world_lock

    world, player = await _world_player(db, user, world_id)
    if player is None:
        raise HTTPException(status_code=404, detail="No player in this world")
    if advance_jobs.is_busy(world_id):
        raise HTTPException(status_code=409, detail=BUSY)
    # One lock around the vote and the tick, so the last two votes can't both advance the day.
    async with get_world_lock(world_id):
        if advance_jobs.is_busy(world_id):
            raise HTTPException(status_code=409, detail=BUSY)
        await db.refresh(world)
        try:
            days_to_go = await turn_service.mark_ready(db, world, player, days)
        except ValueError as e:
            await db.rollback()
            raise HTTPException(status_code=409, detail=str(e))
        await db.commit()
        result, tick = (None, None)
        if days_to_go:
            from game_service import llm_policy
            with llm_policy.as_world():  # the day is everyone's, even when a bot's mark was last
                result, tick = await _run_tick(db, world_id, days_to_go, user)
            await db.refresh(world)
    return result, ReadyResult(
        advanced=tick is not None, tick=tick,
        turn=await turn_service.status(db, world, player, user.role == "admin"),
    )


@router.delete("/worlds/{world_id}/ready", response_model=TurnStatus)
async def api_unmark_ready(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Take back your ready mark before everyone else is ready."""
    from game_service.snapshot_service import get_world_lock

    world, player = await _world_player(db, current_user, world_id)
    if player is None:
        raise HTTPException(status_code=404, detail="No player in this world")
    async with get_world_lock(world_id):
        await db.refresh(world)
        await turn_service.unmark_ready(db, world, player)
        await db.commit()
    return await turn_service.status(db, world, player, current_user.role == "admin")


# ---------------------------------------------------------------------------
# Narrative & News
# ---------------------------------------------------------------------------

@router.get("/worlds/{world_id}/narrative", response_model=List[NarrativeLogResponse])
async def api_get_narrative(
    world_id: str,
    limit: int = 50,
    min_importance: int = 1,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get recent narrative events for a world."""
    logs = list((await db.scalars(select(GameNarrativeLogDB).where(GameNarrativeLogDB.world_id == world_id, GameNarrativeLogDB.importance >= min_importance).order_by(GameNarrativeLogDB.created_at.desc()).limit(limit))).all())
    return [NarrativeLogResponse.model_validate(log) for log in logs]


@router.get("/worlds/{world_id}/news", response_model=List[WorldNewsResponse])
async def api_get_news(
    world_id: str,
    limit: int = Query(20, ge=1, le=200),
    category: Optional[str] = None,
    entity_id: Optional[str] = None,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get world news articles, newest first.

    ``category`` keeps one kind of article. Without it, fan mail (letters to
    one wrestler) is left out. ``entity_id`` keeps articles about that
    wrestler, show, federation or match.
    """
    stmt = select(WorldNewsDB).where(WorldNewsDB.world_id == world_id)
    if category:
        stmt = stmt.where(WorldNewsDB.category == category)
    else:
        stmt = stmt.where(WorldNewsDB.category != "fan_mail")
    stmt = stmt.order_by(WorldNewsDB.created_at.desc())
    if entity_id:
        # related_entities is a JSON list; filter in Python over a bounded window.
        news = [n for n in (await db.scalars(stmt.limit(NEWS_ENTITY_SCAN))).all() if entity_id in (n.related_entities or [])][:limit]
    else:
        news = list((await db.scalars(stmt.limit(limit))).all())
    return [WorldNewsResponse.model_validate(n) for n in news]


# ---------------------------------------------------------------------------
# Promo endpoints
# ---------------------------------------------------------------------------

@router.post("/worlds/{world_id}/promos", response_model=PromoResponse, status_code=201)
async def api_generate_promo(
    world_id: str,
    data: PromoRequest,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Generate or submit a promo for a wrestler."""
    try:
        world = await get_world(db, world_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    await require_world_write_access(db, current_user, world_id)

    try:
        async with llm_policy.world_scope(db, world):
            promo = await svc_generate_promo(
                db, world_id, data.wrestler_id,
                target_wrestler_id=data.target_wrestler_id,
                promo_type=data.promo_type,
                player_direction=data.player_direction,
                game_date=world.current_game_date,
                is_player_written=bool(data.player_content),
                player_content=data.player_content,
            )
        await db.commit()
        await db.refresh(promo)
        return PromoResponse.model_validate(promo)
    except PromoWrestlerNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        _handle_value_error(e)
