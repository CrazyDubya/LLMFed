"""Exports: roster, results and shows as CSV for the promotion's own reader; a show's results sheet as text."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from agent_service.database import get_db
from api_gateway.dependencies import require_federation_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import export_service
from models.game_models import GameFederationDB, ShowDB

router = APIRouter(prefix="/game", tags=["game-exports"])


async def _fed(db: AsyncSession, user: TokenData, federation_id: str) -> GameFederationDB:
    fed = await db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    await require_federation_read_access(db, user, fed.world_id, fed.id)
    return fed


def _csv(fed: GameFederationDB, kind: str, columns, rows) -> Response:
    return Response(
        content=export_service.to_csv(columns, rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{export_service.filename(fed, kind)}"'},
    )


@router.get("/federations/{federation_id}/export/roster.csv")
async def api_export_roster_csv(
    federation_id: str, current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Signed wrestlers with salary, contract end and titles held."""
    fed = await _fed(db, current_user, federation_id)
    return _csv(fed, "roster", export_service.ROSTER_COLUMNS, await export_service.roster_rows(db, fed))


@router.get("/federations/{federation_id}/export/results.csv")
async def api_export_results_csv(
    federation_id: str,
    since: Optional[str] = Query(default=None), until: Optional[str] = Query(default=None),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Every played match, oldest first, optionally between two dates."""
    fed = await _fed(db, current_user, federation_id)
    try:
        rows = await export_service.results_rows(db, fed, since, until)
    except export_service.ExportError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return _csv(fed, "results", export_service.RESULTS_COLUMNS, rows)


@router.get("/federations/{federation_id}/export/shows.csv")
async def api_export_shows_csv(
    federation_id: str,
    since: Optional[str] = Query(default=None), until: Optional[str] = Query(default=None),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Every played show with crowd, ratings and money."""
    fed = await _fed(db, current_user, federation_id)
    try:
        rows = await export_service.shows_rows(db, fed, since, until)
    except export_service.ExportError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return _csv(fed, "shows", export_service.SHOWS_COLUMNS, rows)


@router.get("/shows/{show_id}/results-sheet", response_class=PlainTextResponse)
async def api_results_sheet(
    show_id: str, current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PlainTextResponse:
    """A show written out as text: results once played, the card before. Same reach as the show page."""
    show = await db.get(ShowDB, show_id)
    if show is None:
        raise HTTPException(status_code=404, detail="Show not found")
    return PlainTextResponse(await export_service.results_sheet(db, show))
