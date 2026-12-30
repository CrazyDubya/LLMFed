"""
Tests for API security features.

Tests JWT authentication, CORS, rate limiting, and security headers.
"""

import pytest
from fastapi.testclient import TestClient
from api_gateway.security import create_access_token, decode_token, TokenData
from datetime import timedelta


def test_create_access_token():
    """Test JWT token creation."""
    token = create_access_token(
        data={"sub": "test_user", "username": "testuser"},
        expires_delta=timedelta(minutes=15)
    )

    assert token is not None
    assert isinstance(token, str)
    assert len(token) > 50  # JWT tokens are typically long


def test_decode_valid_token():
    """Test decoding a valid JWT token."""
    token = create_access_token(
        data={"sub": "test_user", "username": "testuser"}
    )

    token_data = decode_token(token)

    assert isinstance(token_data, TokenData)
    assert token_data.user_id == "test_user"
    assert token_data.username == "testuser"


def test_decode_invalid_token():
    """Test decoding an invalid JWT token."""
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc_info:
        decode_token("invalid_token_string")

    assert exc_info.value.status_code == 401
    assert "Could not validate credentials" in exc_info.value.detail


def test_decode_expired_token():
    """Test decoding an expired JWT token."""
    from fastapi import HTTPException

    # Create token that expires immediately
    token = create_access_token(
        data={"sub": "test_user"},
        expires_delta=timedelta(seconds=-1)  # Already expired
    )

    with pytest.raises(HTTPException) as exc_info:
        decode_token(token)

    assert exc_info.value.status_code == 401


def test_password_hashing():
    """Test password hashing and verification."""
    from api_gateway.security import get_password_hash, verify_password

    password = "test_password_123"
    hashed = get_password_hash(password)

    assert hashed != password
    assert len(hashed) > 50

    # Verify correct password
    assert verify_password(password, hashed) is True

    # Verify incorrect password
    assert verify_password("wrong_password", hashed) is False


# Hashes produced by the previous passlib implementation (passlib 1.7.4, bcrypt cost 12).
_PASSLIB_HASH = "$2b$12$M3AGy/Ye5aW4Gh9l/z85FOtWzrwoLDxSBUBj8wbB5S8GAKyzxegRi"
_PASSLIB_HASH_LONG_80_A = "$2b$12$JZa3YS8BqLznLUpHIv6N7eJae9UBg18y0TmnGyQlrpMG05wzWvw82"
_PASSLIB_HASH_UNICODE = "$2b$12$HHSncTq7/UrvJ1TtWpuW3.zy0qjSDmRU86xdD6cYDMJAuccedhJLS"


def test_existing_passlib_hashes_still_verify():
    from api_gateway.security import verify_password

    assert verify_password("correct horse battery", _PASSLIB_HASH) is True
    assert verify_password("wrong", _PASSLIB_HASH) is False
    assert verify_password("p\u00e4ssw\u00f6rd\u2713", _PASSLIB_HASH_UNICODE) is True


def test_password_over_72_bytes_is_truncated_not_rejected():
    """bcrypt uses only the first 72 bytes. passlib truncated silently; bcrypt 5 raises, so we truncate."""
    from api_gateway.security import get_password_hash, verify_password

    assert verify_password("a" * 80, _PASSLIB_HASH_LONG_80_A) is True
    assert verify_password("a" * 72, _PASSLIB_HASH_LONG_80_A) is True
    hashed = get_password_hash("a" * 80)
    assert verify_password("a" * 72, hashed) is True
    assert verify_password("a" * 71, hashed) is False


# Legacy hashes (passlib 1.7.4 on bcrypt 4.0.1, cost 12) for the 72-byte boundary.
_LEGACY_72_A = "$2b$12$SFReFuOQLQIkHKKVsL2Oj.IYQNAIEbQ2nso9I3AHAS/pUHQ8/Cxji"
_LEGACY_73_A = "$2b$12$emzQNBlDvlODszMO.OtPiuS34qKisVzOKvkU6XRM.ELXSMsnKkYke"
_LEGACY_71_A = "$2b$12$/wNJEej7nT9dUnL8vcEjwOfGjvV3fFiN1AzkNkmkdZl0Yo9m5WYdW"
_LEGACY_71_A_PLUS_E_ACUTE = "$2b$12$QE9Z0yUONZfkIvZtFbZs8OpVrFt7.wK6ZCCjz/w7Con7TSvDVe3J."  # 73 bytes, cut inside the 2-byte character
_LEGACY_30_EURO = "$2b$12$G1VTreIDF2.MxxQfvjw7he5pXZuEVKsjvQvH3rQ0QeVnv.7fvxcre"  # 90 bytes


def test_72_byte_boundary_matches_legacy_hashes():
    """Existing behavior kept as is: only the first 72 UTF-8 bytes count. This preserves existing logins; it is not a security feature."""
    from api_gateway.security import verify_password

    assert verify_password("a" * 72, _LEGACY_72_A) is True
    assert verify_password("a" * 73, _LEGACY_72_A) is True      # byte 73 ignored
    assert verify_password("a" * 72, _LEGACY_73_A) is True
    assert verify_password("a" * 73, _LEGACY_73_A) is True
    assert verify_password("a" * 71, _LEGACY_72_A) is False     # 71 bytes is a different password
    assert verify_password("a" * 72, _LEGACY_71_A) is False
    assert verify_password("a" * 71, _LEGACY_71_A) is True


def test_multibyte_passwords_truncate_on_bytes_like_legacy():
    from api_gateway.security import get_password_hash, verify_password

    # 71 ASCII bytes plus a 2-byte character: the cut falls inside the character, as it did before.
    assert verify_password("a" * 71 + "\u00e9", _LEGACY_71_A_PLUS_E_ACUTE) is True
    assert verify_password("a" * 71 + "\u00e8", _LEGACY_71_A_PLUS_E_ACUTE) is True  # same first byte, same legacy result
    assert verify_password("a" * 71, _LEGACY_71_A_PLUS_E_ACUTE) is False
    # 90 bytes of 3-byte characters: first 24 characters (72 bytes) count.
    assert verify_password("\u20ac" * 30, _LEGACY_30_EURO) is True
    assert verify_password("\u20ac" * 24, _LEGACY_30_EURO) is True
    assert verify_password("\u20ac" * 23, _LEGACY_30_EURO) is False
    # New hashes follow the same rule.
    hashed = get_password_hash("\u20ac" * 30)
    assert verify_password("\u20ac" * 24, hashed) is True


def test_malformed_hash_raises_value_error():
    """Same as before the change: a malformed stored hash raises ValueError (passlib's UnknownHashError is one)."""
    from api_gateway.security import verify_password

    with pytest.raises(ValueError):
        verify_password("x", "not-a-hash")


def test_empty_and_unicode_passwords_round_trip():
    from api_gateway.security import get_password_hash, verify_password

    for pw in ("", "p\u00e4ssw\u00f6rd\u2713"):
        assert verify_password(pw, get_password_hash(pw)) is True


def test_security_headers_present():
    """Test that security headers are present in responses."""
    pytest.importorskip("slowapi")
    from api_gateway.main import app

    client = TestClient(app, base_url="http://localhost")
    response = client.get("/")

    # Check for security headers
    assert "x-content-type-options" in response.headers
    assert response.headers["x-content-type-options"] == "nosniff"

    assert "x-frame-options" in response.headers
    assert response.headers["x-frame-options"] == "DENY"

    assert "x-xss-protection" in response.headers
    assert "strict-transport-security" in response.headers
    assert "content-security-policy" in response.headers


def test_cors_headers():
    """Test CORS headers configuration."""
    pytest.importorskip("slowapi")
    from api_gateway.main import app

    client = TestClient(app, base_url="http://localhost")

    # Test preflight request
    response = client.options(
        "/",
        headers={"Origin": "http://localhost:3000"}
    )

    # Check CORS headers
    assert "access-control-allow-origin" in response.headers


def test_rate_limiting_decorator():
    """Test that rate limiting is enforced on unauthenticated auth endpoints."""
    pytest.importorskip("slowapi")
    from unittest.mock import patch
    import uuid
    from api_gateway.limiter import limiter
    from api_gateway.main import app

    assert hasattr(app.state, 'limiter')
    assert app.state.limiter is limiter

    client = TestClient(app, base_url="http://localhost")
    fake_hash = lambda p: f"test-hash:{p}"  # noqa: E731
    fake_verify = lambda p, h: h == fake_hash(p)  # noqa: E731

    with patch("api_gateway.routes.auth_routes.get_password_hash", fake_hash), patch(
        "api_gateway.routes.auth_routes.verify_password", fake_verify
    ):
        # 1. /game/auth/register should return 429 once threshold (5/minute) is exceeded
        limiter._storage.reset()
        register_statuses = []
        tokens = None
        for i in range(20):
            suffix = uuid.uuid4().hex[:8]
            r = client.post("/game/auth/register", json={
                "email": f"ratelimit-{suffix}-{i}@test.local",
                "username": f"ratelimit_{suffix}_{i}",
                "password": "TestPassword123!",
            })
            register_statuses.append(r.status_code)
            if r.status_code == 201 and tokens is None:
                tokens = r.json()
        assert register_statuses[:5] == [201] * 5
        assert 429 in register_statuses
        assert register_statuses[5] == 429
        assert tokens is not None

        # 2. /game/auth/login should return 429 once threshold (10/minute) is exceeded
        limiter._storage.reset()
        login_statuses = []
        for i in range(20):
            r = client.post("/game/auth/login", json={
                "username": tokens["user"]["username"],
                "password": f"WrongPassword_{i}!",
            })
            login_statuses.append(r.status_code)
        assert login_statuses[:10] == [401] * 10
        assert 429 in login_statuses
        assert login_statuses[10] == 429

        # 3. /game/auth/refresh should return 429 once threshold (15/minute) is exceeded
        limiter._storage.reset()
        refresh_statuses = []
        refresh_token = tokens["refresh_token"]
        for _ in range(20):
            r = client.post("/game/auth/refresh", json={"refresh_token": refresh_token})
            refresh_statuses.append(r.status_code)
        assert refresh_statuses[:15] == [200] * 15
        assert 429 in refresh_statuses
        assert refresh_statuses[15] == 429

        # 4. Authenticated /game/auth/me remains unaffected by auth rate limits
        me_resp = client.get(
            "/game/auth/me",
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        )
        assert me_resp.status_code == 200


def test_debug_endpoint_protection(monkeypatch):
    """Test that debug endpoint requires admin and returns 404 when debug is disabled."""
    pytest.importorskip("slowapi")
    from unittest.mock import patch
    import uuid
    from api_gateway.main import app
    from api_gateway.security import get_current_user

    client = TestClient(app, base_url="http://localhost")
    # engine/debug requires admin authentication; register a regular player first
    # to confirm non-admins are rejected with 403 even before debug mode checks.
    with patch("api_gateway.routes.auth_routes.get_password_hash", lambda p: f"test-hash:{p}"):
        resp = client.post("/game/auth/register", json={
            "email": f"debug-endpoint-{uuid.uuid4().hex[:10]}@test.local",
            "username": f"debug_endpoint_{uuid.uuid4().hex[:10]}",
            "password": "irrelevant",
        })
    client.headers["Authorization"] = f"Bearer {resp.json()['access_token']}"

    # Ensure DEBUG_MODE is not set
    monkeypatch.delenv("DEBUG_MODE", raising=False)

    assert client.get("/engine/debug").status_code == 403

    monkeypatch.setitem(
        app.dependency_overrides, get_current_user,
        lambda: TokenData(user_id=resp.json()["user"]["id"], username="debug-admin", role="admin"),
    )
    response = client.get("/engine/debug")

    # Should return 404 for admins when debug is disabled
    assert response.status_code == 404
    assert "Endpoint not found" in str(response.content)


def test_token_expiration_configuration():
    """Test token expiration configuration."""
    from api_gateway.security import ACCESS_TOKEN_EXPIRE_MINUTES

    assert isinstance(ACCESS_TOKEN_EXPIRE_MINUTES, int)
    assert ACCESS_TOKEN_EXPIRE_MINUTES > 0


def test_jwt_secret_key_configuration():
    """Test JWT secret key configuration."""
    from api_gateway.security import SECRET_KEY

    assert SECRET_KEY is not None
    assert len(SECRET_KEY) > 0


def test_token_data_model():
    """Test TokenData model."""
    token_data = TokenData(user_id="test123", username="testuser")

    assert token_data.user_id == "test123"
    assert token_data.username == "testuser"


def test_token_response_model():
    """Test Token response model."""
    from api_gateway.security import Token

    token = Token(access_token="test_token", token_type="bearer")

    assert token.access_token == "test_token"
    assert token.token_type == "bearer"


def test_global_llm_usage_requires_admin(tmp_path, monkeypatch):
    """GET /game/analytics/llm-usage must return 401 unauthenticated, 403 for non-admin roles, and 200 for admin."""
    from sqlalchemy import create_engine
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.orm import sessionmaker
    from agent_service.database import get_db
    from api_gateway.main import app
    from models.core_models import UserDB
    from models.db_models import Base

    db_path = tmp_path / "llm_usage_auth.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine, autoflush=False)
    auth_sessions = async_sessionmaker(bind=auth_engine)
    Base.metadata.create_all(engine)

    with sessions.begin() as db:
        for role in ("player", "viewer", "owner", "admin"):
            db.add(UserDB(
                id=f"user-{role}",
                username=f"u_{role}",
                email=f"{role}@example.test",
                password_hash="unused",
                role=role,
            ))

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)

    try:
        with TestClient(app, base_url="http://localhost") as client:
            # Unauthenticated request -> 401
            assert client.get("/game/analytics/llm-usage").status_code == 401

            # Non-admin roles -> 403
            for role in ("player", "viewer", "owner"):
                token = create_access_token({"sub": f"user-{role}", "username": f"u_{role}", "role": role})
                resp = client.get("/game/analytics/llm-usage", headers={"Authorization": f"Bearer {token}"})
                assert resp.status_code == 403, f"Expected 403 for role={role}, got {resp.status_code}: {resp.text}"

            # Admin role -> 200 with budget summary fields
            admin_token = create_access_token({"sub": "user-admin", "username": "u_admin", "role": "admin"})
            admin_resp = client.get("/game/analytics/llm-usage", headers={"Authorization": f"Bearer {admin_token}"})
            assert admin_resp.status_code == 200, admin_resp.text
            data = admin_resp.json()
            assert "total_cost_usd" in data
            assert "hard_limit_usd" in data
            assert "soft_limit_usd" in data
    finally:
        import asyncio
        asyncio.run(auth_engine.dispose())
        engine.dispose()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
