"""
Pydantic schemas for the game API - request/response models.
"""

from pydantic import model_validator, AliasPath, BaseModel, Field, ConfigDict
from typing import List, Optional, Dict, Any, Literal
from datetime import datetime

from models.game_models import MatchType
from models.scenario_schemas import CustomScenario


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
    pact_price: float | None = None  # what signing them costs on top, under a no-poach pact you agreed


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
    display_name: Optional[str] = Field(default=None, max_length=100)
    signup_code: Optional[str] = Field(default=None, max_length=200)


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=1000)
    new_password: str = Field(min_length=8, max_length=128)


class PasswordReset(BaseModel):
    code: str = Field(min_length=1, max_length=2000)
    new_password: str = Field(min_length=8, max_length=128)


class UserLogin(BaseModel):
    username: str
    password: str


class UserResponse(BaseModel):
    id: str
    email: str
    username: str
    display_name: Optional[str]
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
    description: Optional[str] = None
    is_multiplayer: bool = False
    max_players: int = Field(default=1, ge=1, le=100)
    world_config: Dict[str, Any] = Field(default_factory=dict)
    # Build the world around a description ("1987 territory days"), or start a scenario.
    premise: Optional[str] = Field(default=None, max_length=500)
    scenario: Optional[str] = Field(default=None, max_length=40)
    # A scenario the host wrote or loaded from a file (game_service.scenario_service.CustomScenario).
    custom_scenario: Optional[CustomScenario] = None
    # Give the world a past before play starts: 0, 10, 20 or 30 years of history.
    history_years: int = Field(default=0, ge=0, le=30)


class WorldResponse(BaseModel):
    id: str
    name: str
    description: Optional[str]
    is_multiplayer: bool
    max_players: int
    current_game_date: str
    current_tick: int
    is_active: bool
    world_config: Dict[str, Any]
    created_at: datetime
    host_user_id: Optional[str] = None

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
    current_game_date: Optional[str] = None
    role: str  # player or watch
    state: str  # open, used, expired or revoked
    expires_at: datetime
    you: Optional[str] = None  # host, player or watching when you're already in this world


class WorldInviteResponse(BaseModel):
    id: str
    world_id: str
    code: str
    expires_at: datetime
    max_uses: int
    uses: int
    revoked_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    state: str  # open, used, expired, revoked
    role: str = "player"


class WatchRequest(BaseModel):
    invite_code: str = Field(min_length=1, max_length=64)


class SpectatorResponse(BaseModel):
    user_id: str
    username: Optional[str] = None
    since: Optional[datetime] = None
    is_you: bool = False


class WatchedWorld(BaseModel):
    world_id: str
    name: str
    current_game_date: str
    since: Optional[datetime] = None


class TurnPlayer(BaseModel):
    name: str
    player_type: str
    is_host: bool
    ready: bool
    days: Optional[int] = None
    is_you: bool


class WarBestShow(BaseModel):
    show_id: str
    name: str
    game_date: str
    rating: float


class WarPromotion(BaseModel):
    federation_id: str
    name: str
    short_name: Optional[str] = None
    player_run: bool
    is_yours: bool
    market_share: float
    momentum: int
    prestige: int
    shows: int
    average_rating: Optional[float] = None
    average_tv_rating: Optional[float] = None
    weeks_won: int
    best_show: Optional[WarBestShow] = None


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
    winner_federation_id: Optional[str] = None  # None on a tie
    ratings: List[WarWeekRating]


class PromotionWarResponse(BaseModel):
    world_id: str
    game_date: str
    since: str
    weeks: int
    promotions: List[WarPromotion]
    head_to_head: List[WarHeadToHead]
    recent_weeks: List[WarWeek]


class TurnStatus(BaseModel):
    world_id: str
    shared: bool
    tick_mode: str  # host or ready
    current_tick: int
    current_game_date: str
    is_host: bool
    can_advance: bool
    you_are_ready: bool
    players: List[TurnPlayer]
    league_clock: Optional["LeagueClockStatus"] = None


class TurnSettings(BaseModel):
    tick_mode: str = Field(pattern=r"^(host|ready)$")


class LeagueClockStatus(BaseModel):
    on: bool = False
    every_hours: int = 24
    days: int = 7
    next_at: Optional[str] = None
    seconds_left: Optional[int] = None


class LeagueClockSettings(BaseModel):
    on: bool
    # Real hours between deadlines, and game days the world moves at each one.
    every_hours: int = Field(default=24, ge=1, le=168)
    days: int = Field(default=7, ge=1, le=30)


class LeagueRules(BaseModel):
    on: bool
    salary_cap: Optional[float] = None  # weekly payroll; None is no cap
    roster_min: int
    roster_max: int
    deadline: Optional[str] = None  # month-day, e.g. "11-01"; None is no deadline
    host_veto: bool
    sealed_bids: bool = True
    rookie_draft: bool = True


class LeagueRulesUpdate(BaseModel):
    """Only the rules sent change. Send ``salary_cap`` or ``deadline`` as null to drop it."""
    on: Optional[bool] = None
    salary_cap: Optional[float] = Field(default=None, gt=0, le=10_000_000)
    roster_min: Optional[int] = Field(default=None, ge=0, le=200)
    roster_max: Optional[int] = Field(default=None, ge=0, le=200)
    deadline: Optional[str] = Field(default=None, max_length=5)
    host_veto: Optional[bool] = None
    sealed_bids: Optional[bool] = None
    rookie_draft: Optional[bool] = None


class LeagueTeam(BaseModel):
    federation_id: str
    name: str
    roster: int
    yours: bool
    payroll: Optional[float] = None  # yours only
    cap_room: Optional[float] = None


class LeagueLogEntry(BaseModel):
    date: str
    kind: str
    text: str
    federation_ids: List[str] = []


class LeagueView(BaseModel):
    shared: bool
    rules: LeagueRules
    is_host: bool
    deadline_passed: bool
    teams: List[LeagueTeam] = []
    log: List[LeagueLogEntry] = []
    awaiting_host: List[Dict[str, Any]] = []


class ReadyRequest(BaseModel):
    days: int = Field(default=1, ge=1, le=30)


TurnStatus.model_rebuild()


# ---------------------------------------------------------------------------
# Player
# ---------------------------------------------------------------------------

class PlayerOptions(BaseModel):
    player_type: str = Field(pattern=r"^(promoter|wrestler|manager)$")
    # If promoter: create or join a federation
    federation_name: Optional[str] = Field(default=None, max_length=100)
    federation_description: Optional[str] = None
    # If promoter: work for somebody else's promotion instead (game_service.booker_service)
    hired: bool = False
    # If wrestler: create a character
    wrestler_name: Optional[str] = Field(default=None, max_length=100)
    wrestler_gimmick: Optional[str] = None
    wrestler_alignment: Optional[str] = Field(default="face", pattern=r"^(face|heel|tweener)$")
    wrestler_style: Optional[str] = None  # technical, brawler, highflyer, powerhouse, allrounder
    wrestler_gender: Optional[str] = Field(default=None, pattern=r"^(male|female|non_binary)$")
    # If manager: who you are at ringside
    manager_name: Optional[str] = Field(default=None, max_length=100)
    manager_gender: Optional[str] = Field(default=None, pattern=r"^(male|female|non_binary)$")
    manager_alignment: Optional[str] = Field(default=None, pattern=r"^(face|heel|tweener)$")
    manager_archetype: Optional[str] = Field(
        default=None, pattern=r"^(scheming_manager|corporate_suit|flamboyant_mouthpiece|enforcer_type|old_school)$")
    manager_catchphrase: Optional[str] = Field(default=None, max_length=200)


class PlayerCreate(PlayerOptions):
    world_id: str
    # Needed unless you host the world.
    invite_code: Optional[str] = Field(default=None, max_length=64)


class NewGameCreate(BaseModel):
    world: WorldCreate
    player: PlayerOptions


class PlayerResponse(BaseModel):
    id: str
    user_id: str
    world_id: str
    player_type: str
    federation_id: Optional[str]
    wrestler_id: Optional[str]
    manager_id: Optional[str] = None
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
    short_name: Optional[str]
    description: Optional[str]
    is_npc: bool
    prestige: int
    # Money is None for a viewer who isn't a player in the world.
    budget: Optional[float]
    weekly_revenue: Optional[float]
    weekly_expenses: Optional[float]
    tv_deal_value: Optional[float]
    home_region: str
    style: str
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FederationUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=100)
    description: Optional[str] = None
    style: Optional[str] = None
    home_region: Optional[str] = None


class AudienceSegment(BaseModel):
    population: int
    satisfaction: float


class AudienceCurrent(BaseModel):
    total_population: int
    total_merch_revenue: float
    segments: Dict[str, AudienceSegment]


class AudienceSegmentChange(BaseModel):
    population_delta: int
    satisfaction_delta: float


class AudienceImpact(BaseModel):
    merch_revenue: float
    segments: Dict[str, AudienceSegmentChange]
    # What the crowd noticed besides the wrestling (game_service.show_reaction_service).
    noticed: List[str] = []


class AudienceShow(BaseModel):
    id: str
    name: str
    game_date: str
    audience_impact: Optional[AudienceImpact]

    model_config = ConfigDict(from_attributes=True)


class FederationAudienceResponse(BaseModel):
    current: Optional[AudienceCurrent]
    shows: List[AudienceShow]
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
    # Stats as ranges until scouted (game_service.scouting_service).
    scout_level: int = 0
    report: Optional[dict] = None


class WrestlerResponse(BaseModel):
    id: str
    world_id: str
    name: str
    real_name: Optional[str]
    is_npc: bool
    gimmick: Optional[str]
    alignment: str
    popularity: int
    condition: int
    morale: int
    age: int
    experience_years: int
    weight_class: str
    gender: Optional[str] = "male"
    finisher_name: Optional[str]
    finisher_type: Optional[str]
    catchphrase: Optional[str]
    is_active: bool
    is_injured: bool
    injury_return_date: Optional[str] = None
    injury: Optional[dict] = None
    portrait: Optional[dict] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FreeAgentResponse(WrestlerResponse):
    asking_price: float  # the least they'd sign for, a week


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
    stats: Optional[WrestlerStatsResponse]
    current_federation: Optional[str] = None
    current_championships: List[str] = []
    active_storylines: List[str] = []
    win_loss: Dict[str, int] = Field(default_factory=lambda: {"wins": 0, "losses": 0, "draws": 0})


class CareerHubFederation(BaseModel):
    id: str
    name: str
    short_name: Optional[str] = None
    prestige: int = 50


class CareerHubContract(BaseModel):
    id: str
    status: str
    salary_weekly: float
    start_date: str
    end_date: Optional[str] = None
    is_exclusive: bool = True


class CareerHubChampionship(BaseModel):
    id: str
    name: str
    prestige: int = 50
    defenses: int = 0


class CareerHubRival(BaseModel):
    id: str
    name: str


class CareerHubStoryline(BaseModel):
    id: str
    name: str
    storyline_type: str = "feud"
    status: str = "active"
    heat: int = 50
    rivals: List[CareerHubRival] = Field(default_factory=list)


class CareerHubShow(BaseModel):
    id: str
    name: str
    show_type: str = "weekly"
    game_date: str
    venue: Optional[str] = None
    is_booked: bool = False
    match_id: Optional[str] = None
    opponents: List[str] = Field(default_factory=list)


class CareerHubPromoEvent(BaseModel):
    id: int
    game_date: str
    description: str


class CareerHubResponse(BaseModel):
    wrestler_id: str
    federation: Optional[CareerHubFederation] = None
    contract: Optional[CareerHubContract] = None
    championships: List[CareerHubChampionship] = Field(default_factory=list)
    win_loss: Dict[str, int] = Field(default_factory=lambda: {"wins": 0, "losses": 0, "draws": 0})
    active_storylines: List[CareerHubStoryline] = Field(default_factory=list)
    upcoming_shows: List[CareerHubShow] = Field(default_factory=list)
    recent_promos: List[CareerHubPromoEvent] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Shows
# ---------------------------------------------------------------------------

class ShowCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    show_type: str = Field(default="weekly", pattern=r"^(weekly|ppv|special|house_show)$")
    venue: Optional[str] = Field(default=None, max_length=100)
    region: Optional[str] = None
    capacity: int = Field(default=5000, ge=100, le=100000)
    game_date: str  # YYYY-MM-DD
    brand_id: Optional[str] = Field(default=None, max_length=64)  # a brand's show uses only that brand's roster


class ShowBookingRequest(ShowCreate):
    preset_id: Optional[str] = None


class SlotFormat(BaseModel):
    match_type: Optional[str]


class ShowPresetSlot(SlotFormat):
    segment_type: str
    position: int
    planned_duration_minutes: int


class ShowPresetResponse(BaseModel):
    id: str
    name: str
    show_type: str
    venue: Optional[str]
    region: Optional[str] = None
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
    mark: Optional[Literal["gained_most", "lost_most"]] = None


class ShowResponse(BaseModel):
    id: str
    world_id: str
    federation_id: str
    name: str
    show_type: str
    venue: Optional[str]
    region: Optional[str] = None
    venue_cost: Optional[float] = None
    capacity: int
    attendance: Optional[int]
    game_date: str
    is_completed: bool
    is_canceled: bool
    overall_rating: Optional[float]
    tv_rating: Optional[float]
    gate_revenue: Optional[float]
    created_at: datetime
    brand_id: Optional[str] = None
    # Booked segments, not counting empty preset slots. Zero means the card is empty.
    booked_segments: int = 0
    # Viewers segment by segment on a TV show; None for PPVs, house shows and shows not yet run.
    quarter_hours: Optional[List[QuarterHourPoint]] = None
    # Set when a new PPV lands on the same night as a rival's (game_service.clash_service).
    clash_warning: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class VenueTierResponse(BaseModel):
    tier: str
    min_capacity: int
    suggested_capacity: int
    venue_cost: float
    venues: list[str]


class CrowdMemoryResponse(BaseModel):
    show: str
    rating: float
    date: str
    days_ago: int
    fill_change: float


class SaturationResponse(BaseModel):
    region: str
    shows: int
    free: int
    fill_change: float


class VenueMarketResponse(BaseModel):
    region: str
    regional_strength: float
    is_home_region: bool
    crowd_memory: Optional[CrowdMemoryResponse] = None
    saturation: Optional[SaturationResponse] = None
    favorites: list[str] = Field(default_factory=list, description="Your wrestlers this crowd has adopted")
    tiers: list[VenueTierResponse]


# ---------------------------------------------------------------------------
# Match Booking
# ---------------------------------------------------------------------------

class InterferenceBooking(BaseModel):
    helper_id: str
    helps_id: str


class CinematicBooking(BaseModel):
    """Film it off site: a story and a place (game_service.cinematic_service)."""
    story: Literal["score", "nightmare", "chase", "memories", "hunt"]
    place: Literal["arena", "scrapyard", "house", "town", "harbor"]


class MatchBooking(BaseModel):
    match_type: MatchType = Field(default=MatchType.SINGLES)
    stipulation: Optional[str] = None
    is_title_match: bool = False
    championship_id: Optional[str] = None
    participant_ids: List[str] = Field(
        min_length=2,
        description=(
            "List exactly two wrestlers for singles, three for triple_threat, or four for fatal_four_way. "
            "For tag_team, list exactly four wrestlers: two for the first team, then two for the second. "
            "For handicap, list three or four: the first works alone against the rest. "
            "i_quit and last_man_standing take two, six_way six and eight_way eight. "
            "war_games takes six, eight or ten: the first half is one team, the second half the other. "
            "elimination_chamber takes six: the first two start, the rest come out of the pods in order. "
            "gauntlet takes three to six: the first faces the rest one at a time, in the order listed."
        ),
    )
    planned_winner_id: Optional[str] = None  # Promoter's planned finish
    planned_finish: Optional[str] = None
    planned_duration_minutes: int = Field(default=15, ge=5, le=60)
    segment_position: Optional[int] = None
    slot_id: Optional[str] = None
    # What the loser, the losing team or the losing stable gives up (game_service.stakes_service).
    stakes: Optional[Literal["loser_leaves_town", "career", "hair", "team_split", "stable_disbands"]] = None
    # A run-in for one side of a singles match (game_service.interference_service).
    interference: Optional[InterferenceBooking] = None
    # A second title on the line: champion against champion, one title retires into the other.
    unify_championship_id: Optional[str] = None
    # A free match on a pay-per-view's kickoff pre-show (game_service.kickoff_service).
    kickoff: bool = False
    # A filmed match with no live crowd, rated on its story (game_service.cinematic_service).
    cinematic: Optional[CinematicBooking] = None
    # Who referees it: one of the promotion's own active referees (game_service.referee_service).
    referee_id: Optional[str] = None


class SegmentBooking(BaseModel):
    segment_type: str = Field(pattern=r"^(match|promo|backstage|interview|entrance|angle)$")
    match_booking: Optional[MatchBooking] = None
    wrestler_id: Optional[str] = None  # For promos
    description: Optional[str] = None
    planned_duration_minutes: int = Field(default=10, ge=1, le=60)


# ---------------------------------------------------------------------------
# Player Actions
# ---------------------------------------------------------------------------

class PlayerActionSubmit(BaseModel):
    action_type: str
    action_data: Dict[str, Any]


class PlayerActionResponse(BaseModel):
    id: str
    action_type: str
    action_data: Dict[str, Any]
    status: str
    result: Optional[Dict[str, Any]]
    submitted_at: datetime
    processed_at: Optional[datetime]

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Storylines
# ---------------------------------------------------------------------------

class StorylineCreate(BaseModel):
    wrestler_ids: List[str] = Field(min_length=2)
    storyline_type: str = "feud"
    name: Optional[str] = None
    description: Optional[str] = None
    federation_id: Optional[str] = None


class StorylineParticipantUpdate(BaseModel):
    wrestler_id: str
    role: Optional[str] = None


class StorylineAdvance(BaseModel):
    status: Optional[str] = None
    heat_boost: int = 0
    name: Optional[str] = None
    description: Optional[str] = None
    storyline_type: Optional[str] = None
    planned_blowoff: Optional[str] = None
    resolution: Optional[str] = None
    participants: Optional[List[StorylineParticipantUpdate | str]] = None


class StorylineResponse(BaseModel):
    id: str
    world_id: str
    federation_id: Optional[str]
    name: str
    storyline_type: str
    status: str
    description: Optional[str]
    heat: int
    start_date: Optional[str]
    end_date: Optional[str] = None
    planned_blowoff: Optional[str] = None
    resolution: Optional[str] = None
    blowoff: Optional[Dict[str, Any]] = None
    # The respect handshake after the blowoff, if any: {date, until} (game_service.respect_service).
    handshake: Optional[Dict[str, Any]] = None
    # The last day a handshake can still follow the blowoff, while one can.
    handshake_until: Optional[str] = None
    participants: List[Dict[str, Any]] = []

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Championships
# ---------------------------------------------------------------------------

class ChampionshipCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    weight_class: Optional[str] = None
    is_tag_team: bool = False
    division: str = Field(default="open", pattern=r"^(men|women|open)$")


class ChampionshipResponse(BaseModel):
    id: str
    world_id: str
    federation_id: str
    name: str
    prestige: int
    weight_class: Optional[str]
    weight_limit: Optional[str] = None  # in words, like "up to 205 lbs"
    is_tag_team: bool
    division: str = "open"
    current_holder_id: Optional[str]
    current_holder2_id: Optional[str] = None
    current_holder_team_id: Optional[str] = None
    current_holder_team_name: Optional[str] = None
    holder_name: Optional[str] = None
    holder2_name: Optional[str] = None
    defenses: int
    is_active: bool
    prestige_label: Optional[str] = None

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
    wrestler_name: Optional[str]
    wrestler2_id: Optional[str] = None
    wrestler2_name: Optional[str] = None
    tag_team_id: Optional[str] = None
    tag_team_name: Optional[str] = None
    reign_start: str
    reign_end: Optional[str]
    defenses: int
    how_won: Optional[str]
    how_lost: Optional[str]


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
    related_entities: Optional[List[str]] = None

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# World Tick Status
# ---------------------------------------------------------------------------

class WorldTickStatus(BaseModel):
    world_id: str
    current_game_date: str
    current_tick: int
    events_today: List[str] = []
    pending_actions: int = 0


class ReadyResult(BaseModel):
    advanced: bool  # everyone was ready, so the world moved on
    tick: Optional[WorldTickStatus] = None
    turn: TurnStatus


# ---------------------------------------------------------------------------
# Show Card / Match Results
# ---------------------------------------------------------------------------

class MatchParticipantSummary(BaseModel):
    wrestler_id: str
    name: str = Field(validation_alias=AliasPath("wrestler", "name"))
    role: str
    team: Optional[int] = Field(validation_alias="booked_team")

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
    match_id: Optional[str]
    slot: Optional[SlotFormat] = None
    description: Optional[str]
    planned_duration_minutes: int
    actual_duration_minutes: Optional[int]
    rating: Optional[float]
    crowd_reaction: Optional[str]
    is_completed: bool
    participants: List[MatchParticipantSummary] = Field(
        default=[], validation_alias=AliasPath("match", "participants"),
    )
    promo_speaker: Optional[PromoWrestlerSummary] = None
    promo_target: Optional[PromoWrestlerSummary] = None
    promo_turn_wrestler_id: Optional[str] = None
    promo_turn_alignment: Optional[str] = None
    promo_turn_result: Optional[str] = None
    booked_by_federation_id: Optional[str] = None
    angle_kind: Optional[str] = None
    partners: Optional[List[str]] = None
    against: Optional[List[str]] = None
    ends: Optional[str] = None
    # A surprise debut, return or legend. Hidden (with the cast) from anyone who can't book the show.
    surprise_type: Optional[str] = None
    surprise_leaked: Optional[bool] = None
    surprise_pop: Optional[int] = None
    # Match booking details (populated for match segments so the card builder can edit in place).
    match_type: Optional[str] = None
    stipulation: Optional[str] = None
    is_title_match: Optional[bool] = None
    championship_id: Optional[str] = None
    planned_winner_id: Optional[str] = None
    planned_finish: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class AngleBookingRequest(BaseModel):
    kind: Literal["backstage", "interview", "attack", "betrayal", "signing", "celebration"]
    wrestler_id: str
    target_wrestler_id: Optional[str] = None
    # Who stands with each side: six people in all (game_service.angle_service).
    partners: List[str] = Field(default_factory=list, max_length=5)
    against: List[str] = Field(default_factory=list, max_length=4)
    # A contract signing ends with both names on the line or with a brawl (game_service.contract_signing_service).
    ends: Optional[Literal["clean", "brawl"]] = None
    description: Optional[str] = Field(default=None, max_length=300)
    # Keep the lead's name off the card until the show runs: a debut, a return or a legend.
    surprise: bool = False


class SegmentUpdateRequest(BaseModel):
    """In-place update payload for an uncompleted match, promo, or angle segment."""
    # Match fields
    participant_ids: Optional[List[str]] = Field(default=None, min_length=2)
    match_type: Optional[MatchType] = None
    stipulation: Optional[str] = Field(default=None, max_length=100)
    is_title_match: Optional[bool] = None
    championship_id: Optional[str] = None
    planned_winner_id: Optional[str] = None
    planned_finish: Optional[str] = Field(default=None, max_length=30)
    # Promo / Angle fields
    wrestler_id: Optional[str] = None
    target_wrestler_id: Optional[str] = None
    promo_type: Optional[str] = Field(default=None, pattern=r"^(in_ring|backstage|interview)$")
    turn_wrestler_id: Optional[str] = None
    turn_alignment: Optional[Literal["face", "heel"]] = None
    angle_kind: Optional[Literal["backstage", "interview", "attack", "signing", "betrayal", "celebration"]] = None
    partners: Optional[List[str]] = Field(default=None, max_length=5)
    against: Optional[List[str]] = Field(default=None, max_length=4)
    ends: Optional[Literal["clean", "brawl"]] = None
    surprise: Optional[bool] = None
    description: Optional[str] = Field(default=None, max_length=300)
    planned_duration_minutes: Optional[int] = Field(default=None, ge=1, le=60)


class MatchResultResponse(BaseModel):
    id: str
    match_type: str
    stipulation: Optional[str]
    is_title_match: bool
    winner_id: Optional[str]
    finish_type: Optional[str]
    finish_description: Optional[str]
    match_rating: Optional[float]
    crowd_heat: int
    duration_minutes: Optional[int]
    is_completed: bool
    participants: List[MatchParticipantSummary] = []

    model_config = ConfigDict(from_attributes=True)


class ShowMatchResult(MatchResultResponse):
    my_stars: Optional[Dict[str, Any]] = None  # None when you aren't in the world, so can't rate it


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
    wrestler_ids: List[str]
    wrestlers: List[str]
    rating: Optional[float] = None
    verdict: str


class HouseShowReport(BaseModel):
    """What a house show told you: which pairings work and who shook off ring rust."""
    region: Optional[str] = None
    rust_shaken_off: List[str] = []
    pairings: List[HousePairing] = []


class HypePackage(BaseModel):
    storyline_id: str
    name: str
    text: str
    source: str  # llm or template


class ShowCardResponse(BaseModel):
    show: ShowResponse
    segments: List[ShowSegmentResponse] = []
    # After a house show: the pairings tried and who shook off ring rust. Money stays private.
    house_report: Optional[HouseShowReport] = None
    # On a brand's show: the brand's name and who may be booked (its wrestlers plus anyone with no brand)
    brand_name: Optional[str] = None
    brand_wrestler_ids: Optional[List[str]] = None
    joint: Optional[JointShowInfo] = None
    # Before a pay-per-view: a "previously on" package for each feud settled on the card.
    hype: List[HypePackage] = []


class CardReorderRequest(BaseModel):
    segment_order: List[str] = Field(description="Segment IDs in the desired order")


# ---------------------------------------------------------------------------
# Promo
# ---------------------------------------------------------------------------

class PromoRequest(BaseModel):
    wrestler_id: str
    target_wrestler_id: Optional[str] = None
    promo_type: str = Field(default="in_ring", pattern=r"^(in_ring|backstage|interview)$")
    player_direction: Optional[str] = None  # What vibe/angle to go for
    player_content: Optional[str] = None   # Full player-written promo


class PromoResponse(BaseModel):
    id: str
    wrestler_id: str
    target_wrestler_id: Optional[str]
    content: str
    promo_type: str
    crowd_reaction: Optional[str]
    heat_generated: int
    quality_rating: Optional[float]
    game_date: Optional[str]
    is_player_written: bool
    judge_score: Optional[float] = None
    judge_reason: Optional[str] = None
    judge_source: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Managers & Valets
# ---------------------------------------------------------------------------

class ManagerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    real_name: Optional[str] = Field(default=None, max_length=100)
    gender: str = Field(default="male", pattern=r"^(male|female|non_binary)$")
    alignment: str = Field(default="heel", pattern=r"^(face|heel|tweener)$")
    archetype: str = Field(
        default="scheming_manager",
        pattern=r"^(scheming_manager|corporate_suit|flamboyant_mouthpiece|enforcer_type|old_school)$"
    )
    personality_traits: List[str] = Field(default_factory=list)
    catchphrase: Optional[str] = Field(default=None, max_length=200)


class ManagerResponse(BaseModel):
    id: str
    world_id: str
    federation_id: Optional[str]
    name: str
    real_name: Optional[str]
    gender: str
    alignment: str
    archetype: str
    personality_traits: List[str]
    catchphrase: Optional[str]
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
    contract_started: Optional[str]
    is_active: bool
    manager_name: Optional[str] = None
    client_name: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Stables / Factions
# ---------------------------------------------------------------------------

class StableCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    short_name: Optional[str] = Field(default=None, max_length=20)
    alignment: str = Field(default="heel", pattern=r"^(face|heel|tweener)$")
    catchphrase: Optional[str] = Field(default=None, max_length=200)
    group_finisher_name: Optional[str] = Field(default=None, max_length=100)
    founding_member_ids: List[str] = Field(min_length=2)
    leader_id: str
    manager_id: Optional[str] = None


class StableMemberResponse(BaseModel):
    wrestler_id: str
    wrestler_name: Optional[str] = None
    role: str
    loyalty: int
    influence: int
    joined_date: Optional[str]
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class StableResponse(BaseModel):
    id: str
    world_id: str
    federation_id: str
    name: str
    short_name: Optional[str]
    alignment: str
    catchphrase: Optional[str]
    group_finisher_name: Optional[str]
    heat: int
    prestige: int
    dominance: int
    cohesion: int
    manager_id: Optional[str]
    manager_name: Optional[str] = None
    formed_date: Optional[str]
    is_active: bool
    members: List[StableMemberResponse] = []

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
    name: Optional[str] = Field(default=None, max_length=100)
    short_name: Optional[str] = Field(default=None, max_length=20)
    alignment: Optional[str] = Field(default=None, pattern=r"^(face|heel|tweener)$")
    catchphrase: Optional[str] = Field(default=None, max_length=200)
    group_finisher_name: Optional[str] = Field(default=None, max_length=100)


class FeudBeat(BaseModel):
    date: str
    kind: str  # start, promo, angle, turn, match, end
    text: str
    rating: Optional[float] = None
    match_id: Optional[str] = None
    show_id: Optional[str] = None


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
    world_id: Optional[str] = None
    name: str
    status: str
    heat: int
    storyline_type: str
    federation_id: Optional[str] = None
    description: Optional[str] = None
    planned_blowoff: Optional[str] = None
    resolution: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    sides: List[FeudSide]
    participants: List[Dict[str, Any]] = []
    record: Dict[str, int]  # wins per wrestler id, plus "no_winner"
    beats: List[FeudBeat]
    packages: List[FeudPackage] = []
    can_edit: bool = False
    plan: Optional[Dict[str, Any]] = None
