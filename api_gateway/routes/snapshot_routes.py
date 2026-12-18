"""Snapshot / replay API routes.

Allows creating, listing, deleting, comparing, and restoring durable
world-state checkpoints for "what-if" branching, undo, and replay features.
"""

import logging
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, model_validator

from agent_service.database import get_db
from api_gateway.dependencies import require_host_if_shared
from api_gateway.security import get_current_user, TokenData
from game_service.snapshot_service import (
    BranchPlayerMissingError,
    BranchRoleError,
    ExistingBranchRole,
    NewBranchRole,
    SnapshotLimitError,
    delete_snapshot,
    get_snapshot,
    list_snapshots,
    restore_snapshot,
    save_snapshot,
)
from game_service import advance_jobs, llm_tape
from game_service.rng import MAX_SEED
from game_service.world_service import get_player_for_user
from models.core_models import SnapshotDB
from models.game_models import PlayerDB
from models.game_schemas import PlayerOptions
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game/snapshots", tags=["game-snapshots"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class SnapshotCreate(BaseModel):
    world_id: str
    name: str = Field(default="", max_length=100)
    description: str = Field(default="", max_length=500)
    snapshot_type: str = Field(default="manual", max_length=30)


class SnapshotMeta(BaseModel):
    snapshot_id: str
    world_id: str
    world_name: str = ""
    name: str = ""
    game_date: str = ""
    tick: int = 0
    description: str = ""
    snapshot_type: str = "manual"
    created_at: str = ""
    size_bytes: int = 0
    table_counts: dict = {}


class SelfRole(BaseModel):
    mode: Literal["self"] = "self"


class ExistingRole(BaseModel):
    mode: Literal["existing"]
    player_type: Literal["promoter", "wrestler"]
    entity_id: str = Field(min_length=1, description="Federation or wrestler ID in the saved checkpoint.")


class NewRole(PlayerOptions):
    mode: Literal["new"]


BranchRole = Annotated[SelfRole | ExistingRole | NewRole, Field(discriminator="mode")]


class SnapshotRestore(BaseModel):
    snapshot_id: str
    create_new_world: bool = True
    branch_name: Optional[str] = Field(default=None, max_length=100)
    role: BranchRole = Field(default_factory=SelfRole, description="Player role for a new branch only.")
    # "replay": keep the checkpoint's seed, so the days after it play out as
    # they did (LLM off). "alternate": a new seed (``seed`` or a random one).
    seed_mode: Literal["replay", "alternate"] = "replay"
    seed: Optional[int] = Field(default=None, ge=0, le=MAX_SEED)

    @model_validator(mode="after")
    def _seed_only_for_alternate(self):
        if self.seed is not None and self.seed_mode != "alternate":
            raise ValueError("A seed can only be given for an alternate branch")
        return self


class SnapshotDiff(BaseModel):
    table: str
    snapshot_a_count: int
    snapshot_b_count: int
    difference: int


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _require_world_access(db: AsyncSession, user_id: str, world_id: str) -> PlayerDB:
    try:
        return await get_player_for_user(db, user_id, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="No player in this world")


def _to_snapshot_meta(snap: SnapshotDB) -> SnapshotMeta:
    created_at = snap.created_at.isoformat() if snap.created_at else ""
    return SnapshotMeta(
        snapshot_id=snap.id,
        world_id=snap.world_id,
        world_name=snap.world_name or "",
        name=snap.name or "",
        game_date=str(snap.game_date or ""),
        tick=snap.tick or 0,
        description=snap.description or "",
        snapshot_type=snap.snapshot_type or "manual",
        created_at=created_at,
        size_bytes=snap.size_bytes or 0,
        table_counts=snap.table_counts or {},
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("", response_model=SnapshotMeta, status_code=201)
async def api_create_snapshot(
    body: SnapshotCreate,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create and persist a named checkpoint of the current world state."""
    await _require_world_access(db, current_user.user_id, body.world_id)
    await require_host_if_shared(db, current_user, body.world_id, "save checkpoints")
    try:
        snap = await save_snapshot(
            db,
            world_id=body.world_id,
            name=body.name.strip(),
            description=body.description.strip(),
            snapshot_type=body.snapshot_type,
            created_by_user_id=current_user.user_id,
        )
    except SnapshotLimitError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    return _to_snapshot_meta(snap)


@router.get("", response_model=List[SnapshotMeta])
async def api_list_snapshots(
    world_id: Optional[str] = Query(None),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List saved checkpoints in worlds the user can access."""
    if world_id is not None:
        await _require_world_access(db, current_user.user_id, world_id)
        accessible_worlds = [world_id]
    else:
        accessible_worlds = [
            player_world_id
            for (player_world_id,) in await db.execute(select(PlayerDB.world_id).where(PlayerDB.user_id == current_user.user_id))
        ]
    return [_to_snapshot_meta(snap) for snap in await list_snapshots(db, accessible_worlds)]


class TapeSize(BaseModel):
    replies: int = 0
    days: int = 0
    text_bytes: int = 0


@router.get("/tape", response_model=TapeSize)
async def api_tape_size(
    world_id: str = Query(...),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """How many AI replies the world keeps so a replay branch can read them back."""
    await _require_world_access(db, current_user.user_id, world_id)
    return TapeSize(**await llm_tape.size(db, world_id))


@router.delete("/{snapshot_id}", status_code=204)
async def api_delete_snapshot(
    snapshot_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete a saved checkpoint from a world the user can access."""
    snap = await get_snapshot(db, snapshot_id, include_data=False)
    if snap is None:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    await _require_world_access(db, current_user.user_id, snap.world_id)
    await require_host_if_shared(db, current_user, snap.world_id, "delete checkpoints")
    await delete_snapshot(db, snapshot_id)
    return Response(status_code=204)


@router.post("/restore")
async def api_restore_snapshot(
    body: SnapshotRestore,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Restore a world from a previously saved checkpoint."""
    snap = await get_snapshot(db, body.snapshot_id)
    if snap is None:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    source_player = await _require_world_access(db, current_user.user_id, snap.world_id)
    if not body.create_new_world and advance_jobs.is_busy(snap.world_id):
        raise HTTPException(status_code=409, detail="The world is advancing. Stop it before you rewind.")
    # A rewind moves everyone back, and a branch copies every promotion's private plans.
    await require_host_if_shared(db, current_user, snap.world_id, "restore or branch checkpoints")

    branch_name = None
    branch_role = None
    if body.create_new_world:
        if body.branch_name and body.branch_name.strip():
            branch_name = body.branch_name.strip()
        elif snap.name:
            base = snap.world_name or "Restored"
            branch_name = f"{base} - {snap.name}"
        if isinstance(body.role, ExistingRole):
            branch_role = ExistingBranchRole(body.role.player_type, body.role.entity_id)
        elif isinstance(body.role, NewRole):
            branch_role = NewBranchRole(body.role.model_dump(exclude={"mode"}, exclude_none=True))

    try:
        return await restore_snapshot(
            db,
            snapshot_data=snap.data,
            create_new_world=body.create_new_world,
            branch_player=source_player if body.create_new_world else None,
            branch_name=branch_name,
            seed_mode=body.seed_mode,
            seed=body.seed,
            snapshot_id=snap.id,
            branch_role=branch_role,
        )
    except BranchPlayerMissingError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except BranchRoleError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/compare", response_model=List[SnapshotDiff])
async def api_compare_snapshots(
    snapshot_a: str = Query(..., description="First snapshot ID"),
    snapshot_b: str = Query(..., description="Second snapshot ID"),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Compare table counts between two snapshots to visualize divergence."""
    a = await get_snapshot(db, snapshot_a, include_data=False)
    b = await get_snapshot(db, snapshot_b, include_data=False)
    if a is None or b is None:
        raise HTTPException(status_code=404, detail="One or both snapshots not found")
    for world_id in {a.world_id, b.world_id}:
        await _require_world_access(db, current_user.user_id, world_id)

    counts_a = a.table_counts or {}
    counts_b = b.table_counts or {}
    all_tables = sorted(set(counts_a) | set(counts_b))

    diffs = []
    for table in all_tables:
        ca = counts_a.get(table, 0)
        cb = counts_b.get(table, 0)
        diffs.append(SnapshotDiff(
            table=table,
            snapshot_a_count=ca,
            snapshot_b_count=cb,
            difference=cb - ca,
        ))
    return diffs
