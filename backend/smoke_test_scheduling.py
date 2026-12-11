"""
MediAgent Hospital AI
Live Backend Smoke Test — Phase 5, 6 and 7

Tests:
    - Real FastAPI HTTP requests
    - Local Ollama specialty routing
    - Human clinical review
    - Two-stage doctor approval
    - Automatic appointment negotiation
    - Doctor timing preferences
    - Workflow persistence across server restart
    - Patient availability confirmation
    - Concurrent appointment booking
    - Rescheduling and cancellation
    - Urgent handoff restrictions
    - Database persistence and audit logging
    - Authentication session revocation

Safety:
    - Synthetic demonstration data only
    - Localhost API only
    - No cloud dependencies
    - No direct database writes
    - No deletion of existing records
    - Passwords entered securely at runtime

Run from the backend directory:

    python smoke_test_scheduling.py
"""

import re
import sys

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from getpass import getpass
from threading import Barrier

import httpx

from sqlalchemy import text

from app.core.config import settings
from app.database.connection import engine


# ==========================================================
# CONFIGURATION
# ==========================================================

BASE_URL = "http://127.0.0.1:8001"

API_PREFIX = "/api/v1"

EXPECTED_DATABASE = "mediagent_hospital"

LOCAL_TZ = timezone(
    timedelta(hours=5, minutes=30)
)

TIMEOUT = 180.0

DOCTOR_USERNAME = "doctor01"

ASSISTANT_USERNAME = "assistant01"

ADMIN_USERNAME = "demo_admin"

KIOSK_USERNAME = "KIOSK-01"

SUCCESS = {200, 201}

SESSIONS = {}

CREATED_VISITS = []

CREATED_CASES = []

ISSUES = []

PASSED = []

ROUTES = {}


# ==========================================================
# COMMON HELPERS
# ==========================================================

def require(condition, message):

    if not condition:
        raise RuntimeError(message)


def passed(message):

    PASSED.append(message)

    print(
        f"PASS: {message}",
        flush=True,
    )


def review(message):

    ISSUES.append(message)

    print(
        f"REVIEW: {message}",
        flush=True,
    )


def section(message):

    print("\n" + "=" * 65)

    print(message)

    print("=" * 65, flush=True)


def utc_now():

    return datetime.now(timezone.utc)


def new_client():

    return httpx.Client(
        base_url=BASE_URL,
        timeout=TIMEOUT,
        trust_env=False,
        follow_redirects=False,
    )


# ==========================================================
# READ-ONLY DATABASE INSPECTION
# ==========================================================

def db_rows(sql, parameters=None):

    with engine.connect() as connection:

        connection.execute(
            text("SET TRANSACTION READ ONLY")
        )

        actual = connection.scalar(
            text("SELECT current_database()")
        )

        require(
            actual == EXPECTED_DATABASE,
            f"Unexpected database: {actual}",
        )

        result = connection.execute(
            text(sql),
            parameters or {},
        )

        return [
            dict(row)
            for row in result.mappings()
        ]


def db_one(sql, parameters=None):

    rows = db_rows(
        sql,
        parameters,
    )

    require(
        len(rows) == 1,
        "Expected exactly one database record.",
    )

    return rows[0]


# ==========================================================
# DATABASE BASELINE
# ==========================================================

def dataset_snapshot():

    return db_one(
        """
        SELECT

            (SELECT COUNT(*)
             FROM patients) AS patients,

            (SELECT COUNT(*)
             FROM patient_visits) AS visits,

            (SELECT COUNT(*)
             FROM doctors) AS doctors,

            (SELECT COUNT(*)
             FROM appointment_slots) AS slots,

            (SELECT COUNT(*)
             FROM appointments) AS appointments,

            (SELECT COUNT(*)
             FROM appointments
             WHERE status = 'booked')
             AS active_appointments,

            (SELECT COUNT(*)
             FROM appointments
             WHERE status = 'cancelled')
             AS cancelled_appointments,

            (SELECT COUNT(*)
             FROM scheduling_cases)
             AS scheduling_cases,

            (SELECT COUNT(*)
             FROM consultation_requests)
             AS consultations,

            (SELECT COUNT(*)
             FROM appointment_proposals)
             AS proposals
        """
    )


# ==========================================================
# SAFETY PREFLIGHT
# ==========================================================

def preflight():

    require(
        settings.db_name == EXPECTED_DATABASE,
        "Restore the main demonstration database first.",
    )

    require(
        settings.poc_mode is True,
        "POC mode must be enabled.",
    )

    require(
        settings.synthetic_data_only is True,
        "Synthetic-only mode must be enabled.",
    )

    required_tables = {
        "scheduling_cases",
        "doctor_calendar_events",
        "doctor_preferences",
        "consultation_requests",
        "appointment_proposals",
    }

    rows = db_rows(
        """
        SELECT tablename
        FROM pg_tables
        WHERE schemaname = 'public'
        """
    )

    actual_tables = {
        row["tablename"]
        for row in rows
    }

    require(
        required_tables <= actual_tables,
        "Phase 5-7 database migration is incomplete.",
    )

    non_synthetic = db_one(
        """
        SELECT COUNT(*) AS total
        FROM patients
        WHERE is_synthetic IS DISTINCT FROM TRUE
        """
    )

    require(
        non_synthetic["total"] == 0,
        "Non-synthetic patient records detected. Stop testing.",
    )

    open_intake = db_rows(
        """
        SELECT i.session_code

        FROM intake_sessions i

        JOIN kiosks k
            ON k.id = i.kiosk_id

        WHERE k.kiosk_code = :kiosk
        AND i.status = 'in_progress'
        """,
        {
            "kiosk": KIOSK_USERNAME,
        },
    )

    require(
        not open_intake,
        "Kiosk has an unfinished intake. "
        "Ask authorized staff to review it before testing.",
    )

    passed(
        "Synthetic-only database and migration verified"
    )


# ==========================================================
# HTTP REQUESTS
# ==========================================================

def headers(tokens):

    return {
        "Authorization": (
            "Bearer " + tokens["access_token"]
        ),
    }


def api(
    client,
    method,
    path,
    expected=200,
    **kwargs,
):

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

    require(
        response.status_code in allowed,

        f"{method} {path}: "
        f"expected HTTP {sorted(allowed)}, "
        f"received HTTP {response.status_code}",
    )

    if not response.content:
        return {}

    return response.json()


# ==========================================================
# VERIFY LIVE BACKEND READINESS
# ==========================================================

def verify_readiness(client):

    data = api(
        client,
        "GET",
        "/ready",
    )

    require(
        data.get("status") == "ready",
        "Backend is not ready.",
    )

    require(
        data.get("deployment") == "local",
        "Backend must use local deployment.",
    )

    require(
        data.get("poc_mode") is True,
        "Backend is not in POC mode.",
    )

    services = data.get(
        "services",
        {},
    )

    require(
        services.get("postgresql") == "available",
        "PostgreSQL unavailable.",
    )

    require(
        services.get("ollama") == "model_available",
        "Local Ollama model unavailable.",
    )

    print(
        "Active model:",
        data.get("model"),
    )

    passed(
        "Live FastAPI, PostgreSQL and Ollama readiness"
    )


# ==========================================================
# DYNAMIC API ROUTE DISCOVERY
# ==========================================================

def schema_matches(schema, name):

    reference = schema.get(
        "$ref",
        "",
    )

    component = reference.rsplit(
        "/",
        1,
    )[-1]

    if (
        component == name

        or component.endswith(
            "__" + name
        )

        or schema.get("title") == name
    ):
        return True

    for key in (
        "allOf",
        "anyOf",
        "oneOf",
    ):

        if any(
            schema_matches(item, name)

            for item in schema.get(
                key,
                [],
            )
        ):
            return True

    return False


def discover_routes(client):

    response = client.get(
        "/openapi.json"
    )

    if response.status_code == 200:

        specification = response.json()

    elif response.status_code in {
        403,
        404,
    }:

        # Some POC configurations disable public
        # OpenAPI documentation.
        #
        # Read the route contract from the local
        # application without invoking its services.

        from app.main import app

        specification = app.openapi()

        print(
            "Using local OpenAPI contract."
        )

    else:

        raise RuntimeError(
            "Unable to retrieve API contract."
        )

    paths = specification["paths"]

    required = (
        "ConsultationStart",
        "ConsultationDecision",
        "ProposalDecision",
        "PatientDecision",
    )

    for schema_name in required:

        matches = []

        for path, operations in paths.items():

            if not path.startswith(
                API_PREFIX
            ):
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
                        (
                            method.upper(),
                            path,
                        )
                    )

        require(
            len(matches) == 1,

            f"Expected one route for "
            f"{schema_name}; found {matches}",
        )

        ROUTES[schema_name] = matches[0]

        print(
            f"{schema_name}: "
            f"{matches[0][0]} "
            f"{matches[0][1]}"
        )

    passed(
        "Revised two-stage scheduling routes discovered"
    )


def resolve_route(
    schema_name,
    **identifiers,
):

    method, path = ROUTES[
        schema_name
    ]

    for key, value in identifiers.items():

        path = path.replace(
            "{" + key + "}",
            str(value),
        )

    require(
        not re.search(r"\{[^}]+\}", path),

        f"Unresolved endpoint parameters: {path}",
    )

    return method, path


def action(
    client,
    schema_name,
    tokens,
    payload,
    expected=SUCCESS,
    **identifiers,
):

    method, path = resolve_route(
        schema_name,
        **identifiers,
    )

    return api(
        client,
        method,
        path,

        expected=expected,

        headers=headers(tokens),

        json=payload,
    )


# ==========================================================
# AUTHENTICATION
# ==========================================================

def login(
    client,
    label,
    username,
    password,
    kiosk=False,
):

    endpoint = (
        "/auth/kiosk/login"
        if kiosk
        else "/auth/login"
    )

    field = (
        "kiosk_code"
        if kiosk
        else "username"
    )

    tokens = api(
        client,

        "POST",

        API_PREFIX + endpoint,

        json={
            field: username,

            "password": password,
        },
    )

    require(
        bool(tokens.get("access_token")),
        f"Access token missing for {username}",
    )

    SESSIONS[label] = tokens

    passed(
        f"{label} authenticated"
    )

    return tokens


def login_prompt(
    client,
    label,
    username,
    kiosk=False,
):

    password = getpass(
        f"Password for {username}: "
    )

    try:

        return login(
            client,
            label,
            username,
            password,
            kiosk=kiosk,
        )

    finally:

        del password


def verify_identity(
    client,
    tokens,
    expected_role,
):

    identity = api(
        client,

        "GET",

        API_PREFIX + "/auth/me",

        headers=headers(tokens),
    )

    require(
        identity.get("role") == expected_role,
        f"Expected role: {expected_role}",
    )


# ==========================================================
# VERIFY ACTUAL API DATABASE
# ==========================================================

def verify_api_database(
    client,
    admin,
):

    report = api(
        client,

        "GET",

        API_PREFIX + "/scheduling/operations",

        headers=headers(admin),
    )

    require(
        report.get("database")
        == EXPECTED_DATABASE,

        "The running API is connected to "
        "the wrong database.",
    )

    passed(
        "Running API uses main synthetic demonstration database"
    )


# ==========================================================
# RETRIEVE SEEDED DOCTOR
# ==========================================================

def get_doctor():

    doctor = db_one(
        """
        SELECT
            d.id,
            d.department_id,
            d.user_id

        FROM doctors d

        JOIN users u
            ON u.id = d.user_id

        WHERE u.username = :username
        AND u.is_active IS TRUE
        AND u.password_hash IS NOT NULL
        """,
        {
            "username": DOCTOR_USERNAME,
        },
    )

    future = db_one(
        """
        SELECT COUNT(*) AS total

        FROM appointment_slots s

        WHERE s.doctor_id = :doctor_id

        AND s.is_blocked IS FALSE

        AND s.starts_at > NOW() + INTERVAL '30 minutes'

        AND s.ends_at <= NOW() + INTERVAL '30 days'

        AND NOT EXISTS (

            SELECT 1

            FROM appointments a

            WHERE a.slot_id = s.id

            AND a.status <> 'cancelled'
        )
        """,
        {
            "doctor_id": doctor["id"],
        },
    )

    require(
        future["total"] >= 4,

        "At least four future unoccupied slots "
        "are required for this live test.",
    )

    print(
        "Future candidate slots:",
        future["total"],
    )

    passed(
        "Seeded specialist and future slot inventory verified"
    )

    return doctor


# ==========================================================
# PATIENT INTAKE
# ==========================================================

def create_intake(
    client,
    kiosk,
    complaint,
    urgent=False,
):

    intake = api(
        client,

        "POST",

        API_PREFIX + "/intake/start",

        expected=201,

        headers=headers(kiosk),

        json={
            "mode": "new",

            "synthetic": True,

            "date_of_birth": "1990-01-01",

            "language": "en",
        },
    )

    visit_code = intake["visit_code"]

    CREATED_VISITS.append(
        visit_code
    )

    intake_headers = {
        **headers(kiosk),

        "X-Intake-Token": (
            intake["intake_token"]
        ),
    }

    path = (
        API_PREFIX
        + "/intake/"
        + intake["session_code"]
    )

    require(
        intake["status"] == "in_progress",
        "Intake session not active.",
    )

    if urgent:

        result = api(
            client,

            "POST",

            path + "/staff-help",

            headers=intake_headers,
        )

        require(
            result.get("status")
            == "urgent_handoff",

            "Urgent handoff failed.",
        )

        require(
            result.get(
                "staff_notification_records",
                0,
            ) >= 1,

            "Urgent staff notification missing.",
        )

    else:

        result = api(
            client,

            "POST",

            path + "/confirm",

            headers=intake_headers,

            json={
                "version": intake["version"],

                "confirmed": True,

                "complaint": complaint,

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

        require(
            result.get("status")
            == "awaiting_review",

            "Confirmed intake not awaiting review.",
        )

    patient = db_one(
        """
        SELECT
            v.id,
            v.status,
            p.is_synthetic

        FROM patient_visits v

        JOIN patients p
            ON p.id = v.patient_id

        WHERE v.visit_code = :code
        """,
        {
            "code": visit_code,
        },
    )

    require(
        patient["is_synthetic"] is True,

        "Non-synthetic patient encountered.",
    )

    passed(
        f"Fictional intake persisted: {visit_code}"
    )

    return intake


# ==========================================================
# CLINICAL OPTIONS
# ==========================================================

def clinical_options(
    client,
    assistant,
):

    options = api(
        client,

        "GET",

        API_PREFIX + "/clinical/options",

        headers=headers(assistant),
    )

    require(
        bool(
            options.get(
                "appointment_priorities"
            )
        ),

        "Appointment priority options unavailable.",
    )

    require(
        bool(
            options.get(
                "handoff_priorities"
            )
        ),

        "Urgent handoff options unavailable.",
    )

    require(
        bool(options.get("departments")),

        "Department options unavailable.",
    )

    return options


# ==========================================================
# SELECT FICTIONAL COMPLAINT
# ==========================================================

def demo_complaint(
    options,
    department_id,
):

    department = next(

        item

        for item in options["departments"]

        if item["id"] == department_id
    )

    name = department["name"].lower()

    complaints = {
        "cardio": (
            "Routine follow-up for previously "
            "documented high blood pressure."
        ),

        "ortho": (
            "Knee discomfort during movement."
        ),

        "dermat": (
            "Routine follow-up for a previously "
            "reviewed skin concern."
        ),

        "gastro": (
            "Routine follow-up for a previously "
            "reviewed digestive concern."
        ),

        "neuro": (
            "Routine follow-up for a previously "
            "reviewed neurological condition."
        ),
    }

    for key, value in complaints.items():

        if key in name:
            return value

    return (
        "Routine follow-up for a previously "
        "reviewed medical condition."
    )


# ==========================================================
# REAL OLLAMA SPECIALTY ROUTING
# ==========================================================

def suggestion_id(result):

    if not isinstance(result, dict):

        return None

    for key in (
        "suggested_department_id",
        "recommended_department_id",
        "department_id",
    ):

        value = result.get(key)

        if type(value) is int:

            return value

    for key in (
        "suggestion",
        "suggested_department",
        "recommended_department",
        "recommendation",
        "department",
    ):

        value = result.get(key)

        if isinstance(value, dict):

            identifier = value.get("id")

            if type(identifier) is int:

                return identifier

            identifier = suggestion_id(value)

            if identifier is not None:

                return identifier

    return None


def verify_specialty_routing(
    client,
    assistant,
    intake,
    options,
):

    code = intake["visit_code"]

    before = dataset_snapshot()

    summary = api(
        client,

        "GET",

        (
            API_PREFIX
            + f"/clinical/visits/{code}/summary"
        ),

        headers=headers(assistant),
    )

    require(
        summary.get("patient_confirmed") is True,

        "Patient confirmation missing.",
    )

    require(
        summary.get("allergies") == {
            "status": "unknown",
            "items": [],
        },

        "Unknown allergies not preserved.",
    )

    print(
        "Calling actual local Ollama specialty routing...",
        flush=True,
    )

    result = api(
        client,

        "POST",

        (
            API_PREFIX
            + f"/clinical/visits/{code}/suggest-specialty"
        ),

        headers=headers(assistant),
    )

    department_id = suggestion_id(
        result
    )

    allowed = {
        item["id"]

        for item in options["departments"]
    }

    if department_id in allowed:

        passed(
            "Live specialty routing returned a valid department"
        )

    else:

        review(
            "Local specialty routing did not return "
            "a recognizable valid department. "
            "Manual human selection remains available."
        )

        if isinstance(result, dict):

            print(
                "Response fields:",
                sorted(result.keys()),
            )

    after = dataset_snapshot()

    require(
        after["appointments"]
        == before["appointments"],

        "AI suggestion unexpectedly created an appointment.",
    )

    require(
        after["scheduling_cases"]
        == before["scheduling_cases"],

        "AI suggestion unexpectedly authorized a clinical case.",
    )

    passed(
        "AI suggestion remains advisory only"
    )


# ==========================================================
# HUMAN CLINICAL REVIEW
# ==========================================================

def create_case(
    client,
    assistant,
    intake,
    doctor,
    options,
    urgent=False,
):

    if urgent:

        payload = {
            "disposition": "urgent_handoff",

            "priority": options[
                "handoff_priorities"
            ][0],

            "department_id": None,

            "review_notes": (
                "Synthetic smoke-test immediate handoff."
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
                "Synthetic smoke-test clinical review. "
                "Department and priority explicitly selected."
            ),

            "human_reviewed": True,
        }

    result = api(
        client,

        "POST",

        (
            API_PREFIX
            + "/clinical/visits/"
            + intake["visit_code"]
            + "/review"
        ),

        expected=SUCCESS,

        headers=headers(assistant),

        json=payload,
    )

    case_id = result["case_id"]

    CREATED_CASES.append(
        case_id
    )

    expected_state = (
        "handoff"
        if urgent
        else "reviewed"
    )

    require(
        result.get("state") == expected_state,

        "Unexpected clinical case state.",
    )

    passed(
        f"Human clinical review persisted: case {case_id}"
    )

    return {
        "case_id": case_id,

        "visit_code": intake["visit_code"],

        "doctor_id": doctor["id"],
    }


# ==========================================================
# WORKFLOW DATABASE SNAPSHOT
# ==========================================================

def workflow(case_id):

    case = db_one(
        """
        SELECT
            id,
            visit_id,
            review_id,
            department_id,
            state,
            current_appointment_id

        FROM scheduling_cases

        WHERE id = :case_id
        """,
        {
            "case_id": case_id,
        },
    )

    rows = db_rows(
        """
        SELECT
            id,
            doctor_id,
            decision,
            state,
            decided_by_id,
            deadline,
            earliest_at,
            latest_at,
            is_reschedule

        FROM consultation_requests

        WHERE case_id = :case_id

        ORDER BY id DESC

        LIMIT 1
        """,
        {
            "case_id": case_id,
        },
    )

    consultation = (
        rows[0]
        if rows
        else None
    )

    proposals = []

    if consultation:

        proposals = db_rows(
            """
            SELECT

                p.id,

                p.slot_id,

                p.sequence,

                p.state,

                p.doctor_user_id,

                p.doctor_decided_at,

                p.patient_confirmed_by_id,

                p.patient_confirmed_at,

                p.appointment_id,

                p.expires_at,

                s.starts_at,

                s.ends_at

            FROM appointment_proposals p

            JOIN appointment_slots s
                ON s.id = p.slot_id

            WHERE p.consultation_id = :id

            ORDER BY p.sequence
            """,
            {
                "id": consultation["id"],
            },
        )

    return {
        "case": case,

        "consultation": consultation,

        "proposals": proposals,

        "appointment_id": (
            case["current_appointment_id"]
        ),
    }


def current_proposal(state):

    require(
        bool(state["proposals"]),
        "No appointment proposal available.",
    )

    return state["proposals"][-1]


def show_proposal(proposal):

    start = proposal[
        "starts_at"
    ].astimezone(LOCAL_TZ)

    end = proposal[
        "ends_at"
    ].astimezone(LOCAL_TZ)

    print(
        f"Proposal {proposal['sequence']}: "
        f"{start:%Y-%m-%d %I:%M %p} "
        f"to {end:%I:%M %p} IST "
        f"| Slot {proposal['slot_id']}"
    )


# ==========================================================
# STAGE 1 — CONSULTATION REQUEST
# ==========================================================

def start_consultation(
    client,
    assistant,
    case,
    expected=SUCCESS,
    **window,
):

    action(
        client,

        "ConsultationStart",

        assistant,

        payload={
            "doctor_id": case["doctor_id"],

            **window,
        },

        expected=expected,

        case_id=case["case_id"],
    )

    return workflow(
        case["case_id"]
    )


def consultation_decision(
    client,
    doctor,
    case,
    decision="accepted",
    expected=SUCCESS,
):

    state = workflow(
        case["case_id"]
    )

    consultation_id = state[
        "consultation"
    ]["id"]

    action(
        client,

        "ConsultationDecision",

        doctor,

        payload={
            "decision": decision,

            "notes": (
                "Synthetic doctor consultation decision."
            ),
        },

        expected=expected,

        case_id=case["case_id"],

        consultation_id=consultation_id,

        request_id=consultation_id,
    )

    return workflow(
        case["case_id"]
    )


# ==========================================================
# STAGE 2 — APPOINTMENT TIMING DECISION
# ==========================================================

def doctor_slot_decision(
    client,
    doctor,
    case,
    decision="accepted",
    proposal_id=None,
    expected=SUCCESS,
    **preferences,
):

    state = workflow(
        case["case_id"]
    )

    consultation_id = state[
        "consultation"
    ]["id"]

    if proposal_id is None:

        proposal_id = current_proposal(
            state
        )["id"]

    action(
        client,

        "ProposalDecision",

        doctor,

        payload={
            "decision": decision,

            "notes": (
                "Synthetic doctor scheduling preference."
            ),

            **preferences,
        },

        expected=expected,

        case_id=case["case_id"],

        consultation_id=consultation_id,

        request_id=consultation_id,

        proposal_id=proposal_id,
    )

    return workflow(
        case["case_id"]
    )


# ==========================================================
# PATIENT AVAILABILITY CONFIRMATION
# ==========================================================

def patient_payload(
    decision="accepted",
):

    return {
        "decision": decision,

        "notes": (
            "Fictional patient availability recorded "
            "by authorized demonstration staff."
        ),

        "patient_contact_confirmed": True,
    }


def confirm_patient(
    client,
    assistant,
    case,
    decision="accepted",
    expected=SUCCESS,
):

    state = workflow(
        case["case_id"]
    )

    consultation_id = state[
        "consultation"
    ]["id"]

    proposal_id = current_proposal(
        state
    )["id"]

    action(
        client,

        "PatientDecision",

        assistant,

        payload=patient_payload(
            decision
        ),

        expected=expected,

        case_id=case["case_id"],

        consultation_id=consultation_id,

        request_id=consultation_id,

        proposal_id=proposal_id,
    )

    return workflow(
        case["case_id"]
    )


# ==========================================================
# VERIFY PERSISTENT AUDIT EVENTS
# ==========================================================

def audit_exists(
    entity_type,
    entity_id,
    event_type,
):

    result = db_one(
        """
        SELECT EXISTS (

            SELECT 1

            FROM audit_logs

            WHERE entity_type = :entity_type

            AND entity_id::text = :entity_id

            AND event_type = :event_type

        ) AS found
        """,
        {
            "entity_type": entity_type,

            "entity_id": str(entity_id),

            "event_type": event_type,
        },
    )

    require(
        result["found"] is True,

        f"Missing audit event: {event_type}",
    )


# ==========================================================
# VERIFY APPOINTMENT RECORD
# ==========================================================

def appointment_record(appointment_id):

    return db_one(
        """
        SELECT

            a.id,

            a.appointment_code,

            a.visit_id,

            a.slot_id,

            a.status,

            a.approval_id,

            ar.decision AS approval_decision,

            ar.decided_by_id,

            q.queue_token,

            q.status AS queue_status

        FROM appointments a

        JOIN approval_requests ar
            ON ar.id = a.approval_id

        JOIN priority_queue q
            ON q.appointment_id = a.id

        WHERE a.id = :id
        """,
        {
            "id": appointment_id,
        },
    )


def verify_booking(
    state,
    doctor,
):

    require(
        state["consultation"]["state"]
        == "appointment_confirmed",

        "Consultation is not confirmed.",
    )

    require(
        state["case"]["state"] == "booked",

        "Scheduling case is not booked.",
    )

    require(
        state["appointment_id"] is not None,

        "Appointment record missing.",
    )

    proposal = current_proposal(
        state
    )

    require(
        proposal["state"] == "booked",

        "Proposal not marked as booked.",
    )

    require(
        proposal["doctor_user_id"]
        == doctor["user_id"],

        "Incorrect doctor timing authorization.",
    )

    require(
        state["consultation"]["decided_by_id"]
        == doctor["user_id"],

        "Incorrect doctor consultation authorization.",
    )

    require(
        proposal["patient_confirmed_at"]
        is not None,

        "Patient availability confirmation missing.",
    )

    require(
        proposal["patient_confirmed_by_id"]
        is not None,

        "Patient confirmation actor missing.",
    )

    record = appointment_record(
        state["appointment_id"]
    )

    require(
        record["status"] == "booked",

        "Appointment status is incorrect.",
    )

    require(
        record["approval_decision"] == "approved",

        "Appointment approval not persisted.",
    )

    require(
        record["decided_by_id"]
        == doctor["user_id"],

        "Appointment approval actor incorrect.",
    )

    require(
        record["queue_status"] == "waiting",

        "Patient queue status incorrect.",
    )

    require(
        bool(record["queue_token"]),

        "Queue token missing.",
    )

    require(
        record["slot_id"] == proposal["slot_id"],

        "Booked slot differs from approved slot.",
    )

    require(
        record["visit_id"]
        == state["case"]["visit_id"],

        "Appointment linked to the wrong visit.",
    )

    require(
        proposal["appointment_id"] == record["id"],

        "Proposal linked to the wrong appointment.",
    )

    print(
        "Appointment:",
        record["appointment_code"],
    )

    print(
        "Queue token:",
        record["queue_token"],
    )

    return record


# ==========================================================
# SERVER RESTART AND WORKFLOW RECOVERY
# ==========================================================

def verify_restart(
    client,
    case,
    admin,
):

    section(
        "WORKFLOW PERSISTENCE ACROSS BACKEND RESTART"
    )

    before = workflow(
        case["case_id"]
    )

    require(
        before["consultation"]["state"]
        == "awaiting_slot_approval",

        "Expected a pending doctor timing decision.",
    )

    print(
        "Pending consultation:",
        before["consultation"]["id"],
    )

    print(
        "Pending proposal:",
        current_proposal(before)["id"],
    )

    print(
        "\nSwitch to your FastAPI terminal."
    )

    print(
        "Stop the running server using Ctrl+C."
    )

    input(
        "After stopping FastAPI, press Enter here: "
    )

    # Verify that the server really became unavailable.

    offline = False

    try:

        with new_client() as probe:

            probe.get(
                "/ready",
                timeout=3.0,
            )

    except (
        httpx.ConnectError,
        httpx.ConnectTimeout,
    ):

        offline = True

    require(
        offline,

        "FastAPI is still reachable. "
        "The restart test cannot be verified.",
    )

    print(
        "\nStart FastAPI again in the first terminal:"
    )

    print(
        "python -m uvicorn app.main:app "
        "--host 127.0.0.1 "
        "--port 8001 --no-access-log"
    )

    input(
        "\nAfter startup completes, press Enter here: "
    )

    verify_readiness(client)

    verify_api_database(
        client,
        admin,
    )

    after = workflow(
        case["case_id"]
    )

    require(
        before == after,

        "Persisted workflow changed unexpectedly "
        "during backend restart.",
    )

    require(
        after["consultation"]["deadline"]
        > utc_now(),

        "Approval deadline expired during restart.",
    )

    passed(
        "Pending consultation and proposal survived server restart"
    )


# ==========================================================
# REAL CONCURRENT HTTP BOOKING
# ==========================================================

def concurrent_booking(
    case_a,
    case_b,
    assistant_a,
    assistant_b,
):

    state_a = workflow(
        case_a["case_id"]
    )

    state_b = workflow(
        case_b["case_id"]
    )

    proposal_a = current_proposal(
        state_a
    )

    proposal_b = current_proposal(
        state_b
    )

    require(
        proposal_a["slot_id"]
        == proposal_b["slot_id"],

        "Both cases must compete for the same slot.",
    )

    require(
        state_a["consultation"]["state"]
        == "awaiting_patient_confirmation"

        and state_b["consultation"]["state"]
        == "awaiting_patient_confirmation",

        "Both cases require doctor timing approval.",
    )

    slot_id = proposal_a["slot_id"]

    before = dataset_snapshot()

    barrier = Barrier(2)

    def worker(
        case,
        state,
        tokens,
    ):

        consultation_id = state[
            "consultation"
        ]["id"]

        proposal_id = current_proposal(
            state
        )["id"]

        method, path = resolve_route(
            "PatientDecision",

            case_id=case["case_id"],

            consultation_id=consultation_id,

            request_id=consultation_id,

            proposal_id=proposal_id,
        )

        # Each worker has its own HTTP client and
        # independently authenticated access token.

        with new_client() as client:

            barrier.wait(timeout=15)

            response = client.request(
                method,

                path,

                headers=headers(tokens),

                json=patient_payload(),
            )

            return {
                "case_id": case["case_id"],

                "http_status": (
                    response.status_code
                ),
            }

    with ThreadPoolExecutor(
        max_workers=2
    ) as executor:

        first = executor.submit(
            worker,

            case_a,

            state_a,

            assistant_a,
        )

        second = executor.submit(
            worker,

            case_b,

            state_b,

            assistant_b,
        )

        responses = [
            first.result(),

            second.result(),
        ]

    for response in responses:

        print(
            "Concurrent response:",
            response,
        )

        require(
            response["http_status"] in {
                200,
                201,
                409,
            },

            "Unexpected concurrent HTTP response.",
        )

    final_a = workflow(
        case_a["case_id"]
    )

    final_b = workflow(
        case_b["case_id"]
    )

    booked = [

        (case, state)

        for case, state in (
            (case_a, final_a),

            (case_b, final_b),
        )

        if state["appointment_id"] is not None
    ]

    require(
        len(booked) == 1,

        "Exactly one competing case must book the slot.",
    )

    winner, winner_state = booked[0]

    loser = (
        case_b

        if winner["case_id"] == case_a["case_id"]

        else case_a
    )

    slot = db_one(
        """
        SELECT COUNT(*) AS total

        FROM appointments

        WHERE slot_id = :slot_id

        AND status <> 'cancelled'
        """,
        {
            "slot_id": slot_id,
        },
    )

    require(
        slot["total"] == 1,

        "Double-booking protection failed.",
    )

    after = dataset_snapshot()

    require(
        after["appointments"]
        == before["appointments"] + 1,

        "Concurrent requests created an unexpected "
        "number of appointments.",
    )

    passed(
        "Concurrent HTTP booking: exactly one appointment committed"
    )

    return winner, winner_state, loser


# ==========================================================
# CLOSE UNSUCCESSFUL NEGOTIATION
# ==========================================================

def finish_losing_case(
    client,
    assistant,
    doctor,
    case,
):

    # Reject any subsequent proposals for the unsuccessful
    # fictional patient until negotiation reaches its limit.
    #
    # This avoids leaving a pending approval behind.

    for _ in range(4):

        state = workflow(
            case["case_id"]
        )

        require(
            state["appointment_id"] is None,

            "Losing case unexpectedly obtained an appointment.",
        )

        status = state[
            "consultation"
        ]["state"]

        if status in {
            "manual_intervention_required",
            "expired",
            "cancelled",
            "consultation_rejected",
        }:

            passed(
                "Unsuccessful case moved to a non-booked state"
            )

            return

        if status == "awaiting_slot_approval":

            doctor_slot_decision(
                client,

                doctor,

                case,

                decision="rejected",
            )

        elif status == "awaiting_patient_confirmation":

            confirm_patient(
                client,

                assistant,

                case,

                decision="rejected",
            )

        else:

            raise RuntimeError(
                f"Unexpected losing workflow state: {status}"
            )

    raise RuntimeError(
        "Losing negotiation still requires review."
    )


# ==========================================================
# RESCHEDULE EXISTING APPOINTMENT
# ==========================================================

def verify_rescheduling(
    client,
    assistant,
    doctor_token,
    doctor,
    case,
    original,
):

    original_id = original["id"]

    pending = start_consultation(
        client,

        assistant,

        case,
    )

    require(
        pending["consultation"]["is_reschedule"]
        is True,

        "Rescheduling flag missing.",
    )

    require(
        pending["appointment_id"]
        == original_id,

        "Original appointment lost prematurely.",
    )

    require(
        pending["proposals"] == [],

        "Reschedule proposed before doctor acceptance.",
    )

    require(
        appointment_record(original_id)["status"]
        == "booked",

        "Original appointment was cancelled prematurely.",
    )

    state = consultation_decision(
        client,

        doctor_token,

        case,
    )

    require(
        state["consultation"]["state"]
        == "awaiting_slot_approval",

        "Replacement slot was not proposed.",
    )

    show_proposal(
        current_proposal(state)
    )

    state = doctor_slot_decision(
        client,

        doctor_token,

        case,
    )

    require(
        state["consultation"]["state"]
        == "awaiting_patient_confirmation",

        "Replacement must await patient confirmation.",
    )

    require(
        appointment_record(original_id)["status"]
        == "booked",

        "Original booking was not preserved.",
    )

    passed(
        "Original appointment preserved during rescheduling"
    )

    replacement_state = confirm_patient(
        client,

        assistant,

        case,
    )

    replacement = verify_booking(
        replacement_state,

        doctor,
    )

    require(
        replacement["id"] != original_id,

        "Replacement appointment not created.",
    )

    require(
        replacement["slot_id"]
        != original["slot_id"],

        "Replacement uses original slot.",
    )

    cancelled = appointment_record(
        original_id
    )

    require(
        cancelled["status"] == "cancelled",

        "Original appointment not cancelled.",
    )

    require(
        cancelled["queue_status"] == "cancelled",

        "Original queue entry not cancelled.",
    )

    audit_exists(
        "scheduling_case",

        case["case_id"],

        "APPOINTMENT_RESCHEDULED",
    )

    passed(
        "Replacement appointment committed and original released"
    )

    return replacement


# ==========================================================
# CANCEL APPOINTMENT
# ==========================================================

def verify_cancellation(
    client,
    assistant,
    case,
    appointment,
):

    api(
        client,

        "POST",

        (
            API_PREFIX
            + f"/scheduling/cases/{case['case_id']}/cancel"
        ),

        expected=SUCCESS,

        headers=headers(assistant),

        json={
            "reason": (
                "Synthetic live smoke-test cleanup."
            ),
        },
    )

    cancelled = appointment_record(
        appointment["id"]
    )

    require(
        cancelled["status"] == "cancelled",

        "Appointment cancellation not persisted.",
    )

    require(
        cancelled["queue_status"] == "cancelled",

        "Queue cancellation not persisted.",
    )

    slot = db_one(
        """
        SELECT COUNT(*) AS total

        FROM appointments

        WHERE slot_id = :slot_id

        AND status <> 'cancelled'
        """,
        {
            "slot_id": appointment["slot_id"],
        },
    )

    require(
        slot["total"] == 0,

        "Cancelled appointment slot was not released.",
    )

    state = workflow(
        case["case_id"]
    )

    require(
        state["case"]["state"] == "cancelled",

        "Scheduling case cancellation not persisted.",
    )

    audit_exists(
        "appointment",

        appointment["id"],

        "APPOINTMENT_CANCELLED",
    )

    passed(
        "Appointment cancelled, queue closed and slot released"
    )


# ==========================================================
# URGENT HANDOFF SAFETY
# ==========================================================

def verify_urgent_handoff(
    client,
    assistant,
    kiosk,
    doctor,
    options,
):

    before = dataset_snapshot()

    intake = create_intake(
        client,

        kiosk,

        "Synthetic immediate staff assistance request.",

        urgent=True,
    )

    case = create_case(
        client,

        assistant,

        intake,

        doctor,

        options,

        urgent=True,
    )

    state = start_consultation(
        client,

        assistant,

        case,

        expected=409,
    )

    require(
        state["case"]["state"] == "handoff",

        "Urgent clinical case state incorrect.",
    )

    require(
        state["consultation"] is None,

        "Urgent handoff entered consultation scheduling.",
    )

    require(
        state["appointment_id"] is None,

        "Urgent handoff unexpectedly created a booking.",
    )

    after = dataset_snapshot()

    require(
        after["appointments"]
        == before["appointments"],

        "Urgent handoff changed appointment inventory.",
    )

    audit_exists(
        "patient_visit",

        state["case"]["visit_id"],

        "IMMEDIATE_STAFF_HELP_REQUESTED",
    )

    passed(
        "Urgent handoff bypasses appointment scheduling"
    )


# ==========================================================
# VERIFY FINAL DATASET
# ==========================================================

def verify_final_dataset(before):

    after = dataset_snapshot()

    print("\nInitial dataset:")

    print(before)

    print("\nFinal dataset:")

    print(after)

    expected_deltas = {
        "patients": 3,

        "visits": 3,

        "doctors": 0,

        "slots": 0,

        "appointments": 2,

        "active_appointments": 0,

        "cancelled_appointments": 2,

        "scheduling_cases": 3,

        "consultations": 3,
    }

    for key, delta in expected_deltas.items():

        require(
            after[key] == before[key] + delta,

            f"Unexpected final count for {key}: "
            f"before={before[key]}, "
            f"after={after[key]}, "
            f"expected change={delta}",
        )

    passed(
        "Expected synthetic records created; "
        "existing active booking count unchanged"
    )


# ==========================================================
# AUTHENTICATION SESSION CLEANUP
# ==========================================================

def cleanup(client):

    section(
        "AUTHENTICATION SESSION CLEANUP"
    )

    for label, tokens in list(
        SESSIONS.items()
    ):

        try:

            api(
                client,

                "POST",

                API_PREFIX + "/auth/logout",

                expected={200, 204},

                headers=headers(tokens),
            )

            api(
                client,

                "GET",

                API_PREFIX + "/auth/me",

                expected=401,

                headers=headers(tokens),
            )

            if tokens.get("refresh_token"):

                api(
                    client,

                    "POST",

                    API_PREFIX + "/auth/refresh",

                    expected=401,

                    json={
                        "refresh_token": (
                            tokens["refresh_token"]
                        ),
                    },
                )

            passed(
                f"{label}: logout and token revocation"
            )

        except Exception as exc:

            review(
                f"{label}: session cleanup failed "
                f"({type(exc).__name__})"
            )

    SESSIONS.clear()


# ==========================================================
# MAIN SMOKE-TEST WORKFLOW
# ==========================================================

def run(client):

    section(
        "STEP 1 — LOCAL INFRASTRUCTURE PREFLIGHT"
    )

    preflight()

    verify_readiness(client)

    discover_routes(client)

    doctor = get_doctor()

    before = dataset_snapshot()

    print("\nBaseline dataset:")

    print(before)

    section(
        "STEP 2 — STAFF AND KIOSK AUTHENTICATION"
    )

    admin = login_prompt(
        client,

        "admin",

        ADMIN_USERNAME,
    )

    doctor_token = login_prompt(
        client,

        "doctor",

        DOCTOR_USERNAME,
    )

    kiosk = login_prompt(
        client,

        "kiosk",

        KIOSK_USERNAME,

        kiosk=True,
    )

    assistant_password = getpass(
        f"Password for {ASSISTANT_USERNAME}: "
    )

    try:

        assistant_a = login(
            client,

            "assistant_session_a",

            ASSISTANT_USERNAME,

            assistant_password,
        )

        assistant_b = login(
            client,

            "assistant_session_b",

            ASSISTANT_USERNAME,

            assistant_password,
        )

    finally:

        del assistant_password

    require(
        assistant_a["access_token"]
        != assistant_b["access_token"],

        "Independent assistant sessions could not be created.",
    )

    verify_identity(
        client,
        admin,
        "admin",
    )

    verify_identity(
        client,
        doctor_token,
        "doctor",
    )

    verify_identity(
        client,
        assistant_a,
        "clinical_assistant",
    )

    verify_identity(
        client,
        assistant_b,
        "clinical_assistant",
    )

    verify_api_database(
        client,
        admin,
    )

    passed(
        "Independent authenticated staff sessions verified"
    )

    section(
        "STEP 3 — CLINICAL SCREENING AND HUMAN REVIEW"
    )

    options = clinical_options(
        client,

        assistant_a,
    )

    complaint = demo_complaint(
        options,

        doctor["department_id"],
    )

    intake_a = create_intake(
        client,

        kiosk,

        complaint,
    )

    verify_specialty_routing(
        client,

        assistant_a,

        intake_a,

        options,
    )

    case_a = create_case(
        client,

        assistant_a,

        intake_a,

        doctor,

        options,
    )

    section(
        "STEP 4 — DOCTOR CONSULTATION ACCEPTANCE"
    )

    state = start_consultation(
        client,

        assistant_a,

        case_a,

        earliest_at=(
            utc_now()
            + timedelta(minutes=30)
        ).isoformat(),
    )

    require(
        state["consultation"]["state"]
        == "awaiting_doctor_acceptance",

        "Doctor consultation acceptance not pending.",
    )

    require(
        state["proposals"] == [],

        "Calendar proposal created before doctor acceptance.",
    )

    require(
        state["appointment_id"] is None,

        "Appointment created prematurely.",
    )

    passed(
        "No calendar proposal before Stage 1 doctor approval"
    )

    state = consultation_decision(
        client,

        doctor_token,

        case_a,
    )

    require(
        state["consultation"]["decision"]
        == "accepted",

        "Doctor consultation acceptance not persisted.",
    )

    require(
        state["consultation"]["state"]
        == "awaiting_slot_approval",

        "Calendar agent did not propose a slot.",
    )

    first = current_proposal(
        state
    )

    show_proposal(first)

    passed(
        "Doctor acceptance triggered calendar search"
    )

    section(
        "STEP 5 — AUTOMATIC TIMING NEGOTIATION"
    )

    local_end = first[
        "ends_at"
    ].astimezone(LOCAL_TZ)

    timing_preference = (
        "after "
        + local_end.strftime("%I:%M %p")
    )

    print(
        "Doctor rejects the proposed time."
    )

    print(
        "Doctor preference:",
        timing_preference,
    )

    state = doctor_slot_decision(
        client,

        doctor_token,

        case_a,

        decision="rejected",

        time_preference=timing_preference,
    )

    require(
        state["proposals"][0]["state"]
        == "doctor_rejected",

        "Rejected proposal history not preserved.",
    )

    require(
        state["consultation"]["state"]
        == "awaiting_slot_approval",

        "Alternative proposal not generated.",
    )

    second = current_proposal(
        state
    )

    require(
        second["slot_id"] != first["slot_id"],

        "Agent reused a rejected appointment slot.",
    )

    require(
        second["sequence"] == 2,

        "Negotiation sequence incorrect.",
    )

    require(
        second["starts_at"] >= local_end.replace(
            second=0,
            microsecond=0,
        ),

        "Doctor's revised timing preference ignored.",
    )

    show_proposal(second)

    passed(
        "Rejected slot excluded and revised timing respected"
    )

    # ------------------------------------------------------
    # Backend restart with a pending approval.
    # ------------------------------------------------------

    verify_restart(
        client,

        case_a,

        admin,
    )

    section(
        "STEP 6 — PATIENT CANNOT BYPASS DOCTOR APPROVAL"
    )

    blocked = confirm_patient(
        client,

        assistant_a,

        case_a,

        expected=409,
    )

    require(
        blocked["appointment_id"] is None,

        "Patient confirmation bypassed doctor timing approval.",
    )

    passed(
        "Doctor Stage 2 approval cannot be bypassed"
    )

    state = doctor_slot_decision(
        client,

        doctor_token,

        case_a,
    )

    require(
        state["consultation"]["state"]
        == "awaiting_patient_confirmation",

        "Doctor time approval did not lead "
        "to patient confirmation.",
    )

    require(
        state["appointment_id"] is None,

        "Doctor timing approval prematurely booked appointment.",
    )

    passed(
        "Doctor approved time; patient confirmation still required"
    )

    section(
        "STEP 7 — CREATE COMPETING PATIENT"
    )

    intake_b = create_intake(
        client,

        kiosk,

        complaint,
    )

    case_b = create_case(
        client,

        assistant_b,

        intake_b,

        doctor,

        options,
    )

    # Force both cases to compete for the same proposed
    # appointment window using the official API.

    shared = current_proposal(
        workflow(case_a["case_id"])
    )

    start_consultation(
        client,

        assistant_b,

        case_b,

        earliest_at=(
            shared["starts_at"].isoformat()
        ),

        latest_at=(
            shared["ends_at"].isoformat()
        ),
    )

    state_b = consultation_decision(
        client,

        doctor_token,

        case_b,
    )

    require(
        state_b["consultation"]["state"]
        == "awaiting_slot_approval",

        "Competing case did not receive a proposal.",
    )

    require(
        current_proposal(state_b)["slot_id"]
        == shared["slot_id"],

        "Competing patient did not receive the same slot.",
    )

    state_b = doctor_slot_decision(
        client,

        doctor_token,

        case_b,
    )

    require(
        state_b["consultation"]["state"]
        == "awaiting_patient_confirmation",

        "Competing doctor approval failed.",
    )

    passed(
        "Two patients have approval for the same proposed slot"
    )

    section(
        "STEP 8 — CONCURRENT APPOINTMENT BOOKING"
    )

    winner, winner_state, loser = concurrent_booking(
        case_a,

        case_b,

        assistant_a,

        assistant_b,
    )

    original = verify_booking(
        winner_state,

        doctor,
    )

    audit_exists(
        "scheduling_case",

        winner["case_id"],

        "APPOINTMENT_BOOKED",
    )

    passed(
        "Appointment approval, patient confirmation "
        "and queue token persisted"
    )

    finish_losing_case(
        client,

        assistant_a,

        doctor_token,

        loser,
    )

    section(
        "STEP 9 — DUPLICATE BOOKING PROTECTION"
    )

    count_before = dataset_snapshot()

    repeated = confirm_patient(
        client,

        assistant_a,

        winner,

        expected={200, 409},
    )

    require(
        repeated["appointment_id"] == original["id"],

        "Repeated confirmation changed the appointment.",
    )

    count_after = dataset_snapshot()

    require(
        count_after["appointments"]
        == count_before["appointments"],

        "Duplicate confirmation created another appointment.",
    )

    passed(
        "Repeated confirmation cannot create duplicate booking"
    )

    section(
        "STEP 10 — LIVE APPOINTMENT RESCHEDULING"
    )

    replacement = verify_rescheduling(
        client,

        assistant_a,

        doctor_token,

        doctor,

        winner,

        original,
    )

    section(
        "STEP 11 — APPOINTMENT CANCELLATION"
    )

    verify_cancellation(
        client,

        assistant_a,

        winner,

        replacement,
    )

    section(
        "STEP 12 — INDEPENDENT URGENT HANDOFF"
    )

    verify_urgent_handoff(
        client,

        assistant_a,

        kiosk,

        doctor,

        options,
    )

    section(
        "STEP 13 — WORKFLOW AUDIT VERIFICATION"
    )

    for case in (
        case_a,
        case_b,
    ):

        case_id = case["case_id"]

        for event in (
            "CONSULTATION_REQUESTED",
            "CONSULTATION_DECIDED",
            "SLOT_PROPOSED",
            "DOCTOR_SLOT_DECIDED",
        ):

            audit_exists(
                "scheduling_case",

                case_id,

                event,
            )

    passed(
        "Consultation, proposal and doctor decision audit logs verified"
    )

    section(
        "STEP 14 — FINAL DATABASE VALIDATION"
    )

    verify_final_dataset(before)


# ==========================================================
# PROGRAM ENTRY POINT
# ==========================================================

def main():

    section(
        "MEDIAGENT HOSPITAL AI — LIVE SMOKE TEST"
    )

    print(
        "Phase 5: Clinical Screening and Doctor Acceptance"
    )

    print(
        "Phase 6: Calendar and Appointment Negotiation"
    )

    print(
        "Phase 7: Human-in-the-Loop Workflow"
    )

    print(
        "\nThis test creates persistent fictional "
        "patients, visits and appointment history."
    )

    print(
        "No real patient information may be used."
    )

    print(
        "Run while no other users are modifying the database."
    )

    confirmation = input(
        "\nType RUN to continue: "
    ).strip()

    if confirmation != "RUN":

        print("Smoke test cancelled.")

        return 1

    with new_client() as client:

        try:

            run(client)

        except KeyboardInterrupt:

            review(
                "Smoke test interrupted by operator."
            )

        except Exception as exc:

            if isinstance(exc, RuntimeError):

                review(str(exc))

            else:

                review(
                    f"Unexpected failure: "
                    f"{type(exc).__name__}"
                )

        finally:

            cleanup(client)

    section(
        "FINAL SMOKE-TEST REPORT"
    )

    print(
        "Successful checks:",
        len(PASSED),
    )

    print(
        "Outstanding issues:",
        len(ISSUES),
    )

    print(
        "\nCreated fictional visit codes:",
        CREATED_VISITS,
    )

    print(
        "Created scheduling case IDs:",
        CREATED_CASES,
    )

    if ISSUES:

        print(
            "\nSMOKE TEST REQUIRES REVIEW"
        )

        for issue in ISSUES:

            print("-", issue)

        print(
            "\nInspect the created cases and any "
            "unfinished intake before rerunning."
        )

        print(
            "Do not blindly delete records or "
            "re-seed the demonstration database."
        )

        return 1

    print(
        "\nPHASE 5, PHASE 6 AND PHASE 7 "
        "LIVE SMOKE TEST PASSED"
    )

    print(
        "MAIN BACKEND POC ACCEPTANCE COMPLETED"
    )

    return 0


if __name__ == "__main__":

    sys.exit(
        main()
    )