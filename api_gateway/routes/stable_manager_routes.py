"""Stable and manager routes: stable CRUD, manager CRUD, manager bonds."""

import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import (
    require_federation_write_access,
    require_world_write_access,
    require_wrestlers_in_federation,
)
from api_gateway.security import get_current_user, TokenData
from models.game_schemas import (
    ManagerCreate, ManagerResponse, ManagerClientCreate, ManagerClientResponse,
    StableCreate, StableResponse, StableMemberResponse, StableAddMember, StableUpdate,
    StableMemberRoleUpdate,
)
from models.game_models import (
    GameWrestlerDB, ContractDB, ManagerClientDB, ManagerDB, StableDB,
)
from game_service.world_service import get_world
from game_service import lookups, manager_career_service, manager_service, stable_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game", tags=["game-stable-manager"])


def _handle_value_error(e: ValueError):
    raise HTTPException(status_code=400, detail=str(e))


def _not_played(db: Session, manager_id: Optional[str]) -> None:
    """A manager somebody plays picks their own clients and says their own words."""
    if manager_career_service.player_of(db, manager_id):
        raise HTTPException(status_code=403, detail="Somebody plays that manager; they pick their own clients")


def _get_active_stable_or_404(db: Session, stable_id: str) -> StableDB:
    """Fetch an active stable by ID or raise a 404."""
    stable = db.query(StableDB).filter_by(id=stable_id, is_active=True).first()
    if not stable:
        raise HTTPException(status_code=404, detail="Stable not found")
    return stable


# ---------------------------------------------------------------------------
# Managers & Valets
# ---------------------------------------------------------------------------

@router.get("/worlds/{world_id}/managers", response_model=List[ManagerResponse])
def api_list_managers(
    world_id: str,
    federation_id: Optional[str] = None,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List all managers in a world."""
    managers = manager_service.list_managers(db, world_id, federation_id)
    return [ManagerResponse.model_validate(m) for m in managers]


@router.post("/worlds/{world_id}/managers", response_model=ManagerResponse, status_code=201)
def api_create_manager(
    world_id: str,
    data: ManagerCreate,
    federation_id: Optional[str] = None,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Create a new manager character."""
    try:
        get_world(db, world_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    resolved_federation_id = require_federation_write_access(
        db, current_user, world_id, federation_id, allow_default=True,
    )
    try:
        mgr = manager_service.create_manager(
            db, world_id, name=data.name, alignment=data.alignment,
            archetype=data.archetype, federation_id=resolved_federation_id,
            real_name=data.real_name, gender=data.gender,
            personality_traits=data.personality_traits,
            catchphrase=data.catchphrase,
        )
        return ManagerResponse.model_validate(mgr)
    except ValueError as e:
        _handle_value_error(e)


@router.get("/worlds/{world_id}/manager-bonds")
def api_list_manager_bonds(
    world_id: str,
    federation_id: Optional[str] = None,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List manager-client bonds in a world, optionally filtered by manager federation."""
    bonds = manager_service.list_manager_bonds(db, world_id, federation_id=federation_id)
    results = []
    for item in bonds:
        bond = item["bond"]
        resp = ManagerClientResponse.model_validate(bond)
        resp.manager_name = item["manager_name"]
        resp.client_name = item["client_name"]
        results.append(resp)
    return results


@router.post("/worlds/{world_id}/manager-bonds", response_model=ManagerClientResponse, status_code=201)
def api_assign_manager(
    world_id: str,
    data: ManagerClientCreate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Assign a manager to a wrestler client."""
    try:
        world = get_world(db, world_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    mgr = db.query(ManagerDB).filter_by(id=data.manager_id, world_id=world_id).first()
    if not mgr:
        raise HTTPException(status_code=404, detail="Manager not found in this world")
    resolved_federation_id = require_federation_write_access(
        db, current_user, world_id, mgr.federation_id,
    )
    _not_played(db, mgr.id)
    wrestler = db.query(GameWrestlerDB).filter_by(
        id=data.client_wrestler_id, world_id=world_id,
    ).first()
    if not wrestler:
        raise HTTPException(status_code=404, detail="Wrestler not found in this world")
    require_wrestlers_in_federation(
        db, current_user, world_id, resolved_federation_id, [data.client_wrestler_id],
    )

    try:
        bond = manager_service.assign_manager(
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
def api_remove_manager_bond(
    bond_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """End a manager-client relationship."""
    bond = lookups.by_id(db, ManagerClientDB, bond_id)
    if not bond:
        raise HTTPException(status_code=404, detail="Bond not found")
    mgr = lookups.by_id(db, ManagerDB, bond.manager_id)
    if mgr and mgr.world_id != bond.world_id:
        mgr = None
    resolved_federation_id = require_federation_write_access(
        db, current_user, bond.world_id, mgr.federation_id if mgr else None,
    )
    _not_played(db, bond.manager_id)
    require_wrestlers_in_federation(
        db, current_user, bond.world_id, resolved_federation_id, [bond.client_wrestler_id],
    )

    if not manager_service.remove_manager(db, bond_id):
        raise HTTPException(status_code=404, detail="Bond not found")


@router.post("/managers/{manager_id}/promo")
def api_manager_promo(
    manager_id: str,
    client_wrestler_id: str,
    target_wrestler_id: Optional[str] = None,
    promo_type: str = "in_ring",
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Generate a promo where a manager speaks on behalf of their client. Their promoter only."""
    manager = lookups.by_id(db, ManagerDB, manager_id)
    if manager is None:
        raise HTTPException(status_code=404, detail="Manager or client not found")
    resolved_federation_id = require_federation_write_access(
        db, current_user, manager.world_id, manager.federation_id,
    )
    _not_played(db, manager.id)
    client = db.query(GameWrestlerDB).filter_by(
        id=client_wrestler_id, world_id=manager.world_id,
    ).first()
    if client is None:
        raise HTTPException(status_code=404, detail="Manager or client not found")
    require_wrestlers_in_federation(
        db, current_user, manager.world_id, resolved_federation_id, [client_wrestler_id],
    )
    if target_wrestler_id:
        target = db.query(GameWrestlerDB).filter_by(
            id=target_wrestler_id, world_id=manager.world_id,
        ).first()
        if target is None:
            raise HTTPException(status_code=404, detail="Target wrestler not found in this world")
    result = manager_service.generate_manager_promo(
        db, manager_id, client_wrestler_id, target_wrestler_id, promo_type,
        world_id=manager.world_id,
    )
    if not result["content"]:
        raise HTTPException(status_code=404, detail="Manager or client not found")
    return result


# ---------------------------------------------------------------------------
# Stables / Factions
# ---------------------------------------------------------------------------

@router.get("/worlds/{world_id}/stables", response_model=List[StableResponse])
def api_list_stables(
    world_id: str,
    federation_id: Optional[str] = None,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List all active stables in a world."""
    stables, wrestler_names, manager_names = stable_service.list_stables_with_members(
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
def api_create_stable(
    world_id: str,
    data: StableCreate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Create a new stable/faction."""
    try:
        # Determine federation from the leader wrestler's contract
        leader = db.query(GameWrestlerDB).filter_by(id=data.leader_id, world_id=world_id).first()
        if not leader:
            raise HTTPException(status_code=404, detail="Leader wrestler not found")
        contract = db.query(ContractDB).filter_by(
            wrestler_id=data.leader_id, world_id=world_id, status="active"
        ).first()
        fed_id = contract.federation_id if contract else None
        if not fed_id:
            raise HTTPException(status_code=400, detail="Leader has no active contract")
        require_federation_write_access(db, current_user, world_id, fed_id)

        all_member_ids = set(data.founding_member_ids) | {data.leader_id}
        found_ids = {
            wid for (wid,) in db.query(GameWrestlerDB.id).filter(
                GameWrestlerDB.world_id == world_id,
                GameWrestlerDB.id.in_(all_member_ids),
            ).all()
        }
        missing = sorted(all_member_ids - found_ids)
        if missing:
            raise HTTPException(
                status_code=400, detail=f"Wrestler not found in this world: {missing[0]}"
            )
        require_wrestlers_in_federation(db, current_user, world_id, fed_id, all_member_ids)

        if data.manager_id:
            mgr = db.query(ManagerDB).filter_by(id=data.manager_id, world_id=world_id).first()
            if not mgr:
                raise HTTPException(status_code=404, detail="Manager not found in this world")
            if mgr.federation_id != fed_id and not (
                current_user.role == "admin" and mgr.federation_id is None
            ):
                raise HTTPException(status_code=403, detail="Manager does not belong to this federation")

        world = get_world(db, world_id)
        stable = stable_service.create_stable(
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
        detail = stable_service.get_stable_with_members(db, stable.id)
        resp = StableResponse.model_validate(stable)
        resp.manager_name = detail.get("manager_name")
        resp.members = [StableMemberResponse(**m) for m in detail.get("members", [])]
        return resp
    except ValueError as e:
        _handle_value_error(e)


@router.get("/stables/{stable_id}", response_model=StableResponse)
def api_get_stable(
    stable_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get a stable with its members."""
    data = stable_service.get_stable_with_members(db, stable_id)
    if not data:
        raise HTTPException(status_code=404, detail="Stable not found")
    stable = data["stable"]
    resp = StableResponse.model_validate(stable)
    resp.manager_name = data.get("manager_name")
    resp.members = [StableMemberResponse(**m) for m in data.get("members", [])]
    return resp


@router.post("/stables/{stable_id}/members", status_code=201)
def api_add_stable_member(
    stable_id: str,
    data: StableAddMember,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Add a wrestler to a stable."""
    stable = _get_active_stable_or_404(db, stable_id)
    require_federation_write_access(db, current_user, stable.world_id, stable.federation_id)
    wrestler = db.query(GameWrestlerDB).filter_by(
        id=data.wrestler_id, world_id=stable.world_id,
    ).first()
    if not wrestler:
        raise HTTPException(
            status_code=400,
            detail=f"Wrestler not found in this world: {data.wrestler_id}",
        )
    require_wrestlers_in_federation(
        db, current_user, stable.world_id, stable.federation_id, [data.wrestler_id],
    )
    world = get_world(db, stable.world_id)
    try:
        member = stable_service.add_member(
            db, stable_id, data.wrestler_id, data.role,
            game_date=world.current_game_date if world else None,
        )
    except stable_service.AlreadyActiveMemberError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        _handle_value_error(e)
    return {"id": member.id, "wrestler_id": member.wrestler_id, "role": member.role}


@router.delete("/stables/{stable_id}/members/{wrestler_id}", status_code=204)
def api_remove_stable_member(
    stable_id: str,
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Remove a wrestler from a stable."""
    stable = _get_active_stable_or_404(db, stable_id)
    require_world_write_access(db, current_user, stable.world_id, stable.federation_id)
    world = get_world(db, stable.world_id)
    if not stable_service.remove_member(
        db, stable_id, wrestler_id,
        game_date=world.current_game_date if world else None,
    ):
        raise HTTPException(status_code=404, detail="Member not found")


@router.patch("/stables/{stable_id}/members/{wrestler_id}/role", status_code=200)
def api_promote_stable_member(
    stable_id: str,
    wrestler_id: str,
    data: StableMemberRoleUpdate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Change a stable member's role (e.g. promote to leader)."""
    stable = _get_active_stable_or_404(db, stable_id)
    require_world_write_access(db, current_user, stable.world_id, stable.federation_id)
    try:
        promoted = stable_service.promote_member(db, stable_id, wrestler_id, data.new_role)
    except ValueError as e:
        _handle_value_error(e)
    if not promoted:
        raise HTTPException(status_code=404, detail="Member not found")
    return {"wrestler_id": wrestler_id, "role": data.new_role}


@router.patch("/stables/{stable_id}", response_model=StableResponse)
def api_update_stable(
    stable_id: str,
    data: StableUpdate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Update a stable's details."""
    stable = _get_active_stable_or_404(db, stable_id)
    require_world_write_access(db, current_user, stable.world_id, stable.federation_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(stable, field, value)
    db.commit()
    detail = stable_service.get_stable_with_members(db, stable.id)
    resp = StableResponse.model_validate(stable)
    resp.manager_name = detail.get("manager_name")
    resp.members = [StableMemberResponse(**m) for m in detail.get("members", [])]
    return resp
