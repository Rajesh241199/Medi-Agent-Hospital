from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.hospital import RecordMixin


class KioskCredential(RecordMixin, Base):
    __tablename__ = "kiosk_credentials"

    kiosk_id: Mapped[int] = mapped_column(
        ForeignKey("kiosks.id"),
        unique=True,
        nullable=False,
    )

    password_hash: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("true"),
        nullable=False,
    )


class AuthSession(RecordMixin, Base):
    __tablename__ = "auth_sessions"

    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"),
        nullable=True,
        index=True,
    )

    kiosk_id: Mapped[int | None] = mapped_column(
        ForeignKey("kiosks.id"),
        nullable=True,
        index=True,
    )

    access_nonce: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        nullable=False,
    )

    refresh_hash: Mapped[str | None] = mapped_column(
        String(64),
        unique=True,
        nullable=True,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint(
            "(user_id IS NOT NULL AND kiosk_id IS NULL "
            "AND refresh_hash IS NOT NULL) OR "
            "(user_id IS NULL AND kiosk_id IS NOT NULL "
            "AND refresh_hash IS NULL)",
            name="auth_session_principal",
        ),
    )


class IntakeAccess(RecordMixin, Base):
    __tablename__ = "intake_access"

    intake_session_id: Mapped[int] = mapped_column(
        ForeignKey("intake_sessions.id"),
        unique=True,
        nullable=False,
    )

    auth_session_id: Mapped[int] = mapped_column(
        ForeignKey("auth_sessions.id"),
        nullable=False,
        index=True,
    )

    token_hash: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )