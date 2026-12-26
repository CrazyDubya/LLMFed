"""Wrestler career mode: a wrestler player's own career moves, and the promoter's pitch inbox."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.routes._common import rollback_value_error
from api_gateway.security import TokenData, get_current_user
from game_service import booker_talk_service as booker_talks
from game_service import career_service as career
from game_service import llm_policy
from game_service import play_match_service as play_match
from game_service import player_team_service as player_teams
from game_service import season_service
from game_service.live_show_service import narrative_logger
from models.game_models import GameWrestlerDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-career"])


class PitchRequest(BaseModel):
    gimmick_name: str = Field(min_length=1, max_length=100)
    archetype: str = Field(min_length=1, max_length=30)
    alignment: str = Field(min_length=1, max_length=10)
    pitch: str = Field(min_length=1, max_length=500)


class PitchDecision(BaseModel):
    approve: bool
    note: Optional[str] = Field(default=None, max_length=300)


class AgentRequest(BaseModel):
    agent: str = Field(min_length=1, max_length=10)


class GigRequest(BaseModel):
    gig: str = Field(min_length=1, max_length=20)


class PostRequest(BaseModel):
    text: str = Field(min_length=1, max_length=280)
    tone: str = Field(min_length=1, max_length=10)
    target_wrestler_id: Optional[str] = Field(default=None, max_length=64)


class BookerTalkRequest(BaseModel):
    ask: str = Field(min_length=1, max_length=20)
    words: Optional[str] = Field(default=None, max_length=booker_talks.MAX_CHARS)
    target_wrestler_id: Optional[str] = Field(default=None, max_length=64)
    championship_id: Optional[str] = Field(default=None, max_length=64)


class FarewellRequest(BaseModel):
    shows: int = Field(ge=career.FAREWELL_MIN, le=career.FAREWELL_MAX)


class MatchCallRequest(BaseModel):
    match_id: str = Field(min_length=1, max_length=64)
    call: str = Field(min_length=1, max_length=30)


class TeamAsk(BaseModel):
    partner_id: str = Field(min_length=1, max_length=64)


class TeamAnswer(BaseModel):
    yes: bool


def _own(db: Session, user: TokenData, world_id: str, wrestler_id: str) -> WorldDB:
    """Only the player who is this wrestler. Anyone else gets 404."""
    world = db.get(WorldDB, world_id)
    if world is None or not career.controls(db, world_id, user.user_id, wrestler_id):
        raise HTTPException(status_code=404, detail="Career not found")
    require_world_write_access(db, user, world_id)
    return world


def _done(db: Session, world: WorldDB, wrestler_id: str) -> Dict[str, Any]:
    db.commit()
    result = career.view(db, world, wrestler_id)
    db.rollback()
    return result


@router.get("/worlds/{world_id}/career/pitches")
def api_pitches(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    fed = season_service.promoter_federation(db, world_id, current_user.user_id)
    if not fed:
        raise HTTPException(status_code=404, detail="World not found")
    require_world_write_access(db, current_user, world_id, fed)
    return {"pitches": career.promoter_pitches(db, world_id, fed)}


@router.put("/worlds/{world_id}/career/pitches/{move_id}")
def api_decide_pitch(
    world_id: str,
    move_id: str,
    body: PitchDecision,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    fed = season_service.promoter_federation(db, world_id, current_user.user_id)
    world = db.get(WorldDB, world_id)
    if not fed or world is None:
        raise HTTPException(status_code=404, detail="World not found")
    require_world_write_access(db, current_user, world_id, fed)
    try:
        career.decide_pitch(db, world, fed, move_id, body.approve, body.note, narrative_logger(db, world))
    except ValueError as e:
        raise rollback_value_error(db, e)
    db.commit()
    return {"pitches": career.promoter_pitches(db, world_id, fed)}


@router.get("/worlds/{world_id}/career/{wrestler_id}")
def api_career(
    world_id: str,
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world = _own(db, current_user, world_id, wrestler_id)
    try:
        result = career.view(db, world, wrestler_id)
    except ValueError as e:
        raise rollback_value_error(db, e)
    db.rollback()
    return result


@router.post("/worlds/{world_id}/career/{wrestler_id}/pitch")
def api_pitch(
    world_id: str, wrestler_id: str, body: PitchRequest,
    current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world = _own(db, current_user, world_id, wrestler_id)
    try:
        career.pitch(db, world, wrestler_id, body.gimmick_name, body.archetype, body.alignment, body.pitch,
                     narrative_logger(db, world))
    except ValueError as e:
        raise rollback_value_error(db, e)
    return _done(db, world, wrestler_id)


@router.put("/worlds/{world_id}/career/{wrestler_id}/agent")
def api_agent(
    world_id: str, wrestler_id: str, body: AgentRequest,
    current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world = _own(db, current_user, world_id, wrestler_id)
    try:
        career.set_agent(db, world, wrestler_id, body.agent)
    except ValueError as e:
        raise rollback_value_error(db, e)
    return _done(db, world, wrestler_id)


@router.post("/worlds/{world_id}/career/{wrestler_id}/work-hurt")
def api_work_hurt(
    world_id: str, wrestler_id: str,
    current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world = _own(db, current_user, world_id, wrestler_id)
    try:
        career.work_hurt(db, world, wrestler_id)
    except ValueError as e:
        raise rollback_value_error(db, e)
    return _done(db, world, wrestler_id)


@router.delete("/worlds/{world_id}/career/{wrestler_id}/work-hurt")
def api_sit_out(
    world_id: str, wrestler_id: str,
    current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world = _own(db, current_user, world_id, wrestler_id)
    try:
        career.sit_out(db, world, wrestler_id)
    except ValueError as e:
        raise rollback_value_error(db, e)
    return _done(db, world, wrestler_id)


@router.post("/worlds/{world_id}/career/{wrestler_id}/gigs")
def api_gig(
    world_id: str, wrestler_id: str, body: GigRequest,
    current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world = _own(db, current_user, world_id, wrestler_id)
    try:
        career.side_gig(db, world, wrestler_id, body.gig)
    except ValueError as e:
        raise rollback_value_error(db, e)
    return _done(db, world, wrestler_id)


@router.post("/worlds/{world_id}/career/{wrestler_id}/posts")
def api_post(
    world_id: str, wrestler_id: str, body: PostRequest,
    current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world = _own(db, current_user, world_id, wrestler_id)
    try:
        career.post(db, world, wrestler_id, body.text, body.tone, body.target_wrestler_id)
    except ValueError as e:
        raise rollback_value_error(db, e)
    return _done(db, world, wrestler_id)


@router.post("/worlds/{world_id}/career/{wrestler_id}/farewell")
def api_farewell(
    world_id: str, wrestler_id: str, body: FarewellRequest,
    current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world = _own(db, current_user, world_id, wrestler_id)
    try:
        career.farewell(db, world, wrestler_id, body.shows, narrative_logger(db, world))
    except ValueError as e:
        raise rollback_value_error(db, e)
    return _done(db, world, wrestler_id)


@router.get("/worlds/{world_id}/career/{wrestler_id}/booker")
def api_booker_talks(
    world_id: str, wrestler_id: str,
    current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """What you can ask your booker, who you could name, and your recent talks with their answers."""
    world = _own(db, current_user, world_id, wrestler_id)
    return booker_talks.view(db, world, db.get(GameWrestlerDB, wrestler_id))


@router.post("/worlds/{world_id}/career/{wrestler_id}/booker")
def api_talk_to_booker(
    world_id: str, wrestler_id: str, body: BookerTalkRequest,
    current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Ask your booker for a match, a title shot, a feud or an alliance, in your own words."""
    world = _own(db, current_user, world_id, wrestler_id)
    wrestler = db.get(GameWrestlerDB, wrestler_id)
    try:
        with llm_policy.world_scope(db, world):
            row = booker_talks.talk(db, world, wrestler, body.ask, words=body.words,
                                    target_wrestler_id=body.target_wrestler_id,
                                    championship_id=body.championship_id, log_event=narrative_logger(db, world))
    except ValueError as e:
        raise rollback_value_error(db, e)
    db.commit()
    return {"talk": booker_talks.serialize(db, row), **booker_talks.view(db, world, wrestler)}


@router.get("/worlds/{world_id}/career/{wrestler_id}/match")
def api_play_match_view(
    world_id: str, wrestler_id: str,
    current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Your next booked match: the calls you've made and the next beat to call."""
    world = _own(db, current_user, world_id, wrestler_id)
    return play_match.view(db, world, wrestler_id)


@router.post("/worlds/{world_id}/career/{wrestler_id}/match")
def api_play_match_call(
    world_id: str, wrestler_id: str, body: MatchCallRequest,
    current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Make the next call in your next match. A call can't be taken back."""
    world = _own(db, current_user, world_id, wrestler_id)
    try:
        play_match.call(db, world, wrestler_id, body.match_id, body.call)
    except ValueError as e:
        raise rollback_value_error(db, e)
    db.commit()
    return play_match.view(db, world, wrestler_id)


def _team_done(db: Session, world: WorldDB, wrestler_id: str) -> Dict[str, Any]:
    db.commit()
    return player_teams.view(db, world, wrestler_id)


@router.get("/worlds/{world_id}/career/{wrestler_id}/team")
def api_player_team(world_id: str, wrestler_id: str, current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Your tag team, offers waiting for an answer and the players you could ask."""
    return player_teams.view(db, _own(db, current_user, world_id, wrestler_id), wrestler_id)


@router.post("/worlds/{world_id}/career/{wrestler_id}/team")
def api_ask_partner(world_id: str, wrestler_id: str, body: TeamAsk, current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Ask another player to team up with you."""
    world = _own(db, current_user, world_id, wrestler_id)
    try:
        player_teams.ask(db, world, wrestler_id, body.partner_id)
    except ValueError as e:
        raise rollback_value_error(db, e)
    return _team_done(db, world, wrestler_id)


@router.put("/worlds/{world_id}/career/{wrestler_id}/team/offers/{team_offer_id}")
def api_answer_partner(world_id: str, wrestler_id: str, team_offer_id: str, body: TeamAnswer,
                       current_user: TokenData = Depends(get_current_user),
                       db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Answer an offer to team up, or take your own back."""
    world = _own(db, current_user, world_id, wrestler_id)
    try:
        player_teams.answer(db, world, wrestler_id, team_offer_id, body.yes, narrative_logger(db, world))
    except ValueError as e:
        raise rollback_value_error(db, e)
    return _team_done(db, world, wrestler_id)


@router.post("/worlds/{world_id}/career/{wrestler_id}/team/train")
def api_train_team(world_id: str, wrestler_id: str, current_user: TokenData = Depends(get_current_user),
                   db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """A training session with your partner. Once a week for each of you."""
    world = _own(db, current_user, world_id, wrestler_id)
    try:
        player_teams.train(db, world, wrestler_id)
    except ValueError as e:
        raise rollback_value_error(db, e)
    return _team_done(db, world, wrestler_id)


@router.delete("/worlds/{world_id}/career/{wrestler_id}/team")
def api_leave_team(world_id: str, wrestler_id: str, current_user: TokenData = Depends(get_current_user),
                   db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Walk away from your team."""
    world = _own(db, current_user, world_id, wrestler_id)
    try:
        player_teams.leave(db, world, wrestler_id, narrative_logger(db, world))
    except ValueError as e:
        raise rollback_value_error(db, e)
    return _team_done(db, world, wrestler_id)
