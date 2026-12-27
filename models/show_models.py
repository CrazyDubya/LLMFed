"""
Show and match models: shows, segments, matches, match participants,
match events, promos, and narrative/news logs.
"""

from sqlalchemy import (
    Column, String, Integer, Float, DateTime, JSON, ForeignKey, Text, Boolean,
    Index, UniqueConstraint, false,
)
from sqlalchemy.orm import deferred, relationship
from datetime import datetime, timezone

from models.db_models import Base
from models.ids import new_id


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


# ---------------------------------------------------------------------------
# Shows & Segments
# ---------------------------------------------------------------------------

class ShowDB(Base):
    """A wrestling show/event."""
    __tablename__ = "shows"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    show_type = Column(String(20), default="weekly")
    venue = Column(String(100), nullable=True)
    region = Column(String(50), nullable=True)
    venue_cost = Column(Float, nullable=True)
    capacity = Column(Integer, default=5000)
    attendance = Column(Integer, nullable=True)
    game_date = Column(String(10), nullable=False)  # In-game date
    is_completed = Column(Boolean, default=False)
    is_canceled = Column(Boolean, nullable=False, default=False, server_default=false())
    overall_rating = Column(Float, nullable=True)  # 0-5 stars average
    tv_rating = Column(Float, nullable=True)
    gate_revenue = Column(Float, nullable=True)
    ppv_buys = Column(Integer, nullable=True)
    audience_impact = Column(JSON(none_as_null=True), nullable=True)
    # Viewers segment by segment on a TV show (game_service.quarter_hours).
    quarter_hours = Column(JSON(none_as_null=True), nullable=True)
    # Set while the show runs live, segment by segment (game_service.live_show_service)
    live_state = Column(JSON(none_as_null=True), nullable=True)
    # The brand whose weekly show this is (game_service.brand_service). None: the whole roster.
    brand_id = Column(String, nullable=True, index=True)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)

    world = relationship("WorldDB", back_populates="shows")
    federation = relationship("GameFederationDB", back_populates="shows")
    segments = relationship("ShowSegmentDB", back_populates="show",
                            order_by="ShowSegmentDB.position", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_shows_world_date", "world_id", "game_date"),
        Index("ix_shows_world_completed", "world_id", "is_completed"),
    )


class ShowPresetDB(Base):
    __tablename__ = "show_presets"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False)
    federation_id = Column(String, ForeignKey("game_federations.id", ondelete="CASCADE"), nullable=False)
    name = Column(String(100), nullable=False)
    show_type = Column(String(20), nullable=False)
    venue = Column(String(100), nullable=True)
    region = Column(String(50), nullable=True)
    capacity = Column(Integer, nullable=False)
    slots = Column(JSON, nullable=False)

    __table_args__ = (Index("ix_show_presets_world_federation", "world_id", "federation_id"),)


class ShowSegmentDB(Base):
    """A segment within a show (match, promo, backstage, etc.)."""
    __tablename__ = "show_segments"

    id = Column(String, primary_key=True, default=_uuid)
    show_id = Column(String, ForeignKey("shows.id"), nullable=False, index=True)
    position = Column(Integer, nullable=False)  # Order in the show
    segment_type = Column(String(20), nullable=False)  # match, promo, backstage, etc.
    match_id = Column(String, ForeignKey("matches.id"), nullable=True, index=True)
    promo_id = Column(String, ForeignKey("promos.id"), nullable=True, index=True)
    promo_turn_wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=True)
    promo_turn_alignment = Column(String(20), nullable=True)
    promo_turn_result = Column(Text, nullable=True)
    # On a joint supershow, the guest promotion's segments; empty means the show's own promotion.
    booked_by_federation_id = Column(String, nullable=True)
    slot = Column(JSON(none_as_null=True), nullable=True)
    # Angle segments (backstage, interview, angle): {kind, wrestler_id, target_wrestler_id}.
    angle = Column(JSON(none_as_null=True), nullable=True)
    description = Column(Text, nullable=True)  # For non-match/promo segments
    planned_duration_minutes = Column(Integer, default=15)
    actual_duration_minutes = Column(Integer, nullable=True)
    rating = Column(Float, nullable=True)
    crowd_reaction = Column(String(50), nullable=True)  # pop, heat, silence, mixed
    notes = Column(Text, nullable=True)  # Booker's notes
    is_completed = Column(Boolean, default=False)

    show = relationship("ShowDB", back_populates="segments")
    match = relationship("MatchDB", back_populates="segment", uselist=False)
    promo = relationship("PromoDB", back_populates="segment", uselist=False)


# ---------------------------------------------------------------------------
# Matches
# ---------------------------------------------------------------------------

class MatchDB(Base):
    """A wrestling match within a show."""
    __tablename__ = "matches"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    match_type = Column(String(30), default="singles")
    stipulation = Column(String(100), nullable=True)  # No DQ, Title Match, etc.
    is_title_match = Column(Boolean, default=False)
    championship_id = Column(String, ForeignKey("championships.id"), nullable=True, index=True)
    winner_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=True, index=True)
    finish_type = Column(String(30), nullable=True)
    finish_description = Column(Text, nullable=True)
    referee_id = Column(String, nullable=True, index=True)  # who refereed it (referees.id)
    match_rating = Column(Float, nullable=True)  # 0.0 - 5.0 stars
    crowd_heat = Column(Integer, default=50)  # Final crowd heat level
    duration_minutes = Column(Integer, nullable=True)
    is_completed = Column(Boolean, default=False)
    # Detailed simulation data
    # Tick-by-tick events. Nearly all of a match's bytes, and only a replay reads it, so it loads when asked for.
    simulation_log = deferred(Column(JSON, default=list))
    # Booth lines for the highlight spots (game_service.commentary_service)
    commentary = Column(JSON(none_as_null=True), nullable=True)
    # Match-level notes for screens: how it moved a belt, what the crowd thought.
    notes = Column(JSON(none_as_null=True), nullable=True)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)

    participants = relationship("MatchParticipantDB", back_populates="match",
                                order_by="MatchParticipantDB.id", cascade="all, delete-orphan")
    events = relationship("MatchEventDB", back_populates="match",
                          order_by="MatchEventDB.tick", cascade="all, delete-orphan")
    segment = relationship("ShowSegmentDB", back_populates="match", uselist=False)


class MatchParticipantDB(Base):
    """A wrestler's participation in a match."""
    __tablename__ = "match_participants"

    id = Column(Integer, primary_key=True, autoincrement=True)
    match_id = Column(String, ForeignKey("matches.id"), nullable=False, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False, index=True)
    role = Column(String(20), default="competitor")  # competitor, manager, referee, enforcer
    team = Column(Integer, nullable=True)  # Team number for tag matches
    is_winner = Column(Boolean, default=False)
    performance_rating = Column(Float, nullable=True)

    match = relationship("MatchDB", back_populates="participants")
    wrestler = relationship("GameWrestlerDB", back_populates="match_participations")

    @property
    def booked_team(self):
        """Team as booked; older unplayed tag bookings stored each wrestler's input position (0-3)."""
        match = self.match
        if (match.match_type == "tag_team" and not match.is_completed and len(match.participants) == 4
                and {p.team for p in match.participants} == {0, 1, 2, 3}):
            return self.team // 2
        return self.team


class MatchEventDB(Base):
    """A single event within a match (move, reversal, highspot, etc.)."""
    __tablename__ = "match_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    match_id = Column(String, ForeignKey("matches.id"), nullable=False, index=True)
    tick = Column(Integer, nullable=False)
    acting_wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=True)
    target_wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=True)
    event_type = Column(String(30), nullable=False)  # move, reversal, highspot, finish, etc.
    description = Column(Text, nullable=False)
    crowd_reaction = Column(Text, nullable=True)
    heat_change = Column(Integer, default=0)
    momentum_change = Column(Integer, default=0)
    damage = Column(Integer, default=0)

    match = relationship("MatchDB", back_populates="events")


# ---------------------------------------------------------------------------
# Promos
# ---------------------------------------------------------------------------

class PromoDB(Base):
    """An in-character promo/speech segment."""
    __tablename__ = "promos"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False, index=True)
    content = Column(Text, nullable=False)  # The promo text (LLM generated or player written)
    target_wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=True)
    promo_type = Column(String(30), default="in_ring")  # in_ring, backstage, interview
    crowd_reaction = Column(String(30), nullable=True)
    heat_generated = Column(Integer, default=0)
    quality_rating = Column(Float, nullable=True)  # 0-5
    game_date = Column(String(10), nullable=True)
    is_player_written = Column(Boolean, default=False)
    player_direction = Column(Text, nullable=True)  # Player's general direction for AI
    # What the promo judge made of the words (player-written promos only):
    # a 0-5 content score, a one-line reason, and "rules" or "llm".
    judge_score = Column(Float, nullable=True)
    judge_reason = Column(Text, nullable=True)
    judge_source = Column(String(10), nullable=True)
    created_at = Column(DateTime, default=_utc_now)

    wrestler = relationship("GameWrestlerDB", back_populates="promos",
                            foreign_keys="PromoDB.wrestler_id")
    target_wrestler = relationship("GameWrestlerDB",
                                   foreign_keys="PromoDB.target_wrestler_id")
    segment = relationship("ShowSegmentDB", back_populates="promo", uselist=False)


class PromoBattleDB(Base):
    """Two wrestlers trade promos and a judge picks the winner on the words.

    open: the challenger has spoken and the opponent's side may answer.
    judged: both promos are in and a winner (or a draw) is set.
    expired: nobody answered in time; the challenger takes the win by default.
    """
    __tablename__ = "promo_battles"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    challenger_wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False)
    opponent_wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False)
    challenger_promo_id = Column(String, ForeignKey("promos.id"), nullable=False)
    response_promo_id = Column(String, ForeignKey("promos.id"), nullable=True)
    status = Column(String(20), nullable=False, default="open")
    challenger_score = Column(Float, nullable=True)
    opponent_score = Column(Float, nullable=True)
    winner_wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=True)
    verdict = Column(Text, nullable=True)
    effects = Column(JSON, nullable=True)
    started_tick = Column(Integer, nullable=False, default=0)
    expires_tick = Column(Integer, nullable=False, default=0)
    game_date = Column(String(10), nullable=True)
    created_at = Column(DateTime, default=_utc_now)

    challenger_promo = relationship("PromoDB", foreign_keys=[challenger_promo_id])
    response_promo = relationship("PromoDB", foreign_keys=[response_promo_id])

    __table_args__ = (Index("ix_promo_battles_world_status", "world_id", "status"),)


class PickemPickDB(Base):
    """Someone's call on who wins a match on an upcoming show.

    Scored once the show runs: right, wrong, or void when the match ends with
    no winner or the show is called off. Calling an underdog scores double.
    """
    __tablename__ = "pickem_picks"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    show_id = Column(String, ForeignKey("shows.id"), nullable=False, index=True)
    match_id = Column(String, ForeignKey("matches.id"), nullable=False, index=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False)
    underdog = Column(Boolean, nullable=False, default=False)
    result = Column(String(10), nullable=True)  # right, wrong, void; None until the show runs
    points = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)

    __table_args__ = (UniqueConstraint("match_id", "user_id", name="uq_pickem_picks_match_user"),)


# ---------------------------------------------------------------------------
# Player Actions (the queue)
# ---------------------------------------------------------------------------

class PlayerActionDB(Base):
    """A player's queued decision awaiting world tick processing."""
    __tablename__ = "player_actions"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    player_id = Column(String, ForeignKey("players.id"), nullable=False, index=True)
    action_type = Column(String(30), nullable=False)
    action_data = Column(JSON, nullable=False)  # Payload specific to action type
    status = Column(String(20), default="pending")
    result = Column(JSON, nullable=True)
    submitted_at = Column(DateTime, default=_utc_now)
    processed_at = Column(DateTime, nullable=True)

    __table_args__ = (
        Index("ix_player_actions_pending", "world_id", "status"),
    )


# ---------------------------------------------------------------------------
# Narrative & History
# ---------------------------------------------------------------------------

class GameNarrativeLogDB(Base):
    """World event log - what happened in the game world."""
    __tablename__ = "game_narrative_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    game_date = Column(String(10), nullable=False)
    tick = Column(Integer, nullable=False)
    event_type = Column(String(30), nullable=False)  # match, promo, signing, injury, etc.
    description = Column(Text, nullable=False)
    involved_entities = Column(JSON, default=list)  # List of wrestler/federation IDs
    importance = Column(Integer, default=5)  # 1-10 scale for filtering
    created_at = Column(DateTime, default=_utc_now)

    world = relationship("WorldDB", back_populates="narrative_logs")

    __table_args__ = (
        Index("ix_narrative_world_date", "world_id", "game_date"),
    )


class WorldNewsDB(Base):
    """LLM-generated news articles about the wrestling world."""
    __tablename__ = "world_news"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    headline = Column(String(200), nullable=False)
    body = Column(Text, nullable=False)
    category = Column(String(30), default="general")  # results, rumors, injury, business
    game_date = Column(String(10), nullable=False)
    is_kayfabe = Column(Boolean, default=True)  # In-character vs "dirt sheet"
    source = Column(String(50), default="Turnbuckle Wire")
    related_entities = Column(JSON, default=list)
    created_at = Column(DateTime, default=_utc_now)

    world = relationship("WorldDB", back_populates="world_news")
