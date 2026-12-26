"""Auth service: the admin promotion the CLI uses."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import auth_service
from models.core_models import UserDB
from models.db_models import Base


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_admin_promotion(db):
    user = UserDB(
        email="ace@example.test",
        username="ace",
        password_hash="hashed-password",
    )
    db.add(user)
    db.commit()

    auth_service.promote_user_to_admin(db, "ace")
    db.refresh(user)
    assert user.role == "admin"
    with pytest.raises(ValueError, match="User not found"):
        auth_service.promote_user_to_admin(db, "missing")
