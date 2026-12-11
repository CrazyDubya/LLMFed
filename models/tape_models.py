"""
LLM tape: every model answer a seeded game day got, so a replay can reuse it.

One row per call: which world and seed, which day (``tick``), which feature,
a hash of the prompt with world-specific ids taken out, and which time that
same prompt came up that day (``occurrence``). ``content`` is the answer, or
None when the day used its template (the model failed, or the world's daily
budget was spent), so a replay uses the template at the same moment.

See ``game_service.llm_tape``.
"""

from datetime import datetime, timezone

from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint

from models.db_models import Base

__all__ = ["LLMTapeDB"]


def _utc_now():
    return datetime.now(timezone.utc)


class LLMTapeDB(Base):
    """One LLM answer recorded during a seeded game day."""
    __tablename__ = "llm_tape"
    __table_args__ = (
        UniqueConstraint("world_id", "seed", "tick", "prompt_key", "occurrence", name="uq_llm_tape_slot"),
        Index("ix_llm_tape_world_tick", "world_id", "tick"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False)
    seed = Column(BigInteger, nullable=False)
    tick = Column(Integer, nullable=False)
    feature = Column(String(40), nullable=False)
    prompt_key = Column(String(64), nullable=False)
    occurrence = Column(Integer, nullable=False, default=0)
    content = Column(Text, nullable=True)
    created_at = Column(DateTime, default=_utc_now)
