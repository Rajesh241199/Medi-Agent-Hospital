from datetime import timedelta
from uuid import uuid4

import jwt
import pytest

from fastapi import HTTPException
from pydantic import ValidationError

from app.core.hospital_security import (
    AUDIENCE,
    ISSUER,
    Principal,
    decode_access_token,
    hash_password,
    issue_access_token,
    require_roles,
    throttle,
    token_digest,
    utc_now,
    verify_password,
)
from app.models import AuthSession
from app.schemas.hospital_intake import (
    MedicalCategory,
    StartIntakeRequest,
)
from app.services.intake_service import (
    needs_staff_help,
)


TEST_KEY = "synthetic-test-signing-key-" + ("x" * 48)


@pytest.fixture(autouse=True)
def configure_key(monkeypatch):
    monkeypatch.setenv(
        "MEDIAGENT_JWT_SECRET",
        TEST_KEY,
    )


def make_token(**overrides):
    now = utc_now()

    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "user:1",
        "sid": 1,
        "jti": "test-nonce",
        "kind": "staff",
        "iat": now - timedelta(minutes=1),
        "nbf": now - timedelta(minutes=1),
        "exp": now + timedelta(minutes=5),
    }

    claims.update(overrides)

    return jwt.encode(
        claims,
        TEST_KEY,
        algorithm="HS256",
    )


# 1. Password hashing and verification

def test_password_hashing():
    password = "Synthetic-Test-Password-123"

    encoded = hash_password(password)

    assert encoded != password

    assert encoded.startswith("$argon2id$")

    assert verify_password(password, encoded)

    assert not verify_password(
        "incorrect-password",
        encoded,
    )


# 2. Reject short passwords

def test_short_password_rejected():
    with pytest.raises(ValueError):
        hash_password("short")


# 3. Token hash stability

def test_token_digest():
    first = token_digest("test-token")

    assert len(first) == 64

    assert first == token_digest("test-token")

    assert first != token_digest("other-token")


# 4. Valid access-token claims

def test_valid_access_token():
    session = AuthSession(
        id=1,
        user_id=1,
        access_nonce="test-nonce",
        refresh_hash="a" * 64,
        expires_at=utc_now() + timedelta(hours=1),
    )

    token, lifetime = issue_access_token(session)

    claims = decode_access_token(token)

    assert claims["kind"] == "staff"

    assert claims["sub"] == "user:1"

    assert claims["sid"] == 1

    assert 0 < lifetime <= 900


# 5. Expired JWT rejected

def test_expired_token():
    token = make_token(
        exp=utc_now() - timedelta(seconds=5)
    )

    with pytest.raises(HTTPException) as error:
        decode_access_token(token)

    assert error.value.status_code == 401


# 6. Wrong signing key rejected

def test_invalid_signature():
    valid = make_token()

    claims = jwt.decode(
        valid,
        TEST_KEY,
        algorithms=["HS256"],
        audience=AUDIENCE,
        issuer=ISSUER,
    )

    forged = jwt.encode(
        claims,
        "different-test-key-" + ("z" * 48),
        algorithm="HS256",
    )

    with pytest.raises(HTTPException) as error:
        decode_access_token(forged)

    assert error.value.status_code == 401


# 7. Incorrect audience rejected

def test_invalid_audience():
    with pytest.raises(HTTPException):
        decode_access_token(
            make_token(aud="another-application")
        )


# 8. Role-based authorization

def test_role_enforcement():
    principal = Principal(
        kind="staff",
        session_id=1,
        user_id=1,
        role="doctor",
    )

    require_roles(principal, "doctor")

    with pytest.raises(HTTPException) as error:
        require_roles(principal, "admin")

    assert error.value.status_code == 403


# 9. Rate limit

def test_rate_limiting():
    key = uuid4().hex

    throttle(key, limit=2)

    throttle(key, limit=2)

    with pytest.raises(HTTPException) as error:
        throttle(key, limit=2)

    assert error.value.status_code == 429


# 10. Preserve unknown allergy status

def test_unknown_medical_status():
    result = MedicalCategory(
        status="unknown",
        items=[],
    )

    assert result.status == "unknown"

    assert result.items == []


# 11. Contradictory information rejected

def test_conflicting_medical_status():
    with pytest.raises(ValidationError):
        MedicalCategory(
            status="none_reported",
            items=["Penicillin"],
        )


# 12. Synthetic declaration required

def test_synthetic_registration_required():
    with pytest.raises(ValidationError):
        StartIntakeRequest(
            mode="new",
            synthetic=False,
            date_of_birth="1990-01-01",
        )


# 13. Immediate staff-help signal

def test_staff_help_signal():
    assert needs_staff_help(
        "I have chest pain right now."
    )

    assert needs_staff_help(
        "I can't breathe."
    )

    assert not needs_staff_help(
        "I need a general consultation."
    )