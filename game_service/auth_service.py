"""
Authentication and user management service.
"""

import logging
from sqlalchemy.orm import Session

from models.game_models import UserDB

logger = logging.getLogger(__name__)


def promote_user_to_admin(db: Session, username: str) -> None:
    """Grant the admin role to an existing account."""
    user = db.query(UserDB).filter(UserDB.username == username).one_or_none()
    if user is None:
        raise ValueError("User not found")
    user.role = "admin"
    db.commit()
