from uuid import uuid4

import pytest

from fastapi.testclient import TestClient

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api import hospital as hospital_api

from app.core.config import settings
from app.core.hospital_security import (
    _rate_buckets,
    hash_password,
)
from app.database.connection import engine
from app.main import app

from app.models import (
    Kiosk,
    KioskCredential,
    User,
)

from app.services.patient_extraction import (
    PatientExtraction,
)


TEST_PASSWORD = "Synthetic-Test-Password-123"

TEST_KEY = "synthetic-test-signing-key-" + ("z" * 48)


# ==========================================================
# ISOLATED DATABASE AND API FIXTURE
# ==========================================================

@pytest.fixture
def client(monkeypatch):
    if settings.db_name != "mediagent_hospital_test":
        pytest.skip(
            "Dedicated hospital test database required."
        )

    assert settings.poc_mode is True

    assert settings.synthetic_data_only is True

    monkeypatch.setenv(
        "MEDIAGENT_JWT_SECRET",
        TEST_KEY,
    )

    _rate_buckets.clear()

    with engine.connect() as connection:
        assert connection.scalar(
            text("SELECT current_database()")
        ) == "mediagent_hospital_test"

        # SELECT starts a transaction.
        # End it before opening the outer test transaction.

        connection.rollback()

        transaction = connection.begin()

        try:
            encoded = hash_password(TEST_PASSWORD)

            # Prepare staff credentials inside the
            # outer test transaction only.

            with Session(
                bind=connection,
                join_transaction_mode="create_savepoint",
            ) as db:
                with db.begin():
                    for username in (
                        "demo_admin",
                        "doctor01",
                        "doctor03",
                        "assistant01",
                        "demo_receptionist",
                    ):
                        user = db.scalar(
                            select(User).where(
                                User.username == username
                            )
                        )

                        assert user is not None

                        user.password_hash = encoded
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

                        assert kiosk is not None

                        credential = db.scalar(
                            select(KioskCredential).where(
                                KioskCredential.kiosk_id
                                == kiosk.id
                            )
                        )

                        if credential is None:
                            db.add(
                                KioskCredential(
                                    kiosk_id=kiosk.id,
                                    password_hash=encoded,
                                    is_active=True,
                                )
                            )
                        else:
                            credential.password_hash = encoded
                            credential.is_active = True

            def override_db():
                with Session(
                    bind=connection,
                    join_transaction_mode="create_savepoint",
                ) as db:
                    yield db

            previous_override = (
                app.dependency_overrides.get(
                    hospital_api.get_db
                )
            )

            app.dependency_overrides[
                hospital_api.get_db
            ] = override_db

            test_client = TestClient(app)

            try:
                yield test_client

            finally:
                test_client.close()

                if previous_override is None:
                    app.dependency_overrides.pop(
                        hospital_api.get_db,
                        None,
                    )
                else:
                    app.dependency_overrides[
                        hospital_api.get_db
                    ] = previous_override

        finally:
            if transaction.is_active:
                transaction.rollback()

            _rate_buckets.clear()


# ==========================================================
# COMMON TEST HELPERS
# ==========================================================

def staff_login(client, username="assistant01"):
    response = client.post(
        "/api/v1/auth/login",
        json={
            "username": username,
            "password": TEST_PASSWORD,
        },
    )

    assert response.status_code == 200, response.text

    return response.json()


def kiosk_login(client, code="KIOSK-01"):
    response = client.post(
        "/api/v1/auth/kiosk/login",
        json={
            "kiosk_code": code,
            "password": TEST_PASSWORD,
        },
    )

    assert response.status_code == 200, response.text

    return response.json()


def auth_headers(tokens):
    return {
        "Authorization": (
            f"Bearer {tokens['access_token']}"
        )
    }


def start_new_intake(client, kiosk):
    response = client.post(
        "/api/v1/intake/start",
        headers=auth_headers(kiosk),
        json={
            "mode": "new",
            "synthetic": True,
            "date_of_birth": "1990-01-01",
            "language": "en",
        },
    )

    assert response.status_code == 201, response.text

    return response.json()


def intake_headers(kiosk, intake):
    return {
        **auth_headers(kiosk),
        "X-Intake-Token": intake["intake_token"],
    }


def intake_url(intake, suffix=""):
    return (
        "/api/v1/intake/"
        + intake["session_code"]
        + suffix
    )


def confirmation_payload(version=0):
    return {
        "version": version,
        "confirmed": True,
        "complaint": "Knee pain",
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
    }


# ==========================================================
# TEST 1 - STAFF AUTHENTICATION
# ==========================================================

def test_staff_login_and_identity(client):
    tokens = staff_login(client, "doctor01")

    response = client.get(
        "/api/v1/auth/me",
        headers=auth_headers(tokens),
    )

    assert response.status_code == 200

    assert response.json()["role"] == "doctor"

    assert response.json()["username"] == "doctor01"

    assert (
        response.headers["Cache-Control"]
        == "no-store"
    )


# ==========================================================
# TEST 2 - INVALID CREDENTIALS
# ==========================================================

def test_invalid_credentials(client):
    response = client.post(
        "/api/v1/auth/login",
        json={
            "username": "doctor01",
            "password": "incorrect-password",
        },
    )

    assert response.status_code == 401

    assert "incorrect-password" not in response.text

    secret = "should-not-be-echoed-" + uuid4().hex

    malformed = client.post(
        "/api/v1/auth/login",
        json={
            "password": secret,
        },
    )

    assert malformed.status_code == 422

    assert secret not in malformed.text


# ==========================================================
# TEST 3 - REFRESH TOKEN ROTATION
# ==========================================================

def test_refresh_rotation(client):
    old = staff_login(client, "doctor01")

    response = client.post(
        "/api/v1/auth/refresh",
        json={
            "refresh_token": old["refresh_token"]
        },
    )

    assert response.status_code == 200

    new = response.json()

    assert (
        new["refresh_token"]
        != old["refresh_token"]
    )

    previous_access = client.get(
        "/api/v1/auth/me",
        headers=auth_headers(old),
    )

    assert previous_access.status_code == 401

    replay = client.post(
        "/api/v1/auth/refresh",
        json={
            "refresh_token": old["refresh_token"]
        },
    )

    assert replay.status_code == 401

    current_access = client.get(
        "/api/v1/auth/me",
        headers=auth_headers(new),
    )

    assert current_access.status_code == 200


# ==========================================================
# TEST 4 - LOGOUT REVOCATION
# ==========================================================

def test_logout_revokes_session(client):
    tokens = staff_login(client)

    logout = client.post(
        "/api/v1/auth/logout",
        headers=auth_headers(tokens),
    )

    assert logout.status_code == 200

    result = client.get(
        "/api/v1/auth/me",
        headers=auth_headers(tokens),
    )

    assert result.status_code == 401

    refresh = client.post(
        "/api/v1/auth/refresh",
        json={
            "refresh_token": tokens["refresh_token"]
        },
    )

    assert refresh.status_code == 401


# ==========================================================
# TEST 5 - ROLE-BASED ACCESS
# ==========================================================

def test_staff_role_restrictions(client):
    admin = staff_login(client, "demo_admin")

    doctor = staff_login(client, "doctor01")

    kiosk = kiosk_login(client)

    assert client.get(
        "/api/v1/staff/operations",
        headers=auth_headers(admin),
    ).status_code == 200

    assert client.get(
        "/api/v1/staff/operations",
        headers=auth_headers(doctor),
    ).status_code == 403

    assert client.get(
        "/api/v1/auth/me",
        headers=auth_headers(kiosk),
    ).status_code == 403

    assert client.get(
        "/api/v1/auth/me",
    ).status_code == 401


# ==========================================================
# TEST 6 - RETURNING PATIENT VERIFICATION
# ==========================================================

def test_returning_patient_registration(client):
    kiosk = kiosk_login(client)

    payload = {
        "mode": "returning",
        "synthetic": True,
        "patient_code": "PAT-00001",
        "date_of_birth": "1952-02-02",
        "language": "en",
    }

    invalid = client.post(
        "/api/v1/intake/start",
        headers=auth_headers(kiosk),
        json={
            **payload,
            "date_of_birth": "1999-01-01",
        },
    )

    assert invalid.status_code == 404

    valid = client.post(
        "/api/v1/intake/start",
        headers=auth_headers(kiosk),
        json=payload,
    )

    assert valid.status_code == 201

    assert (
        valid.json()["patient_code"]
        == "PAT-00001"
    )

    assert "medical_history" not in valid.json()


# ==========================================================
# TEST 7 - NEW PATIENT REGISTRATION
# ==========================================================

def test_new_patient_registration(client):
    kiosk = kiosk_login(client)

    intake = start_new_intake(
        client,
        kiosk,
    )

    assert intake["patient_code"].startswith(
        "PAT-NEW-"
    )

    assert intake["version"] == 0

    assert intake["status"] == "in_progress"

    assert "refresh_token" not in kiosk


# ==========================================================
# TEST 8 - CROSS-KIOSK AND TOKEN ISOLATION
# ==========================================================

def test_intake_session_isolation(client):
    first = kiosk_login(client, "KIOSK-01")

    second = kiosk_login(client, "KIOSK-02")

    intake = start_new_intake(client, first)

    forbidden_request = client.get(
        intake_url(intake),
        headers=intake_headers(second, intake),
    )

    assert forbidden_request.status_code == 404

    wrong_token = client.get(
        intake_url(intake),
        headers={
            **auth_headers(first),
            "X-Intake-Token": "z" * 64,
        },
    )

    assert wrong_token.status_code == 404

    relogged = kiosk_login(client, "KIOSK-01")

    assert client.get(
        intake_url(intake),
        headers=intake_headers(relogged, intake),
    ).status_code == 404

    assert client.get(
        intake_url(intake),
        headers=intake_headers(first, intake),
    ).status_code == 200


# ==========================================================
# TEST 9 - PATIENT CONFIRMATION AND PERSISTENCE
# ==========================================================

def test_confirmed_intake_persistence(client):
    kiosk = kiosk_login(client)

    intake = start_new_intake(client, kiosk)

    confirmed = client.post(
        intake_url(intake, "/confirm"),
        headers=intake_headers(kiosk, intake),
        json=confirmation_payload(),
    )

    assert confirmed.status_code == 200

    assert (
        confirmed.json()["status"]
        == "awaiting_review"
    )

    assistant = staff_login(client)

    result = client.get(
        "/api/v1/staff/visits/"
        + intake["visit_code"],
        headers=auth_headers(assistant),
    )

    assert result.status_code == 200

    record = result.json()

    assert record["patient_confirmed"] is True

    assert record["medical_history"]["items"] == [
        "Diabetes"
    ]

    assert record["medications"]["items"] == [
        "Metformin"
    ]

    assert record["allergies"] == {
        "status": "unknown",
        "items": [],
    }

    # Closing intake invalidates its patient token.

    assert client.get(
        intake_url(intake),
        headers=intake_headers(kiosk, intake),
    ).status_code == 404

    receptionist = staff_login(
        client,
        "demo_receptionist",
    )

    assert client.get(
        "/api/v1/staff/visits/"
        + intake["visit_code"],
        headers=auth_headers(receptionist),
    ).status_code == 403


# ==========================================================
# TEST 10 - LLM EXTRACTION AND STALE UPDATE PROTECTION
# ==========================================================

def test_message_extraction_and_version(
    client,
    monkeypatch,
):
    monkeypatch.setattr(
        hospital_api,
        "extract_patient",
        lambda statement: PatientExtraction(
            name=None,
            age=None,
            complaint="knee pain",
            symptom_duration="5 days",
            medical_history=None,
            medications=None,
            allergies=None,
        ),
    )

    kiosk = kiosk_login(client)

    intake = start_new_intake(client, kiosk)

    response = client.post(
        intake_url(intake, "/message"),
        headers=intake_headers(kiosk, intake),
        json={
            "version": 0,
            "message": "I have knee pain for 5 days.",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["version"] == 1

    assert (
        data["suggested"]["complaint"]
        == "knee pain"
    )

    assert "medical conditions" in (
        data["next_question"]
    )

    stale = client.post(
        intake_url(intake, "/confirm"),
        headers=intake_headers(kiosk, intake),
        json=confirmation_payload(version=0),
    )

    assert stale.status_code == 409


# ==========================================================
# TEST 11 - URGENT HANDOFF BYPASSES LLM
# ==========================================================

def test_urgent_handoff_without_llm(
    client,
    monkeypatch,
):
    calls = []

    def unexpected_llm(statement):
        calls.append(statement)

        raise RuntimeError(
            "LLM must not be called"
        )

    monkeypatch.setattr(
        hospital_api,
        "extract_patient",
        unexpected_llm,
    )

    kiosk = kiosk_login(client)

    intake = start_new_intake(client, kiosk)

    response = client.post(
        intake_url(intake, "/message"),
        headers=intake_headers(kiosk, intake),
        json={
            "version": 0,
            "message": "I have chest pain right now.",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "urgent_handoff"

    assert data["clinical_priority"] == "unassigned"

    assert data["staff_notification_records"] >= 1

    assert not calls

    assistant = staff_login(client)

    queue = client.get(
        "/api/v1/staff/intake-queue",
        headers=auth_headers(assistant),
    )

    assert queue.status_code == 200

    assert any(
        item["visit_code"] == intake["visit_code"]
        and item["status"] == "urgent_handoff"
        for item in queue.json()["visits"]
    )


# ==========================================================
# TEST 12 - MANUAL FALLBACK WHEN LLM FAILS
# ==========================================================

def test_llm_failure_manual_fallback(
    client,
    monkeypatch,
):
    def failing_llm(statement):
        raise TimeoutError(
            "Synthetic provider timeout"
        )

    monkeypatch.setattr(
        hospital_api,
        "extract_patient",
        failing_llm,
    )

    kiosk = kiosk_login(client)

    intake = start_new_intake(client, kiosk)

    response = client.post(
        intake_url(intake, "/message"),
        headers=intake_headers(kiosk, intake),
        json={
            "version": 0,
            "message": "I have knee pain.",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["manual_entry_available"]

    assert data["suggested"] == {}

    confirmed = client.post(
        intake_url(intake, "/confirm"),
        headers=intake_headers(kiosk, intake),
        json=confirmation_payload(
            version=data["version"]
        ),
    )

    assert confirmed.status_code == 200


# ==========================================================
# TEST 13 - ADMINISTRATIVE KIOSK RESET
# ==========================================================

def test_kiosk_reset(client):
    kiosk = kiosk_login(client)

    intake = start_new_intake(client, kiosk)

    reception = staff_login(
        client,
        "demo_receptionist",
    )

    reset = client.post(
        "/api/v1/staff/kiosks/KIOSK-01/reset",
        headers=auth_headers(reception),
    )

    assert reset.status_code == 200

    assert reset.json()["reset"] is True

    assert client.get(
        intake_url(intake),
        headers=intake_headers(kiosk, intake),
    ).status_code == 404

    next_intake = start_new_intake(client, kiosk)

    assert (
        next_intake["session_code"]
        != intake["session_code"]
    )


# ==========================================================
# TEST 14 - DOCTOR RESOURCE-LEVEL AUTHORIZATION
# ==========================================================

def test_doctor_assigned_visit_access(client):
    assigned = staff_login(client, "doctor01")

    unassigned = staff_login(client, "doctor03")

    url = "/api/v1/staff/visits/DEMO-VISIT-001"

    assert client.get(
        url,
        headers=auth_headers(assigned),
    ).status_code == 200

    assert client.get(
        url,
        headers=auth_headers(unassigned),
    ).status_code == 404


# ==========================================================
# TEST 15 - NOTIFICATION OWNERSHIP
# ==========================================================

def test_staff_notification_ownership(client):
    kiosk = kiosk_login(client)

    intake = start_new_intake(client, kiosk)

    response = client.post(
        intake_url(intake, "/staff-help"),
        headers=intake_headers(kiosk, intake),
    )

    assert response.status_code == 200

    assert response.json()["status"] == "urgent_handoff"

    assistant = staff_login(client)

    notifications = client.get(
        "/api/v1/staff/notifications",
        headers=auth_headers(assistant),
    )

    assert notifications.status_code == 200

    record = next(
        item
        for item in notifications.json()["notifications"]
        if item["type"] == "urgent_handoff"
    )

    url = (
        "/api/v1/staff/notifications/"
        + str(record["id"])
        + "/ack"
    )

    doctor = staff_login(client, "doctor01")

    assert client.post(
        url,
        headers=auth_headers(doctor),
    ).status_code == 404

    acknowledged = client.post(
        url,
        headers=auth_headers(assistant),
    )

    assert acknowledged.status_code == 200

    assert acknowledged.json()["acknowledged"] is True


# Contextual negative answers must progress through the real HTTP workflow.
def test_contextual_intake_negative_answers(client, monkeypatch):
    calls = []

    def extract(statement):
        calls.append(statement)
        return PatientExtraction(
            name=None, age=None,
            complaint='knee pain' if len(calls) == 1 else None,
            symptom_duration='5 days' if len(calls) == 1 else None,
            medical_history=None, medications=None, allergies=None,
        )

    monkeypatch.setattr(hospital_api, 'extract_patient', extract)
    kiosk = kiosk_login(client)
    intake = start_new_intake(client, kiosk)
    version = 0
    for message, expected_question in [
        ('I have knee pain for 5 days.', 'medical conditions'),
        ('No', 'medicines'),
        ('None', 'allergies'),
        ('Not sure', 'confirm'),
    ]:
        response = client.post(intake_url(intake, '/message'),
            headers=intake_headers(kiosk, intake),
            json={'version': version, 'message': message})
        assert response.status_code == 200, response.text
        data = response.json()
        version += 1
        assert data['version'] == version
        assert expected_question in data['next_question'].lower()
    assert data['suggested']['complaint'] == 'knee pain'
    assert data['suggested']['symptom_duration'] == '5 days'
    assert data['suggested']['medical_history'] == []
    assert data['suggested']['medications'] == []
    assert data['suggested']['allergies'] is None
    assert data['explicitly_unknown_fields'] == ['allergies']
    payload = {
        'version': version, 'confirmed': True,
        'complaint': 'knee pain', 'symptom_duration': '5 days',
        'medical_history': {'status': 'none_reported', 'items': []},
        'medications': {'status': 'none_reported', 'items': []},
        'allergies': {'status': 'unknown', 'items': []},
    }
    response = client.post(intake_url(intake, '/confirm'),
        headers=intake_headers(kiosk, intake), json=payload)
    assert response.status_code == 200, response.text
    assistant = staff_login(client)
    detail = client.get('/api/v1/staff/visits/' + intake['visit_code'],
        headers=auth_headers(assistant))
    assert detail.status_code == 200, detail.text
    for field in ('medical_history', 'medications', 'allergies'):
        assert detail.json()[field] == payload[field]
