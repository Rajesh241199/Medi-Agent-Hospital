from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)

from sqlalchemy.dialects.postgresql import JSONB

from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base

from app.database.enums import (
    UserRole,
    MedicalInformationStatus,
    VisitStatus,
    IntakeStatus,
    ClinicalPriority,
    ClinicalDisposition,
    ApprovalStatus,
    AppointmentStatus,
    QueueStatus,
    NotificationType,
    KioskStatus,
)


# ==================================================
# COMMON DATABASE HELPERS
# ==================================================

def enum_check(
    column: str,
    enum_type: type[StrEnum],
    name: str,
) -> CheckConstraint:

    values = ", ".join(
        f"'{member.value}'"
        for member in enum_type
    )

    return CheckConstraint(
        f"{column} IN ({values})",
        name=name,
    )


class RecordMixin:

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


# ==================================================
# 1. ROLES
# ==================================================

class Role(RecordMixin, Base):

    __tablename__ = "roles"

    code: Mapped[str] = mapped_column(
        String(40),
        unique=True,
        nullable=False,
    )

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    __table_args__ = (
        enum_check("code", UserRole, "role_code"),
    )


# ==================================================
# 2. USERS
# ==================================================

class User(RecordMixin, Base):

    __tablename__ = "users"

    role_id: Mapped[int] = mapped_column(
        ForeignKey("roles.id"),
        nullable=False,
        index=True,
    )

    username: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
    )

    full_name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    password_hash: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("false"),
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "NOT is_active OR password_hash IS NOT NULL",
            name="active_user_requires_password",
        ),
    )


# ==================================================
# 3. DEPARTMENTS
# ==================================================

class Department(RecordMixin, Base):

    __tablename__ = "departments"

    code: Mapped[str] = mapped_column(
        String(30),
        unique=True,
        nullable=False,
    )

    name: Mapped[str] = mapped_column(
        String(120),
        unique=True,
        nullable=False,
    )

    description: Mapped[str | None] = mapped_column(Text)

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("true"),
        nullable=False,
    )


# ==================================================
# 4. DOCTORS
# ==================================================

class Doctor(RecordMixin, Base):

    __tablename__ = "doctors"

    department_id: Mapped[int] = mapped_column(
        ForeignKey("departments.id"),
        nullable=False,
        index=True,
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        unique=True,
        nullable=False,
    )

    doctor_code: Mapped[str] = mapped_column(
        String(30),
        unique=True,
        nullable=False,
    )

    full_name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    specialization: Mapped[str] = mapped_column(
        String(120),
        nullable=False,
    )

    room_number: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    is_available: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("true"),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "id",
            "user_id",
            name="uq_doctors_id_user",
        ),
    )


# ==================================================
# 5. PATIENTS
# ==================================================

class Patient(RecordMixin, Base):

    __tablename__ = "patients"

    patient_code: Mapped[str] = mapped_column(
        String(30),
        unique=True,
        nullable=False,
    )

    full_name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    date_of_birth: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    preferred_language: Mapped[str] = mapped_column(
        String(10),
        server_default="en",
        nullable=False,
    )

    is_synthetic: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("true"),
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "is_synthetic = true",
            name="synthetic_patient_only",
        ),
        CheckConstraint(
            "preferred_language IN ('en', 'ta')",
            name="patient_language",
        ),
    )


# ==================================================
# 6. KIOSKS
# ==================================================

class Kiosk(RecordMixin, Base):

    __tablename__ = "kiosks"

    kiosk_code: Mapped[str] = mapped_column(
        String(30),
        unique=True,
        nullable=False,
    )

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    location: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        server_default=KioskStatus.ACTIVE.value,
        nullable=False,
    )

    __table_args__ = (
        enum_check("status", KioskStatus, "kiosk_status"),
    )


# ==================================================
# 7. PATIENT VISITS
# ==================================================

class PatientVisit(RecordMixin, Base):

    __tablename__ = "patient_visits"

    visit_code: Mapped[str] = mapped_column(
        String(30),
        unique=True,
        nullable=False,
    )

    patient_id: Mapped[int] = mapped_column(
        ForeignKey("patients.id"),
        nullable=False,
        index=True,
    )

    requested_department_id: Mapped[int | None] = (
        mapped_column(
            ForeignKey("departments.id"),
            nullable=True,
        )
    )

    complaint: Mapped[str | None] = mapped_column(Text)

    symptom_duration: Mapped[str | None] = mapped_column(
        String(100)
    )

    status: Mapped[str] = mapped_column(
        String(30),
        server_default=VisitStatus.INTAKE.value,
        nullable=False,
        index=True,
    )

    medical_history_status: Mapped[str] = mapped_column(
        String(30),
        server_default=MedicalInformationStatus.NOT_REPORTED.value,
        nullable=False,
    )

    medication_status: Mapped[str] = mapped_column(
        String(30),
        server_default=MedicalInformationStatus.NOT_REPORTED.value,
        nullable=False,
    )

    allergy_status: Mapped[str] = mapped_column(
        String(30),
        server_default=MedicalInformationStatus.NOT_REPORTED.value,
        nullable=False,
    )

    __table_args__ = (
        enum_check(
            "status",
            VisitStatus,
            "visit_status",
        ),
        enum_check(
            "medical_history_status",
            MedicalInformationStatus,
            "history_status",
        ),
        enum_check(
            "medication_status",
            MedicalInformationStatus,
            "medication_status",
        ),
        enum_check(
            "allergy_status",
            MedicalInformationStatus,
            "allergy_status",
        ),
        Index(
            "ix_patient_visits_patient_created",
            "patient_id",
            "created_at",
        ),
    )


# ==================================================
# 8. MEDICAL HISTORY
# ==================================================

class MedicalHistory(RecordMixin, Base):

    __tablename__ = "medical_history"

    visit_id: Mapped[int] = mapped_column(
        ForeignKey("patient_visits.id"),
        nullable=False,
        index=True,
    )

    condition_name: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
    )

    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint(
            "visit_id",
            "condition_name",
            name="uq_history_visit_condition",
        ),
    )


# ==================================================
# 9. PATIENT ALLERGIES
# ==================================================

class PatientAllergy(RecordMixin, Base):

    __tablename__ = "patient_allergies"

    visit_id: Mapped[int] = mapped_column(
        ForeignKey("patient_visits.id"),
        nullable=False,
        index=True,
    )

    allergen: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
    )

    reported_reaction: Mapped[str | None] = mapped_column(
        Text
    )

    __table_args__ = (
        UniqueConstraint(
            "visit_id",
            "allergen",
            name="uq_allergies_visit_allergen",
        ),
    )


# ==================================================
# 10. PATIENT MEDICATIONS
# ==================================================

class PatientMedication(RecordMixin, Base):

    __tablename__ = "patient_medications"

    visit_id: Mapped[int] = mapped_column(
        ForeignKey("patient_visits.id"),
        nullable=False,
        index=True,
    )

    medication_name: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
    )

    reported_dosage: Mapped[str | None] = mapped_column(
        String(100)
    )

    reported_frequency: Mapped[str | None] = mapped_column(
        String(100)
    )

    __table_args__ = (
        UniqueConstraint(
            "visit_id",
            "medication_name",
            name="uq_medications_visit_name",
        ),
    )


# ==================================================
# 11. DOCTOR SCHEDULES
# ==================================================

class DoctorSchedule(RecordMixin, Base):

    __tablename__ = "doctor_schedules"

    doctor_id: Mapped[int] = mapped_column(
        ForeignKey("doctors.id"),
        nullable=False,
        index=True,
    )

    starts_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    ends_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("true"),
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "ends_at > starts_at",
            name="valid_schedule_interval",
        ),
        UniqueConstraint(
            "doctor_id",
            "starts_at",
            name="uq_schedule_doctor_start",
        ),
        UniqueConstraint(
            "id",
            "doctor_id",
            name="uq_schedule_id_doctor",
        ),
    )


# ==================================================
# 12. APPOINTMENT SLOTS
# ==================================================

class AppointmentSlot(RecordMixin, Base):

    __tablename__ = "appointment_slots"

    schedule_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        index=True,
    )

    doctor_id: Mapped[int] = mapped_column(
        ForeignKey("doctors.id"),
        nullable=False,
    )

    starts_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    ends_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    is_blocked: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("false"),
        nullable=False,
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["schedule_id", "doctor_id"],
            ["doctor_schedules.id", "doctor_schedules.doctor_id"],
            name="fk_slot_schedule_doctor",
        ),
        UniqueConstraint(
            "doctor_id",
            "starts_at",
            name="uq_slot_doctor_start",
        ),
        UniqueConstraint(
            "id",
            "doctor_id",
            name="uq_slot_id_doctor",
        ),
        CheckConstraint(
            "ends_at = starts_at + interval '15 minutes'",
            name="slot_duration",
        ),
        CheckConstraint(
            "mod(EXTRACT(EPOCH FROM starts_at), 900) = 0",
            name="slot_time_alignment",
        ),
        Index(
            "ix_slots_doctor_time",
            "doctor_id",
            "starts_at",
        ),
    )


# ==================================================
# 13. INTAKE SESSIONS
# ==================================================

class IntakeSession(RecordMixin, Base):

    __tablename__ = "intake_sessions"

    visit_id: Mapped[int] = mapped_column(
        ForeignKey("patient_visits.id"),
        nullable=False,
        index=True,
    )

    kiosk_id: Mapped[int] = mapped_column(
        ForeignKey("kiosks.id"),
        nullable=False,
        index=True,
    )

    session_code: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False,
    )

    language: Mapped[str] = mapped_column(
        String(10),
        server_default="en",
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        server_default=IntakeStatus.IN_PROGRESS.value,
        nullable=False,
    )

    draft_data: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    __table_args__ = (
        enum_check(
            "status",
            IntakeStatus,
            "intake_status",
        ),
        CheckConstraint(
            "language IN ('en', 'ta')",
            name="intake_language",
        ),
        CheckConstraint(
            "(status = 'confirmed' AND confirmed_at IS NOT NULL) "
            "OR "
            "(status <> 'confirmed' AND confirmed_at IS NULL)",
            name="intake_confirmation",
        ),
        Index(
            "uq_intake_active_visit",
            "visit_id",
            unique=True,
            postgresql_where=text("status = 'in_progress'"),
        ),
        Index(
            "uq_intake_active_kiosk",
            "kiosk_id",
            unique=True,
            postgresql_where=text("status = 'in_progress'"),
        ),
    )


# ==================================================
# 14. CLINICAL REVIEWS
# ==================================================

class ClinicalReview(RecordMixin, Base):

    __tablename__ = "clinical_reviews"

    visit_id: Mapped[int] = mapped_column(
        ForeignKey("patient_visits.id"),
        nullable=False,
        index=True,
    )

    reviewer_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
    )

    priority: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    disposition: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    review_notes: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    reviewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        enum_check(
            "priority",
            ClinicalPriority,
            "clinical_priority",
        ),
        enum_check(
            "disposition",
            ClinicalDisposition,
            "clinical_disposition",
        ),
        CheckConstraint(
            "(disposition = 'appointment' "
            "AND priority IN ('routine', 'expedited')) "
            "OR "
            "(disposition = 'urgent_handoff' "
            "AND priority = 'urgent') "
            "OR "
            "(disposition = 'manual_review' "
            "AND priority = 'unassigned')",
            name="priority_disposition_consistency",
        ),
        UniqueConstraint(
            "id",
            "visit_id",
            "disposition",
            name="uq_review_visit_disposition",
        ),
    )


# ==================================================
# 15. DOCTOR APPROVAL REQUESTS
# ==================================================

class ApprovalRequest(RecordMixin, Base):

    __tablename__ = "approval_requests"

    visit_id: Mapped[int] = mapped_column(
        ForeignKey("patient_visits.id"),
        nullable=False,
        index=True,
    )

    review_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    review_disposition: Mapped[str] = mapped_column(
        String(30),
        server_default="appointment",
        nullable=False,
    )

    slot_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    doctor_id: Mapped[int] = mapped_column(
        ForeignKey("doctors.id"),
        nullable=False,
        index=True,
    )

    requested_by_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
    )

    decision: Mapped[str] = mapped_column(
        String(30),
        server_default=ApprovalStatus.PENDING.value,
        nullable=False,
        index=True,
    )

    decided_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"),
        nullable=True,
    )

    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    decision_notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        ForeignKeyConstraint(
            ["review_id", "visit_id", "review_disposition"],
            [
                "clinical_reviews.id",
                "clinical_reviews.visit_id",
                "clinical_reviews.disposition",
            ],
            name="fk_approval_review_visit_disposition",
        ),
        ForeignKeyConstraint(
            ["slot_id", "doctor_id"],
            ["appointment_slots.id", "appointment_slots.doctor_id"],
            name="fk_approval_slot_doctor",
        ),
        ForeignKeyConstraint(
            ["doctor_id", "decided_by_id"],
            ["doctors.id", "doctors.user_id"],
            name="fk_approval_deciding_doctor",
        ),
        CheckConstraint(
            "review_disposition = 'appointment'",
            name="approval_requires_appointment_review",
        ),
        enum_check(
            "decision",
            ApprovalStatus,
            "approval_decision",
        ),
        CheckConstraint(
            "(decision = 'pending' "
            "AND decided_by_id IS NULL "
            "AND decided_at IS NULL) "
            "OR "
            "(decision IN ('approved', 'rejected') "
            "AND decided_by_id IS NOT NULL "
            "AND decided_at IS NOT NULL)",
            name="approval_decision_metadata",
        ),
        UniqueConstraint(
            "id",
            "visit_id",
            "slot_id",
            "decision",
            name="uq_approval_visit_slot_decision",
        ),
    )


# ==================================================
# 16. APPOINTMENTS
# ==================================================

class Appointment(RecordMixin, Base):

    __tablename__ = "appointments"

    appointment_code: Mapped[str] = mapped_column(
        String(40),
        unique=True,
        nullable=False,
    )

    visit_id: Mapped[int] = mapped_column(
        ForeignKey("patient_visits.id"),
        nullable=False,
        index=True,
    )

    slot_id: Mapped[int] = mapped_column(
        ForeignKey("appointment_slots.id"),
        nullable=False,
        index=True,
    )

    approval_id: Mapped[int] = mapped_column(
        Integer,
        unique=True,
        nullable=False,
    )

    approval_decision: Mapped[str] = mapped_column(
        String(30),
        server_default=ApprovalStatus.APPROVED.value,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        server_default=AppointmentStatus.BOOKED.value,
        nullable=False,
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["approval_id", "visit_id", "slot_id", "approval_decision"],
            [
                "approval_requests.id",
                "approval_requests.visit_id",
                "approval_requests.slot_id",
                "approval_requests.decision",
            ],
            name="fk_appointment_approved_request",
        ),
        CheckConstraint(
            "approval_decision = 'approved'",
            name="appointment_requires_approval",
        ),
        enum_check(
            "status",
            AppointmentStatus,
            "appointment_status",
        ),

        # A cancelled appointment releases its slot.
        # Completed and no-show appointments retain history.

        Index(
            "uq_appointments_occupied_slot",
            "slot_id",
            unique=True,
            postgresql_where=text("status <> 'cancelled'"),
        ),

        # A visit cannot hold two active appointments.

        Index(
            "uq_appointments_active_visit",
            "visit_id",
            unique=True,
            postgresql_where=text(
                "status IN ('booked', 'checked_in')"
            ),
        ),
    )


# ==================================================
# 17. PRIORITY QUEUE
# ==================================================

class PriorityQueue(RecordMixin, Base):

    __tablename__ = "priority_queue"

    appointment_id: Mapped[int] = mapped_column(
        ForeignKey("appointments.id"),
        unique=True,
        nullable=False,
    )

    queue_token: Mapped[str] = mapped_column(
        String(40),
        unique=True,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        server_default=QueueStatus.WAITING.value,
        nullable=False,
        index=True,
    )

    checked_in_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        enum_check(
            "status",
            QueueStatus,
            "queue_status",
        ),
    )


# ==================================================
# 18. NOTIFICATIONS
# ==================================================

class Notification(RecordMixin, Base):

    __tablename__ = "notifications"

    visit_id: Mapped[int] = mapped_column(
        ForeignKey("patient_visits.id"),
        nullable=False,
        index=True,
    )

    recipient_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )

    notification_type: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
    )

    message: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )

    acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    __table_args__ = (
        enum_check(
            "notification_type",
            NotificationType,
            "notification_type",
        ),
    )


# ==================================================
# 19. AUDIT LOGS
# ==================================================

class AuditLog(RecordMixin, Base):

    __tablename__ = "audit_logs"

    event_key: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
    )

    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"),
        nullable=True,
        index=True,
    )

    event_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )

    entity_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    entity_id: Mapped[str | None] = mapped_column(
        String(100)
    )

    event_data: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )