"""Contract renewals: a promoter's talks with wrestlers whose deals are ending, and a wrestler's own talks."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import case
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.routes._common import run_route_action
from api_gateway.security import TokenData, get_current_user
from game_service import contract_renewal_service as renewals
from game_service import llm_policy
from game_service.live_show_service import narrative_logger
from game_service.world_service import get_federation
from models.game_models import ContractRenewalDB, GameWrestlerDB, PlayerDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-renewals"])


class RenewalOffer(BaseModel):
    salary_weekly: float = Field(ge=renewals.MIN_SALARY, le=1_000_000)
    length_weeks: Optional[int] = Field(default=None, ge=renewals.MIN_LENGTH_WEEKS, le=renewals.MAX_LENGTH_WEEKS)


class RenewalCounter(BaseModel):
    salary_weekly: float = Field(ge=renewals.MIN_SALARY, le=1_000_000)


def _renewal(db: Session, renewal_id: str) -> ContractRenewalDB:
    renewal = db.get(ContractRenewalDB, renewal_id)
    if renewal is None:
        raise HTTPException(status_code=404, detail="Contract talks not found")
    return renewal


def _require_wrestler_player(db: Session, user: TokenData, renewal: ContractRenewalDB) -> None:
    player = renewals.wrestler_player(db, renewal)
    if player is None or player.user_id != user.user_id:
        raise HTTPException(status_code=403, detail="Only this wrestler's player can answer.")


@router.get("/federations/{federation_id}/renewals")
def api_list_renewals(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Contract talks at a federation, open ones first. Its promoter only."""
    try:
        federation = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_write_access(db, current_user, federation.world_id, federation_id)
    open_first = case((ContractRenewalDB.status.in_(renewals.OPEN), 0), else_=1)
    rows = db.query(ContractRenewalDB).filter(ContractRenewalDB.federation_id == federation_id).order_by(
        open_first, ContractRenewalDB.deadline, ContractRenewalDB.id,
    ).limit(100).all()
    return {
        "federation_id": federation_id,
        "open_count": sum(1 for r in rows if r.status in renewals.OPEN),
        "renewals": [renewals.serialize(db, r) for r in rows],
    }


@router.get("/wrestlers/{wrestler_id}/renewal")
def api_wrestler_renewal(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """A wrestler's latest contract talks: for that wrestler's player only."""
    wrestler = db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    player = db.query(PlayerDB).filter_by(
        user_id=current_user.user_id, world_id=wrestler.world_id, wrestler_id=wrestler_id, is_active=True,
    ).first()
    if player is None and current_user.role != "admin":
        raise HTTPException(status_code=403, detail="You can only see your own wrestler's contract talks.")
    latest = db.query(ContractRenewalDB).filter(ContractRenewalDB.wrestler_id == wrestler_id).order_by(
        ContractRenewalDB.opened_date.desc(), ContractRenewalDB.id.desc(),
    ).first()
    return {"wrestler_id": wrestler_id, "renewal": renewals.serialize(db, latest) if latest else None}


@router.post("/renewals/{renewal_id}/offer")
def api_offer(renewal_id: str, data: RenewalOffer, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The promoter offers a weekly salary and a length."""
    renewal = _renewal(db, renewal_id)
    require_world_write_access(db, current_user, renewal.world_id, renewal.federation_id)
    world = db.get(WorldDB, renewal.world_id)

    def _action():
        with llm_policy.world_scope(db, world):
            renewals.promoter_offer(
                db, renewal, data.salary_weekly, data.length_weeks,
                world.current_game_date, narrative_logger(db, world),
            )

    def _view():
        db.refresh(renewal)
        return renewals.serialize(db, renewal)

    return run_route_action(db, _action, view=_view, not_found_404=False, rollback_on_error=False)


@router.post("/renewals/{renewal_id}/accept-counter")
def api_accept_counter(renewal_id: str, current_user: TokenData = Depends(get_current_user),
                       db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    renewal = _renewal(db, renewal_id)
    require_world_write_access(db, current_user, renewal.world_id, renewal.federation_id)
    world = db.get(WorldDB, renewal.world_id)

    def _action():
        with llm_policy.world_scope(db, world):
            renewals.promoter_accept_counter(db, renewal, world.current_game_date, narrative_logger(db, world))

    def _view():
        db.refresh(renewal)
        return renewals.serialize(db, renewal)

    return run_route_action(db, _action, view=_view, not_found_404=False, rollback_on_error=False)


@router.post("/renewals/{renewal_id}/release")
def api_release(renewal_id: str, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The promoter lets the wrestler go when the deal ends."""
    renewal = _renewal(db, renewal_id)
    require_world_write_access(db, current_user, renewal.world_id, renewal.federation_id)
    world = db.get(WorldDB, renewal.world_id)

    def _action():
        with llm_policy.world_scope(db, world):
            renewals.promoter_release(db, renewal, world.current_game_date, narrative_logger(db, world))

    def _view():
        db.refresh(renewal)
        return renewals.serialize(db, renewal)

    return run_route_action(db, _action, view=_view, not_found_404=False, rollback_on_error=False)


@router.post("/renewals/{renewal_id}/accept")
def api_accept(renewal_id: str, current_user: TokenData = Depends(get_current_user),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    renewal = _renewal(db, renewal_id)
    _require_wrestler_player(db, current_user, renewal)
    world = db.get(WorldDB, renewal.world_id)

    def _action():
        with llm_policy.world_scope(db, world):
            renewals.wrestler_accept(db, renewal, world.current_game_date, narrative_logger(db, world))

    def _view():
        db.refresh(renewal)
        return renewals.serialize(db, renewal)

    return run_route_action(db, _action, view=_view, not_found_404=False, rollback_on_error=False)


@router.post("/renewals/{renewal_id}/counter")
def api_counter(renewal_id: str, data: RenewalCounter, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    renewal = _renewal(db, renewal_id)
    _require_wrestler_player(db, current_user, renewal)
    world = db.get(WorldDB, renewal.world_id)

    def _action():
        with llm_policy.world_scope(db, world):
            renewals.wrestler_counter(
                db, renewal, data.salary_weekly, world.current_game_date, narrative_logger(db, world),
            )

    def _view():
        db.refresh(renewal)
        return renewals.serialize(db, renewal)

    return run_route_action(db, _action, view=_view, not_found_404=False, rollback_on_error=False)


@router.post("/renewals/{renewal_id}/walk")
def api_walk(renewal_id: str, current_user: TokenData = Depends(get_current_user),
             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The wrestler turns down a new deal and leaves when the current one ends."""
    renewal = _renewal(db, renewal_id)
    _require_wrestler_player(db, current_user, renewal)
    world = db.get(WorldDB, renewal.world_id)

    def _action():
        with llm_policy.world_scope(db, world):
            renewals.wrestler_walk(db, renewal, world.current_game_date, narrative_logger(db, world))

    def _view():
        db.refresh(renewal)
        return renewals.serialize(db, renewal)

    return run_route_action(db, _action, view=_view, not_found_404=False, rollback_on_error=False)
