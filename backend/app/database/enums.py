from enum import StrEnum


class UserRole(StrEnum):
    ADMIN = "admin"
    DOCTOR = "doctor"
    CLINICAL_ASSISTANT = "clinical_assistant"
    RECEPTIONIST = "receptionist"


class MedicalInformationStatus(StrEnum):
    NOT_REPORTED = "not_reported"
    UNKNOWN = "unknown"
    NONE_REPORTED = "none_reported"
    PRESENT = "present"
    REQUIRES_CLARIFICATION = "requires_clarification"


class VisitStatus(StrEnum):
    INTAKE = "intake"
    AWAITING_REVIEW = "awaiting_review"
    AWAITING_APPROVAL = "awaiting_approval"
    BOOKED = "booked"
    URGENT_HANDOFF = "urgent_handoff"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class IntakeStatus(StrEnum):
    IN_PROGRESS = "in_progress"
    CONFIRMED = "confirmed"
    ABANDONED = "abandoned"


class ClinicalPriority(StrEnum):
    ROUTINE = "routine"
    EXPEDITED = "expedited"
    URGENT = "urgent"
    UNASSIGNED = "unassigned"


class ClinicalDisposition(StrEnum):
    APPOINTMENT = "appointment"
    URGENT_HANDOFF = "urgent_handoff"
    MANUAL_REVIEW = "manual_review"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class AppointmentStatus(StrEnum):
    BOOKED = "booked"
    CHECKED_IN = "checked_in"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"


class QueueStatus(StrEnum):
    WAITING = "waiting"
    CALLED = "called"
    IN_CONSULTATION = "in_consultation"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class NotificationType(StrEnum):
    URGENT_HANDOFF = "urgent_handoff"
    APPROVAL_REQUEST = "approval_request"
    APPOINTMENT_CONFIRMED = "appointment_confirmed"
    MANUAL_REVIEW = "manual_review"


class KioskStatus(StrEnum):
    ACTIVE = "active"
    OFFLINE = "offline"
    MAINTENANCE = "maintenance"