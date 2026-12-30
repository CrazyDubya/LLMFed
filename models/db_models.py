"""
SQLAlchemy database models for LLMFed.

These models define the database schema and relationships for the wrestling
federation simulator.
"""

from sqlalchemy import Column, String, Integer, DateTime, JSON, ForeignKey, Text, Index
from sqlalchemy.orm import DeclarativeBase, relationship
from datetime import datetime, timezone
import uuid


def _utc_now():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class AgentDB(Base):
    """SQLAlchemy model for the agents table."""
    __tablename__ = "agents"

    agent_id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, nullable=False, index=True)
    name = Column(String, nullable=False)
    role = Column(String, nullable=False, default="participant")
    gimmick_description = Column(Text, nullable=False)
    llm_config = Column(JSON, nullable=False)
    federation_id = Column(String, ForeignKey("federations.federation_id"), nullable=True)
    current_heat = Column(Integer, default=0)
    momentum = Column(Integer, default=0)
    webhook_url = Column(String, nullable=True)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)

    # Relationship to federation
    federation = relationship("FederationDB", back_populates="agents")


class FederationDB(Base):
    """SQLAlchemy model for the federations table."""
    __tablename__ = "federations"

    federation_id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String, nullable=False, unique=True)
    description = Column(Text, nullable=False)
    tier = Column(String, nullable=False, default="independent")
    owner_user_id = Column(String, nullable=False, index=True)
    webhook_url = Column(String, nullable=True)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)

    # Relationship to agents
    agents = relationship("AgentDB", back_populates="federation")


class AgentActionLogDB(Base):
    """Records an action an agent submitted in response to an event.

    Distinct from EngineRequestDB (which logs what the engine asked of an
    agent each tick) — this is the agent's own submitted response.
    """
    __tablename__ = "agent_action_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(String, nullable=False, index=True)
    agent_id = Column(String, nullable=False, index=True)
    target_agent_id = Column(String, nullable=True)
    chosen_action_id = Column(String, nullable=False)
    commentary = Column(Text, nullable=True)
    intensity = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=_utc_now)


class EngineRequestDB(Base):
    """SQLAlchemy model for engine requests."""
    __tablename__ = "engine_requests"

    id = Column(Integer, primary_key=True, autoincrement=True)
    request_id = Column(String, nullable=False, unique=True)
    agent_id = Column(String, nullable=False, index=True)
    due_tick = Column(Integer, nullable=False)
    context_json = Column(Text, nullable=False)
    status = Column(String, nullable=False, default="pending", index=True)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)


class NarrativeLogDB(Base):
    """SQLAlchemy model for narrative logs."""
    __tablename__ = "narrative_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    tick_id = Column(String, nullable=False)
    time_index = Column(Integer, nullable=False, index=True)
    agent_id = Column(String, nullable=False, index=True)
    role = Column(String, nullable=False)
    description = Column(Text, nullable=False)
    created_at = Column(DateTime, default=_utc_now)

    __table_args__ = (
        Index("ix_narrative_tick_time", "tick_id", "time_index"),
    )

