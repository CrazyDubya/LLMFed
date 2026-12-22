"""
Pydantic schemas for the game API - request/response models.
"""

from pydantic import model_validator, AliasPath, BaseModel, Field, ConfigDict
from typing import Optional, Any, Literal
from datetime import datetime

from models.game_models import MatchType


class TalentOfferCreate(BaseModel):
    wrestler_id: str = Field(min_length=1)
    kind: Literal["expiring", "buyout"]
    salary_offered: float = Field(gt=0, allow_inf_nan=False)


class TalentOfferResponse(BaseModel):
    id: str
    wrestler_name: str
    kind: Literal["expiring", "buyout"]
    salary_offered: float
    buyout_fee: float | None
    status: Literal["pending", "accepted", "rejected", "expired"]
    expires_date: str
    outcome: str | None


class TalentOfferTarget(BaseModel):
    wrestler_id: str
    wrestler_name: str
    federation_name: str
    contract_end_date: str | None
    salary_weekly: float | None  # None for another promoter's wrestler: their payroll is private
    can_make_expiring_offer: bool
    buyout_fee: float | None


class TalentMarketResponse(BaseModel):
    targets: list[TalentOfferTarget]
    offers: list[TalentOfferResponse]


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

class UserRegister(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    username: str = Field(min_length=3, max_length=50, pattern=r"^[a-zA-Z0-9_-]+$")
    password: str = Field(min_length=8, max_length=128)
    display_name: str | None = Field(default=None, max_length=100)


class UserLogin(BaseModel):
    username: str
    password: str


class UserResponse(BaseModel):
    id: str
    email: str
    username: str
    display_name: str | None
    role: str
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserResponse


class RefreshTokenRequest(BaseModel):
    refresh_token: str


# ---------------------------------------------------------------------------
# World
# ---------------------------------------------------------------------------

class WorldCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    is_multiplayer: bool = False
    max_players: int = Field(default=1, ge=1, le=100)
    world_config: dict[str, Any] = Field(default_factory=dict)
    # Build the world around a description ("1987 territory days"), or start a scenario.
    premise: str | None = Field(default=None, max_length=500)
    scenario: str | None = Field(default=None, max_length=40)
    # Give the world a past before play starts: 0, 10, 20 or 30 years of history.
    history_years: int = Field(default=0, ge=0, le=30)


class WorldResponse(BaseModel):
    id: str
    name: str
    description: str | None
    is_multiplayer: bool
    max_players: int
    current_game_date: str
    current_tick: int
    is_active: bool
    world_config: dict[str, Any]
    created_at: datetime
    host_user_id: str | None = None

    model_config = ConfigDict(from_attributes=True)


class WorldInviteCreate(BaseModel):
    expires_in_days: int = Field(default=7, ge=1, le=30)
    max_uses: int = Field(default=1, ge=1, le=100)
    role: str = Field(default="player", pattern=r"^(player|watch)$")  # play in the world, or only watch it


class InvitePreview(BaseModel):
    """What an invite link opens, shown before anyone uses it. Using it still needs the join call."""
    code: str
    world_id: str
    world_name: str
    current_game_date: str | None = None
    role: str  # player or watch
    state: str  # open, used, expired or revoked
    expires_at: datetime
    you: str | None = None  # host, player or watching when you're already in this world


class WorldInviteResponse(BaseModel):
    id: str
    world_id: str
    code: str
    expires_at: datetime
    max_uses: int
    uses: int
    revoked_at: datetime | None = None
    created_at: datetime | None = None
    state: str  # open, used, expired, revoked
    role: str = "player"


class WatchRequest(BaseModel):
    invite_code: str = Field(min_length=1, max_length=64)


class SpectatorResponse(BaseModel):
    user_id: str
    username: str | None = None
    since: datetime | None = None
    is_you: bool = False


class WatchedWorld(BaseModel):
    world_id: str
    name: str
    current_game_date: str
    since: datetime | None = None


class TurnPlayer(BaseModel):
    name: str
    player_type: str
    is_host: bool
    ready: bool
    days: int | None = None
    is_you: bool


class WarBestShow(BaseModel):
    show_id: str
    name: str
    game_date: str
    rating: float


class WarPromotion(BaseModel):
    federation_id: str
    name: str
    short_name: str | None = None
    player_run: bool
    is_yours: bool
    market_share: float
    momentum: int
    prestige: int
    shows: int
    average_rating: float | None = None
    average_tv_rating: float | None = None
    weeks_won: int
    best_show: WarBestShow | None = None


class WarHeadToHead(BaseModel):
    federation_id: str
    name: str
    wins: int
    opponent_id: str
    opponent_name: str
    losses: int
    ties: int


class WarWeekRating(BaseModel):
    federation_id: str
    name: str
    average_rating: float


class WarWeek(BaseModel):
    week_of: str
    winner_federation_id: str | None = None  # None on a tie
    ratings: list[WarWeekRating]


class PromotionWarResponse(BaseModel):
    world_id: str
    game_date: str
    since: str
    weeks: int
    promotions: list[WarPromotion]
    head_to_head: list[WarHeadToHead]
    recent_weeks: list[WarWeek]


class TurnStatus(BaseModel):
    world_id: str
    shared: bool
    tick_mode: str  # host or ready
    current_tick: int
    current_game_date: str
    is_host: bool
    can_advance: bool
    you_are_ready: bool
    players: list[TurnPlayer]
    league_clock: Optional["LeagueClockStatus"] = None


class TurnSettings(BaseModel):
    tick_mode: str = Field(pattern=r"^(host|ready)$")


class LeagueClockStatus(BaseModel):
    on: bool = False
    every_hours: int = 24
    days: int = 7
    next_at: str | None = None
    seconds_left: int | None = None


class LeagueClockSettings(BaseModel):
    on: bool
    # Real hours between deadlines, and game days the world moves at each one.
    every_hours: int = Field(default=24, ge=1, le=168)
    days: int = Field(default=7, ge=1, le=30)


class LeagueRules(BaseModel):
    on: bool
    salary_cap: float | None = None  # weekly payroll; None is no cap
    roster_min: int
    roster_max: int
    deadline: str | None = None  # month-day, e.g. "11-01"; None is no deadline
    host_veto: bool


class LeagueRulesUpdate(BaseModel):
    """Only the rules sent change. Send ``salary_cap`` or ``deadline`` as null to drop it."""
    on: bool | None = None
    salary_cap: float | None = Field(default=None, gt=0, le=10_000_000)
    roster_min: int | None = Field(default=None, ge=0, le=200)
    roster_max: int | None = Field(default=None, ge=0, le=200)
    deadline: str | None = Field(default=None, max_length=5)
    host_veto: bool | None = None


class LeagueTeam(BaseModel):
    federation_id: str
    name: str
    roster: int
    yours: bool
    payroll: float | None = None  # yours only
    cap_room: float | None = None


class LeagueLogEntry(BaseModel):
    date: str
    kind: str
    text: str
    federation_ids: list[str] = []


class LeagueView(BaseModel):
    shared: bool
    rules: LeagueRules
    is_host: bool
    deadline_passed: bool
    teams: list[LeagueTeam] = []
    log: list[LeagueLogEntry] = []
    awaiting_host: list[dict[str, Any]] = []


class ReadyRequest(BaseModel):
    days: int = Field(default=1, ge=1, le=30)


TurnStatus.model_rebuild()


# ---------------------------------------------------------------------------
# Player
# ---------------------------------------------------------------------------

class PlayerOptions(BaseModel):
    player_type: str = Field(pattern=r"^(promoter|wrestler)$")
    # If promoter: create or join a federation
    federation_name: str | None = Field(default=None, max_length=100)
    federation_description: str | None = None
    # If wrestler: create a character
    wrestler_name: str | None = Field(default=None, max_length=100)
    wrestler_gimmick: str | None = None
    wrestler_alignment: str | None = Field(default="face", pattern=r"^(face|heel|tweener)$")
    wrestler_style: str | None = None  # technical, brawler, highflyer, powerhouse, allrounder
    wrestler_gender: str | None = Field(default=None, pattern=r"^(male|female|non_binary)$")


class PlayerCreate(PlayerOptions):
    world_id: str
    # Needed unless you host the world.
    invite_code: str | None = Field(default=None, max_length=64)


class NewGameCreate(BaseModel):
    world: WorldCreate
    player: PlayerOptions


class PlayerResponse(BaseModel):
    id: str
    user_id: str
    world_id: str
    player_type: str
    federation_id: str | None
    wrestler_id: str | None
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Federation
# ---------------------------------------------------------------------------

class FederationResponse(BaseModel):
    id: str
    world_id: str
    name: str
    short_name: str | None
    description: str | None
    is_npc: bool
    prestige: int
    # Money is None for a viewer who isn't a player in the world.
    budget: float | None
    weekly_revenue: float | None
    weekly_expenses: float | None
    tv_deal_value: float | None
    home_region: str
    style: str
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FederationUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    description: str | None = None
    style: str | None = None
    home_region: str | None = None


class AudienceSegment(BaseModel):
    population: int
    satisfaction: float


class AudienceCurrent(BaseModel):
    total_population: int
    total_merch_revenue: float
    segments: dict[str, AudienceSegment]


class AudienceSegmentChange(BaseModel):
    population_delta: int
    satisfaction_delta: float


class AudienceImpact(BaseModel):
    merch_revenue: float
    segments: dict[str, AudienceSegmentChange]


class AudienceShow(BaseModel):
    id: str
    name: str
    game_date: str
    audience_impact: AudienceImpact | None

    model_config = ConfigDict(from_attributes=True)


class FederationAudienceResponse(BaseModel):
    current: AudienceCurrent | None
    shows: list[AudienceShow]
    next_cursor: str | None


# ---------------------------------------------------------------------------
# Wrestler
# ---------------------------------------------------------------------------

class ScoutingShortlistAdd(BaseModel):
    wrestler_id: str


class ScoutingShortlistResponse(BaseModel):
    wrestler_id: str
    wrestler_name: str
    status: Literal["free_agent", "signed", "inactive"]
    signed_federation_name: str | None


class WrestlerResponse(BaseModel):
    id: str
    world_id: str
    name: str
    real_name: str | None
    is_npc: bool
    gimmick: str | None
    alignment: str
    popularity: int
    condition: int
    morale: int
    age: int
    experience_years: int
    weight_class: str
    gender: str | None = "male"
    finisher_name: str | None
    finisher_type: str | None
    catchphrase: str | None
    is_active: bool
    is_injured: bool
    injury_return_date: str | None = None
    injury: dict | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class WrestlerStatsResponse(BaseModel):
    power: int
    speed: int
    technical: int
    aerial: int
    brawling: int
    submission: int
    stamina: int
    toughness: int
    charisma: int
    mic_skill: int
    psychology: int
    selling: int

    model_config = ConfigDict(from_attributes=True)


class WrestlerDetailResponse(BaseModel):
    wrestler: WrestlerResponse
    stats: WrestlerStatsResponse | None
    current_federation: str | None = None
    current_championships: list[str] = []
    active_storylines: list[str] = []
    win_loss: dict[str, int] = Field(default_factory=lambda: {"wins": 0, "losses": 0, "draws": 0})


# ---------------------------------------------------------------------------
# Shows
# ---------------------------------------------------------------------------

class ShowCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    show_type: str = Field(default="weekly", pattern=r"^(weekly|ppv|special|house_show)$")
    venue: str | None = Field(default=None, max_length=100)
    region: str | None = None
    capacity: int = Field(default=5000, ge=100, le=100000)
    game_date: str  # YYYY-MM-DD
    brand_id: str | None = Field(default=None, max_length=64)  # a brand's show uses only that brand's roster


class ShowBookingRequest(ShowCreate):
    preset_id: str | None = None


class SlotFormat(BaseModel):
    match_type: str | None


class ShowPresetSlot(SlotFormat):
    segment_type: str
    position: int
    planned_duration_minutes: int


class ShowPresetResponse(BaseModel):
    id: str
    name: str
    show_type: str
    venue: str | None
    region: str | None = None
    capacity: int
    slots: list[ShowPresetSlot]

    model_config = ConfigDict(from_attributes=True)


class QuarterHourPoint(BaseModel):
    segment_id: str
    position: int
    label: str
    segment_type: str
    minute: int
    viewers: int
    delta: int
    change: float
    mark: Literal["gained_most", "lost_most"] | None = None


class ShowResponse(BaseModel):
    id: str
    world_id: str
    federation_id: str
    name: str
    show_type: str
    venue: str | None
    region: str | None = None
    venue_cost: float | None = None
    capacity: int
    attendance: int | None
    game_date: str
    is_completed: bool
    is_canceled: bool
    overall_rating: float | None
    tv_rating: float | None
    gate_revenue: float | None
    created_at: datetime
    brand_id: str | None = None
    # Booked segments, not counting empty preset slots. Zero means the card is empty.
    booked_segments: int = 0
    # Viewers segment by segment on a TV show; None for PPVs, house shows and shows not yet run.
    quarter_hours: list[QuarterHourPoint] | None = None

    model_config = ConfigDict(from_attributes=True)


class VenueTierResponse(BaseModel):
    tier: str
    min_capacity: int
    suggested_capacity: int
    venue_cost: float
    venues: list[str]


class VenueMarketResponse(BaseModel):
    region: str
    regional_strength: float
    is_home_region: bool
    tiers: list[VenueTierResponse]


# ---------------------------------------------------------------------------
# Match Booking
# ---------------------------------------------------------------------------

class MatchBooking(BaseModel):
    match_type: MatchType = Field(default=MatchType.SINGLES)
    stipulation: str | None = None
    is_title_match: bool = False
    championship_id: str | None = None
    participant_ids: list[str] = Field(
        min_length=2,
        description=(
            "List exactly two wrestlers for singles, three for triple_threat, or four for fatal_four_way. "
            "For tag_team, list exactly four wrestlers: two for the first team, then two for the second. "
            "For handicap, list three or four: the first works alone against the rest. "
            "i_quit and last_man_standing take two, six_way six and eight_way eight. "
            "war_games takes six, eight or ten: the first half is one team, the second half the other. "
            "elimination_chamber takes six: the first two start, the rest come out of the pods in order."
        ),
    )
    planned_winner_id: str | None = None  # Promoter's planned finish
    planned_finish: str | None = None
    planned_duration_minutes: int = Field(default=15, ge=5, le=60)
    segment_position: int | None = None
    slot_id: str | None = None
    # Loser leaves town, career against career or hair against hair (game_service.stakes_service).
    stakes: Literal["loser_leaves_town", "career", "hair"] | None = None


class SegmentBooking(BaseModel):
    segment_type: str = Field(pattern=r"^(match|promo|backstage|interview|entrance|angle)$")
    match_booking: MatchBooking | None = None
    wrestler_id: str | None = None  # For promos
    description: str | None = None
    planned_duration_minutes: int = Field(default=10, ge=1, le=60)


# ---------------------------------------------------------------------------
# Player Actions
# ---------------------------------------------------------------------------

class PlayerActionSubmit(BaseModel):
    action_type: str
    action_data: dict[str, Any]


class PlayerActionResponse(BaseModel):
    id: str
    action_type: str
    action_data: dict[str, Any]
    status: str
    result: dict[str, Any] | None
    submitted_at: datetime
    processed_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Storylines
# ---------------------------------------------------------------------------

class StorylineCreate(BaseModel):
    wrestler_ids: list[str] = Field(min_length=2)
    storyline_type: str = "feud"
    name: str | None = None
    description: str | None = None
    federation_id: str | None = None


class StorylineAdvance(BaseModel):
    status: str | None = None
    heat_boost: int = 0


class StorylineResponse(BaseModel):
    id: str
    world_id: str
    federation_id: str | None
    name: str
    storyline_type: str
    status: str
    description: str | None
    heat: int
    start_date: str | None
    end_date: str | None = None
    resolution: str | None = None
    blowoff: dict[str, Any] | None = None
    participants: list[dict[str, Any]] = []

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Championships
# ---------------------------------------------------------------------------

class ChampionshipCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    weight_class: str | None = None
    is_tag_team: bool = False
    division: str = Field(default="open", pattern=r"^(men|women|open)$")


class ChampionshipResponse(BaseModel):
    id: str
    world_id: str
    federation_id: str
    name: str
    prestige: int
    weight_class: str | None
    is_tag_team: bool
    division: str = "open"
    current_holder_id: str | None
    defenses: int
    is_active: bool
    prestige_label: str | None = None

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="after")
    def _label_prestige(self):
        if self.prestige_label is None:
            from game_service.title_prestige import label
            self.prestige_label = label(self.prestige)
        return self


class ChampionshipReignResponse(BaseModel):
    id: int
    wrestler_id: str
    wrestler_name: str | None
    reign_start: str
    reign_end: str | None
    defenses: int
    how_won: str | None
    how_lost: str | None


# ---------------------------------------------------------------------------
# Narrative / News
# ---------------------------------------------------------------------------

class NarrativeLogResponse(BaseModel):
    id: int
    game_date: str
    event_type: str
    description: str
    importance: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class WorldNewsResponse(BaseModel):
    id: str
    headline: str
    body: str
    category: str
    game_date: str
    is_kayfabe: bool
    source: str
    related_entities: list[str] | None = None

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# World Tick Status
# ---------------------------------------------------------------------------

class WorldTickStatus(BaseModel):
    world_id: str
    current_game_date: str
    current_tick: int
    events_today: list[str] = []
    pending_actions: int = 0


class ReadyResult(BaseModel):
    advanced: bool  # everyone was ready, so the world moved on
    tick: WorldTickStatus | None = None
    turn: TurnStatus


# ---------------------------------------------------------------------------
# Show Card / Match Results
# ---------------------------------------------------------------------------

class MatchParticipantSummary(BaseModel):
    wrestler_id: str
    name: str = Field(validation_alias=AliasPath("wrestler", "name"))
    role: str
    team: int | None = Field(validation_alias="booked_team")

    model_config = ConfigDict(from_attributes=True)


class PromoWrestlerSummary(BaseModel):
    wrestler_id: str = Field(validation_alias="id")
    name: str

    model_config = ConfigDict(from_attributes=True)


class ShowSegmentResponse(BaseModel):
    id: str
    show_id: str
    position: int
    segment_type: str
    match_id: str | None
    slot: SlotFormat | None = None
    description: str | None
    planned_duration_minutes: int
    actual_duration_minutes: int | None
    rating: float | None
    crowd_reaction: str | None
    is_completed: bool
    participants: list[MatchParticipantSummary] = Field(
        default=[], validation_alias=AliasPath("match", "participants"),
    )
    promo_speaker: PromoWrestlerSummary | None = None
    promo_target: PromoWrestlerSummary | None = None
    promo_turn_wrestler_id: str | None = None
    promo_turn_alignment: str | None = None
    promo_turn_result: str | None = None
    booked_by_federation_id: str | None = None
    angle_kind: str | None = None  # backstage, interview or attack
    # A surprise debut, return or legend. Hidden (with the cast) from anyone who can't book the show.
    surprise_type: str | None = None
    surprise_leaked: bool | None = None
    surprise_pop: int | None = None

    model_config = ConfigDict(from_attributes=True)


class AngleBookingRequest(BaseModel):
    kind: Literal["backstage", "interview", "attack"]
    wrestler_id: str
    target_wrestler_id: str | None = None
    description: str | None = Field(default=None, max_length=300)
    # Keep the lead's name off the card until the show runs: a debut, a return or a legend.
    surprise: bool = False


class MatchResultResponse(BaseModel):
    id: str
    match_type: str
    stipulation: str | None
    is_title_match: bool
    winner_id: str | None
    finish_type: str | None
    finish_description: str | None
    match_rating: float | None
    crowd_heat: int
    duration_minutes: int | None
    is_completed: bool
    participants: list[MatchParticipantSummary] = []

    model_config = ConfigDict(from_attributes=True)


class JointShowSide(BaseModel):
    federation_id: str
    name: str


class JointShowInfo(BaseModel):
    """A joint supershow: each promoter books their own half of the card."""
    deal_id: str
    host: JointShowSide
    guest: JointShowSide
    guest_share: int
    segments_each: int


class HousePairing(BaseModel):
    match_id: str
    wrestler_ids: list[str]
    wrestlers: list[str]
    rating: float | None = None
    verdict: str


class HouseShowReport(BaseModel):
    """What a house show told you: which pairings work and who shook off ring rust."""
    region: str | None = None
    rust_shaken_off: list[str] = []
    pairings: list[HousePairing] = []


class HypePackage(BaseModel):
    storyline_id: str
    name: str
    text: str
    source: str  # llm or template


class ShowCardResponse(BaseModel):
    show: ShowResponse
    segments: list[ShowSegmentResponse] = []
    # After a house show: the pairings tried and who shook off ring rust. Money stays private.
    house_report: HouseShowReport | None = None
    # On a brand's show: the brand's name and who may be booked (its wrestlers plus anyone with no brand)
    brand_name: str | None = None
    brand_wrestler_ids: list[str] | None = None
    joint: JointShowInfo | None = None
    # Before a pay-per-view: a "previously on" package for each feud settled on the card.
    hype: list[HypePackage] = []


class CardReorderRequest(BaseModel):
    segment_order: list[str] = Field(description="Segment IDs in the desired order")


# ---------------------------------------------------------------------------
# Promo
# ---------------------------------------------------------------------------

class PromoRequest(BaseModel):
    wrestler_id: str
    target_wrestler_id: str | None = None
    promo_type: str = Field(default="in_ring", pattern=r"^(in_ring|backstage|interview)$")
    player_direction: str | None = None  # What vibe/angle to go for
    player_content: str | None = None   # Full player-written promo


class PromoResponse(BaseModel):
    id: str
    wrestler_id: str
    target_wrestler_id: str | None
    content: str
    promo_type: str
    crowd_reaction: str | None
    heat_generated: int
    quality_rating: float | None
    game_date: str | None
    is_player_written: bool
    judge_score: float | None = None
    judge_reason: str | None = None
    judge_source: str | None = None

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Managers & Valets
# ---------------------------------------------------------------------------

class ManagerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    real_name: str | None = Field(default=None, max_length=100)
    gender: str = Field(default="male", pattern=r"^(male|female|non_binary)$")
    alignment: str = Field(default="heel", pattern=r"^(face|heel|tweener)$")
    archetype: str = Field(
        default="scheming_manager",
        pattern=r"^(scheming_manager|corporate_suit|flamboyant_mouthpiece|enforcer_type|old_school)$"
    )
    personality_traits: list[str] = Field(default_factory=list)
    catchphrase: str | None = Field(default=None, max_length=200)


class ManagerResponse(BaseModel):
    id: str
    world_id: str
    federation_id: str | None
    name: str
    real_name: str | None
    gender: str
    alignment: str
    archetype: str
    personality_traits: list[str]
    catchphrase: str | None
    charisma: int
    mic_skill: int
    cunning: int
    interference_skill: int
    can_wrestle: bool
    popularity: int
    heat: int
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ManagerClientCreate(BaseModel):
    manager_id: str
    client_wrestler_id: str
    role: str = Field(default="manager", pattern=r"^(manager|valet|advocate|handler)$")
    specialization: str = Field(
        default="all_around",
        pattern=r"^(promo_boost|interference|negotiation|distraction|all_around)$"
    )


class ManagerClientResponse(BaseModel):
    id: str
    world_id: str
    manager_id: str
    client_wrestler_id: str
    role: str
    effectiveness: int
    specialization: str
    charisma_bonus: int
    heat_bonus: int
    contract_started: str | None
    is_active: bool
    manager_name: str | None = None
    client_name: str | None = None

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Stables / Factions
# ---------------------------------------------------------------------------

class StableCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    short_name: str | None = Field(default=None, max_length=20)
    alignment: str = Field(default="heel", pattern=r"^(face|heel|tweener)$")
    catchphrase: str | None = Field(default=None, max_length=200)
    group_finisher_name: str | None = Field(default=None, max_length=100)
    founding_member_ids: list[str] = Field(min_length=2)
    leader_id: str
    manager_id: str | None = None


class StableMemberResponse(BaseModel):
    wrestler_id: str
    wrestler_name: str | None = None
    role: str
    loyalty: int
    influence: int
    joined_date: str | None
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class StableResponse(BaseModel):
    id: str
    world_id: str
    federation_id: str
    name: str
    short_name: str | None
    alignment: str
    catchphrase: str | None
    group_finisher_name: str | None
    heat: int
    prestige: int
    dominance: int
    cohesion: int
    manager_id: str | None
    manager_name: str | None = None
    formed_date: str | None
    is_active: bool
    members: list[StableMemberResponse] = []

    model_config = ConfigDict(from_attributes=True)


class StableAddMember(BaseModel):
    wrestler_id: str
    role: str = Field(
        default="member",
        pattern=r"^(leader|enforcer|mouthpiece|lieutenant|member|recruit)$"
    )


class StableMemberRoleUpdate(BaseModel):
    new_role: str = Field(
        pattern=r"^(leader|enforcer|mouthpiece|lieutenant|member|recruit)$"
    )


class StableUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    short_name: str | None = Field(default=None, max_length=20)
    alignment: str | None = Field(default=None, pattern=r"^(face|heel|tweener)$")
    catchphrase: str | None = Field(default=None, max_length=200)
    group_finisher_name: str | None = Field(default=None, max_length=100)


class FeudBeat(BaseModel):
    date: str
    kind: str  # start, promo, angle, turn, match, end
    text: str
    rating: float | None = None
    match_id: str | None = None
    show_id: str | None = None


class FeudSide(BaseModel):
    wrestler_id: str
    name: str


class FeudPackage(BaseModel):
    show_id: str
    show_name: str
    date: str
    text: str
    source: str


class FeudStoryResponse(BaseModel):
    storyline_id: str
    name: str
    status: str
    heat: int
    storyline_type: str
    federation_id: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    sides: list[FeudSide]
    record: dict[str, int]  # wins per wrestler id, plus "no_winner"
    beats: list[FeudBeat]
    packages: list[FeudPackage] = []
