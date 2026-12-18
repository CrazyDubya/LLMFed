"""The business office: ticket prices, production, TV talks and sponsors. The promoter's own screen."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_owned_federation_with_world_dep
from api_gateway.routes._common import run_route_action
from game_service import business_office, llm_policy
from models.game_models import GameFederationDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-business"])


class BusinessLevers(BaseModel):
    ticket_level: Optional[str] = Field(default=None, pattern=r"^(cheap|standard|premium)$")
    production_level: Optional[str] = Field(default=None, pattern=r"^(lean|standard|lavish)$")


class TvMove(BaseModel):
    move: str = Field(pattern=r"^(open|counter|accept|walk)$")
    ask: Optional[float] = Field(default=None, gt=0, le=10_000_000)


class SponsorMove(BaseModel):
    sponsor_id: str = Field(min_length=1, max_length=64)
    action: str = Field(pattern=r"^(accept|decline|end)$")


@router.get("/federations/{federation_id}/business")
def api_business(
    world_fed: tuple[WorldDB, GameFederationDB] = Depends(require_owned_federation_with_world_dep),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """The business office: levers, TV deal and talks, sponsors, last week's books. Its promoter only."""
    world, fed = world_fed
    view = business_office.serialize(db, world, fed)
    db.commit()
    return view


@router.put("/federations/{federation_id}/business/levers")
def api_set_levers(
    data: BusinessLevers,
    world_fed: tuple[WorldDB, GameFederationDB] = Depends(require_owned_federation_with_world_dep),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world, fed = world_fed
    return run_route_action(
        db,
        lambda: business_office.set_levers(db, fed, data.ticket_level, data.production_level),
        view=lambda: business_office.serialize(db, world, fed),
        not_found_404=False,
    )


@router.post("/federations/{federation_id}/business/tv")
def api_tv(
    data: TvMove,
    world_fed: tuple[WorldDB, GameFederationDB] = Depends(require_owned_federation_with_world_dep),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Open talks with a network, counter its offer, accept it, or walk away."""
    world, fed = world_fed

    def move():
        if data.move == "open":
            with llm_policy.world_scope(db, world):
                return business_office.open_talks(db, world, fed)
        if data.move == "counter":
            if data.ask is None:
                raise ValueError("Say what you're asking for.")
            return business_office.counter(db, world, fed, data.ask)
        if data.move == "accept":
            return business_office.accept(db, world, fed)
        return business_office.walk(db, world, fed)

    return run_route_action(
        db,
        move,
        view=lambda: business_office.serialize(db, world, fed),
        not_found_404=False,
    )


@router.post("/federations/{federation_id}/business/sponsors")
def api_sponsor(
    data: SponsorMove,
    world_fed: tuple[WorldDB, GameFederationDB] = Depends(require_owned_federation_with_world_dep),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Accept or decline a sponsor's offer, or end a signed deal."""
    world, fed = world_fed
    return run_route_action(
        db,
        lambda: business_office.answer_sponsor(db, world, fed, data.sponsor_id, data.action),
        view=lambda: business_office.serialize(db, world, fed),
        not_found_404=False,
    )
