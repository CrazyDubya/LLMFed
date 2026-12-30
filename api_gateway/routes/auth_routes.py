"""Authentication routes: registration, login, refresh, API key management."""

import logging
import os
import secrets
from typing import Optional
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError

from agent_service.database import get_db
from api_gateway import security, tries
from api_gateway.limiter import limiter
from api_gateway.security import (
    get_current_user,
    TokenData,
    TokenPair,
    create_token_pair,
    decode_token,
    generate_api_key,
    hash_api_key,
    password_mark,
)
from models.game_schemas import (
    PasswordChange, PasswordReset, UserRegister, UserLogin, UserResponse, TokenResponse, RefreshTokenRequest,
)
from api_gateway.security import get_password_hash, verify_password
from models.game_models import UserDB

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game", tags=["game-auth"])

AUTH_REGISTER_RATE_LIMIT = os.getenv("AUTH_REGISTER_RATE_LIMIT", "5/minute")
AUTH_LOGIN_RATE_LIMIT = os.getenv("AUTH_LOGIN_RATE_LIMIT", "10/minute")
AUTH_REFRESH_RATE_LIMIT = os.getenv("AUTH_REFRESH_RATE_LIMIT", "15/minute")


def _handle_value_error(e: ValueError):
    raise HTTPException(status_code=400, detail=str(e))


def _pair(user: UserDB) -> TokenPair:
    return create_token_pair(user.id, user.username, getattr(user, "role", "player"), password_hash=user.password_hash)


def _signed_in(user: UserDB) -> TokenResponse:
    pair = _pair(user)
    return TokenResponse(
        access_token=pair.access_token, refresh_token=pair.refresh_token, user=UserResponse.model_validate(user))


# ---------------------------------------------------------------------------
# Auth endpoints
# ---------------------------------------------------------------------------

def _signup_code() -> str:
    """The code a new account needs on this server, or "" when anyone may register."""
    return os.getenv("LLMFED_SIGNUP_CODE", "").strip()


@router.get("/auth/signup")
async def api_signup_rules():
    """What a new account needs, so the sign-up form can ask for it."""
    return {"code_required": bool(_signup_code())}


@router.post("/auth/register", response_model=TokenResponse, status_code=201)
@limiter.limit(AUTH_REGISTER_RATE_LIMIT)
async def api_register(request: Request, data: UserRegister, db: AsyncSession = Depends(get_db)):
    """Register a new user account. A server can ask for a sign-up code (LLMFED_SIGNUP_CODE)."""
    code = _signup_code()
    given = (data.signup_code or "").strip()
    if code:
        counted = tries.signup_codes.start(tries.address(request), "everyone") if given else ()
        if not secrets.compare_digest(given.encode(), code.encode()):
            raise HTTPException(status_code=403, detail="This server needs a sign-up code. Ask its host for it.")
        tries.signup_codes.was_right(counted)
    try:
        user = UserDB(
            email=data.email,
            username=data.username,
            password_hash=await tries.off_the_loop(get_password_hash, data.password),
            display_name=data.display_name or data.username,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return _signed_in(user)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Username or email already exists")


@lru_cache(maxsize=1)
def _nobodys_hash() -> str:
    """What a password is checked against when there's no such user, so the answer takes as long."""
    return security.get_password_hash(secrets.token_urlsafe(24))


def _password_is_right(password: str, password_hash: Optional[str]) -> bool:
    right = verify_password(password, password_hash or _nobodys_hash())
    return right and password_hash is not None


@router.post("/auth/login", response_model=TokenResponse)
@limiter.limit(AUTH_LOGIN_RATE_LIMIT)
async def api_login(request: Request, data: UserLogin, db: AsyncSession = Depends(get_db)):
    """Login and receive JWT token. Too many wrong passwords in a row have to wait."""
    name, address = data.username.casefold(), tries.address(request)
    counted = tries.passwords.start(f"{name}\n{address}", name, address)
    try:
        result = await db.execute(select(UserDB).where(UserDB.username == data.username))
        user = result.scalar_one_or_none()
        right = await tries.passwords.check(counted, _password_is_right, data.password, user.password_hash if user else None)
        if not right:
            raise ValueError("Invalid username or password")
        if not user.is_active:
            raise ValueError("Account is disabled")
        return _signed_in(user)
    except ValueError as e:
        raise HTTPException(status_code=401, detail=str(e))


@router.post("/auth/password", response_model=TokenResponse)
async def api_change_password(
    data: PasswordChange,
    request: Request,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Pick a new password while signed in. Every other device has to sign in again."""
    user = await db.get(UserDB, current_user.user_id)
    if user is None or current_user.bot_world_id is not None:
        raise HTTPException(status_code=403, detail="Only the owner of an account can change its password")
    name, address = user.username.casefold(), tries.address(request)
    counted = tries.passwords.start(f"{name}\n{address}", name, address)
    if not await tries.passwords.check(counted, _password_is_right, data.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="That isn't your current password")
    user.password_hash = await tries.off_the_loop(get_password_hash, data.new_password)
    await db.commit()
    await db.refresh(user)
    return _signed_in(user)


@router.post("/auth/password/reset", response_model=TokenResponse)
async def api_reset_password(data: PasswordReset, db: AsyncSession = Depends(get_db)):
    """Pick a new password with a code from the person who runs the server (scripts/reset_password.py)."""
    refused = HTTPException(status_code=400, detail="That code has been used or has run out. Ask for a new one.")
    try:
        code = decode_token(data.code.strip(), expected_type="reset")
    except HTTPException:
        raise refused
    user = await db.get(UserDB, code.user_id)
    if user is None or not user.is_active or code.password_mark != password_mark(user.password_hash):
        raise refused
    user.password_hash = await tries.off_the_loop(get_password_hash, data.new_password)
    user.api_key = None  # whoever had the old password may have made it
    await db.commit()
    await db.refresh(user)
    logger.info("Password reset with a code for user %s", user.id)
    return _signed_in(user)


@router.post("/auth/refresh")
@limiter.limit(AUTH_REFRESH_RATE_LIMIT)
async def api_refresh_token(request: Request, body: RefreshTokenRequest, db: AsyncSession = Depends(get_db)):
    """Exchange a refresh token for a new access + refresh token pair."""
    token_data = decode_token(body.refresh_token, expected_type="refresh")
    result = await db.execute(
        select(UserDB).where(UserDB.id == token_data.user_id, UserDB.is_active.is_(True))
    )
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=401, detail="User account is inactive or no longer exists")
    if token_data.password_mark != password_mark(user.password_hash):
        raise HTTPException(status_code=401, detail="The password has changed. Sign in again.")
    pair = _pair(user)
    return {
        "access_token": pair.access_token,
        "refresh_token": pair.refresh_token,
        "token_type": "bearer",
    }


@router.get("/auth/me", response_model=UserResponse)
async def api_get_me(
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get current user info."""
    try:
        result = await db.execute(select(UserDB).where(UserDB.id == current_user.user_id))
        user = result.scalar_one_or_none()
        if user is None:
            raise ValueError("User not found")
        return UserResponse.model_validate(user)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/auth/api-key")
async def api_generate_api_key(
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Generate a new API key for the current user."""
    from models.game_models import UserDB
    result = await db.execute(select(UserDB).where(UserDB.id == current_user.user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    new_key = generate_api_key()
    user.api_key = hash_api_key(new_key)
    await db.commit()

    return {"api_key": new_key, "message": "Save this key — it won't be shown again."}


@router.delete("/auth/api-key")
async def api_revoke_api_key(
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Revoke the current user's API key."""
    from models.game_models import UserDB
    result = await db.execute(select(UserDB).where(UserDB.id == current_user.user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    user.api_key = None
    await db.commit()

    return {"message": "API key revoked"}
