"""Exports: roster, results and shows as CSV for the promotion's own reader; a show's results sheet as text."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_federation_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import export_service
from models.game_models import GameFederationDB, ShowDB

router = APIRouter(prefix="/game", tags=["game-exports"])


def _fed(db: Session, user: TokenData, federation_id: str) -> GameFederationDB:
    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    require_federation_read_access(db, user, fed.world_id, fed.id)
    return fed


def _csv(fed: GameFederationDB, kind: str, columns, rows) -> Response:
    return Response(
        content=export_service.to_csv(columns, rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{export_service.filename(fed, kind)}"'},
    )


@router.get("/federations/{federation_id}/export/roster.csv")
def api_export_roster_csv(federation_id: str, current_user: TokenData = Depends(get_current_user),
                          db: Session = Depends(get_db_sync)) -> Response:
    """Signed wrestlers with salary, contract end and titles held."""
    fed = _fed(db, current_user, federation_id)
    return _csv(fed, "roster", export_service.ROSTER_COLUMNS, export_service.roster_rows(db, fed))


@router.get("/federations/{federation_id}/export/results.csv")
def api_export_results_csv(federation_id: str,
                           since: Optional[str] = Query(default=None), until: Optional[str] = Query(default=None),
                           current_user: TokenData = Depends(get_current_user),
                           db: Session = Depends(get_db_sync)) -> Response:
    """Every played match, oldest first, optionally between two dates."""
    fed = _fed(db, current_user, federation_id)
    try:
        rows = export_service.results_rows(db, fed, since, until)
    except export_service.ExportError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return _csv(fed, "results", export_service.RESULTS_COLUMNS, rows)


@router.get("/federations/{federation_id}/export/shows.csv")
def api_export_shows_csv(federation_id: str,
                         since: Optional[str] = Query(default=None), until: Optional[str] = Query(default=None),
                         current_user: TokenData = Depends(get_current_user),
                         db: Session = Depends(get_db_sync)) -> Response:
    """Every played show with crowd, ratings and money."""
    fed = _fed(db, current_user, federation_id)
    try:
        rows = export_service.shows_rows(db, fed, since, until)
    except export_service.ExportError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return _csv(fed, "shows", export_service.SHOWS_COLUMNS, rows)


@router.get("/shows/{show_id}/results-sheet", response_class=PlainTextResponse)
def api_results_sheet(show_id: str, current_user: TokenData = Depends(get_current_user),
                      db: Session = Depends(get_db_sync)) -> PlainTextResponse:
    """A show written out as text: results once played, the card before. Same reach as the show page."""
    show = db.get(ShowDB, show_id)
    if show is None:
        raise HTTPException(status_code=404, detail="Show not found")
    return PlainTextResponse(export_service.results_sheet(db, show))
