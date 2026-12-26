"""
Federation models: federations, PPV events, booking visions, wrestler pushes, talent offers.
"""

from sqlalchemy import (
    Column, String, Integer, Float, DateTime, JSON, ForeignKey, Text, Boolean,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from datetime import datetime, timezone

from models.db_models import Base
from models.ids import new_id


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


# ---------------------------------------------------------------------------
# Federations (game-level, distinct from legacy FederationDB)
# ---------------------------------------------------------------------------

class GameFederationDB(Base):
    """A wrestling federation/promotion in the game world."""
    __tablename__ = "game_federations"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    short_name = Column(String(10), nullable=True)
    description = Column(Text, nullable=True)
    is_npc = Column(Boolean, default=True)  # AI-controlled unless player owns it
    prestige = Column(Integer, default=50)  # 0-100 scale
    budget = Column(Float, default=100000.0)
    weekly_revenue = Column(Float, default=0.0)
    weekly_expenses = Column(Float, default=0.0)
    tv_deal_value = Column(Float, default=0.0)
    home_region = Column(String(50), default="Northeast")
    style = Column(String(50), default="Sports Entertainment")  # Strong style, lucha, etc.
    founded_date = Column(String(10), nullable=True)  # In-game date
    market_share = Column(Float, default=0.0)  # Percentage of total viewership
    momentum = Column(Integer, default=50)  # 0-100, how "hot" the fed is
    fanbase_loyalty = Column(Integer, default=50)  # 0-100, how loyal the audience is (affects floor)
    regional_strength = Column(JSON, default=dict)  # {region: 0-100} strength per market
    fan_base_snapshot = Column(JSON, nullable=True)  # Serialized fan_service.FanBase (segments, satisfaction, merch)
    is_active = Column(Boolean, default=True)
    ai_personality = Column(JSON, default=dict)  # LLM personality traits for NPC booking
    # --- Kayfabe Profile ---
    kayfabe_strictness = Column(Integer, default=50)  # 0-100, how strictly kayfabe is enforced
    allows_worked_shoots = Column(Boolean, default=True)  # Whether worked shoots are permitted
    social_media_policy = Column(String(20), default="guided")  # strict_kayfabe, guided, free
    # How the locker room is run (game_service.culture_service): balanced, strict, family, cutthroat
    locker_culture = Column(String(12), nullable=False, default="balanced", server_default="balanced")
    # The announce team (game_service.commentary_service), made on first use
    commentary_team = Column(JSON(none_as_null=True), nullable=True)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)

    world = relationship("WorldDB", back_populates="federations")
    talent_offers = relationship("TalentOfferDB", back_populates="federation")
    owner_player = relationship("PlayerDB", back_populates="federation",
                                foreign_keys="PlayerDB.federation_id", uselist=False)
    contracts = relationship("ContractDB", back_populates="federation")
    shows = relationship("ShowDB", back_populates="federation")
    championships = relationship("ChampionshipDB", back_populates="federation")

    __table_args__ = (
        UniqueConstraint("world_id", "name", name="uq_federation_name_world"),
    )


# ---------------------------------------------------------------------------
# Business office (game_service.business_office)
# ---------------------------------------------------------------------------

class FederationBusinessDB(Base):
    """A promotion's business settings: ticket and production levers, TV talks, sponsors."""
    __tablename__ = "federation_business"

    id = Column(String, primary_key=True, default=_uuid)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, unique=True)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    ticket_level = Column(String(10), nullable=False, default="standard")  # cheap, standard, premium
    production_level = Column(String(10), nullable=False, default="standard")  # lean, standard, lavish
    # Medical staff (game_service.medical_service): none, basic, good, elite
    medical_level = Column(String(10), nullable=False, default="none", server_default="none")
    # The signed TV deal: {"network", "weekly_fee", "until_tick", "min_rating"}
    tv_contract = Column(JSON(none_as_null=True), nullable=True)
    # Open talks: {"network", "offer", "ask", "round", "exec_line", "opened_tick"}
    tv_talks = Column(JSON(none_as_null=True), nullable=True)
    # Signed sponsors and offers on the table: [{"id", "name", "kind", "weekly", "status", ...}]
    sponsors = Column(JSON, default=list)
    # Last week's money, line by line, for the office screen.
    last_week = Column(JSON(none_as_null=True), nullable=True)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)


# ---------------------------------------------------------------------------
# Merchandise by wrestler (game_service.merch_service)
# ---------------------------------------------------------------------------

class MerchSalesDB(Base):
    """One wrestler's merch sales for one promotion in one month, and their cut."""
    __tablename__ = "merch_sales"
    __table_args__ = (UniqueConstraint("federation_id", "wrestler_id", "month", name="uq_merch_month"),)

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False, index=True)
    month = Column(String(7), nullable=False)  # YYYY-MM
    revenue = Column(Float, nullable=False, default=0.0)
    cut = Column(Float, nullable=False, default=0.0)  # paid to the wrestler from merchandise_split
    shows = Column(Integer, nullable=False, default=0)  # shows they worked that month
    created_at = Column(DateTime, default=_utc_now)


# ---------------------------------------------------------------------------
# Scouting shortlist
# ---------------------------------------------------------------------------

class ScoutingShortlistEntryDB(Base):
    """A free agent bookmarked by a federation."""
    __tablename__ = "scouting_shortlist_entries"

    id = Column(String, primary_key=True, default=_uuid)
    federation_id = Column(String, ForeignKey("game_federations.id", ondelete="CASCADE"), nullable=False)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id", ondelete="CASCADE"), nullable=False)
    # How closely the promotion has scouted them, 0 to 3 (game_service.scouting_service).
    scout_level = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime, nullable=False, default=_utc_now)

    __table_args__ = (
        UniqueConstraint("federation_id", "wrestler_id", name="uq_scouting_shortlist_federation_wrestler"),
    )


# ---------------------------------------------------------------------------
# Talent Offers (Inter-Federation)
# ---------------------------------------------------------------------------

class TalentOfferDB(Base):
    """A contract offer from a federation to a wrestler (poaching/signing)."""
    __tablename__ = "talent_offers"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False, index=True)
    salary_offered = Column(Float, default=2000.0)
    contract_length_weeks = Column(Integer, default=52)
    status = Column(String(20), default="pending")  # pending, accepted, rejected, expired
    offered_date = Column(String(10), nullable=False)
    expires_date = Column(String(10), nullable=True)
    source_contract_id = Column(String, nullable=True)
    buyout_fee = Column(Float, nullable=True)
    outcome = Column(Text, nullable=True)
    created_at = Column(DateTime, default=_utc_now)

    federation = relationship("GameFederationDB", back_populates="talent_offers")


# ---------------------------------------------------------------------------
# Promoter Vision & Booking Plans
# ---------------------------------------------------------------------------

class PPVEventDB(Base):
    """A planned or completed PPV event on a federation's annual calendar.

    PPVs are the destination -- weekly TV exists to build toward them.
    Created at world gen for the full year, then rolled forward annually.
    """
    __tablename__ = "ppv_events"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    name = Column(String(100), nullable=False)  # "WrestleMania", "SummerSlam", etc.
    theme = Column(String(50), nullable=True)  # tournament, grudge_matches, showcase, etc.
    scheduled_date = Column(String(10), nullable=False)  # YYYY-MM-DD
    is_crown_jewel = Column(Boolean, default=False)  # The big one (WrestleMania equivalent)
    brand_id = Column(String, nullable=True, index=True)  # a brand-only PPV uses only that brand's roster
    is_completed = Column(Boolean, default=False)
    show_id = Column(String, ForeignKey("shows.id"), nullable=True)  # Linked when show is created
    capacity = Column(Integer, default=10000)
    venue = Column(String(100), nullable=True)

    # Penciled-in main event (may change)
    planned_main_event = Column(JSON, default=dict)  # {wrestler_ids: [], title_id: str, storyline_id: str}
    # [{wrestler_ids, title_id, match_type, storyline_id, status: "penciled"|"ink"}]
    planned_matches = Column(JSON, default=list)

    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)


class BookingVisionDB(Base):
    """A federation's strategic booking vision -- the promoter's master plan.

    This is the 'big picture': identity, goals, who to push, what the
    crown jewel PPV should look like. NPC feds get one at world gen;
    player feds get a suggested one they can edit.
    """
    __tablename__ = "booking_visions"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, unique=True)

    # Strategic identity
    identity = Column(String(200), nullable=True)  # "The workrate company", "Sports entertainment empire"
    long_term_goal = Column(String(200), nullable=True)  # "Become #1 federation", "Dominate the Southeast"
    crown_jewel_vision = Column(JSON, default=dict)  # {main_event_dream: str, theme: str, ideal_wrestlers: []}

    # Push tiers -- who the promoter sees at each level
    push_tiers = Column(JSON, default=dict)
    # Structure: {
    #   "main_event": [wrestler_id, ...],
    #   "upper_midcard": [wrestler_id, ...],
    #   "midcard": [wrestler_id, ...],
    #   "lower_card": [wrestler_id, ...],
    #   "jobber": [wrestler_id, ...],
    #   "developmental": [wrestler_id, ...],
    # }

    # Wrestler trajectories -- planned direction for specific wrestlers
    trajectories = Column(JSON, default=dict)
    # Structure: {wrestler_id: {
    #   "direction": "rising"|"established"|"transitional"|"cooling_off",
    #   "target_tier": "main_event",
    #   "target_date": "2026-06-01",  # When they should arrive
    #   "notes": "Next big babyface",
    #   "status": "penciled"|"ink",
    # }}

    # Title pipelines -- who's next for each belt
    title_pipelines = Column(JSON, default=dict)
    # Structure: {championship_id: {
    #   "current_holder": wrestler_id,
    #   "planned_reign_weeks": 16,
    #   "next_challengers": [wrestler_id, wrestler_id],
    #   "dream_match": {wrestler_ids: [], ppv_event_id: str},
    # }}

    # Planned feuds/storylines that haven't started yet
    planned_storylines = Column(JSON, default=list)
    # [{wrestler_ids: [], type: "feud"|"betrayal", target_ppv_id: str, status: "penciled"|"ink"}]

    # Adaptation log -- what changed and why
    adaptation_log = Column(JSON, default=list)
    # [{date: str, change: str, reason: str}]

    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)


class WrestlerPushDB(Base):
    """Tracks a wrestler's current push status and trajectory within a federation.

    Separate from BookingVisionDB for efficient querying -- 'who are my main eventers?'
    """
    __tablename__ = "wrestler_pushes"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False, index=True)

    # main_event, upper_midcard, midcard, lower_card, jobber, developmental
    push_tier = Column(String(20), default="midcard")
    direction = Column(String(20), default="established")  # rising, established, transitional, cooling_off
    confidence = Column(Integer, default=50)  # 0-100, how confident the booker is in this push
    protected = Column(Boolean, default=False)  # Protected wrestlers don't job clean
    weeks_at_tier = Column(Integer, default=0)  # How long they've been at current tier

    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)

    __table_args__ = (
        UniqueConstraint("federation_id", "wrestler_id", name="uq_push_fed_wrestler"),
    )


# ---------------------------------------------------------------------------
# Contract renewals
# ---------------------------------------------------------------------------

class ContractRenewalDB(Base):
    """Talks to extend a contract that is about to run out.

    One row per contract end date (a renewed contract can come up again later).
    It opens when the contract is within the renewal
    window and ends ``signed`` (the contract is extended), ``walked`` (the
    wrestler will leave when it runs out), ``released`` (the federation lets
    them go) or ``lapsed`` (the end date came with no deal).
    """
    __tablename__ = "contract_renewals"
    __table_args__ = (UniqueConstraint("contract_id", "deadline", name="uq_contract_renewals_contract_deadline"),)

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    contract_id = Column(String, ForeignKey("contracts.id"), nullable=False)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    # open, offered, countered, signed, walked, released, lapsed
    status = Column(String(20), nullable=False, default="open")
    current_salary = Column(Float, nullable=False)
    ask_salary = Column(Float, nullable=False)  # what the wrestler wants per week
    offer_salary = Column(Float, nullable=True)  # the federation's latest offer
    counter_salary = Column(Float, nullable=True)  # the other side's latest counter
    offer_clauses = Column(JSON(none_as_null=True), nullable=True)  # clauses in the promoter's latest offer
    length_weeks = Column(Integer, nullable=False, default=52)
    offers_made = Column(Integer, nullable=False, default=0)
    deadline = Column(String(10), nullable=False)  # the contract's end date
    opened_date = Column(String(10), nullable=False)
    closed_date = Column(String(10), nullable=True)
    outcome = Column(Text, nullable=True)
    agent_line = Column(Text, nullable=True)  # the wrestler's agent, in character, on their latest counter
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)


class OwnerTargetDB(Base):
    """A quarter's targets from the board for a player-run promotion (game_service.owner_target_service).

    ``targets`` holds the goals set when the quarter opened; ``results`` the
    actual figures and which goals were met once the quarter is graded.
    """
    __tablename__ = "owner_targets"
    __table_args__ = (UniqueConstraint("federation_id", "quarter", name="uq_owner_targets_federation_quarter"),)

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    quarter = Column(String(7), nullable=False)  # e.g. 2026-Q2
    starts_on = Column(String(10), nullable=False)
    ends_on = Column(String(10), nullable=False)
    start_budget = Column(Float, nullable=False, default=0.0)
    targets = Column(JSON, nullable=False, default=dict)
    status = Column(String(10), nullable=False, default="open")  # open, graded
    results = Column(JSON(none_as_null=True), nullable=True)
    reward = Column(Float, nullable=True)
    verdict = Column(Text, nullable=True)
    graded_on = Column(String(10), nullable=True)
    created_at = Column(DateTime, default=_utc_now)


class DebutVignetteDB(Base):
    """A run of vignettes building to a new signing's debut (game_service.vignette_service)."""
    __tablename__ = "debut_vignettes"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False, index=True)
    started_on = Column(String(10), nullable=False)
    weeks = Column(Integer, nullable=False)
    aired = Column(Integer, nullable=False, default=0)
    anticipation = Column(Integer, nullable=False, default=0)
    status = Column(String(10), nullable=False, default="running")  # running, debuted, returned, canceled
    kind = Column(String(10), nullable=False, default="debut", server_default="debut")  # debut, return
    ended_on = Column(String(10), nullable=True)
    pop_gain = Column(Integer, nullable=True)
    log = Column(JSON(none_as_null=True), nullable=True)  # one entry per show that aired one
    created_at = Column(DateTime, default=_utc_now)


class CelebrityAppearanceDB(Base):
    """A fictional celebrity booked on a show (game_service.celebrity_service)."""
    __tablename__ = "celebrity_appearances"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    show_id = Column(String, ForeignKey("shows.id"), nullable=False, index=True)
    celebrity = Column(String(40), nullable=False)  # a key in celebrity_service.POOL
    role = Column(String(20), nullable=False)  # ringside, involved, wrestles
    fee = Column(Float, nullable=False)
    status = Column(String(10), nullable=False, default="booked")  # booked, appeared, canceled
    # Wrestling: partner_id, trainer_id, since, then match_id, skill and embarrassed once it's happened.
    plan = Column(JSON(none_as_null=True), nullable=True)
    outcome = Column(JSON(none_as_null=True), nullable=True)
    created_at = Column(DateTime, default=_utc_now)


class RefereeDB(Base):
    """One of a promotion's referees (game_service.referee_service, core_engine.referees)."""
    __tablename__ = "referees"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    trait = Column(String(20), nullable=False)  # strict, lenient, slow_count
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=_utc_now)


class FinanceWeekDB(Base):
    """One promotion's money for one week, line by line (game_service.finance_service)."""
    __tablename__ = "finance_weeks"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    week_ending = Column(String(10), nullable=False)
    lines = Column(JSON, nullable=False, default=dict)  # category -> amount; costs are negative
    net = Column(Float, nullable=False, default=0.0)
    budget_after = Column(Float, nullable=True)
    created_at = Column(DateTime, default=_utc_now)
