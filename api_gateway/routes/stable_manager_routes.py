"""Stable and manager routes: stable CRUD, manager CRUD, manager bonds."""

import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import get_current_user, TokenData
from models.game_schemas import (
    ManagerCreate, ManagerResponse, ManagerClientCreate, ManagerClientResponse,
    StableCreate, StableResponse, StableMemberResponse, StableAddMember, StableUpdate,
    StableMemberRoleUpdate,
)
from models.game_models import (
    GameWrestlerDB, ContractDB, StableDB,
)
from game_service.world_service import get_world
from game_service import stable_service, manager_service
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game", tags=["game-stable-manager"])


def _handle_value_error(e: ValueError):
    raise HTTPException(status_code=400, detail=str(e))


async def _get_active_stable_or_404(db: AsyncSession, stable_id: str) -> StableDB:
    """Fetch an active stable by ID or raise a 404."""
    stable = (await db.scalars(select(StableDB).filter_by(id=stable_id, is_active=True))).first()
    if not stable:
        raise HTTPException(status_code=404, detail="Stable not found")
    return stable


# ---------------------------------------------------------------------------
# Managers & Valets
# ---------------------------------------------------------------------------

@router.get("/worlds/{world_id}/managers", response_model=List[ManagerResponse])
async def api_list_managers(
    world_id: str,
    federation_id: Optional[str] = None,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all managers in a world."""
    managers = await manager_service.list_managers(db, world_id, federation_id)
    return [ManagerResponse.model_validate(m) for m in managers]


@router.post("/worlds/{world_id}/managers", response_model=ManagerResponse, status_code=201)
async def api_create_manager(
    world_id: str,
    data: ManagerCreate,
    federation_id: Optional[str] = None,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a new manager character."""
    try:
        await get_world(db, world_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    await require_world_write_access(db, current_user, world_id, federation_id)
    try:
        mgr = await manager_service.create_manager(
            db, world_id, name=data.name, alignment=data.alignment,
            archetype=data.archetype, federation_id=federation_id,
            real_name=data.real_name, gender=data.gender,
            personality_traits=data.personality_traits,
            catchphrase=data.catchphrase,
        )
        return ManagerResponse.model_validate(mgr)
    except ValueError as e:
        _handle_value_error(e)


@router.get("/worlds/{world_id}/manager-bonds")
async def api_list_manager_bonds(
    world_id: str,
    federation_id: Optional[str] = None,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List manager-client bonds in a world, optionally filtered by manager federation."""
    bonds = await manager_service.list_manager_bonds(db, world_id, federation_id=federation_id)
    results = []
    for item in bonds:
        bond = item["bond"]
        resp = ManagerClientResponse.model_validate(bond)
        resp.manager_name = item["manager_name"]
        resp.client_name = item["client_name"]
        results.append(resp)
    return results


@router.post("/worlds/{world_id}/manager-bonds", response_model=ManagerClientResponse, status_code=201)
async def api_assign_manager(
    world_id: str,
    data: ManagerClientCreate,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Assign a manager to a wrestler client."""
    from models.game_models import ManagerDB
    try:
        world = await get_world(db, world_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    mgr = (await db.scalars(select(ManagerDB).filter_by(id=data.manager_id, world_id=world_id))).first()
    if not mgr:
        raise HTTPException(status_code=404, detail="Manager not found in this world")
    await require_world_write_access(db, current_user, world_id, mgr.federation_id)

    try:
        bond = await manager_service.assign_manager(
            db, world_id, manager_id=data.manager_id,
            client_wrestler_id=data.client_wrestler_id,
            role=data.role, specialization=data.specialization,
            game_date=world.current_game_date,
        )
        return ManagerClientResponse.model_validate(bond)
    except manager_service.WrestlerNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except manager_service.ManagerAlreadyAssignedError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        _handle_value_error(e)


@router.delete("/manager-bonds/{bond_id}", status_code=204)
async def api_remove_manager_bond(
    bond_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """End a manager-client relationship."""
    from models.game_models import ManagerClientDB, ManagerDB
    bond = await db.get(ManagerClientDB, bond_id)
    if not bond:
        raise HTTPException(status_code=404, detail="Bond not found")
    mgr = await db.get(ManagerDB, bond.manager_id)
    await require_world_write_access(db, current_user, bond.world_id, mgr.federation_id if mgr else None)

    if not await manager_service.remove_manager(db, bond_id):
        raise HTTPException(status_code=404, detail="Bond not found")


@router.post("/managers/{manager_id}/promo")
async def api_manager_promo(
    manager_id: str,
    client_wrestler_id: str,
    target_wrestler_id: Optional[str] = None,
    promo_type: str = "in_ring",
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Generate a promo where a manager speaks on behalf of their client. Their promoter only."""
    from models.game_models import ManagerDB
    manager = await db.get(ManagerDB, manager_id)
    if manager is None:
        raise HTTPException(status_code=404, detail="Manager or client not found")
    await require_world_write_access(db, current_user, manager.world_id, manager.federation_id)
    result = await manager_service.generate_manager_promo(
        db, manager_id, client_wrestler_id, target_wrestler_id, promo_type
    )
    if not result["content"]:
        raise HTTPException(status_code=404, detail="Manager or client not found")
    return result


# ---------------------------------------------------------------------------
# Stables / Factions
# ---------------------------------------------------------------------------

@router.get("/worlds/{world_id}/stables", response_model=List[StableResponse])
async def api_list_stables(
    world_id: str,
    federation_id: Optional[str] = None,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all active stables in a world."""
    stables, wrestler_names, manager_names = await stable_service.list_stables_with_members(
        db, world_id, federation_id
    )
    results = []
    for stable in stables:
        resp = StableResponse.model_validate(stable)
        resp.manager_name = manager_names.get(stable.manager_id)
        for member in resp.members:
            member.wrestler_name = wrestler_names.get(member.wrestler_id, "Unknown")
        results.append(resp)
    return results


@router.post("/worlds/{world_id}/stables", response_model=StableResponse, status_code=201)
async def api_create_stable(
    world_id: str,
    data: StableCreate,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a new stable/faction."""
    try:
        # Determine federation from the leader wrestler's contract
        leader = (await db.scalars(select(GameWrestlerDB).filter_by(id=data.leader_id, world_id=world_id))).first()
        if not leader:
            raise HTTPException(status_code=404, detail="Leader wrestler not found")
        contract = (await db.scalars(select(ContractDB).filter_by(wrestler_id=data.leader_id, status="active"))).first()
        fed_id = contract.federation_id if contract else None
        if not fed_id:
            raise HTTPException(status_code=400, detail="Leader has no active contract")
        await require_world_write_access(db, current_user, world_id, fed_id)

        world = await get_world(db, world_id)
        stable = await stable_service.create_stable(
            db, world_id, fed_id, name=data.name,
            leader_id=data.leader_id,
            founding_member_ids=data.founding_member_ids,
            alignment=data.alignment,
            short_name=data.short_name,
            catchphrase=data.catchphrase,
            group_finisher_name=data.group_finisher_name,
            manager_id=data.manager_id,
            game_date=world.current_game_date if world else None,
        )
        detail = await stable_service.get_stable_with_members(db, stable.id)
        await db.refresh(stable, ["members"])
        resp = StableResponse.model_validate(stable)
        resp.manager_name = detail.get("manager_name")
        resp.members = [StableMemberResponse(**m) for m in detail.get("members", [])]
        return resp
    except ValueError as e:
        _handle_value_error(e)


@router.get("/stables/{stable_id}", response_model=StableResponse)
async def api_get_stable(
    stable_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get a stable with its members."""
    data = await stable_service.get_stable_with_members(db, stable_id)
    if not data:
        raise HTTPException(status_code=404, detail="Stable not found")
    stable = data["stable"]
    await db.refresh(stable, ["members"])
    resp = StableResponse.model_validate(stable)
    resp.manager_name = data.get("manager_name")
    resp.members = [StableMemberResponse(**m) for m in data.get("members", [])]
    return resp


@router.post("/stables/{stable_id}/members", status_code=201)
async def api_add_stable_member(
    stable_id: str,
    data: StableAddMember,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Add a wrestler to a stable."""
    stable = await _get_active_stable_or_404(db, stable_id)
    await require_world_write_access(db, current_user, stable.world_id, stable.federation_id)
    world = await get_world(db, stable.world_id)
    try:
        member = await stable_service.add_member(
            db, stable_id, data.wrestler_id, data.role,
            game_date=world.current_game_date if world else None,
        )
    except stable_service.AlreadyActiveMemberError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        _handle_value_error(e)
    return {"id": member.id, "wrestler_id": member.wrestler_id, "role": member.role}


@router.delete("/stables/{stable_id}/members/{wrestler_id}", status_code=204)
async def api_remove_stable_member(
    stable_id: str,
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Remove a wrestler from a stable."""
    stable = await _get_active_stable_or_404(db, stable_id)
    await require_world_write_access(db, current_user, stable.world_id, stable.federation_id)
    world = await get_world(db, stable.world_id)
    if not await stable_service.remove_member(
        db, stable_id, wrestler_id,
        game_date=world.current_game_date if world else None,
    ):
        raise HTTPException(status_code=404, detail="Member not found")


@router.patch("/stables/{stable_id}/members/{wrestler_id}/role", status_code=200)
async def api_promote_stable_member(
    stable_id: str,
    wrestler_id: str,
    data: StableMemberRoleUpdate,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Change a stable member's role (e.g. promote to leader)."""
    stable = await _get_active_stable_or_404(db, stable_id)
    await require_world_write_access(db, current_user, stable.world_id, stable.federation_id)
    try:
        promoted = await stable_service.promote_member(db, stable_id, wrestler_id, data.new_role)
    except ValueError as e:
        _handle_value_error(e)
    if not promoted:
        raise HTTPException(status_code=404, detail="Member not found")
    return {"wrestler_id": wrestler_id, "role": data.new_role}


@router.patch("/stables/{stable_id}", response_model=StableResponse)
async def api_update_stable(
    stable_id: str,
    data: StableUpdate,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update a stable's details."""
    stable = await _get_active_stable_or_404(db, stable_id)
    await require_world_write_access(db, current_user, stable.world_id, stable.federation_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(stable, field, value)
    await db.commit()
    detail = await stable_service.get_stable_with_members(db, stable.id)
    await db.refresh(stable, ["members"])
    resp = StableResponse.model_validate(stable)
    resp.manager_name = detail.get("manager_name")
    resp.members = [StableMemberResponse(**m) for m in detail.get("members", [])]
    return resp
