"""
Core world models: users, players, worlds, and world state.
"""

from sqlalchemy import (
    Column, String, Integer, DateTime, JSON, ForeignKey, Text, Boolean, LargeBinary, UniqueConstraint,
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
# Users & Players
# ---------------------------------------------------------------------------

class UserDB(Base):
    """User account for authentication."""
    __tablename__ = "users"

    # Roles: admin, owner, player, viewer
    VALID_ROLES = ("admin", "owner", "player", "viewer")

    id = Column(String, primary_key=True, default=_uuid)
    email = Column(String(255), nullable=False, unique=True, index=True)
    username = Column(String(50), nullable=False, unique=True, index=True)
    password_hash = Column(String(255), nullable=False)
    display_name = Column(String(100), nullable=True)
    role = Column(String(20), nullable=False, default="player")
    # Stores the lowercase 64-character SHA-256 hex digest of the user's API key.
    api_key = Column(String(64), nullable=True, unique=True, index=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)

    players = relationship("PlayerDB", back_populates="user", cascade="all, delete-orphan")


class PlayerDB(Base):
    """A user's game identity within a world."""
    __tablename__ = "players"

    id = Column(String, primary_key=True, default=_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    player_type = Column(String(20), nullable=False)  # promoter, wrestler or manager
    # If promoter, links to a federation. If wrestler, links to a wrestler character.
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=True, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=True, index=True)
    manager_id = Column(String, ForeignKey("managers.id"), nullable=True)
    is_active = Column(Boolean, default=True)
    # The world tick this player last caught up to (game_service.away_digest_service).
    last_seen_tick = Column(Integer, nullable=True)
    # Cached opener for the away digest: {since_tick, until_tick, opener, written_by_ai}.
    away_digest = Column(JSON(none_as_null=True), nullable=True)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)

    user = relationship("UserDB", back_populates="players")
    world = relationship("WorldDB", back_populates="players")
    federation = relationship("GameFederationDB", back_populates="owner_player", foreign_keys=[federation_id])
    wrestler = relationship("GameWrestlerDB", back_populates="player", foreign_keys=[wrestler_id])

    __table_args__ = (
        UniqueConstraint("user_id", "world_id", name="uq_player_user_world"),
    )


# ---------------------------------------------------------------------------
# World
# ---------------------------------------------------------------------------

class WorldDB(Base):
    """A game world instance (single-player or multiplayer)."""
    __tablename__ = "worlds"

    id = Column(String, primary_key=True, default=_uuid)
    name = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    is_multiplayer = Column(Boolean, default=False)
    max_players = Column(Integer, default=1)
    # The user who runs the world: hands out invites, and in a multiplayer world
    # decides when the day advances. Null only for a world nobody has joined yet.
    host_user_id = Column(String, nullable=True, index=True)  # a users.id
    current_game_date = Column(String(10), default="2026-01-01")  # YYYY-MM-DD in-game
    current_tick = Column(Integer, default=0)
    is_active = Column(Boolean, default=True)
    world_config = Column(JSON, default=dict)  # Difficulty, speed, etc.
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)

    players = relationship("PlayerDB", back_populates="world")
    federations = relationship("GameFederationDB", back_populates="world")
    wrestlers = relationship("GameWrestlerDB", back_populates="world")
    shows = relationship("ShowDB", back_populates="world")
    storylines = relationship("StorylineDB", back_populates="world")
    championships = relationship("ChampionshipDB", back_populates="world")
    world_state = relationship("WorldStateDB", back_populates="world", cascade="all, delete-orphan")
    narrative_logs = relationship("GameNarrativeLogDB", back_populates="world")
    world_news = relationship("WorldNewsDB", back_populates="world")


class WorldInviteDB(Base):
    """A code the host hands out so someone else can join their world."""
    __tablename__ = "world_invites"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    code = Column(String(32), nullable=False, unique=True, index=True)
    created_by_user_id = Column(String, ForeignKey("users.id"), nullable=True)
    expires_at = Column(DateTime, nullable=False)
    max_uses = Column(Integer, nullable=False, default=1)
    uses = Column(Integer, nullable=False, default=0)
    revoked_at = Column(DateTime, nullable=True)
    role = Column(String(10), nullable=False, default="player", server_default="player")  # player or watch
    created_at = Column(DateTime, default=_utc_now)


class WorldSpectatorDB(Base):
    """Someone watching a world: they follow it but play no part in it."""
    __tablename__ = "world_spectators"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    created_at = Column(DateTime, default=_utc_now)

    __table_args__ = (UniqueConstraint("world_id", "user_id", name="uq_world_spectators_world_user"),)


class BotSeatDB(Base):
    """An outside AI agent playing a promoter seat in one world.

    The host adds it; it gets its own player (and a federation) under a bot
    account nobody can sign in to, and a token that only works for that seat:
    reads in its world, and a short list of a promoter's moves for its own
    federation (see ``game_service.bot_seat_service.allowed``). Only a hash of
    the token is kept.
    """
    __tablename__ = "bot_seats"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, unique=True)
    player_id = Column(String, ForeignKey("players.id"), nullable=False)
    created_by_user_id = Column(String, ForeignKey("users.id"), nullable=True)
    name = Column(String(60), nullable=False)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    token_hint = Column(String(16), nullable=False)
    last_used_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=_utc_now)


class WorldStateDB(Base):
    """Key-value store for world-level state."""
    __tablename__ = "world_state"

    id = Column(Integer, primary_key=True, autoincrement=True)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    key = Column(String(100), nullable=False)
    value = Column(JSON, nullable=False)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)

    world = relationship("WorldDB", back_populates="world_state")

    __table_args__ = (
        UniqueConstraint("world_id", "key", name="uq_world_state_key"),
    )


class SnapshotDB(Base):
    """Durable compressed world-state checkpoint stored in the game database."""
    __tablename__ = "world_snapshots"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by_user_id = Column(String, ForeignKey("users.id"), nullable=True, index=True)
    name = Column(String(100), nullable=False, default="")
    description = Column(Text, nullable=False, default="")
    snapshot_type = Column(String(30), nullable=False, default="manual")
    world_name = Column(String(100), nullable=False, default="")
    game_date = Column(String(10), nullable=False, default="")
    tick = Column(Integer, nullable=False, default=0)
    size_bytes = Column(Integer, nullable=False, default=0)
    table_counts = Column(JSON, nullable=False, default=dict)
    wrestler_index = Column(JSON, nullable=True, default=None)
    data = Column(LargeBinary, nullable=False)
    created_at = Column(DateTime, nullable=False, default=_utc_now, index=True)


class ChatChannelDB(Base):
    """The group chat a world's host connected (game_service.chat_channel_service).

    The address is a password for the channel: checkpoints and exports leave this table out.
    """
    __tablename__ = "chat_channels"

    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), primary_key=True)
    url = Column(String(300), nullable=False)
    kinds = Column(JSON, nullable=False, default=list)
    posted = Column(JSON, nullable=False, default=list)  # ids of news already sent or passed over
    last_deadline = Column(String(40), nullable=True)
    failures = Column(Integer, nullable=False, default=0)
    stopped = Column(Text, nullable=True)  # why it stopped, for the host
    connected_by = Column(String, nullable=True)
    created_at = Column(DateTime, default=_utc_now)


class PuzzleScoreDB(Base):
    """One go at a day's booking puzzle (game_service.puzzle_service). It belongs to a person, not to a world."""
    __tablename__ = "puzzle_scores"
    __table_args__ = (UniqueConstraint("user_id", "day", "attempt", name="uq_puzzle_go"),)

    id = Column(String, primary_key=True, default=_uuid)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    day = Column(String(10), nullable=False, index=True)
    attempt = Column(Integer, nullable=False)
    score = Column(Integer, nullable=False)
    card = Column(JSON, nullable=False, default=list)  # five pairs of the day's wrestler ids, opener first
    created_at = Column(DateTime, default=_utc_now)


class GhostRunDB(Base):
    """A promotion's weeks that a rewind threw away (game_service.ghost_service).

    Checkpoints don't copy it, and it names its promotion without a foreign key: a rewind
    removes the promotion's row and puts it back with the same id.
    """
    __tablename__ = "ghost_runs"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    federation_id = Column(String, nullable=False, index=True)
    started_on = Column(String(10), nullable=False)
    ended_on = Column(String(10), nullable=False)
    weeks = Column(JSON, nullable=False, default=list)  # [{week, crowd, rating, money}], oldest first
    created_at = Column(DateTime, default=_utc_now)
