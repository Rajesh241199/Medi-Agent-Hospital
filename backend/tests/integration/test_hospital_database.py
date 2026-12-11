from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import pytest

from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.connection import engine

from app.database.seed import (
    seed_demo,
    get_database_counts,
)

from app.models import (
    Patient,
    PatientVisit,
    Doctor,
    AppointmentSlot,
    ClinicalReview,
    ApprovalRequest,
    Appointment,
    PriorityQueue,
    IntakeSession,
    Kiosk,
)


# ==========================================================
# TEST DATABASE CONFIGURATION
# ==========================================================

TEST_DATABASE_NAME = "mediagent_hospital_test"


@pytest.fixture(scope="module", autouse=True)
def require_test_database():

    if settings.db_name != TEST_DATABASE_NAME:

        pytest.skip(
            "Hospital database integration tests require "
            "the isolated mediagent_hospital_test database."
        )

    # Verify the actual connected PostgreSQL database.
    # Never run mutation tests against the main database.

    with engine.connect() as connection:

        actual_database = connection.scalar(
            text("SELECT current_database()")
        )

    assert actual_database == TEST_DATABASE_NAME, (
        "Unsafe test database connection detected. "
        "Database integration tests stopped."
    )

    assert settings.poc_mode is True

    assert settings.synthetic_data_only is True


# ==========================================================
# DATABASE TRANSACTION FIXTURE
# ==========================================================

@pytest.fixture
def db():

    with engine.connect() as connection:

        transaction = connection.begin()

        session = Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
        )

        try:

            yield session

        finally:

            session.close()

            if transaction.is_active:

                transaction.rollback()


# ==========================================================
# COMMON TEST HELPERS
# ==========================================================

def generate_test_code(prefix: str) -> str:

    return f"{prefix}-{uuid4().hex[:12]}"


def add_record(db: Session, record):

    db.add(record)

    db.flush()

    return record


# ==========================================================
# DATABASE CONSTRAINT ASSERTION HELPER
# ==========================================================

@contextmanager
def expect_constraint_failure(
    db: Session,
    *constraint_names: str,
):

    # Use a nested transaction so an expected
    # integrity failure does not invalidate
    # the remaining test transaction.

    with pytest.raises(IntegrityError) as error:

        with db.begin_nested():

            yield

    diagnostic = getattr(
        error.value.orig,
        "diag",
        None,
    )

    actual_constraint = getattr(
        diagnostic,
        "constraint_name",
        None,
    )

    assert actual_constraint in constraint_names, (
        f"Expected constraint: {constraint_names}. "
        f"Actual constraint: {actual_constraint}."
    )


# ==========================================================
# RETRIEVE SAMPLE PATIENT
# ==========================================================

def get_sample_patient(db: Session) -> Patient:

    patient = db.scalar(
        select(Patient)
        .order_by(Patient.id)
        .limit(1)
    )

    assert patient is not None, (
        "Synthetic patient records are missing."
    )

    return patient


# ==========================================================
# RETRIEVE SAMPLE APPOINTMENT SLOT
# ==========================================================

def get_sample_slot(db: Session) -> AppointmentSlot:

    occupied_slots = (
        select(Appointment.slot_id)
        .where(Appointment.status != "cancelled")
    )

    slot = db.scalar(
        select(AppointmentSlot)
        .where(
            AppointmentSlot.id.not_in(occupied_slots),
            AppointmentSlot.is_blocked.is_(False),
        )
        .order_by(AppointmentSlot.id.desc())
        .limit(1)
    )

    assert slot is not None, (
        "No unoccupied synthetic appointment slots found."
    )

    return slot


# ==========================================================
# RETRIEVE EXISTING BOOKED APPOINTMENT
# ==========================================================

def get_booked_appointment(
    db: Session,
) -> Appointment:

    appointment = db.scalar(
        select(Appointment)
        .where(
            Appointment.status == "booked"
        )
        .order_by(Appointment.id)
        .limit(1)
    )

    assert appointment is not None, (
        "Synthetic booked appointment not found."
    )

    return appointment


# ==========================================================
# CREATE SYNTHETIC TEST VISIT
# ==========================================================

def create_visit(db: Session) -> PatientVisit:

    patient = get_sample_patient(db)

    return add_record(
        db,
        PatientVisit(
            visit_code=generate_test_code(
                "TEST-VISIT"
            ),
            patient_id=patient.id,
            complaint="Synthetic database test",
            symptom_duration=None,
            status="awaiting_review",
        ),
    )


# ==========================================================
# CREATE SIMULATED CLINICAL REVIEW
# ==========================================================

def create_review(
    db: Session,
    visit: PatientVisit,
) -> ClinicalReview:

    reviewer_id = db.scalar(
        select(
            ClinicalReview.reviewer_user_id
        )
        .order_by(ClinicalReview.id)
        .limit(1)
    )

    assert reviewer_id is not None

    return add_record(
        db,
        ClinicalReview(
            visit_id=visit.id,
            reviewer_user_id=reviewer_id,
            priority="routine",
            disposition="appointment",
            review_notes=(
                "Synthetic database integration test. "
                "Simulated human review."
            ),
        ),
    )


# ==========================================================
# CREATE DOCTOR APPROVAL REQUEST
# ==========================================================

def create_approval(
    db: Session,
    review: ClinicalReview,
    slot: AppointmentSlot,
    approved: bool = True,
    deciding_user_id: int | None = None,
) -> ApprovalRequest:

    doctor = db.get(
        Doctor,
        slot.doctor_id,
    )

    assert doctor is not None

    if approved:

        deciding_user_id = (
            doctor.user_id
            if deciding_user_id is None
            else deciding_user_id
        )

    else:

        deciding_user_id = None

    return add_record(
        db,
        ApprovalRequest(
            visit_id=review.visit_id,

            review_id=review.id,

            review_disposition="appointment",

            slot_id=slot.id,

            doctor_id=doctor.id,

            requested_by_id=(
                review.reviewer_user_id
            ),

            decision=(
                "approved"
                if approved
                else "pending"
            ),

            decided_by_id=deciding_user_id,

            decided_at=(
                datetime.now(timezone.utc)
                if approved
                else None
            ),

            decision_notes=(
                "Simulated doctor approval."
                if approved
                else None
            ),
        ),
    )


# ==========================================================
# CREATE APPOINTMENT
# ==========================================================

def create_appointment(
    db: Session,
    approval: ApprovalRequest,
) -> Appointment:

    return add_record(
        db,
        Appointment(
            appointment_code=generate_test_code(
                "TEST-APT"
            ),
            visit_id=approval.visit_id,
            slot_id=approval.slot_id,
            approval_id=approval.id,
            approval_decision="approved",
            status="booked",
        ),
    )


# ==========================================================
# TEST 1 - HOSPITAL DATABASE SCHEMA
# ==========================================================

def test_hospital_schema_exists(db):

    tables = set(
        inspect(
            db.connection()
        ).get_table_names()
    )

    expected_tables = {
        "roles",
        "users",
        "departments",
        "doctors",
        "patients",
        "kiosks",
        "patient_visits",
        "medical_history",
        "patient_allergies",
        "patient_medications",
        "doctor_schedules",
        "appointment_slots",
        "intake_sessions",
        "clinical_reviews",
        "approval_requests",
        "appointments",
        "priority_queue",
        "notifications",
        "audit_logs",
        "alembic_version",
    }

    missing_tables = expected_tables - tables

    assert not missing_tables, (
        f"Missing database tables: {missing_tables}"
    )


# ==========================================================
# TEST 2 - SYNTHETIC DATA IDEMPOTENCY
# ==========================================================

def test_seed_idempotency():

    first_counts = seed_demo()

    second_counts = seed_demo()

    assert first_counts == second_counts

    assert second_counts["patients"] == 100

    assert second_counts["doctors"] == 12

    assert second_counts["appointment_slots"] == 720

    assert second_counts["audit_logs"] == 1


# ==========================================================
# TEST 3 - EXPECTED SYNTHETIC DATASET
# ==========================================================

def test_synthetic_dataset_counts(db):

    counts = get_database_counts(db)

    expected_counts = {
        "appointment_slots": 720,
        "appointments": 4,
        "approval_requests": 5,
        "audit_logs": 1,
        "clinical_reviews": 6,
        "departments": 6,
        "doctor_schedules": 60,
        "doctors": 12,
        "intake_sessions": 6,
        "kiosks": 3,
        "medical_history": 25,
        "notifications": 6,
        "patient_allergies": 10,
        "patient_medications": 25,
        "patient_visits": 106,
        "patients": 100,
        "priority_queue": 2,
        "roles": 4,
        "users": 20,
    }

    for table_name, expected_count in (
        expected_counts.items()
    ):

        assert counts[table_name] == expected_count, (
            f"{table_name}: expected "
            f"{expected_count}, "
            f"received {counts[table_name]}"
        )


# ==========================================================
# TEST 4 - REJECT NON-SYNTHETIC PATIENT RECORDS
# ==========================================================

def test_non_synthetic_patient_rejected(db):

    with expect_constraint_failure(
        db,
        "ck_patients_synthetic_patient_only",
        "synthetic_patient_only",
    ):

        add_record(
            db,
            Patient(
                patient_code=generate_test_code(
                    "TEST-PAT"
                ),
                full_name="Synthetic Test Record",
                date_of_birth=date(1990, 1, 1),
                preferred_language="en",
                is_synthetic=False,
            ),
        )


# ==========================================================
# TEST 5 - REJECT INVALID ALLERGY STATUS
# ==========================================================

def test_invalid_allergy_status_rejected(db):

    patient = get_sample_patient(db)

    with expect_constraint_failure(
        db,
        "ck_patient_visits_allergy_status",
        "allergy_status",
    ):

        add_record(
            db,
            PatientVisit(
                visit_code=generate_test_code(
                    "TEST-VISIT"
                ),
                patient_id=patient.id,
                allergy_status="invalid_status",
            ),
        )


# ==========================================================
# TEST 6 - PREVENT DUPLICATE DOCTOR SLOTS
# ==========================================================

def test_duplicate_doctor_slot_rejected(db):

    existing = get_sample_slot(db)

    with expect_constraint_failure(
        db,
        "uq_slot_doctor_start",
    ):

        add_record(
            db,
            AppointmentSlot(
                schedule_id=existing.schedule_id,
                doctor_id=existing.doctor_id,
                starts_at=existing.starts_at,
                ends_at=existing.ends_at,
                is_blocked=False,
            ),
        )


# ==========================================================
# TEST 7 - REJECT INVALID SLOT ALIGNMENT
# ==========================================================

def test_unaligned_slot_rejected(db):

    existing = get_sample_slot(db)

    invalid_start = (
        existing.starts_at
        + timedelta(minutes=1)
    )

    with expect_constraint_failure(
        db,
        "ck_appointment_slots_slot_time_alignment",
        "slot_time_alignment",
    ):

        add_record(
            db,
            AppointmentSlot(
                schedule_id=existing.schedule_id,
                doctor_id=existing.doctor_id,

                starts_at=invalid_start,

                ends_at=(
                    invalid_start
                    + timedelta(minutes=15)
                ),

                is_blocked=False,
            ),
        )


# ==========================================================
# TEST 8 - APPOINTMENT REQUIRES APPROVED REQUEST
# ==========================================================

def test_pending_approval_cannot_create_appointment(
    db,
):

    visit = create_visit(db)

    review = create_review(
        db,
        visit,
    )

    slot = get_sample_slot(db)

    approval = create_approval(
        db=db,
        review=review,
        slot=slot,
        approved=False,
    )

    assert approval.decision == "pending"

    with expect_constraint_failure(
        db,
        "fk_appointment_approved_request",
    ):

        create_appointment(
            db,
            approval,
        )


# ==========================================================
# TEST 9 - URGENT HANDOFF RESTRICTIONS
# ==========================================================

def test_urgent_review_cannot_authorize_appointment(
    db,
):

    review = db.scalar(
        select(ClinicalReview)
        .where(
            ClinicalReview.disposition
            == "urgent_handoff"
        )
        .limit(1)
    )

    assert review is not None

    slot = get_sample_slot(db)

    with expect_constraint_failure(
        db,
        "fk_approval_review_visit_disposition",
    ):

        create_approval(
            db=db,
            review=review,
            slot=slot,
            approved=False,
        )


# ==========================================================
# TEST 10 - REJECT INCORRECT APPROVING DOCTOR
# ==========================================================

def test_wrong_doctor_cannot_approve(db):

    visit = create_visit(db)

    review = create_review(
        db,
        visit,
    )

    slot = get_sample_slot(db)

    incorrect_doctor = db.scalar(
        select(Doctor)
        .where(
            Doctor.id != slot.doctor_id
        )
        .limit(1)
    )

    assert incorrect_doctor is not None

    with expect_constraint_failure(
        db,
        "fk_approval_deciding_doctor",
    ):

        create_approval(
            db=db,
            review=review,
            slot=slot,
            approved=True,
            deciding_user_id=(
                incorrect_doctor.user_id
            ),
        )


# ==========================================================
# TEST 11 - PREVENT DOUBLE BOOKING
# ==========================================================

def test_duplicate_slot_booking_rejected(db):

    existing = get_booked_appointment(db)

    slot = db.get(
        AppointmentSlot,
        existing.slot_id,
    )

    assert slot is not None

    visit = create_visit(db)

    review = create_review(
        db,
        visit,
    )

    approval = create_approval(
        db=db,
        review=review,
        slot=slot,
        approved=True,
    )

    with expect_constraint_failure(
        db,
        "uq_appointments_occupied_slot",
    ):

        create_appointment(
            db,
            approval,
        )


# ==========================================================
# TEST 12 - PREVENT MULTIPLE ACTIVE APPOINTMENTS
# ==========================================================

def test_duplicate_active_visit_booking_rejected(
    db,
):

    existing = get_booked_appointment(db)

    original_approval = db.get(
        ApprovalRequest,
        existing.approval_id,
    )

    assert original_approval is not None

    review = db.get(
        ClinicalReview,
        original_approval.review_id,
    )

    assert review is not None

    occupied_slots = (
        select(Appointment.slot_id)
        .where(Appointment.status != "cancelled")
    )

    different_slot = db.scalar(
        select(AppointmentSlot)
        .where(
            AppointmentSlot.doctor_id
            == original_approval.doctor_id,
            AppointmentSlot.id.not_in(occupied_slots),
            AppointmentSlot.is_blocked.is_(False),
        )
        .order_by(AppointmentSlot.starts_at)
        .limit(1)
    )

    assert different_slot is not None

    assert different_slot.id != existing.slot_id

    approval = create_approval(
        db=db,
        review=review,
        slot=different_slot,
        approved=True,
    )

    with expect_constraint_failure(
        db,
        "uq_appointments_active_visit",
    ):

        create_appointment(
            db,
            approval,
        )


# ==========================================================
# TEST 13 - CANCELLED APPOINTMENT RELEASES SLOT
# ==========================================================

def test_cancelled_appointment_releases_slot(db):

    existing = get_booked_appointment(db)

    slot = db.get(
        AppointmentSlot,
        existing.slot_id,
    )

    assert slot is not None

    # Cancel the existing synthetic appointment.

    existing.status = "cancelled"

    db.flush()

    # Create another synthetic patient visit.

    visit = create_visit(db)

    review = create_review(
        db,
        visit,
    )

    approval = create_approval(
        db=db,
        review=review,
        slot=slot,
        approved=True,
    )

    new_appointment = create_appointment(
        db,
        approval,
    )

    assert new_appointment.id != existing.id

    assert new_appointment.slot_id == existing.slot_id

    assert new_appointment.status == "booked"

    assert existing.status == "cancelled"


# ==========================================================
# TEST 14 - PREVENT DUPLICATE PATIENT QUEUE ENTRIES
# ==========================================================

def test_duplicate_queue_entry_rejected(db):

    existing = db.scalar(
        select(PriorityQueue)
        .order_by(PriorityQueue.id)
        .limit(1)
    )

    assert existing is not None

    with expect_constraint_failure(
        db,
        "uq_priority_queue_appointment_id",
        "priority_queue_appointment_id_key",
    ):

        add_record(
            db,
            PriorityQueue(
                appointment_id=(
                    existing.appointment_id
                ),
                queue_token=generate_test_code(
                    "TEST-QUEUE"
                ),
                status="waiting",
            ),
        )


# ==========================================================
# TEST 15 - PROTECT ACTIVE KIOSK SESSIONS
# ==========================================================

def test_kiosk_cannot_hold_two_active_sessions(
    db,
):

    kiosk = db.scalar(
        select(Kiosk)
        .order_by(Kiosk.id)
        .limit(1)
    )

    assert kiosk is not None

    first_visit = create_visit(db)

    second_visit = create_visit(db)

    first_session = add_record(
        db,
        IntakeSession(
            visit_id=first_visit.id,
            kiosk_id=kiosk.id,
            session_code=generate_test_code(
                "TEST-SESSION"
            ),
            language="en",
            status="in_progress",
        ),
    )

    assert first_session.status == "in_progress"

    # The same kiosk must not hold two
    # simultaneous active patient sessions.

    with expect_constraint_failure(
        db,
        "uq_intake_active_kiosk",
    ):

        add_record(
            db,
            IntakeSession(
                visit_id=second_visit.id,
                kiosk_id=kiosk.id,
                session_code=generate_test_code(
                    "TEST-SESSION"
                ),
                language="en",
                status="in_progress",
            ),
        )