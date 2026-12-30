"""Wrestler routes: wrestler details, wrestler stats, wrestler stable/manager info."""

import logging
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_read_access
from api_gateway.security import get_current_user, TokenData
from models.defaults import unless_none
from models.game_schemas import (
    WrestlerResponse, WrestlerStatsResponse, WrestlerDetailResponse,
    CareerHubFederation, CareerHubContract, CareerHubChampionship,
    CareerHubRival, CareerHubStoryline, CareerHubShow, CareerHubPromoEvent,
    CareerHubResponse,
)
from models.game_models import (
    ContractDB, ChampionshipDB, StorylineDB, StorylineParticipantDB, LIVE_STORYLINE_STATUSES,
    GameWrestlerDB, GimmickHistoryDB, WrestlerBackstoryDB, PlayerDB, WrestlerGoalDB, WorldDB, GameFederationDB,
    ShowDB, ShowSegmentDB, MatchDB, MatchParticipantDB, GameNarrativeLogDB,
)
from game_service.world_service import (
    get_world_wrestlers, get_wrestler_with_stats,
)
from game_service import intent_service, manager_service, memory_prompt, memory_service, stable_service
from game_service.ticker_query_helpers import get_active_gimmick
from models.memory_models import MEMORY_TIER_MONTH, MEMORY_TIER_YEAR

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game", tags=["game-wrestler"])

ALLOWED_VOCABULARIES = ("simple", "elaborate", "street", "academic", "minimal")
ALLOWED_CADENCES = (
    "rapid_fire", "slow_burn", "staccato", "conversational",
    "emotional", "precise", "hypnotic", "measured", "rallying",
)
ALLOWED_PROMO_TEMPOS = (
    "aggressive", "methodical", "erratic", "cool",
    "menacing", "building", "controlled", "sparse", "dignified",
)
ALLOWED_SPEECH_PATTERNS = (
    "third_person", "yelling", "whispering", "monotone",
    "growling", "short_sentences", "passionate", "rising_intensity",
    "condescending", "technical_references", "whisper", "one_liners",
    "preaching", "self_deprecating", "pop_culture", "profane",
    "honest", "respectful", "tradition_invoking", "inclusive",
    "motivational", "excited", "cavalier",
)
MAX_CATCHPHRASES = 5
MAX_CATCHPHRASE_CHARS = 80
MAX_SPEECH_PATTERNS = 5
MAX_MOTIVATION_CHARS = 50
MAX_PRE_CAREER_CHARS = 100
MAX_ORIGIN_STORY_CHARS = 500
MAX_FAMILY_SITUATION_CHARS = 50


class WrestlerGoalResponse(BaseModel):
    id: int
    goal_type: str
    progress: int

    model_config = ConfigDict(from_attributes=True)


class VoiceStyleUpdate(BaseModel):
    vocabulary: Optional[str] = None
    cadence: Optional[str] = None
    promo_tempo: Optional[str] = None
    speech_patterns: Optional[List[str]] = None
    catchphrases: Optional[List[str]] = None

    @field_validator("vocabulary")
    @classmethod
    def _validate_vocabulary(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        if v not in ALLOWED_VOCABULARIES:
            raise ValueError(f"vocabulary must be one of {', '.join(ALLOWED_VOCABULARIES)}")
        return v

    @field_validator("cadence")
    @classmethod
    def _validate_cadence(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        if v not in ALLOWED_CADENCES:
            raise ValueError(f"cadence must be one of {', '.join(ALLOWED_CADENCES)}")
        return v

    @field_validator("promo_tempo")
    @classmethod
    def _validate_promo_tempo(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        if v not in ALLOWED_PROMO_TEMPOS:
            raise ValueError(f"promo_tempo must be one of {', '.join(ALLOWED_PROMO_TEMPOS)}")
        return v

    @field_validator("speech_patterns")
    @classmethod
    def _validate_speech_patterns(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return None
        if len(v) > MAX_SPEECH_PATTERNS:
            raise ValueError(f"At most {MAX_SPEECH_PATTERNS} speech patterns are allowed")
        deduped: List[str] = []
        for item in v:
            if item not in ALLOWED_SPEECH_PATTERNS:
                raise ValueError(f"Invalid speech pattern: {item}")
            if item not in deduped:
                deduped.append(item)
        return deduped

    @field_validator("catchphrases")
    @classmethod
    def _validate_catchphrases(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return None
        cleaned: List[str] = []
        for raw in v:
            text = " ".join((raw or "").split())
            if not text:
                continue
            if len(text) > MAX_CATCHPHRASE_CHARS:
                raise ValueError(f"Each catchphrase must be at most {MAX_CATCHPHRASE_CHARS} characters")
            if text not in cleaned:
                cleaned.append(text)
        if len(cleaned) > MAX_CATCHPHRASES:
            raise ValueError(f"At most {MAX_CATCHPHRASES} catchphrases are allowed")
        return cleaned


class BackstoryUpdate(BaseModel):
    wrestling_motivation: Optional[str] = Field(default=None, max_length=MAX_MOTIVATION_CHARS)
    pre_wrestling_career: Optional[str] = Field(default=None, max_length=MAX_PRE_CAREER_CHARS)
    origin_story: Optional[str] = Field(default=None, max_length=MAX_ORIGIN_STORY_CHARS)
    family_situation: Optional[str] = Field(default=None, max_length=MAX_FAMILY_SITUATION_CHARS)

    @field_validator("wrestling_motivation", "pre_wrestling_career", "origin_story", "family_situation")
    @classmethod
    def _clean_text(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = " ".join(v.split())
        return cleaned or None


class WrestlerPersonaUpdate(BaseModel):
    voice_style: Optional[VoiceStyleUpdate] = None
    backstory: Optional[BackstoryUpdate] = None


class MemorySummaryUpdate(BaseModel):
    summary: str = Field(..., min_length=1, max_length=memory_service.MAX_SUMMARY_CHARS)

    @field_validator("summary")
    @classmethod
    def _clean_summary(cls, v: str) -> str:
        cleaned = " ".join((v or "").split())
        if not cleaned:
            raise ValueError("Memory summary cannot be empty")
        return cleaned


def _require_wrestler_creative_access(
    db: Session,
    current_user: TokenData,
    wrestler_id: str,
    forbidden_detail: str = "You can only edit your own wrestler or wrestlers in your federation",
) -> GameWrestlerDB:
    wrestler = db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    if current_user.role == "admin":
        return wrestler
    player = db.query(PlayerDB).filter(
        PlayerDB.user_id == current_user.user_id,
        PlayerDB.world_id == wrestler.world_id,
        PlayerDB.is_active.is_(True),
    ).first()
    allowed = player is not None and player.wrestler_id == wrestler_id
    if not allowed and player is not None and player.federation_id:
        allowed = intent_service.active_federation_id(db, wrestler.world_id, wrestler_id) == player.federation_id
    if not allowed:
        raise HTTPException(status_code=403, detail=forbidden_detail)
    return wrestler


def _serialize_persona(
    wrestler: GameWrestlerDB,
    gimmick: Optional[GimmickHistoryDB],
    backstory: Optional[WrestlerBackstoryDB],
) -> Dict[str, Any]:
    vs = dict(gimmick.voice_style or {}) if gimmick else {}
    return {
        "wrestler_id": wrestler.id,
        "name": wrestler.name,
        "voice_style": {
            "vocabulary": vs.get("vocabulary") or "",
            "cadence": vs.get("cadence") or "",
            "promo_tempo": vs.get("promo_tempo") or "",
            "speech_patterns": list(vs.get("speech_patterns") or []),
            "catchphrases": list(vs.get("catchphrases") or []),
        },
        "backstory": {
            "wrestling_motivation": (backstory.wrestling_motivation or "") if backstory else "",
            "pre_wrestling_career": (backstory.pre_wrestling_career or "") if backstory else "",
            "origin_story": (backstory.origin_story or "") if backstory else "",
            "family_situation": (backstory.family_situation or "") if backstory else "",
        },
        "options": {
            "vocabularies": list(ALLOWED_VOCABULARIES),
            "cadences": list(ALLOWED_CADENCES),
            "promo_tempos": list(ALLOWED_PROMO_TEMPOS),
            "speech_patterns": list(ALLOWED_SPEECH_PATTERNS),
        },
    }


# ---------------------------------------------------------------------------
# Wrestler endpoints
# ---------------------------------------------------------------------------

@router.get("/worlds/{world_id}/wrestlers", response_model=List[WrestlerResponse])
def api_list_wrestlers(
    world_id: str,
    limit: int = 100,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List wrestlers in a world."""
    require_world_read_access(db, current_user, world_id, allow_spectator=True)
    wrestlers = get_world_wrestlers(db, world_id, limit=limit)
    return [WrestlerResponse.model_validate(w) for w in wrestlers]


@router.get("/wrestlers/{wrestler_id}", response_model=WrestlerDetailResponse)
def api_get_wrestler(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get wrestler details with stats."""
    try:
        wrestler, stats = get_wrestler_with_stats(db, wrestler_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_read_access(db, current_user, wrestler.world_id, allow_spectator=True)
    # Get current federation
    contract = db.query(ContractDB).filter(
        ContractDB.wrestler_id == wrestler_id,
        ContractDB.status == "active",
    ).first()

    # Get championships
    champs = db.query(ChampionshipDB).filter(
        (ChampionshipDB.current_holder_id == wrestler_id) | (ChampionshipDB.current_holder2_id == wrestler_id),
    ).all()

    # Get active storylines
    storyline_parts = db.query(StorylineParticipantDB).join(StorylineParticipantDB.storyline).filter(
        StorylineParticipantDB.wrestler_id == wrestler_id,
        StorylineParticipantDB.left_date == None,
        StorylineDB.status.in_(LIVE_STORYLINE_STATUSES),
    ).all()

    # Compute win/loss record
    from core_engine.match_aftermath import compute_win_loss
    win_loss = compute_win_loss(db, wrestler_id)

    return WrestlerDetailResponse(
        wrestler=WrestlerResponse.model_validate(wrestler),
        stats=WrestlerStatsResponse.model_validate(stats) if stats else None,
        current_federation=contract.federation_id if contract else None,
        current_championships=[c.name for c in champs],
        active_storylines=[sp.storyline_id for sp in storyline_parts],
        win_loss=win_loss,
    )


@router.get("/wrestlers/{wrestler_id}/goals", response_model=list[WrestlerGoalResponse])
def api_get_wrestler_goals(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get the saved progress of the signed-in player's active career goals."""
    player = db.query(PlayerDB).join(PlayerDB.wrestler).filter(
        GameWrestlerDB.id == wrestler_id,
        GameWrestlerDB.world_id == PlayerDB.world_id,
        PlayerDB.user_id == current_user.user_id,
        PlayerDB.player_type == "wrestler",
        PlayerDB.is_active,
    ).first()
    if player is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")

    return db.query(WrestlerGoalDB).filter(
        WrestlerGoalDB.wrestler_id == wrestler_id,
        WrestlerGoalDB.status == "active",
    ).order_by(WrestlerGoalDB.id).all()


@router.get("/worlds/{world_id}/wrestlers/{wrestler_id}/hub", response_model=CareerHubResponse)
def api_get_wrestler_hub(
    world_id: str,
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Unified Career Hub dossier, schedule, and promo feed for the owning wrestler player."""
    player = db.query(PlayerDB).join(PlayerDB.wrestler).filter(
        GameWrestlerDB.id == wrestler_id,
        GameWrestlerDB.world_id == world_id,
        PlayerDB.world_id == world_id,
        PlayerDB.user_id == current_user.user_id,
        PlayerDB.player_type == "wrestler",
        PlayerDB.is_active,
    ).first()
    if player is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")

    world = db.get(WorldDB, world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")

    # Active contract and federation
    contract = db.query(ContractDB).filter(
        ContractDB.world_id == world_id,
        ContractDB.wrestler_id == wrestler_id,
        ContractDB.status == "active",
    ).first()
    federation_dto = None
    contract_dto = None
    if contract is not None:
        fed = db.get(GameFederationDB, contract.federation_id)
        if fed is not None:
            federation_dto = CareerHubFederation(
                id=fed.id,
                name=fed.name,
                short_name=fed.short_name,
                prestige=unless_none(fed.prestige, 50),
            )
        contract_dto = CareerHubContract(
            id=contract.id,
            status=contract.status,
            salary_weekly=contract.salary_weekly or 0.0,
            start_date=contract.start_date,
            end_date=contract.end_date,
            is_exclusive=bool(contract.is_exclusive),
        )

    # Held championships
    champs = db.query(ChampionshipDB).filter(
        ChampionshipDB.world_id == world_id,
        (ChampionshipDB.current_holder_id == wrestler_id) | (ChampionshipDB.current_holder2_id == wrestler_id),
    ).order_by(ChampionshipDB.prestige.desc(), ChampionshipDB.name.asc()).all()
    championship_dtos = [
        CareerHubChampionship(
            id=c.id,
            name=c.name,
            prestige=unless_none(c.prestige, 50),
            defenses=c.defenses or 0,
        )
        for c in champs
    ]

    # Win-loss record
    from core_engine.match_aftermath import compute_win_loss
    win_loss = compute_win_loss(db, wrestler_id)

    # Active storylines with rival names and heat
    storylines = db.query(StorylineDB).join(
        StorylineParticipantDB, StorylineParticipantDB.storyline_id == StorylineDB.id,
    ).filter(
        StorylineDB.world_id == world_id,
        StorylineParticipantDB.wrestler_id == wrestler_id,
        StorylineParticipantDB.left_date.is_(None),
        StorylineDB.status.in_(LIVE_STORYLINE_STATUSES),
    ).order_by(StorylineDB.heat.desc(), StorylineDB.id.asc()).all()

    storyline_ids = [s.id for s in storylines]
    rivals_by_storyline: dict[str, list[CareerHubRival]] = {sid: [] for sid in storyline_ids}
    if storyline_ids:
        other_rows = db.query(
            StorylineParticipantDB.storyline_id,
            GameWrestlerDB.id,
            GameWrestlerDB.name,
        ).join(
            GameWrestlerDB, GameWrestlerDB.id == StorylineParticipantDB.wrestler_id,
        ).filter(
            StorylineParticipantDB.storyline_id.in_(storyline_ids),
            StorylineParticipantDB.left_date.is_(None),
            StorylineParticipantDB.wrestler_id != wrestler_id,
        ).order_by(GameWrestlerDB.name.asc()).all()
        for sid, wid, wname in other_rows:
            rivals_by_storyline[sid].append(CareerHubRival(id=wid, name=wname))

    storyline_dtos = [
        CareerHubStoryline(
            id=s.id,
            name=s.name,
            storyline_type=s.storyline_type or "feud",
            status=s.status or "active",
            heat=s.heat or 0,
            rivals=rivals_by_storyline.get(s.id, []),
        )
        for s in storylines
    ]

    # Next 5 upcoming federation shows with booking flags
    upcoming_show_dtos: list[CareerHubShow] = []
    if contract is not None:
        shows = db.query(ShowDB).filter(
            ShowDB.world_id == world_id,
            ShowDB.federation_id == contract.federation_id,
            ~ShowDB.is_completed,
            ~ShowDB.is_canceled,
            ShowDB.game_date >= world.current_game_date,
        ).order_by(ShowDB.game_date.asc(), ShowDB.id.asc()).limit(5).all()

        show_ids = [sh.id for sh in shows]
        booked_match_by_show: dict[str, str] = {}
        opponents_by_match: dict[str, list[str]] = {}
        if show_ids:
            booked_rows = db.query(
                ShowSegmentDB.show_id,
                MatchDB.id,
            ).join(
                MatchDB, MatchDB.id == ShowSegmentDB.match_id,
            ).join(
                MatchParticipantDB, MatchParticipantDB.match_id == MatchDB.id,
            ).filter(
                ShowSegmentDB.show_id.in_(show_ids),
                MatchParticipantDB.wrestler_id == wrestler_id,
                MatchParticipantDB.role == "competitor",
                ~MatchDB.is_completed,
            ).order_by(ShowSegmentDB.position.asc()).all()
            for show_id, match_id in booked_rows:
                booked_match_by_show.setdefault(show_id, match_id)

            booked_match_ids = list(set(booked_match_by_show.values()))
            if booked_match_ids:
                opp_rows = db.query(
                    MatchParticipantDB.match_id,
                    GameWrestlerDB.name,
                ).join(
                    GameWrestlerDB, GameWrestlerDB.id == MatchParticipantDB.wrestler_id,
                ).filter(
                    MatchParticipantDB.match_id.in_(booked_match_ids),
                    MatchParticipantDB.role == "competitor",
                    MatchParticipantDB.wrestler_id != wrestler_id,
                ).order_by(GameWrestlerDB.name.asc()).all()
                for mid, opp_name in opp_rows:
                    opponents_by_match.setdefault(mid, []).append(opp_name)

        for sh in shows:
            mid = booked_match_by_show.get(sh.id)
            upcoming_show_dtos.append(CareerHubShow(
                id=sh.id,
                name=sh.name,
                show_type=sh.show_type or "weekly",
                game_date=sh.game_date,
                venue=sh.venue,
                is_booked=mid is not None,
                match_id=mid,
                opponents=opponents_by_match.get(mid, []) if mid else [],
            ))

    # Recent promo narrative events involving this wrestler
    promo_logs = db.query(GameNarrativeLogDB).filter(
        GameNarrativeLogDB.world_id == world_id,
        GameNarrativeLogDB.event_type == "promo",
    ).order_by(GameNarrativeLogDB.id.desc()).limit(100).all()
    recent_promo_dtos: list[CareerHubPromoEvent] = []
    for log in promo_logs:
        entities = log.involved_entities or []
        if wrestler_id in entities:
            recent_promo_dtos.append(CareerHubPromoEvent(
                id=log.id,
                game_date=log.game_date,
                description=log.description,
            ))
            if len(recent_promo_dtos) >= 5:
                break

    return CareerHubResponse(
        wrestler_id=wrestler_id,
        federation=federation_dto,
        contract=contract_dto,
        championships=championship_dtos,
        win_loss=win_loss,
        active_storylines=storyline_dtos,
        upcoming_shows=upcoming_show_dtos,
        recent_promos=recent_promo_dtos,
    )


@router.get("/wrestlers/{wrestler_id}/career")
def api_get_wrestler_career(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Career so far: all-time record, each remembered year and the last 12 months.

    For that wrestler's player, their promoter, or an admin: these are the
    wrestler's own memories.
    """
    wrestler = _require_wrestler_creative_access(
        db, current_user, wrestler_id,
        forbidden_detail="You can only see your own wrestler's career",
    )

    years = memory_service.memories_for(db, wrestler_id, tier=MEMORY_TIER_YEAR)
    months = memory_service.memories_for(db, wrestler_id, tier=MEMORY_TIER_MONTH, limit=12)
    return {
        "wrestler_id": wrestler_id,
        "name": wrestler.name,
        "record": memory_prompt.career_record(db, wrestler_id),
        "years": [memory_service.serialize(m) for m in years],
        "months": [memory_service.serialize(m) for m in months],
    }


@router.patch("/wrestlers/{wrestler_id}/career/memories/{memory_id}")
def api_update_wrestler_memory(
    wrestler_id: str,
    memory_id: str,
    data: MemorySummaryUpdate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Edit one of a wrestler's monthly or yearly career memories and mark it player-edited."""
    _require_wrestler_creative_access(db, current_user, wrestler_id)
    try:
        row = memory_service.update_memory_summary(db, wrestler_id, memory_id, data.summary)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    db.commit()
    return memory_service.serialize(row)


@router.get("/wrestlers/{wrestler_id}/persona")
def api_get_wrestler_persona(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Get a wrestler's editable voice style and backstory fields."""
    wrestler = _require_wrestler_creative_access(db, current_user, wrestler_id)
    gimmick = get_active_gimmick(db, wrestler_id)
    backstory = db.query(WrestlerBackstoryDB).filter(
        WrestlerBackstoryDB.wrestler_id == wrestler_id,
    ).first()
    return _serialize_persona(wrestler, gimmick, backstory)


@router.put("/wrestlers/{wrestler_id}/persona")
def api_update_wrestler_persona(
    wrestler_id: str,
    data: WrestlerPersonaUpdate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Update a wrestler's active gimmick voice style and/or backstory fields."""
    wrestler = _require_wrestler_creative_access(db, current_user, wrestler_id)
    gimmick = get_active_gimmick(db, wrestler_id)
    backstory = db.query(WrestlerBackstoryDB).filter(
        WrestlerBackstoryDB.wrestler_id == wrestler_id,
    ).first()

    if data.voice_style is not None:
        if gimmick is None:
            gimmick = GimmickHistoryDB(
                wrestler_id=wrestler.id,
                gimmick_name=wrestler.name,
                alignment=wrestler.alignment or "face",
                voice_style={},
                is_active=True,
            )
            db.add(gimmick)
        updated_vs = dict(gimmick.voice_style or {})
        vs_fields = data.voice_style.model_fields_set
        if "vocabulary" in vs_fields:
            if data.voice_style.vocabulary is None:
                updated_vs.pop("vocabulary", None)
            else:
                updated_vs["vocabulary"] = data.voice_style.vocabulary
        if "cadence" in vs_fields:
            if data.voice_style.cadence is None:
                updated_vs.pop("cadence", None)
            else:
                updated_vs["cadence"] = data.voice_style.cadence
        if "promo_tempo" in vs_fields:
            if data.voice_style.promo_tempo is None:
                updated_vs.pop("promo_tempo", None)
            else:
                updated_vs["promo_tempo"] = data.voice_style.promo_tempo
        if "speech_patterns" in vs_fields:
            updated_vs["speech_patterns"] = list(data.voice_style.speech_patterns or [])
        if "catchphrases" in vs_fields:
            updated_vs["catchphrases"] = list(data.voice_style.catchphrases or [])
        gimmick.voice_style = updated_vs

    if data.backstory is not None:
        if backstory is None:
            backstory = WrestlerBackstoryDB(wrestler_id=wrestler.id)
            db.add(backstory)
        bs_fields = data.backstory.model_fields_set
        if "wrestling_motivation" in bs_fields:
            backstory.wrestling_motivation = data.backstory.wrestling_motivation
        if "pre_wrestling_career" in bs_fields:
            backstory.pre_wrestling_career = data.backstory.pre_wrestling_career
        if "origin_story" in bs_fields:
            backstory.origin_story = data.backstory.origin_story
        if "family_situation" in bs_fields:
            backstory.family_situation = data.backstory.family_situation

    db.commit()
    return _serialize_persona(wrestler, gimmick, backstory)


@router.get("/wrestlers/{wrestler_id}/manager")
def api_get_wrestler_manager(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get a wrestler's active manager."""
    wrestler = db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    require_world_read_access(db, current_user, wrestler.world_id, allow_spectator=True)
    result = manager_service.get_wrestler_manager(db, wrestler_id)
    if not result:
        return {"has_manager": False}
    bond = result["bond"]
    return {
        "has_manager": True,
        "manager_id": bond.manager_id,
        "manager_name": result["manager_name"],
        "role": bond.role,
        "effectiveness": bond.effectiveness,
        "specialization": bond.specialization,
        "charisma_bonus": bond.charisma_bonus,
        "heat_bonus": bond.heat_bonus,
    }


@router.get("/wrestlers/{wrestler_id}/stable")
def api_get_wrestler_stable(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get the stable a wrestler belongs to, if any."""
    wrestler = db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    require_world_read_access(db, current_user, wrestler.world_id, allow_spectator=True)
    result = stable_service.get_wrestler_stable(db, wrestler_id)
    if not result:
        return {"in_stable": False}
    stable = result["stable"]
    member = result["member"]
    return {
        "in_stable": True,
        "stable_id": stable.id,
        "stable_name": stable.name,
        "role": member.role,
        "loyalty": member.loyalty,
        "influence": member.influence,
    }
