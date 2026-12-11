from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.hospital import RecordMixin


class DoctorCalendarEvent(RecordMixin, Base):

    __tablename__ = "doctor_calendar_events"

    doctor_id: Mapped[int] = mapped_column(
        ForeignKey("doctors.id"),
        index=True,
    )

    starts_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True)
    )

    ends_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True)
    )

    kind: Mapped[str] = mapped_column(
        String(24)
    )

    active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
    )

    __table_args__ = (
        CheckConstraint(
            "ends_at > starts_at",
            name="calendar_event_interval",
        ),
    )


class DoctorPreference(RecordMixin, Base):

    __tablename__ = "doctor_preferences"

    doctor_id: Mapped[int] = mapped_column(
        ForeignKey("doctors.id"),
        unique=True,
    )

    preferred_start_minute: Mapped[int] = mapped_column(
        Integer,
        default=0,
    )

    preferred_end_minute: Mapped[int] = mapped_column(
        Integer,
        default=1440,
    )

    max_daily: Mapped[int] = mapped_column(
        Integer,
        default=40,
    )

    buffer_minutes: Mapped[int] = mapped_column(
        Integer,
        default=0,
    )

    __table_args__ = (
        CheckConstraint(
            """
            preferred_start_minute >= 0
            AND preferred_end_minute <= 1440
            AND preferred_start_minute < preferred_end_minute
            AND max_daily BETWEEN 1 AND 100
            AND buffer_minutes BETWEEN 0 AND 60
            """,
            name="calendar_preferences_valid",
        ),
    )


class ConsultationRequest(RecordMixin, Base):

    __tablename__ = "consultation_requests"

    case_id: Mapped[int] = mapped_column(
        ForeignKey("scheduling_cases.id"),
        index=True,
    )

    doctor_id: Mapped[int] = mapped_column(
        ForeignKey("doctors.id"),
        index=True,
    )

    requested_by_id: Mapped[int] = mapped_column(
        ForeignKey("users.id")
    )

    decision: Mapped[str] = mapped_column(
        String(16),
        default="pending",
    )

    state: Mapped[str] = mapped_column(
        String(40),
        index=True,
    )

    decided_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id")
    )

    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    decision_notes: Mapped[str | None] = mapped_column(
        String(500)
    )

    deadline: Mapped[datetime] = mapped_column(
        DateTime(timezone=True)
    )

    earliest_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    latest_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    is_reschedule: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
    )

    __table_args__ = (
        CheckConstraint(
            "decision IN ('pending','accepted','rejected','expired')",
            name="consultation_decision",
        ),
        CheckConstraint(
            """
            state IN (
                'awaiting_doctor_acceptance',
                'awaiting_slot_approval',
                'awaiting_patient_confirmation',
                'manual_intervention_required',
                'appointment_confirmed',
                'consultation_rejected',
                'expired',
                'cancelled',
                'checking_calendar'
            )
            """,
            name="consultation_state",
        ),
    )


class AppointmentProposal(RecordMixin, Base):

    __tablename__ = "appointment_proposals"

    consultation_id: Mapped[int] = mapped_column(
        ForeignKey("consultation_requests.id"),
        index=True,
    )

    slot_id: Mapped[int] = mapped_column(
        ForeignKey("appointment_slots.id")
    )

    sequence: Mapped[int] = mapped_column(
        Integer
    )

    state: Mapped[str] = mapped_column(
        String(24),
        index=True,
    )

    doctor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id")
    )

    doctor_decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    doctor_notes: Mapped[str | None] = mapped_column(
        String(500)
    )

    patient_confirmed_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id")
    )

    patient_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    patient_notes: Mapped[str | None] = mapped_column(
        String(500)
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True)
    )

    appointment_id: Mapped[int | None] = mapped_column(
        ForeignKey("appointments.id"),
        unique=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "consultation_id",
            "sequence",
            name="proposal_sequence_unique",
        ),
        UniqueConstraint(
            "consultation_id",
            "slot_id",
            name="proposal_slot_unique",
        ),
        CheckConstraint(
            """
            state IN (
                'pending',
                'doctor_accepted',
                'doctor_rejected',
                'patient_rejected',
                'expired',
                'unavailable',
                'booked',
                'cancelled'
            )
            """,
            name="proposal_state",
        ),
        CheckConstraint(
            "sequence BETWEEN 1 AND 3",
            name="proposal_limit",
        ),
    )