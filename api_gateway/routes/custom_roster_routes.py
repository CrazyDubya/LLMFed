import inspect
from sqlalchemy.ext.asyncio import AsyncSession
"""Create and edit wrestlers and titles, and export or import a roster as JSON. Owner only."""

from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import custom_roster_service as roster
from models.game_models import ChampionshipDB, GameFederationDB, GameNarrativeLogDB, GameWrestlerDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-custom-roster"])


class NewWrestler(BaseModel):
    name: str = Field(min_length=1, max_length=roster.TEXT_LIMITS["name"])
    gender: str = Field(default="male", max_length=12)
    alignment: str = Field(default="face", max_length=10)
    weight_class: str = Field(default="heavyweight", max_length=20)
    age: int = Field(default=24, ge=18, le=50)
    hometown: Optional[str] = Field(default=None, max_length=roster.TEXT_LIMITS["hometown"])
    gimmick: Optional[str] = Field(default=None, max_length=roster.TEXT_LIMITS["gimmick"])
    catchphrase: Optional[str] = Field(default=None, max_length=roster.TEXT_LIMITS["catchphrase"])
    entrance_music: Optional[str] = Field(default=None, max_length=roster.TEXT_LIMITS["entrance_music"])
    finisher_name: Optional[str] = Field(default=None, max_length=roster.TEXT_LIMITS["finisher_name"])
    finisher_type: str = Field(default="power", max_length=12)
    stats: Dict[str, int] = Field(default_factory=dict)


class WrestlerEdit(BaseModel):
    name: Optional[str] = Field(default=None, max_length=roster.TEXT_LIMITS["name"])
    hometown: Optional[str] = Field(default=None, max_length=roster.TEXT_LIMITS["hometown"])
    gimmick: Optional[str] = Field(default=None, max_length=roster.TEXT_LIMITS["gimmick"])
    catchphrase: Optional[str] = Field(default=None, max_length=roster.TEXT_LIMITS["catchphrase"])
    entrance_music: Optional[str] = Field(default=None, max_length=roster.TEXT_LIMITS["entrance_music"])
    finisher_name: Optional[str] = Field(default=None, max_length=roster.TEXT_LIMITS["finisher_name"])
    finisher_type: Optional[str] = Field(default=None, max_length=12)


class NewTitle(BaseModel):
    name: str = Field(min_length=1, max_length=roster.TEXT_LIMITS["name"])
    division: str = Field(default="open", max_length=10)
    weight_class: Optional[str] = Field(default=None, max_length=20)
    is_tag_team: bool = False


class TitleEdit(BaseModel):
    name: Optional[str] = Field(default=None, max_length=roster.TEXT_LIMITS["name"])
    division: Optional[str] = Field(default=None, max_length=10)
    weight_class: Optional[str] = Field(default=None, max_length=20)


class RosterFile(BaseModel):
    format: str = Field(max_length=40)
    version: int
    promotion: Optional[str] = Field(default=None, max_length=120)
    exported_on: Optional[str] = Field(default=None, max_length=40)
    wrestlers: List[Dict[str, Any]] = Field(default_factory=list, max_length=roster.IMPORT_MAX_WRESTLERS)
    titles: List[Dict[str, Any]] = Field(default_factory=list, max_length=roster.IMPORT_MAX_TITLES)


async def _fed(db: AsyncSession, user: TokenData, federation_id: str) -> tuple[WorldDB, GameFederationDB]:
    fed = await db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    await require_world_write_access(db, user, fed.world_id, fed.id)
    return await db.get(WorldDB, fed.world_id), fed


def _logger(db: AsyncSession, world: WorldDB) -> Callable:
    def log_event(event_type: str, description: str, involved: list = None, importance: int = 5):
        db.add(GameNarrativeLogDB(
            world_id=world.id, game_date=world.current_game_date, tick=world.current_tick,
            event_type=event_type, description=description, involved_entities=involved or [],
            importance=importance,
        ))
    return log_event


async def _run(db: AsyncSession, fn: Callable[[], Any]) -> Any:
    try:
        result = fn()
        if inspect.isawaitable(result):
            result = await result
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    await db.commit()
    return result


def _set(model: BaseModel) -> Dict[str, Any]:
    return model.model_dump(exclude_unset=True)


@router.get("/federations/{federation_id}/workshop")
async def api_workshop(federation_id: str, current_user: TokenData = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """The create rules, your roster's editable details and your titles."""
    world, fed = await _fed(db, current_user, federation_id)
    return await roster.workshop(db, world, fed)


@router.post("/federations/{federation_id}/wrestlers")
async def api_create_wrestler(federation_id: str, data: NewWrestler, current_user: TokenData = Depends(get_current_user),
                        db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Create a wrestler within the stat budget; they join your roster on a one-year starter deal."""
    world, fed = await _fed(db, current_user, federation_id)
    w = await _run(db, lambda: roster.create_wrestler(db, world, fed, data.model_dump()))
    _logger(db, world)("wrestler_created", f"{fed.name} signed newcomer {w.name}", [fed.id, w.id], 4)
    await db.commit()
    return {"wrestler": await roster.serialize_wrestler(db, w), **await roster.workshop(db, world, fed)}


@router.patch("/federations/{federation_id}/wrestlers/{wrestler_id}")
async def api_edit_wrestler(federation_id: str, wrestler_id: str, data: WrestlerEdit,
                      current_user: TokenData = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Change a wrestler's name, gimmick, catchphrase, hometown, music or finisher."""
    world, fed = await _fed(db, current_user, federation_id)
    wrestler = await db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None:
        raise HTTPException(status_code=409, detail="You can only edit wrestlers on your own roster")
    w = await _run(db, lambda: roster.edit_wrestler(db, world, fed, wrestler, _set(data)))
    return {"wrestler": await roster.serialize_wrestler(db, w)}


@router.post("/federations/{federation_id}/championships")
async def api_create_title(federation_id: str, data: NewTitle, current_user: TokenData = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Create a title. It starts vacant with low prestige."""
    world, fed = await _fed(db, current_user, federation_id)
    t = await _run(db, lambda: roster.create_title(db, world, fed, data.model_dump()))
    return {"title": await roster.serialize_title(db, t)}


@router.patch("/federations/{federation_id}/championships/{championship_id}")
async def api_edit_title(federation_id: str, championship_id: str, data: TitleEdit,
                   current_user: TokenData = Depends(get_current_user),
                   db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Rename a title or change its division or weight class."""
    world, fed = await _fed(db, current_user, federation_id)
    title = await db.get(ChampionshipDB, championship_id)
    t = await _run(db, lambda: roster.edit_title(db, world, fed, title, _set(data)))
    return {"title": await roster.serialize_title(db, t)}


@router.post("/federations/{federation_id}/championships/{championship_id}/retire")
async def api_retire_title(federation_id: str, championship_id: str, current_user: TokenData = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Retire a title. Refused while it is on an upcoming card."""
    world, fed = await _fed(db, current_user, federation_id)
    title = await db.get(ChampionshipDB, championship_id)
    await _run(db, lambda: roster.retire_title(db, world, fed, title, _logger(db, world)))
    return await roster.workshop(db, world, fed)


@router.get("/federations/{federation_id}/roster/export")
async def api_export_roster(federation_id: str, current_user: TokenData = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Your roster and titles as a JSON file another world can import."""
    world, fed = await _fed(db, current_user, federation_id)
    return await roster.export(db, world, fed)


@router.post("/federations/{federation_id}/roster/import")
async def api_import_roster(federation_id: str, data: RosterFile, current_user: TokenData = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Add a roster file's wrestlers and titles. Names already in this world are skipped."""
    world, fed = await _fed(db, current_user, federation_id)
    report = await _run(db, lambda: roster.import_roster(db, world, fed, data.model_dump()))
    if report["added"] or report["titles_added"]:
        _logger(db, world)("roster_imported", f"{fed.name} brought in {len(report['added'])} wrestlers",
                           [fed.id], 4)
        await db.commit()
    return {"report": report, **await roster.workshop(db, world, fed)}
