"""
Security and authentication utilities for the LLMFed API.

Provides JWT token generation/validation, API key authentication,
role-based access control (RBAC), and production safety checks.
"""

import hashlib
import hmac
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Header, Request, WebSocket, WebSocketException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agent_service.database import AsyncSessionLocal, get_db
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
SECRET_KEY = os.getenv("JWT_SECRET_KEY", "dev-secret-key-change-in-production")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
REFRESH_TOKEN_EXPIRE_DAYS = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "7"))

# Role hierarchy: admin > owner > player > viewer
ROLE_HIERARCHY = {"admin": 4, "owner": 3, "player": 2, "viewer": 1}

# Production safety
# Values that ship with the code, so they sign nothing safely.
_EXAMPLE_SECRETS = {"", "dev-secret-key-change-in-production", "change-this-to-a-random-secret-key-in-production"}
_IS_PRODUCTION = os.getenv("ENV", "").lower() in ("production", "prod")

# Password hashing: bcrypt directly (cost factor 12, the same default passlib used).
# bcrypt only uses the first 72 bytes of a password. passlib truncated silently and bcrypt 5
# raises instead, so truncate explicitly to keep the same behavior on every bcrypt version.
_BCRYPT_MAX_BYTES = 72

# HTTP Bearer token scheme (auto_error=False allows optional auth)
security = HTTPBearer(auto_error=False)


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class TokenData(BaseModel):
    """Decoded token payload."""
    user_id: str
    username: Optional[str] = None
    role: str = "player"
    # Set when the caller is a bot seat (an outside AI promoter) in this world.
    bot_world_id: Optional[str] = None
    # Which password a token was made under (see password_mark).
    password_mark: Optional[str] = None


class Token(BaseModel):
    """Token response model."""
    access_token: str
    token_type: str


class TokenPair(BaseModel):
    """Access + refresh token pair."""
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


# ---------------------------------------------------------------------------
# Production safety check
# ---------------------------------------------------------------------------

def validate_production_config() -> None:
    """Reject an empty JWT secret, or one that came with the code, in production.

    Should be called at application startup.
    """
    if _IS_PRODUCTION and SECRET_KEY.strip() in _EXAMPLE_SECRETS:
        raise RuntimeError(
            "FATAL: JWT_SECRET_KEY is empty or an example value in production. "
            "Set a strong secret via the JWT_SECRET_KEY environment variable."
        )
    if _IS_PRODUCTION:
        logger.info("Production security config validated")


# ---------------------------------------------------------------------------
# Password utilities
# ---------------------------------------------------------------------------

def _password_bytes(password: str) -> bytes:
    return password.encode("utf-8")[:_BCRYPT_MAX_BYTES]


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against its hash.

    A malformed stored hash raises ValueError, as it did with passlib (UnknownHashError is a ValueError).
    """
    hashed = hashed_password.encode("utf-8") if isinstance(hashed_password, str) else hashed_password
    return bcrypt.checkpw(_password_bytes(plain_password), hashed)


def get_password_hash(password: str) -> str:
    """Generate password hash."""
    return bcrypt.hashpw(_password_bytes(password), bcrypt.gensalt()).decode("ascii")


# ---------------------------------------------------------------------------
# API key utilities
# ---------------------------------------------------------------------------

def generate_api_key() -> str:
    """Generate a random 48-character API key."""
    return secrets.token_urlsafe(36)


_VALID_API_KEY_RE = re.compile(r"^[\x21-\x7e]+$")


def hash_api_key(api_key: str) -> str:
    """Return the lowercase 64-character SHA-256 hex digest of an API key."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Token creation
# ---------------------------------------------------------------------------

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Create a JWT access token."""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire, "type": "access"})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def create_refresh_token(data: dict) -> str:
    """Create a JWT refresh token (longer-lived, for token renewal)."""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    to_encode.update({"exp": expire, "type": "refresh"})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def password_mark(password_hash: str) -> str:
    """A short mark of the password a token was made under. A new password gives a new mark.

    Tokens carry it, so a new password signs out everywhere else, and a reset code works once.
    """
    return hmac.new(SECRET_KEY.encode(), password_hash.encode(), hashlib.sha256).hexdigest()[:20]


def create_token_pair(user_id: str, username: str, role: str = "player", *, password_hash: str) -> TokenPair:
    """Create both access and refresh tokens for a user."""
    payload = {"sub": user_id, "username": username, "role": role, "pwm": password_mark(password_hash)}
    return TokenPair(
        access_token=create_access_token(payload),
        refresh_token=create_refresh_token(payload),
    )


RESET_CODE_HOURS = 24


def create_reset_code(user_id: str, password_hash: str) -> str:
    """A code that lets this user pick a new password: once, within a day."""
    expire = datetime.now(timezone.utc) + timedelta(hours=RESET_CODE_HOURS)
    return jwt.encode({"sub": user_id, "pwm": password_mark(password_hash), "exp": expire, "type": "reset"},
                      SECRET_KEY, algorithm=ALGORITHM)


# ---------------------------------------------------------------------------
# Token decoding
# ---------------------------------------------------------------------------

def decode_token(token: str, expected_type: str = "access") -> TokenData:
    """Decode and validate a JWT token.

    Raises HTTPException on invalid or expired tokens.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
        token_type = payload.get("type", "access")
        if token_type != expected_type:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Expected {expected_type} token, got {token_type}",
            )
        return TokenData(
            user_id=user_id,
            username=payload.get("username"),
            role=payload.get("role", "player"),
            password_mark=payload.get("pwm"),
        )
    except jwt.InvalidTokenError:
        raise credentials_exception


# ---------------------------------------------------------------------------
# FastAPI dependencies
# ---------------------------------------------------------------------------

async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    x_api_key: Optional[str] = Header(None),
    x_bot_token: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
) -> TokenData:
    """Authenticate via JWT bearer token, X-API-Key header, or a bot seat's X-Bot-Token.

    Raises 401 if none is provided or the one given is invalid.
    """
    if x_bot_token is not None:
        return await _authenticate_bot_token(x_bot_token, request, db)

    # Try JWT first
    if credentials is not None:
        token_data = decode_token(credentials.credentials)
        return await _authenticate_token_user(token_data, db)

    # Try API key
    if x_api_key is not None:
        return await _authenticate_api_key(x_api_key, db)

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required (Bearer token or X-API-Key header)",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_optional_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    x_api_key: Optional[str] = Header(None),
    x_bot_token: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
) -> Optional[TokenData]:
    """Optionally authenticate — returns None if no credentials provided."""
    if x_bot_token is not None:
        # A bot's token is either good for this request or refused outright, never ignored.
        return await _authenticate_bot_token(x_bot_token, request, db)
    if credentials is not None:
        try:
            token_data = decode_token(credentials.credentials)
            return await _authenticate_token_user(token_data, db)
        except HTTPException:
            return None
    if x_api_key is not None:
        try:
            return await _authenticate_api_key(x_api_key, db)
        except HTTPException:
            return None
    return None


WS_AUTH_SUBPROTOCOL = "bearer"


async def get_websocket_user(
    websocket: WebSocket,
    authorization: Optional[str] = Header(None),
    x_api_key: Optional[str] = Header(None),
) -> TokenData:
    """Authenticate a WebSocket handshake with the same credentials as the REST API.

    Browsers cannot set headers on a WebSocket handshake, so they offer the JWT as
    ``Sec-WebSocket-Protocol: bearer, <jwt>``, which keeps it out of URLs and access
    logs. Rejects with close code 1008. Uses its own short-lived session so an open
    socket doesn't hold a pooled connection for its whole lifetime.
    """
    token = None
    subprotocols = websocket.scope.get("subprotocols", [])
    if len(subprotocols) == 2 and subprotocols[0] == WS_AUTH_SUBPROTOCOL:
        token = subprotocols[1]
    scheme, _, bearer = (authorization or "").partition(" ")
    if scheme.lower() == "bearer" and bearer:
        token = bearer
    try:
        async with AsyncSessionLocal() as db:
            if token is not None:
                return await _authenticate_token_user(decode_token(token), db)
            if x_api_key is not None:
                return await _authenticate_api_key(x_api_key, db)
    except HTTPException as exc:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION, reason=exc.detail)
    raise WebSocketException(
        code=status.WS_1008_POLICY_VIOLATION,
        reason="Authentication required (bearer subprotocol, Bearer token or X-API-Key header)",
    )


async def require_websocket_world_access(world_id: str, user: TokenData) -> None:
    """Require world read authorization (player, spectator, or admin) before accepting a WebSocket.

    Uses a short-lived async session so open sockets do not hold pooled DB connections.
    Non-existent and unauthorized worlds receive the same 1008 rejection reason so
    outsiders cannot enumerate valid world IDs.
    """
    from models.core_models import PlayerDB, WorldDB, WorldSpectatorDB

    async with AsyncSessionLocal() as db:
        world_exists = (
            await db.execute(select(WorldDB.id).where(WorldDB.id == world_id))
        ).scalar_one_or_none()
        if world_exists is None:
            raise WebSocketException(
                code=status.WS_1008_POLICY_VIOLATION,
                reason="World not found",
            )
        if user.role == "admin":
            return
        is_player = (
            await db.execute(
                select(PlayerDB.id).where(
                    PlayerDB.world_id == world_id,
                    PlayerDB.user_id == user.user_id,
                )
            )
        ).scalar_one_or_none()
        if is_player is not None:
            return
        is_spectator = (
            await db.execute(
                select(WorldSpectatorDB.id).where(
                    WorldSpectatorDB.world_id == world_id,
                    WorldSpectatorDB.user_id == user.user_id,
                )
            )
        ).scalar_one_or_none()
        if is_spectator is not None:
            return

    raise WebSocketException(
        code=status.WS_1008_POLICY_VIOLATION,
        reason="World not found",
    )


def require_role(*allowed_roles: str):
    """Dependency factory: require the authenticated user to have one of the allowed roles.

    Usage::

        @router.post("/admin-only")
        def admin_endpoint(user: TokenData = Depends(require_role("admin"))):
            ...

        @router.post("/owner-or-admin")
        def mixed_endpoint(user: TokenData = Depends(require_role("admin", "owner"))):
            ...
    """
    async def _check(
        current_user: TokenData = Depends(get_current_user),
    ) -> TokenData:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{current_user.role}' not authorized. Requires: {', '.join(allowed_roles)}",
            )
        return current_user

    return _check


def require_minimum_role(minimum_role: str):
    """Dependency factory: require at least *minimum_role* in the role hierarchy.

    Example: require_minimum_role("owner") allows admin and owner but blocks player/viewer.
    """
    min_level = ROLE_HIERARCHY.get(minimum_role, 0)

    async def _check(
        current_user: TokenData = Depends(get_current_user),
    ) -> TokenData:
        user_level = ROLE_HIERARCHY.get(current_user.role, 0)
        if user_level < min_level:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires at least '{minimum_role}' role",
            )
        return current_user

    return _check


# ---------------------------------------------------------------------------
# API key authentication (internal helper)
# ---------------------------------------------------------------------------

async def _authenticate_token_user(token_data: TokenData, db: AsyncSession) -> TokenData:
    """Revalidate that a JWT subject still refers to an active user."""
    from models.game_models import UserDB

    result = await db.execute(
        select(UserDB).where(UserDB.id == token_data.user_id, UserDB.is_active.is_(True))
    )
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive or no longer exists",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if token_data.password_mark is not None and token_data.password_mark != password_mark(user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The password has changed. Sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return TokenData(user_id=user.id, username=user.username, role=getattr(user, "role", "player"))


async def _authenticate_bot_token(token: str, request: Request, db: AsyncSession) -> TokenData:
    """A bot seat's token: good only for its own seat's reads and moves (bot_seat_service.allowed)."""
    from game_service import bot_seat_service, llm_policy
    from models.game_models import BotSeatDB, PlayerDB, UserDB

    invalid = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid bot token")
    if not token.startswith(bot_seat_service.TOKEN_PREFIX):
        raise invalid
    seat = (await db.execute(select(BotSeatDB).where(
        BotSeatDB.token_hash == bot_seat_service.hash_token(token), BotSeatDB.revoked_at.is_(None),
    ))).scalar_one_or_none()
    if seat is None:
        raise invalid
    user = (await db.execute(select(UserDB).where(
        UserDB.id == seat.user_id, UserDB.is_active.is_(True)))).scalar_one_or_none()
    player = (await db.execute(select(PlayerDB).where(PlayerDB.id == seat.player_id))).scalar_one_or_none()
    if user is None or player is None or not player.is_active:
        raise invalid
    if not bot_seat_service.allowed(request.method, request.url.path, seat.world_id, player.federation_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="A bot seat can't do that; it may read its world and run its own promotion")
    identity = TokenData(user_id=user.id, username=user.username, role="player", bot_world_id=seat.world_id)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    # Once a minute is plenty, and it spares every read from waiting behind a day being played.
    if seat.last_used_at is None or now - seat.last_used_at >= timedelta(minutes=1):
        seat.last_used_at = now
        try:
            await db.commit()
        except Exception:  # noqa: BLE001 - a missed timestamp must never refuse the request
            await db.rollback()
    llm_policy.mark_bot_request()
    return identity


async def _authenticate_api_key(api_key: str, db: AsyncSession) -> TokenData:
    """Look up a user by SHA-256 API key digest using the request's async database session."""
    from models.game_models import UserDB

    if not isinstance(api_key, str) or not _VALID_API_KEY_RE.fullmatch(api_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
        )

    digest = hash_api_key(api_key)
    result = await db.execute(
        select(UserDB).where(UserDB.api_key == digest, UserDB.is_active.is_(True))
    )
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
        )
    return TokenData(
        user_id=user.id,
        username=user.username,
        role=getattr(user, "role", "player"),
    )
