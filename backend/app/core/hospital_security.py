import hashlib
import os
import secrets

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from threading import Lock
from time import monotonic
from uuid import uuid4

import jwt

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError

from fastapi import HTTPException

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    AuditLog,
    AuthSession,
    Kiosk,
    KioskCredential,
    Role,
    User,
)


ISSUER = "mediagent-hospital-local"
AUDIENCE = "mediagent-hospital-api"

STAFF_ACCESS_MINUTES = 15
STAFF_SESSION_HOURS = 8
KIOSK_ACCESS_MINUTES = 60
INTAKE_ACCESS_MINUTES = 30

KEY_FILE = (
    Path(__file__).resolve().parents[2]
    / ".hospital-jwt-key"
)

password_hasher = PasswordHasher()

_rate_lock = Lock()
_rate_buckets: dict[str, tuple[float, int]] = {}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def random_token() -> str:
    return secrets.token_urlsafe(48)


def token_digest(token: str) -> str:
    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()


def initialize_key() -> None:
    """Create a local signing key without overwriting one."""

    try:
        fd = os.open(
            KEY_FILE,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )

    except FileExistsError:
        signing_key()
        return

    with os.fdopen(fd, "w", encoding="utf-8") as file:
        file.write(random_token())


def signing_key() -> str:
    key = os.environ.get("MEDIAGENT_JWT_SECRET")

    if key is None:
        if not KEY_FILE.is_file():
            raise RuntimeError(
                "Local JWT signing key is missing. "
                "Initialize it before starting the API."
            )

        key = KEY_FILE.read_text(
            encoding="utf-8"
        ).strip()

    if len(key.encode("utf-8")) < 32:
        raise RuntimeError(
            "JWT signing key is too short."
        )

    return key


def hash_password(password: str) -> str:
    if not 12 <= len(password) <= 128:
        raise ValueError(
            "Password must contain 12 to 128 characters."
        )

    return password_hasher.hash(password)


@lru_cache(maxsize=1)
def dummy_password_hash() -> str:
    return password_hasher.hash(random_token())


def verify_password(
    password: str,
    encoded_hash: str | None,
) -> bool:
    if not 1 <= len(password) <= 128:
        return False

    candidate_hash = (
        encoded_hash or dummy_password_hash()
    )

    try:
        valid = password_hasher.verify(
            candidate_hash,
            password,
        )
        return bool(valid and encoded_hash)

    except (VerificationError, InvalidHashError):
        return False


def unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Invalid or expired authentication.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def forbidden() -> HTTPException:
    return HTTPException(
        status_code=403,
        detail="Access is not permitted.",
    )


def throttle(
    key: str,
    limit: int = 10,
    seconds: int = 60,
) -> None:
    """Single-process POC rate limiter."""

    now = monotonic()

    with _rate_lock:
        expired = [
            k for k, (end, _) in _rate_buckets.items()
            if end <= now
        ]

        for expired_key in expired:
            _rate_buckets.pop(expired_key, None)

        if (
            key not in _rate_buckets
            and len(_rate_buckets) >= 4096
        ):
            raise HTTPException(
                status_code=429,
                detail="Too many requests.",
                headers={"Retry-After": "60"},
            )

        end, count = _rate_buckets.get(
            key,
            (now + seconds, 0),
        )

        if count >= limit:
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Try again later.",
                headers={
                    "Retry-After": str(
                        max(1, int(end - now))
                    )
                },
            )

        _rate_buckets[key] = (end, count + 1)


def audit_event(
    db: Session,
    event_type: str,
    entity_type: str,
    entity_id: str | int | None = None,
    actor_user_id: int | None = None,
    event_data: dict | None = None,
) -> None:
    db.add(
        AuditLog(
            event_key=uuid4().hex,
            actor_user_id=actor_user_id,
            event_type=event_type,
            entity_type=entity_type,
            entity_id=(
                str(entity_id)
                if entity_id is not None
                else None
            ),
            event_data=event_data,
        )
    )


@dataclass(frozen=True)
class Principal:
    kind: str
    session_id: int
    user_id: int | None = None
    kiosk_id: int | None = None
    role: str | None = None


def issue_access_token(
    auth_session: AuthSession,
) -> tuple[str, int]:
    now = utc_now()

    is_staff = auth_session.user_id is not None

    lifetime = (
        STAFF_ACCESS_MINUTES
        if is_staff
        else KIOSK_ACCESS_MINUTES
    )

    expires = min(
        now + timedelta(minutes=lifetime),
        auth_session.expires_at,
    )

    if expires <= now:
        raise unauthorized()

    subject = (
        f"user:{auth_session.user_id}"
        if is_staff
        else f"kiosk:{auth_session.kiosk_id}"
    )

    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": subject,
        "sid": auth_session.id,
        "jti": auth_session.access_nonce,
        "kind": "staff" if is_staff else "kiosk",
        "iat": now,
        "nbf": now,
        "exp": expires,
    }

    token = jwt.encode(
        claims,
        signing_key(),
        algorithm="HS256",
    )

    return token, int((expires - now).total_seconds())


def decode_access_token(token: str) -> dict:
    try:
        claims = jwt.decode(
            token,
            signing_key(),
            algorithms=["HS256"],
            issuer=ISSUER,
            audience=AUDIENCE,
            options={
                "require": [
                    "iss",
                    "aud",
                    "sub",
                    "sid",
                    "jti",
                    "kind",
                    "iat",
                    "nbf",
                    "exp",
                ]
            },
        )

        if type(claims["sid"]) is not int:
            raise unauthorized()

        if claims["kind"] not in ("staff", "kiosk"):
            raise unauthorized()

        return claims

    except jwt.InvalidTokenError:
        raise unauthorized() from None


def create_auth_session(
    db: Session,
    *,
    user_id: int | None = None,
    kiosk_id: int | None = None,
) -> dict:
    if (user_id is None) == (kiosk_id is None):
        raise ValueError(
            "Exactly one principal is required."
        )

    refresh_token = (
        random_token()
        if user_id is not None
        else None
    )

    lifetime = (
        timedelta(hours=STAFF_SESSION_HOURS)
        if user_id is not None
        else timedelta(minutes=KIOSK_ACCESS_MINUTES)
    )

    auth_session = AuthSession(
        user_id=user_id,
        kiosk_id=kiosk_id,
        access_nonce=secrets.token_hex(24),
        refresh_hash=(
            token_digest(refresh_token)
            if refresh_token
            else None
        ),
        expires_at=utc_now() + lifetime,
    )

    db.add(auth_session)
    db.flush()

    token, expires_in = issue_access_token(
        auth_session
    )

    result = {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
    }

    if refresh_token is not None:
        result["refresh_token"] = refresh_token

    return result


def authenticate(
    db: Session,
    token: str,
    expected_kind: str | None = None,
) -> Principal:
    claims = decode_access_token(token)

    auth_session = db.scalar(
        select(AuthSession)
        .where(AuthSession.id == claims["sid"])
        .with_for_update()
    )

    if (
        auth_session is None
        or auth_session.revoked_at is not None
        or auth_session.expires_at <= utc_now()
        or not secrets.compare_digest(
            auth_session.access_nonce,
            str(claims["jti"]),
        )
    ):
        raise unauthorized()

    if expected_kind and claims["kind"] != expected_kind:
        raise forbidden()

    if auth_session.user_id is not None:
        user = db.get(User, auth_session.user_id)

        if (
            user is None
            or not user.is_active
            or not user.password_hash
            or claims["kind"] != "staff"
            or claims["sub"] != f"user:{user.id}"
        ):
            raise unauthorized()

        role = db.get(Role, user.role_id)

        if role is None:
            raise unauthorized()

        return Principal(
            kind="staff",
            session_id=auth_session.id,
            user_id=user.id,
            role=role.code,
        )

    kiosk = db.get(Kiosk, auth_session.kiosk_id)

    credential = db.scalar(
        select(KioskCredential).where(
            KioskCredential.kiosk_id
            == auth_session.kiosk_id
        )
    )

    if (
        kiosk is None
        or kiosk.status != "active"
        or credential is None
        or not credential.is_active
        or claims["kind"] != "kiosk"
        or claims["sub"] != f"kiosk:{kiosk.id}"
    ):
        raise unauthorized()

    return Principal(
        kind="kiosk",
        session_id=auth_session.id,
        kiosk_id=kiosk.id,
    )


def require_roles(
    principal: Principal,
    *allowed_roles: str,
) -> None:
    if (
        principal.kind != "staff"
        or principal.role not in allowed_roles
    ):
        raise forbidden()


def rotate_refresh_token(
    db: Session,
    refresh_token: str,
) -> dict:
    auth_session = db.scalar(
        select(AuthSession)
        .where(
            AuthSession.refresh_hash
            == token_digest(refresh_token)
        )
        .with_for_update()
    )

    if (
        auth_session is None
        or auth_session.user_id is None
        or auth_session.revoked_at is not None
        or auth_session.expires_at <= utc_now()
    ):
        raise unauthorized()

    user = db.get(User, auth_session.user_id)

    if (
        user is None
        or not user.is_active
        or not user.password_hash
    ):
        raise unauthorized()

    new_refresh = random_token()

    auth_session.refresh_hash = token_digest(
        new_refresh
    )

    # Invalidate the previously issued access token.
    auth_session.access_nonce = secrets.token_hex(24)

    db.flush()

    token, expires_in = issue_access_token(
        auth_session
    )

    audit_event(
        db,
        "AUTH_REFRESHED",
        "auth_session",
        auth_session.id,
        actor_user_id=user.id,
    )

    return {
        "access_token": token,
        "refresh_token": new_refresh,
        "token_type": "bearer",
        "expires_in": expires_in,
    }