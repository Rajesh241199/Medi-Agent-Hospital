"""
MediAgent Hospital AI

Integration tests for:

Phase 5:
    Clinical screening and human clinical review.

Phase 6:
    Doctor acceptance, calendar management,
    appointment negotiation and transactional booking.

Phase 7:
    Persistent human-in-the-loop workflow transitions.

Safety:
    Uses only the isolated synthetic test database.
    Uses temporary test credentials.
    Rolls back transactions after each test.
    Does not require cloud services.
"""

from contextlib import contextmanager
from datetime import timedelta
from uuid import uuid4

import pytest

from fastapi.testclient import TestClient

from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.api import hospital as hospital_api
from app.api import scheduling as scheduling_api

from app.core.config import settings

from app.core.hospital_security import (
    _rate_buckets,
    hash_password,
    utc_now,
)

from app.database.connection import engine

from app.main import app

from app.models import (
    Appointment,
    AppointmentSlot,
    ApprovalRequest,
    ClinicalReview,
    Doctor,
    IntakeSession,
    Kiosk,
    KioskCredential,
    PatientVisit,
    PriorityQueue,
    User,
)

from app.models.scheduling_case import (
    SchedulingCase,
)

from app.models.negotiation import (
    AppointmentProposal,
    ConsultationRequest,
    DoctorCalendarEvent,
    DoctorPreference,
)

from app.services import scheduling_service

from app.services.negotiation_service import (
    LOCAL_TZ,
)


# ==========================================================
# TEST CONFIGURATION
# ==========================================================

TEST_DATABASE = "mediagent_hospital_test"

TEST_PASSWORD = "Synthetic-Integration-Password-2026"

TEST_JWT_SECRET = (
    "mediagent-synthetic-integration-test-"
    + ("x" * 48)
)

API = "/api/v1"

SUCCESS_CODES = {200, 201}


# ==========================================================
# DATABASE SAFETY VALIDATION
# ==========================================================

def validate_test_database(connection):

    assert settings.db_name == TEST_DATABASE, (
        "Integration tests must use "
        "mediagent_hospital_test."
    )

    assert settings.poc_mode is True

    assert settings.synthetic_data_only is True

    actual_database = connection.scalar(
        text("SELECT current_database()")
    )

    assert actual_database == TEST_DATABASE, (
        f"Unexpected database: {actual_database}"
    )


# ==========================================================
# TEST DATABASE AND FASTAPI FIXTURE
# ==========================================================

@pytest.fixture
def environment(monkeypatch):

    assert settings.db_name == TEST_DATABASE, (
        "Set DB_NAME=mediagent_hospital_test "
        "before running integration tests."
    )

    monkeypatch.setenv(
        "MEDIAGENT_JWT_SECRET",
        TEST_JWT_SECRET,
    )

    monkeypatch.setenv(
        "LANGSMITH_TRACING",
        "false",
    )

    monkeypatch.setenv(
        "LANGCHAIN_TRACING_V2",
        "false",
    )

    _rate_buckets.clear()

    with engine.connect() as connection:

        validate_test_database(connection)

        connection.rollback()

        outer_transaction = connection.begin()

        previous_overrides = dict(
            app.dependency_overrides
        )

        client = None

        try:

            encoded_password = hash_password(
                TEST_PASSWORD
            )

            # ----------------------------------------------
            # Configure temporary test credentials.
            # ----------------------------------------------

            with Session(
                bind=connection,
                join_transaction_mode="create_savepoint",
            ) as db:

                with db.begin():

                    for username in (
                        "demo_admin",
                        "assistant01",
                        "doctor01",
                        "doctor03",
                        "demo_receptionist",
                    ):

                        user = db.scalar(
                            select(User).where(
                                User.username == username
                            )
                        )

                        assert user is not None, (
                            f"Missing seeded user: {username}"
                        )

                        user.password_hash = (
                            encoded_password
                        )

                        user.is_active = True

                    for code in (
                        "KIOSK-01",
                        "KIOSK-02",
                    ):

                        kiosk = db.scalar(
                            select(Kiosk).where(
                                Kiosk.kiosk_code == code
                            )
                        )

                        assert kiosk is not None, (
                            f"Missing seeded kiosk: {code}"
                        )

                        credential = db.scalar(
                            select(KioskCredential)
                            .where(
                                KioskCredential.kiosk_id
                                == kiosk.id
                            )
                        )

                        if credential is None:

                            credential = KioskCredential(
                                kiosk_id=kiosk.id,
                                password_hash=(
                                    encoded_password
                                ),
                                is_active=True,
                            )

                            db.add(credential)

                        else:

                            credential.password_hash = (
                                encoded_password
                            )

                            credential.is_active = True

            # ----------------------------------------------
            # Reuse the isolated database connection
            # for API requests.
            # ----------------------------------------------

            def override_db():

                with Session(
                    bind=connection,
                    join_transaction_mode="create_savepoint",
                ) as db:

                    yield db

            app.dependency_overrides[
                hospital_api.get_db
            ] = override_db

            scheduling_dependency = getattr(
                scheduling_api,
                "get_db",
                None,
            )

            if scheduling_dependency is not None:

                app.dependency_overrides[
                    scheduling_dependency
                ] = override_db

            # ----------------------------------------------
            # Use an allowed local hostname.
            # ----------------------------------------------

            client = TestClient(
                app,
                base_url="http://127.0.0.1:8001",
            )

            yield {
                "client": client,
                "connection": connection,
                "tokens": {},
            }

        finally:

            if client is not None:

                client.close()

            app.dependency_overrides.clear()

            app.dependency_overrides.update(
                previous_overrides
            )

            if outer_transaction.is_active:

                outer_transaction.rollback()

            _rate_buckets.clear()


# ==========================================================
# DIRECT DATABASE INSPECTION
# ==========================================================

@contextmanager
def database(environment):

    with Session(
        bind=environment["connection"],
        join_transaction_mode="create_savepoint",
    ) as db:

        yield db


# ==========================================================
# HTTP REQUEST HELPER
# ==========================================================

def request(
    environment,
    method,
    path,
    expected=200,
    **kwargs,
):

    client = environment["client"]

    response = client.request(
        method,
        path,
        **kwargs,
    )

    allowed = (
        {expected}
        if isinstance(expected, int)
        else set(expected)
    )

    assert response.status_code in allowed, (
        f"\nRequest: {method} {path}"
        f"\nExpected HTTP: {allowed}"
        f"\nActual HTTP: {response.status_code}"
        f"\nResponse: {response.text[:1500]}"
    )

    if not response.content:

        return {}

    return response.json()


# ==========================================================
# AUTHENTICATION HELPERS
# ==========================================================

def login(environment, username):

    tokens = environment["tokens"]

    if username in tokens:

        return tokens[username]

    kiosk = username.startswith("KIOSK-")

    endpoint = (
        f"{API}/auth/kiosk/login"
        if kiosk
        else f"{API}/auth/login"
    )

    identity_field = (
        "kiosk_code"
        if kiosk
        else "username"
    )

    result = request(
        environment,
        "POST",
        endpoint,
        expected=200,
        json={
            identity_field: username,
            "password": TEST_PASSWORD,
        },
    )

    assert result.get("access_token")

    tokens[username] = result

    return result


def auth(environment, username):

    result = login(
        environment,
        username,
    )

    return {
        "Authorization": (
            f"Bearer {result['access_token']}"
        )
    }


# ==========================================================
# DISCOVER REVISED SCHEDULING ENDPOINTS
# ==========================================================

def schema_matches(schema, schema_name):

    reference = schema.get("$ref", "")

    title = schema.get("title", "")

    component = reference.rsplit("/", 1)[-1]

    if (
        component == schema_name
        or component.endswith(
            "__" + schema_name
        )
        or title == schema_name
    ):

        return True

    for key in (
        "allOf",
        "anyOf",
        "oneOf",
    ):

        if any(
            schema_matches(item, schema_name)
            for item in schema.get(key, [])
        ):

            return True

    return False


def endpoint_for(schema_name):

    matches = []

    paths = app.openapi()["paths"]

    for path, operations in paths.items():

        if not path.startswith(API):

            continue

        for method in (
            "post",
            "put",
            "patch",
        ):

            operation = operations.get(
                method,
                {},
            )

            schema = (
                operation
                .get("requestBody", {})
                .get("content", {})
                .get("application/json", {})
                .get("schema", {})
            )

            if schema_matches(
                schema,
                schema_name,
            ):

                matches.append(
                    (method.upper(), path)
                )

    assert len(matches) == 1, (
        f"Expected one endpoint for {schema_name}, "
        f"found: {matches}. "
        "Verify app/api/scheduling.py."
    )

    return matches[0]


def action(
    environment,
    schema_name,
    username,
    payload,
    expected=SUCCESS_CODES,
    **identifiers,
):

    method, path = endpoint_for(
        schema_name
    )

    for key, value in identifiers.items():

        path = path.replace(
            "{" + key + "}",
            str(value),
        )

    assert "{" not in path, (
        f"Unresolved endpoint parameters: {path}"
    )

    return request(
        environment,
        method,
        path,
        expected=expected,
        headers=auth(
            environment,
            username,
        ),
        json=payload,
    )


# ==========================================================
# SEEDED DOCTOR HELPER
# ==========================================================

def get_doctor(environment, username="doctor01"):

    with database(environment) as db:

        doctor = db.scalar(
            select(Doctor)
            .join(
                User,
                User.id == Doctor.user_id,
            )
            .where(
                User.username == username
            )
        )

        assert doctor is not None, (
            f"No doctor linked to {username}"
        )

        return {
            "id": doctor.id,
            "department_id": doctor.department_id,
            "user_id": doctor.user_id,
        }


# ==========================================================
# APPOINTMENT COUNTERS
# ==========================================================

def appointment_count(environment):

    with database(environment) as db:

        return db.scalar(
            select(func.count())
            .select_from(Appointment)
        )


# ==========================================================
# CREATE SYNTHETIC PATIENT INTAKE
# ==========================================================

def create_intake(
    environment,
    urgent=False,
    kiosk_code="KIOSK-01",
):

    kiosk_headers = auth(
        environment,
        kiosk_code,
    )

    intake = request(
        environment,
        "POST",
        f"{API}/intake/start",
        expected=201,
        headers=kiosk_headers,
        json={
            "mode": "new",
            "synthetic": True,
            "date_of_birth": "1990-01-01",
            "language": "en",
        },
    )

    headers = {
        **kiosk_headers,
        "X-Intake-Token": (
            intake["intake_token"]
        ),
    }

    session_code = intake[
        "session_code"
    ]

    if urgent:

        result = request(
            environment,
            "POST",
            (
                f"{API}/intake/"
                f"{session_code}/staff-help"
            ),
            expected=200,
            headers=headers,
        )

        assert result["status"] == (
            "urgent_handoff"
        )

    else:

        result = request(
            environment,
            "POST",
            (
                f"{API}/intake/"
                f"{session_code}/confirm"
            ),
            expected=200,
            headers=headers,
            json={
                "version": intake["version"],
                "confirmed": True,
                "complaint": (
                    "Synthetic knee discomfort"
                ),
                "symptom_duration": "5 days",

                "medical_history": {
                    "status": "present",
                    "items": ["Diabetes"],
                },

                "medications": {
                    "status": "present",
                    "items": ["Metformin"],
                },

                "allergies": {
                    "status": "unknown",
                    "items": [],
                },
            },
        )

        assert result["status"] == (
            "awaiting_review"
        )

    return intake


# ==========================================================
# RETRIEVE CLINICAL REVIEW OPTIONS
# ==========================================================

def clinical_options(environment):

    options = request(
        environment,
        "GET",
        f"{API}/clinical/options",
        headers=auth(
            environment,
            "assistant01",
        ),
    )

    assert options[
        "appointment_priorities"
    ], (
        "No seeded outpatient priority values."
    )

    assert options[
        "handoff_priorities"
    ], (
        "No seeded handoff priority values."
    )

    return options


# ==========================================================
# CREATE HUMAN-AUTHORIZED SCHEDULING CASE
# ==========================================================

def create_case(
    environment,
    urgent=False,
):

    doctor = get_doctor(
        environment
    )

    intake = create_intake(
        environment,
        urgent=urgent,
    )

    options = clinical_options(
        environment
    )

    if urgent:

        payload = {
            "disposition": "urgent_handoff",

            "priority": options[
                "handoff_priorities"
            ][0],

            "department_id": None,

            "review_notes": (
                "Synthetic immediate staff handoff."
            ),

            "human_reviewed": True,
        }

    else:

        payload = {
            "disposition": "appointment",

            "priority": options[
                "appointment_priorities"
            ][0],

            "department_id": (
                doctor["department_id"]
            ),

            "review_notes": (
                "Synthetic intake independently "
                "reviewed by clinical staff."
            ),

            "human_reviewed": True,
        }

    result = request(
        environment,
        "POST",
        (
            f"{API}/clinical/visits/"
            f"{intake['visit_code']}/review"
        ),
        expected=SUCCESS_CODES,
        headers=auth(
            environment,
            "assistant01",
        ),
        json=payload,
    )

    assert result.get("case_id")

    return {
        "case_id": result["case_id"],
        "doctor": doctor,
        "visit_code": intake["visit_code"],
        "review": result,
    }


# ==========================================================
# INDEPENDENT WORKFLOW DATABASE SNAPSHOT
# ==========================================================

def snapshot(environment, case_id):

    with database(environment) as db:

        case = db.get(
            SchedulingCase,
            case_id,
        )

        assert case is not None

        consultation = db.scalar(
            select(ConsultationRequest)
            .where(
                ConsultationRequest.case_id
                == case_id
            )
            .order_by(
                ConsultationRequest.id.desc()
            )
            .limit(1)
        )

        result = {
            "case_id": case.id,

            "booking_state": case.state,

            "visit_id": case.visit_id,

            "review_id": case.review_id,

            "appointment_id": (
                case.current_appointment_id
            ),

            "consultation": None,

            "proposals": [],
        }

        if consultation is not None:

            result["consultation"] = {
                "id": consultation.id,

                "doctor_id": consultation.doctor_id,

                "decision": consultation.decision,

                "state": consultation.state,

                "deadline": consultation.deadline,

                "earliest_at": consultation.earliest_at,

                "is_reschedule": (
                    consultation.is_reschedule
                ),
            }

            rows = db.scalars(
                select(AppointmentProposal)
                .where(
                    AppointmentProposal.consultation_id
                    == consultation.id
                )
                .order_by(
                    AppointmentProposal.sequence
                )
            ).all()

            for proposal in rows:

                slot = db.get(
                    AppointmentSlot,
                    proposal.slot_id,
                )

                result["proposals"].append({
                    "id": proposal.id,

                    "slot_id": proposal.slot_id,

                    "sequence": proposal.sequence,

                    "state": proposal.state,

                    "starts_at": slot.starts_at,

                    "ends_at": slot.ends_at,

                    "appointment_id": (
                        proposal.appointment_id
                    ),

                    "doctor_user_id": (
                        proposal.doctor_user_id
                    ),

                    "patient_confirmed_at": (
                        proposal.patient_confirmed_at
                    ),
                })

        return result


def latest_proposal(environment, case_id):

    state = snapshot(
        environment,
        case_id,
    )

    assert state["proposals"], (
        "Expected an appointment proposal. "
        "Verify future seeded slots, doctor "
        "preferences and calendar availability."
    )

    return state["proposals"][-1]


# ==========================================================
# START CONSULTATION NEGOTIATION
# ==========================================================

def start_consultation(
    environment,
    case,
    expected=SUCCESS_CODES,
    **window,
):

    action(
        environment,

        "ConsultationStart",

        "assistant01",

        payload={
            "doctor_id": case["doctor"]["id"],
            **window,
        },

        expected=expected,

        case_id=case["case_id"],
    )

    return snapshot(
        environment,
        case["case_id"],
    )


# ==========================================================
# STAGE 1 — DOCTOR CASE DECISION
# ==========================================================

def decide_consultation(
    environment,
    case,
    decision="accepted",
    username="doctor01",
    expected=SUCCESS_CODES,
):

    state = snapshot(
        environment,
        case["case_id"],
    )

    consultation_id = state[
        "consultation"
    ]["id"]

    action(
        environment,

        "ConsultationDecision",

        username,

        payload={
            "decision": decision,
            "notes": (
                "Synthetic doctor consultation "
                "decision."
            ),
        },

        expected=expected,

        case_id=case["case_id"],

        consultation_id=consultation_id,

        request_id=consultation_id,
    )

    return snapshot(
        environment,
        case["case_id"],
    )


# ==========================================================
# STAGE 2 — DOCTOR SLOT DECISION
# ==========================================================

def decide_proposal(
    environment,
    case,
    decision="accepted",
    username="doctor01",
    proposal_id=None,
    expected=SUCCESS_CODES,
    **preferences,
):

    state = snapshot(
        environment,
        case["case_id"],
    )

    consultation_id = state[
        "consultation"
    ]["id"]

    if proposal_id is None:

        proposal_id = state[
            "proposals"
        ][-1]["id"]

    action(
        environment,

        "ProposalDecision",

        username,

        payload={
            "decision": decision,
            "notes": (
                "Synthetic doctor timing decision."
            ),
            **preferences,
        },

        expected=expected,

        case_id=case["case_id"],

        consultation_id=consultation_id,

        request_id=consultation_id,

        proposal_id=proposal_id,
    )

    return snapshot(
        environment,
        case["case_id"],
    )


# ==========================================================
# PATIENT AVAILABILITY CONFIRMATION
# ==========================================================

def confirm_patient(
    environment,
    case,
    decision="accepted",
    username="assistant01",
    expected=SUCCESS_CODES,
    proposal_id=None,
    **preferences,
):

    state = snapshot(
        environment,
        case["case_id"],
    )

    consultation_id = state[
        "consultation"
    ]["id"]

    if proposal_id is None:

        proposal_id = state[
            "proposals"
        ][-1]["id"]

    action(
        environment,

        "PatientDecision",

        username,

        payload={
            "decision": decision,

            "notes": (
                "Synthetic patient availability "
                "confirmed by clinical staff."
            ),

            "patient_contact_confirmed": True,

            **preferences,
        },

        expected=expected,

        case_id=case["case_id"],

        consultation_id=consultation_id,

        request_id=consultation_id,

        proposal_id=proposal_id,
    )

    return snapshot(
        environment,
        case["case_id"],
    )


# ==========================================================
# COMPLETE A STANDARD NEGOTIATION
# ==========================================================

def book_case(environment, case):

    start_consultation(
        environment,
        case,
    )

    accepted = decide_consultation(
        environment,
        case,
    )

    assert accepted[
        "consultation"
    ]["state"] == "awaiting_slot_approval"

    doctor_approved = decide_proposal(
        environment,
        case,
    )

    assert doctor_approved[
        "consultation"
    ]["state"] == "awaiting_patient_confirmation"

    booked = confirm_patient(
        environment,
        case,
    )

    assert booked[
        "consultation"
    ]["state"] == "appointment_confirmed"

    assert booked[
        "booking_state"
    ] == "booked"

    assert booked["appointment_id"]

    return booked


# ==========================================================
# TEST 1
# REQUIRED API ENDPOINTS ARE REGISTERED
# ==========================================================

def test_required_scheduling_routes_registered():

    paths = app.openapi()["paths"]

    required = [
        f"{API}/clinical/options",
        f"{API}/clinical/worklist",
        (
            f"{API}/clinical/visits/"
            "{visit_code}/summary"
        ),
        (
            f"{API}/clinical/visits/"
            "{visit_code}/suggest-specialty"
        ),
        (
            f"{API}/clinical/visits/"
            "{visit_code}/review"
        ),
    ]

    for path in required:

        assert path in paths, (
            f"Missing endpoint: {path}"
        )

    for schema_name in (
        "ConsultationStart",
        "ConsultationDecision",
        "ProposalDecision",
        "PatientDecision",
        "CalendarBlock",
        "PreferenceUpdate",
    ):

        endpoint_for(
            schema_name
        )


# ==========================================================
# TEST 2
# AUTHENTICATION AND ROLE ENFORCEMENT
# ==========================================================

def test_clinical_role_authorization(environment):

    request(
        environment,
        "GET",
        f"{API}/clinical/options",
        expected=401,
    )

    request(
        environment,
        "GET",
        f"{API}/clinical/options",
        expected=403,
        headers=auth(
            environment,
            "KIOSK-01",
        ),
    )

    intake = create_intake(
        environment
    )

    request(
        environment,
        "GET",
        (
            f"{API}/clinical/visits/"
            f"{intake['visit_code']}/summary"
        ),
        expected={403, 404},
        headers=auth(
            environment,
            "demo_receptionist",
        ),
    )

    result = request(
        environment,
        "GET",
        f"{API}/clinical/options",
        headers=auth(
            environment,
            "assistant01",
        ),
    )

    assert result["departments"]


# ==========================================================
# TEST 3
# PATIENT SUMMARY PRESERVES UNKNOWN ALLERGIES
# ==========================================================

def test_clinical_summary_preserves_patient_data(
    environment,
):

    intake = create_intake(
        environment
    )

    result = request(
        environment,
        "GET",
        (
            f"{API}/clinical/visits/"
            f"{intake['visit_code']}/summary"
        ),
        headers=auth(
            environment,
            "assistant01",
        ),
    )

    assert result["patient_confirmed"] is True

    assert result["complaint"] == (
        "Synthetic knee discomfort"
    )

    assert result["symptom_duration"] == (
        "5 days"
    )

    assert result["medical_history"]["items"] == [
        "Diabetes"
    ]

    assert result["medications"]["items"] == [
        "Metformin"
    ]

    assert result["allergies"] == {
        "status": "unknown",
        "items": [],
    }


# ==========================================================
# TEST 4
# AI SPECIALTY SUGGESTION IS ADVISORY ONLY
# ==========================================================

def test_specialty_suggestion_cannot_create_booking(
    environment,
    monkeypatch,
):

    doctor = get_doctor(
        environment
    )

    intake = create_intake(
        environment
    )

    calls = []

    def fake_generate(*args, **kwargs):

        calls.append(True)

        return (
            '{"department_id": '
            + str(doctor["department_id"])
            + "}"
        )

    monkeypatch.setattr(
        scheduling_service.llm_service,
        "generate",
        fake_generate,
    )

    before = appointment_count(
        environment
    )

    request(
        environment,
        "POST",
        (
            f"{API}/clinical/visits/"
            f"{intake['visit_code']}/suggest-specialty"
        ),
        headers=auth(
            environment,
            "assistant01",
        ),
    )

    assert calls

    assert appointment_count(
        environment
    ) == before

    with database(environment) as db:

        visit = db.scalar(
            select(PatientVisit)
            .where(
                PatientVisit.visit_code
                == intake["visit_code"]
            )
        )

        review = db.scalar(
            select(ClinicalReview)
            .where(
                ClinicalReview.visit_id
                == visit.id
            )
        )

        case = db.scalar(
            select(SchedulingCase)
            .where(
                SchedulingCase.visit_id
                == visit.id
            )
        )

        assert review is None

        assert case is None


# ==========================================================
# TEST 5
# CONSULTATION ACCEPTANCE REQUIRED BEFORE CALENDAR SEARCH
# ==========================================================

def test_no_proposal_before_doctor_acceptance(
    environment,
):

    case = create_case(
        environment
    )

    before = appointment_count(
        environment
    )

    state = start_consultation(
        environment,
        case,
    )

    assert state[
        "consultation"
    ]["decision"] == "pending"

    assert state[
        "consultation"
    ]["state"] == "awaiting_doctor_acceptance"

    assert state["proposals"] == []

    assert state["appointment_id"] is None

    assert appointment_count(
        environment
    ) == before


# ==========================================================
# TEST 6
# DOCTOR REJECTS CONSULTATION REQUEST
# ==========================================================

def test_doctor_rejects_consultation(
    environment,
):

    case = create_case(
        environment
    )

    start_consultation(
        environment,
        case,
    )

    state = decide_consultation(
        environment,
        case,
        decision="rejected",
    )

    assert state[
        "consultation"
    ]["decision"] == "rejected"

    assert state[
        "consultation"
    ]["state"] == "consultation_rejected"

    assert state["proposals"] == []

    assert state["appointment_id"] is None


# ==========================================================
# TEST 7
# UNASSIGNED DOCTOR CANNOT APPROVE CONSULTATION
# ==========================================================

def test_unassigned_doctor_cannot_accept_case(
    environment,
):

    case = create_case(
        environment
    )

    start_consultation(
        environment,
        case,
    )

    state = decide_consultation(
        environment,
        case,
        username="doctor03",
        expected={403, 404},
    )

    assert state[
        "consultation"
    ]["decision"] == "pending"

    assert state["proposals"] == []

    assert state["appointment_id"] is None


# ==========================================================
# TEST 8
# DOCTOR ACCEPTANCE AUTOMATICALLY PROPOSES SLOT
# ==========================================================

def test_doctor_acceptance_triggers_calendar_agent(
    environment,
):

    case = create_case(
        environment
    )

    start_consultation(
        environment,
        case,
    )

    state = decide_consultation(
        environment,
        case,
    )

    assert state[
        "consultation"
    ]["decision"] == "accepted"

    assert state[
        "consultation"
    ]["state"] == "awaiting_slot_approval"

    assert len(
        state["proposals"]
    ) == 1

    proposal = state[
        "proposals"
    ][0]

    assert proposal["sequence"] == 1

    assert proposal["state"] == "pending"

    assert proposal["starts_at"] > utc_now()

    assert state["appointment_id"] is None

    with database(environment) as db:

        slot = db.get(
            AppointmentSlot,
            proposal["slot_id"],
        )

        assert slot.doctor_id == (
            case["doctor"]["id"]
        )

        assert slot.is_blocked is False


# ==========================================================
# TEST 9
# DOCTOR REJECTION AUTOMATICALLY PROPOSES ALTERNATIVE
# ==========================================================

def test_slot_rejection_triggers_new_proposal(
    environment,
):

    case = create_case(
        environment
    )

    start_consultation(
        environment,
        case,
    )

    decide_consultation(
        environment,
        case,
    )

    first = latest_proposal(
        environment,
        case["case_id"],
    )

    state = decide_proposal(
        environment,
        case,
        decision="rejected",
    )

    assert state[
        "consultation"
    ]["state"] == "awaiting_slot_approval"

    assert len(
        state["proposals"]
    ) == 2

    rejected, replacement = state[
        "proposals"
    ]

    assert rejected["state"] == (
        "doctor_rejected"
    )

    assert replacement["state"] == "pending"

    assert replacement["sequence"] == 2

    assert replacement["slot_id"] != (
        first["slot_id"]
    )

    assert state["appointment_id"] is None


# ==========================================================
# TEST 10
# DOCTOR NATURAL-LANGUAGE TIMING PREFERENCE
# ==========================================================

def test_doctor_preference_changes_next_slot(
    environment,
):

    case = create_case(
        environment
    )

    start_consultation(
        environment,
        case,
    )

    decide_consultation(
        environment,
        case,
    )

    first = latest_proposal(
        environment,
        case["case_id"],
    )

    local_end = first[
        "ends_at"
    ].astimezone(
        LOCAL_TZ
    )

    preference = (
        "after "
        + local_end.strftime("%I:%M %p")
    )

    state = decide_proposal(
        environment,
        case,
        decision="rejected",
        time_preference=preference,
    )

    assert state[
        "consultation"
    ]["state"] == "awaiting_slot_approval"

    replacement = state[
        "proposals"
    ][-1]

    expected_earliest = local_end.replace(
        second=0,
        microsecond=0,
    )

    assert replacement[
        "starts_at"
    ] >= expected_earliest

    assert replacement["slot_id"] != (
        first["slot_id"]
    )

    assert state[
        "consultation"
    ]["earliest_at"] >= expected_earliest


# ==========================================================
# TEST 11
# PATIENT CANNOT CONFIRM BEFORE DOCTOR SLOT APPROVAL
# ==========================================================

def test_patient_cannot_bypass_doctor_slot_approval(
    environment,
):

    case = create_case(
        environment
    )

    start_consultation(
        environment,
        case,
    )

    decide_consultation(
        environment,
        case,
    )

    before = appointment_count(
        environment
    )

    state = confirm_patient(
        environment,
        case,
        expected=409,
    )

    assert state[
        "consultation"
    ]["state"] == "awaiting_slot_approval"

    assert state["appointment_id"] is None

    assert appointment_count(
        environment
    ) == before


# ==========================================================
# TEST 12
# DOCTOR TIME APPROVAL DOES NOT BOOK APPOINTMENT
# ==========================================================

def test_doctor_slot_approval_waits_for_patient(
    environment,
):

    case = create_case(
        environment
    )

    before = appointment_count(
        environment
    )

    start_consultation(
        environment,
        case,
    )

    decide_consultation(
        environment,
        case,
    )

    state = decide_proposal(
        environment,
        case,
    )

    assert state[
        "consultation"
    ]["state"] == "awaiting_patient_confirmation"

    assert state[
        "proposals"
    ][-1]["state"] == "doctor_accepted"

    assert state["appointment_id"] is None

    assert appointment_count(
        environment
    ) == before


# ==========================================================
# TEST 13
# PATIENT REJECTS TIMING
# ==========================================================

def test_patient_rejection_restarts_negotiation(
    environment,
):

    case = create_case(
        environment
    )

    start_consultation(
        environment,
        case,
    )

    decide_consultation(
        environment,
        case,
    )

    decide_proposal(
        environment,
        case,
    )

    first = latest_proposal(
        environment,
        case["case_id"],
    )

    state = confirm_patient(
        environment,
        case,
        decision="rejected",
    )

    assert state[
        "consultation"
    ]["state"] == "awaiting_slot_approval"

    assert len(
        state["proposals"]
    ) == 2

    assert state[
        "proposals"
    ][0]["state"] == "patient_rejected"

    assert state[
        "proposals"
    ][1]["state"] == "pending"

    assert state[
        "proposals"
    ][1]["slot_id"] != first["slot_id"]

    assert state["appointment_id"] is None


# ==========================================================
# TEST 14
# COMPLETE TWO-STAGE BOOKING AND DATABASE PERSISTENCE
# ==========================================================

def test_complete_appointment_booking(
    environment,
):

    case = create_case(
        environment
    )

    before = appointment_count(
        environment
    )

    state = book_case(
        environment,
        case,
    )

    appointment_id = state[
        "appointment_id"
    ]

    assert appointment_count(
        environment
    ) == before + 1

    with database(environment) as db:

        appointment = db.get(
            Appointment,
            appointment_id,
        )

        assert appointment is not None

        assert appointment.status == "booked"

        assert appointment.visit_id == (
            state["visit_id"]
        )

        assert appointment.appointment_code

        approval = db.get(
            ApprovalRequest,
            appointment.approval_id,
        )

        assert approval is not None

        assert approval.decision == "approved"

        assert approval.decided_by_id == (
            case["doctor"]["user_id"]
        )

        queue = db.scalar(
            select(PriorityQueue)
            .where(
                PriorityQueue.appointment_id
                == appointment.id
            )
        )

        assert queue is not None

        assert queue.status == "waiting"

        assert queue.queue_token

        proposal = db.get(
            AppointmentProposal,
            state["proposals"][-1]["id"],
        )

        assert proposal.state == "booked"

        assert proposal.appointment_id == (
            appointment.id
        )

        assert proposal.patient_confirmed_at

        assert proposal.patient_confirmed_by_id


# ==========================================================
# TEST 15
# STALE PROPOSAL CANNOT BE APPROVED
# ==========================================================

def test_superseded_proposal_cannot_be_approved(
    environment,
):

    case = create_case(
        environment
    )

    start_consultation(
        environment,
        case,
    )

    decide_consultation(
        environment,
        case,
    )

    first = latest_proposal(
        environment,
        case["case_id"],
    )

    decide_proposal(
        environment,
        case,
        decision="rejected",
    )

    state = decide_proposal(
        environment,
        case,
        proposal_id=first["id"],
        expected={404, 409},
    )

    assert state[
        "proposals"
    ][0]["state"] == "doctor_rejected"

    assert state[
        "proposals"
    ][-1]["state"] == "pending"

    assert state["appointment_id"] is None


# ==========================================================
# TEST 16
# MAXIMUM THREE AUTOMATIC PROPOSALS
# ==========================================================

def test_negotiation_limit_requires_manual_review(
    environment,
):

    case = create_case(
        environment
    )

    start_consultation(
        environment,
        case,
    )

    decide_consultation(
        environment,
        case,
    )

    for _ in range(3):

        state = decide_proposal(
            environment,
            case,
            decision="rejected",
        )

    assert state[
        "consultation"
    ]["state"] == "manual_intervention_required"

    assert len(
        state["proposals"]
    ) == 3

    slot_ids = {
        proposal["slot_id"]
        for proposal in state["proposals"]
    }

    assert len(slot_ids) == 3

    assert all(
        proposal["state"] == "doctor_rejected"
        for proposal in state["proposals"]
    )

    assert state["appointment_id"] is None


# ==========================================================
# TEST 17
# DOCTOR APPROVAL DEADLINE EXPIRED
# ==========================================================

def test_expired_consultation_cannot_be_accepted(
    environment,
):

    case = create_case(
        environment
    )

    state = start_consultation(
        environment,
        case,
    )

    consultation_id = state[
        "consultation"
    ]["id"]

    # Change only the isolated test transaction.
    # Avoid sleeping for the real 15-minute deadline.

    with database(environment) as db:

        with db.begin():

            consultation = db.get(
                ConsultationRequest,
                consultation_id,
            )

            consultation.deadline = (
                utc_now()
                - timedelta(minutes=1)
            )

    state = decide_consultation(
        environment,
        case,
        expected={200, 409},
    )

    assert state[
        "consultation"
    ]["decision"] == "expired"

    assert state[
        "consultation"
    ]["state"] == "expired"

    assert state["proposals"] == []

    assert state["appointment_id"] is None


# ==========================================================
# TEST 18
# NO AVAILABLE SLOTS WITHIN SEARCH HORIZON
# ==========================================================

def test_no_available_slot_requires_staff_intervention(
    environment,
):

    case = create_case(
        environment
    )

    start_consultation(
        environment,
        case,
        earliest_at=(
            utc_now()
            + timedelta(days=31)
        ).isoformat(),
    )

    state = decide_consultation(
        environment,
        case,
    )

    assert state[
        "consultation"
    ]["state"] == "manual_intervention_required"

    assert state["proposals"] == []

    assert state["appointment_id"] is None


# ==========================================================
# TEST 19
# DOCTOR CALENDAR BLOCKS AND FINAL REVALIDATION
# ==========================================================

def test_calendar_change_invalidates_approved_slot(
    environment,
):

    case = create_case(
        environment
    )

    before = appointment_count(
        environment
    )

    start_consultation(
        environment,
        case,
    )

    decide_consultation(
        environment,
        case,
    )

    decide_proposal(
        environment,
        case,
    )

    first = latest_proposal(
        environment,
        case["case_id"],
    )

    # Doctor adds a ward round after accepting
    # the originally proposed appointment time.

    action(
        environment,

        "CalendarBlock",

        "doctor01",

        payload={
            "starts_at": (
                first["starts_at"].isoformat()
            ),

            "ends_at": (
                first["ends_at"].isoformat()
            ),

            "kind": "ward_round",
        },
    )

    state = confirm_patient(
        environment,
        case,
    )

    assert state[
        "proposals"
    ][0]["state"] == "unavailable"

    assert state[
        "consultation"
    ]["state"] == "awaiting_slot_approval"

    replacement = state[
        "proposals"
    ][-1]

    assert replacement["slot_id"] != (
        first["slot_id"]
    )

    assert replacement["state"] == "pending"

    assert state["appointment_id"] is None

    assert appointment_count(
        environment
    ) == before


# ==========================================================
# TEST 20
# DOCTOR PREFERENCES ARE PERSISTED
# ==========================================================

def test_doctor_preferences_persistence(
    environment,
):

    doctor = get_doctor(
        environment
    )

    preferences = {
        "preferred_start_minute": 540,
        "preferred_end_minute": 1020,
        "max_daily": 20,
        "buffer_minutes": 5,
    }

    action(
        environment,

        "PreferenceUpdate",

        "doctor01",

        payload=preferences,
    )

    with database(environment) as db:

        record = db.scalar(
            select(DoctorPreference)
            .where(
                DoctorPreference.doctor_id
                == doctor["id"]
            )
        )

        assert record is not None

        for field, expected in preferences.items():

            assert getattr(
                record,
                field,
            ) == expected


# ==========================================================
# TEST 21
# URGENT HANDOFF MUST NOT ENTER ROUTINE SCHEDULING
# ==========================================================

def test_urgent_handoff_cannot_be_scheduled(
    environment,
):

    before = appointment_count(
        environment
    )

    case = create_case(
        environment,
        urgent=True,
    )

    assert case[
        "review"
    ]["state"] == "handoff"

    state = start_consultation(
        environment,
        case,
        expected=409,
    )

    assert state["consultation"] is None

    assert state["proposals"] == []

    assert state["appointment_id"] is None

    assert appointment_count(
        environment
    ) == before

    with database(environment) as db:

        visit = db.get(
            PatientVisit,
            state["visit_id"],
        )

        assert visit.status == (
            "urgent_handoff"
        )


# ==========================================================
# TEST 22
# DUPLICATE PATIENT CONFIRMATION CANNOT DOUBLE BOOK
# ==========================================================

def test_duplicate_confirmation_does_not_double_book(
    environment,
):

    case = create_case(
        environment
    )

    state = book_case(
        environment,
        case,
    )

    original_id = state[
        "appointment_id"
    ]

    before = appointment_count(
        environment
    )

    repeated = confirm_patient(
        environment,
        case,
        expected={200, 409},
    )

    assert repeated[
        "appointment_id"
    ] == original_id

    assert appointment_count(
        environment
    ) == before


# ==========================================================
# TEST 23
# RESCHEDULING PRESERVES ORIGINAL BOOKING
# ==========================================================

def test_rescheduling_preserves_original_appointment(
    environment,
):

    case = create_case(
        environment
    )

    original = book_case(
        environment,
        case,
    )

    original_id = original[
        "appointment_id"
    ]

    pending = start_consultation(
        environment,
        case,
    )

    assert pending[
        "consultation"
    ]["is_reschedule"] is True

    assert pending[
        "appointment_id"
    ] == original_id

    accepted = decide_consultation(
        environment,
        case,
    )

    assert accepted[
        "appointment_id"
    ] == original_id

    rejected = decide_proposal(
        environment,
        case,
        decision="rejected",
    )

    assert rejected[
        "appointment_id"
    ] == original_id

    with database(environment) as db:

        appointment = db.get(
            Appointment,
            original_id,
        )

        assert appointment.status == "booked"

    decide_proposal(
        environment,
        case,
        decision="accepted",
    )

    replacement = confirm_patient(
        environment,
        case,
    )

    replacement_id = replacement[
        "appointment_id"
    ]

    assert replacement_id != original_id

    assert replacement[
        "consultation"
    ]["state"] == "appointment_confirmed"

    with database(environment) as db:

        old_appointment = db.get(
            Appointment,
            original_id,
        )

        new_appointment = db.get(
            Appointment,
            replacement_id,
        )

        assert old_appointment.status == (
            "cancelled"
        )

        assert new_appointment.status == (
            "booked"
        )

        assert old_appointment.slot_id != (
            new_appointment.slot_id
        )

        old_queue = db.scalar(
            select(PriorityQueue)
            .where(
                PriorityQueue.appointment_id
                == original_id
            )
        )

        new_queue = db.scalar(
            select(PriorityQueue)
            .where(
                PriorityQueue.appointment_id
                == replacement_id
            )
        )

        assert old_queue.status == (
            "cancelled"
        )

        assert new_queue.status == "waiting"


# ==========================================================
# TEST 24
# CANCELLATION RELEASES THE APPOINTMENT SLOT
# ==========================================================

def test_appointment_cancellation(
    environment,
):

    case = create_case(
        environment
    )

    state = book_case(
        environment,
        case,
    )

    appointment_id = state[
        "appointment_id"
    ]

    request(
        environment,

        "POST",

        (
            f"{API}/scheduling/cases/"
            f"{case['case_id']}/cancel"
        ),

        expected=SUCCESS_CODES,

        headers=auth(
            environment,
            "assistant01",
        ),

        json={
            "reason": (
                "Synthetic appointment cancellation."
            ),
        },
    )

    with database(environment) as db:

        appointment = db.get(
            Appointment,
            appointment_id,
        )

        assert appointment.status == "cancelled"

        active_booking = db.scalar(
            select(Appointment.id)
            .where(
                Appointment.slot_id
                == appointment.slot_id,

                Appointment.status
                != "cancelled",
            )
            .limit(1)
        )

        assert active_booking is None

        queue = db.scalar(
            select(PriorityQueue)
            .where(
                PriorityQueue.appointment_id
                == appointment_id
            )
        )

        assert queue.status == "cancelled"

        updated_case = db.get(
            SchedulingCase,
            case["case_id"],
        )

        assert updated_case.state == "cancelled"


# ==========================================================
# TEST 25
# HOSPITAL OPERATIONS REPORT AUTHORIZATION
# ==========================================================

def test_operations_reporting_authorization(
    environment,
):

    result = request(
        environment,

        "GET",

        f"{API}/scheduling/operations",

        headers=auth(
            environment,
            "demo_admin",
        ),
    )

    assert result["database"] == (
        TEST_DATABASE
    )

    assert "case_counts" in result

    request(
        environment,

        "GET",

        f"{API}/scheduling/operations",

        expected=403,

        headers=auth(
            environment,
            "doctor01",
        ),
    )

    request(
        environment,

        "GET",

        f"{API}/scheduling/operations",

        expected=403,

        headers=auth(
            environment,
            "KIOSK-01",
        ),
    )


# ==========================================================
# TEST 26
# POSTGRESQL INDEPENDENT CONNECTION LOCK CONTENTION
# ==========================================================

def test_postgresql_slot_lock_contention():

    assert settings.db_name == TEST_DATABASE

    # This test uses two independent connections.
    # It performs no inserts, updates or deletes.

    with engine.connect() as first:

        validate_test_database(first)

        first.rollback()

        with first.begin():

            slot_id = first.scalar(
                text(
                    """
                    SELECT id
                    FROM appointment_slots
                    ORDER BY id
                    LIMIT 1
                    FOR UPDATE
                    """
                )
            )

            assert slot_id is not None

            with engine.connect() as second:

                validate_test_database(second)

                second.rollback()

                transaction = second.begin()

                try:

                    second.execute(
                        text(
                            "SET LOCAL lock_timeout = '500ms'"
                        )
                    )

                    with pytest.raises(
                        DBAPIError
                    ) as error:

                        second.execute(
                            text(
                                """
                                SELECT id
                                FROM appointment_slots
                                WHERE id = :slot_id
                                FOR UPDATE
                                """
                            ),
                            {
                                "slot_id": slot_id
                            },
                        )

                    assert getattr(
                        error.value.orig,
                        "sqlstate",
                        None,
                    ) == "55P03"

                finally:

                    if transaction.is_active:

                        transaction.rollback()

def test_doctor_agenda_and_assistant_rescheduling(environment):
    case = create_case(environment)
    original_id = book_case(environment, case)["appointment_id"]

    doctor_headers = auth(environment, "doctor01")
    other_doctor_headers = auth(environment, "doctor03")
    path = f"{API}/calendar/me/appointments/{original_id}/reschedule"

    schedule = request(environment, "GET", f"{API}/calendar/me", headers=doctor_headers)
    assert schedule["timezone"] == "Asia/Kolkata"
    assert any(row["id"] == original_id for row in schedule["appointments"])
    other = request(environment, "GET", f"{API}/calendar/me", headers=other_doctor_headers)
    assert all(row["id"] != original_id for row in other["appointments"])
    slot = next(item for item in schedule["slots"] if item["status"] == "available")
    payload = {"slot_id": slot["id"]}

    request(environment, "POST", path, expected=404, headers=other_doctor_headers, json=payload)
    request(
        environment, "POST", path, expected=403,
        headers=auth(environment, "demo_receptionist"), json=payload,
    )

    pending = request(
        environment, "POST", path, expected=201,
        headers=doctor_headers, json=payload,
    )
    assert pending["status"] == "awaiting_slot_approval"
    assert pending["starts_at"] == slot["starts_at"]
    assert snapshot(environment, case["case_id"])["appointment_id"] == original_id

    confirm_patient(environment, case, expected=409)
    assert snapshot(environment, case["case_id"])["appointment_id"] == original_id

    approved = decide_proposal(environment, case)
    assert approved["consultation"]["state"] == "awaiting_patient_confirmation"
    assert approved["appointment_id"] == original_id

    replacement = confirm_patient(environment, case)
    assert replacement["appointment_id"] != original_id
    assert replacement["consultation"]["state"] == "appointment_confirmed"