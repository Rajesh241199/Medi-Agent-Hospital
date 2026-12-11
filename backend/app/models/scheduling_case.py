from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Integer,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.hospital import RecordMixin


class SchedulingCase(RecordMixin, Base):

    __tablename__ = "scheduling_cases"

    visit_id: Mapped[int] = mapped_column(
        ForeignKey("patient_visits.id"),
        unique=True,
    )

    review_id: Mapped[int] = mapped_column(
        ForeignKey("clinical_reviews.id"),
        unique=True,
    )

    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id"),
        index=True,
    )

    pending_approval_id: Mapped[int | None] = mapped_column(
        ForeignKey("approval_requests.id"),
        unique=True,
    )

    current_appointment_id: Mapped[int | None] = mapped_column(
        ForeignKey("appointments.id"),
        unique=True,
    )

    state: Mapped[str] = mapped_column(
        String(32),
        index=True,
    )

    priority_rank: Mapped[int] = mapped_column(
        Integer
    )

    __table_args__ = (
        CheckConstraint(
            "priority_rank IN (0, 1)",
            name="scheduling_rank",
        ),
        CheckConstraint(
            """
            (
                state = 'handoff'
                AND department_id IS NULL
                AND pending_approval_id IS NULL
                AND current_appointment_id IS NULL
            )
            OR (
                department_id IS NOT NULL
                AND (
                    (
                        state = 'reviewed'
                        AND pending_approval_id IS NULL
                        AND current_appointment_id IS NULL
                    )
                    OR (
                        state = 'approval_pending'
                        AND pending_approval_id IS NOT NULL
                        AND current_appointment_id IS NULL
                    )
                    OR (
                        state = 'booked'
                        AND pending_approval_id IS NULL
                        AND current_appointment_id IS NOT NULL
                    )
                    OR (
                        state = 'reschedule_pending'
                        AND pending_approval_id IS NOT NULL
                        AND current_appointment_id IS NOT NULL
                    )
                    OR (
                        state = 'cancelled'
                        AND pending_approval_id IS NULL
                        AND current_appointment_id IS NOT NULL
                    )
                )
            )
            """,
            name="scheduling_state_shape",
        ),
    )