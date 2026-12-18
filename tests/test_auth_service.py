"""Auth service: register, sign in, tokens, lookups and the admin promotion the CLI uses."""

from sqlalchemy.ext.asyncio import create_async_engine
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from api_gateway.security import decode_token, verify_password
from game_service import auth_service
from models.core_models import UserDB
from models.db_models import Base


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


async def test_register_hashes_the_password_and_defaults_the_display_name(db):
    user = await auth_service.register_user(db, "ace@example.test", "ace", "s3cret-pass")
    assert user.id and user.display_name == "ace" and user.role == "player"
    assert user.password_hash != "s3cret-pass"
    assert verify_password("s3cret-pass", user.password_hash)
    named = await auth_service.register_user(db, "bo@example.test", "bo", "another-pass", display_name="Bo Dallas")
    assert named.display_name == "Bo Dallas"


@pytest.mark.parametrize("email,username", [("ace@example.test", "other"), ("other@example.test", "ace")])
async def test_a_taken_username_or_email_is_refused_and_the_session_still_works(db, email, username):
    await auth_service.register_user(db, "ace@example.test", "ace", "s3cret-pass")
    with pytest.raises(ValueError, match="already exists"):
        await auth_service.register_user(db, email, username, "pass-word")
    assert (await db.scalar(select(func.count()).select_from(UserDB)) or 0) == 1


async def test_sign_in_checks_the_password_and_the_account(db):
    await auth_service.register_user(db, "ace@example.test", "ace", "s3cret-pass")
    assert (await auth_service.authenticate_user(db, "ace", "s3cret-pass")).username == "ace"
    with pytest.raises(ValueError, match="Invalid username or password"):
        await auth_service.authenticate_user(db, "ace", "wrong")
    with pytest.raises(ValueError, match="Invalid username or password"):
        await auth_service.authenticate_user(db, "nobody", "s3cret-pass")
    user = (await db.scalars(select(UserDB).filter_by(username="ace"))).one()
    user.is_active = False
    await db.commit()
    with pytest.raises(ValueError, match="disabled"):
        await auth_service.authenticate_user(db, "ace", "s3cret-pass")


async def test_the_token_carries_the_user(db):
    user = await auth_service.register_user(db, "ace@example.test", "ace", "s3cret-pass")
    data = decode_token(auth_service.create_user_token(user))
    assert data.user_id == user.id


async def test_lookup_and_admin_promotion(db):
    user = await auth_service.register_user(db, "ace@example.test", "ace", "s3cret-pass")
    assert (await auth_service.get_user_by_id(db, user.id)).username == "ace"
    with pytest.raises(ValueError, match="User not found"):
        await auth_service.get_user_by_id(db, "missing")
    await auth_service.promote_user_to_admin(db, "ace")
    await db.refresh(user)
    assert user.role == "admin"
    with pytest.raises(ValueError, match="User not found"):
        await auth_service.promote_user_to_admin(db, "missing")
