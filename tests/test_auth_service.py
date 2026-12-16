"""Auth service: register, sign in, tokens, lookups and the admin promotion the CLI uses."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api_gateway.security import decode_token, verify_password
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


def test_register_hashes_the_password_and_defaults_the_display_name(db):
    user = auth_service.register_user(db, "ace@example.test", "ace", "s3cret-pass")
    assert user.id and user.display_name == "ace" and user.role == "player"
    assert user.password_hash != "s3cret-pass"
    assert verify_password("s3cret-pass", user.password_hash)
    named = auth_service.register_user(db, "bo@example.test", "bo", "another-pass", display_name="Bo Dallas")
    assert named.display_name == "Bo Dallas"


@pytest.mark.parametrize("email,username", [("ace@example.test", "other"), ("other@example.test", "ace")])
def test_a_taken_username_or_email_is_refused_and_the_session_still_works(db, email, username):
    auth_service.register_user(db, "ace@example.test", "ace", "s3cret-pass")
    with pytest.raises(ValueError, match="already exists"):
        auth_service.register_user(db, email, username, "pass-word")
    assert db.query(UserDB).count() == 1


def test_sign_in_checks_the_password_and_the_account(db):
    auth_service.register_user(db, "ace@example.test", "ace", "s3cret-pass")
    assert auth_service.authenticate_user(db, "ace", "s3cret-pass").username == "ace"
    with pytest.raises(ValueError, match="Invalid username or password"):
        auth_service.authenticate_user(db, "ace", "wrong")
    with pytest.raises(ValueError, match="Invalid username or password"):
        auth_service.authenticate_user(db, "nobody", "s3cret-pass")
    user = db.query(UserDB).filter_by(username="ace").one()
    user.is_active = False
    db.commit()
    with pytest.raises(ValueError, match="disabled"):
        auth_service.authenticate_user(db, "ace", "s3cret-pass")


def test_the_token_carries_the_user(db):
    user = auth_service.register_user(db, "ace@example.test", "ace", "s3cret-pass")
    data = decode_token(auth_service.create_user_token(user))
    assert data.user_id == user.id


def test_lookup_and_admin_promotion(db):
    user = auth_service.register_user(db, "ace@example.test", "ace", "s3cret-pass")
    assert auth_service.get_user_by_id(db, user.id).username == "ace"
    with pytest.raises(ValueError, match="User not found"):
        auth_service.get_user_by_id(db, "missing")
    auth_service.promote_user_to_admin(db, "ace")
    db.refresh(user)
    assert user.role == "admin"
    with pytest.raises(ValueError, match="User not found"):
        auth_service.promote_user_to_admin(db, "missing")
