"""Authentication routes: registration, login, refresh, API key management."""

import logging
import os
import secrets
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError

from agent_service.database import get_db
from api_gateway.limiter import limiter
from api_gateway.security import (
    get_current_user,
    TokenData,
    create_token_pair,
    decode_token,
    generate_api_key,
)
from models.game_schemas import (
    UserRegister, UserLogin, UserResponse, TokenResponse, RefreshTokenRequest,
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
    if code and not secrets.compare_digest(given.encode(), code.encode()):
        raise HTTPException(status_code=403, detail="This server needs a sign-up code. Ask its host for it.")
    try:
        user = UserDB(
            email=data.email,
            username=data.username,
            password_hash=get_password_hash(data.password),
            display_name=data.display_name or data.username,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        pair = create_token_pair(user.id, user.username, getattr(user, "role", "player"))
        return TokenResponse(
            access_token=pair.access_token,
            refresh_token=pair.refresh_token,
            user=UserResponse.model_validate(user),
        )
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Username or email already exists")


@router.post("/auth/login", response_model=TokenResponse)
@limiter.limit(AUTH_LOGIN_RATE_LIMIT)
async def api_login(request: Request, data: UserLogin, db: AsyncSession = Depends(get_db)):
    """Login and receive JWT token."""
    try:
        result = await db.execute(select(UserDB).where(UserDB.username == data.username))
        user = result.scalar_one_or_none()
        if user is None or not verify_password(data.password, user.password_hash):
            raise ValueError("Invalid username or password")
        if not user.is_active:
            raise ValueError("Account is disabled")
        pair = create_token_pair(user.id, user.username, getattr(user, "role", "player"))
        return TokenResponse(
            access_token=pair.access_token,
            refresh_token=pair.refresh_token,
            user=UserResponse.model_validate(user),
        )
    except ValueError as e:
        raise HTTPException(status_code=401, detail=str(e))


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
    pair = create_token_pair(user.id, user.username, getattr(user, "role", "player"))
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
    user.api_key = new_key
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
