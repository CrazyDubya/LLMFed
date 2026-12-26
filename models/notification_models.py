"""
Notifications: short alerts for a player about things that need them.

Each alert is kept for the in-app inbox (the bell). When the server has web
push keys set and the player turned on browser alerts, it is also sent to
their browsers. Push is sent later by a background step, never inside a
tick, so a slow push service can't hold up the game.

``push_state`` is ``None`` until that step looks at the alert, then ``sent``
(reached at least one browser), ``none`` (no browser to send to), ``off``
(push isn't set up on this server) or ``failed``.
"""

from datetime import datetime, timezone

from sqlalchemy import JSON, Column, DateTime, ForeignKey, String, Text, UniqueConstraint

from models.db_models import Base
from models.ids import new_id

__all__ = ["NotificationDB", "PushSubscriptionDB", "NotificationPrefsDB", "WrestlerFollowDB",
           "SubjectFollowDB"]


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


class NotificationDB(Base):
    """One alert for one user."""
    __tablename__ = "notifications"

    id = Column(String, primary_key=True, default=_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=True, index=True)
    kind = Column(String(30), nullable=False)
    title = Column(String(120), nullable=False)
    body = Column(Text, nullable=False, default="")
    # A path inside the web app, such as /game/promoter?tab=lockerroom.
    link = Column(String(300), nullable=True)
    # Stops the same alert going out twice (one per deadline, one per offer).
    dedupe_key = Column(String(200), nullable=True)
    created_at = Column(DateTime, default=_utc_now, index=True)
    read_at = Column(DateTime, nullable=True)
    push_state = Column(String(10), nullable=True)

    __table_args__ = (
        UniqueConstraint("user_id", "dedupe_key", name="uq_notification_user_key"),
    )


class PushSubscriptionDB(Base):
    """One browser that agreed to get push alerts for a user."""
    __tablename__ = "push_subscriptions"

    id = Column(String, primary_key=True, default=_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    endpoint = Column(Text, nullable=False, unique=True)
    p256dh = Column(String(200), nullable=False)
    auth = Column(String(100), nullable=False)
    created_at = Column(DateTime, default=_utc_now)


class NotificationPrefsDB(Base):
    """Which kinds of alert a user wants. A kind not listed is on."""
    __tablename__ = "notification_prefs"

    user_id = Column(String, ForeignKey("users.id"), primary_key=True)
    kinds = Column(JSON, nullable=False, default=dict)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)


class WrestlerFollowDB(Base):
    """A person following a wrestler (game_service.follow_service).

    Like the bell inbox this is a person's own list, not world state, so
    checkpoints don't copy it. ``last_state`` is what the wrestler looked like
    when last checked, so the daily check can say what changed.
    """
    __tablename__ = "wrestler_follows"

    id = Column(String, primary_key=True, default=_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False, index=True)
    last_state = Column(JSON(none_as_null=True), nullable=True)
    created_at = Column(DateTime, default=_utc_now)

    __table_args__ = (
        UniqueConstraint("user_id", "wrestler_id", name="uq_wrestler_follow_user_wrestler"),
    )


class SubjectFollowDB(Base):
    """A person following a promotion or a title (game_service.subject_follow_service).

    A person's own list, like ``WrestlerFollowDB``: checkpoints don't copy it, and it names its
    subject without a foreign key so rewinding a world leaves it alone.
    """
    __tablename__ = "subject_follows"

    id = Column(String, primary_key=True, default=_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    kind = Column(String(12), nullable=False)  # promotion or title
    subject_id = Column(String, nullable=False)
    last_state = Column(JSON(none_as_null=True), nullable=True)
    created_at = Column(DateTime, default=_utc_now)

    __table_args__ = (
        UniqueConstraint("user_id", "kind", "subject_id", name="uq_subject_follow_user_subject"),
    )
