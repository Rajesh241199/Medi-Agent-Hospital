import httpx
import json

from datetime import datetime, timezone
from getpass import getpass

BASE_URL = "http://127.0.0.1:8001"

CASE_ID = 37
OLD_CONSULTATION_ID = 37
DOCTOR_ID = 5
VISIT_CODE = "VIS-e3153b8cc1a34125"

CASE_PATH = f"/api/v1/scheduling/cases/{CASE_ID}"

EARLIEST = "2026-12-08T09:00:00+05:30"
LATEST = "2026-12-08T12:00:00+05:30"


def heading(message):
    print("\n" + "=" * 65)
    print(message)
    print("=" * 65)


def main():

    with httpx.Client(
        base_url=BASE_URL,
        timeout=30,
    ) as client:

        heading("STEP 1: BACKEND READINESS")

        ready = client.get("/ready")
        ready.raise_for_status()

        if ready.json().get("poc_mode") is not True:
            raise RuntimeError("POC mode required.")

        print("PASS: Backend ready")

        heading("STEP 2: CLINICAL ASSISTANT LOGIN")

        password = getpass("Enter assistant01 password: ")

        try:
            login = client.post(
                "/api/v1/auth/login",
                json={
                    "username": "assistant01",
                    "password": password,
                },
            )
        finally:
            del password

        login.raise_for_status()

        headers = {
            "Authorization":
                "Bearer " + login.json()["access_token"]
        }

        try:

            identity = client.get(
                "/api/v1/auth/me",
                headers=headers,
            )

            identity.raise_for_status()

            if identity.json().get("role") != "clinical_assistant":
                raise RuntimeError("Unexpected role.")

            print("PASS: Authentication successful")

            heading("STEP 3: VERIFY EXPIRED CASE")

            response = client.get(
                CASE_PATH,
                headers=headers,
            )

            response.raise_for_status()

            case = response.json()
            summary = case.get("clinical_summary") or {}
            old = case.get("consultation") or {}

            print("Case ID:", case.get("case_id"))
            print("Case state:", case.get("state"))
            print("Old consultation:", old.get("id"))
            print("Old decision:", old.get("decision"))

            if case.get("case_id") != CASE_ID:
                raise RuntimeError("Case identity mismatch.")

            if summary.get("visit_code") != VISIT_CODE:
                raise RuntimeError("Visit identity mismatch.")

            if summary.get("patient_confirmed") is not True:
                raise RuntimeError("Patient intake not confirmed.")

            if case.get("state") != "expired":
                raise RuntimeError("Case is not expired.")

            if old.get("id") != OLD_CONSULTATION_ID:
                raise RuntimeError("Consultation mismatch.")

            if old.get("decision") != "expired":
                raise RuntimeError(
                    "Original consultation is not confirmed expired."
                )

            if (
                case.get("appointment_id") is not None
                or case.get("pending_approval_id") is not None
                or case.get("proposals")
                or summary.get("reported_handoff_message")
            ):
                raise RuntimeError(
                    "Existing appointment, approval, proposal "
                    "or urgent handoff requires separate review."
                )

            print("PASS: Expired case verified")

            heading("STEP 4: VERIFY SPECIALIST ELIGIBILITY")

            response = client.get(
                f"{CASE_PATH}/doctors",
                headers=headers,
            )

            response.raise_for_status()

            doctors = response.json().get("doctors", [])

            print(json.dumps(doctors, indent=2))

            if not any(
                doctor.get("doctor_id") == DOCTOR_ID
                for doctor in doctors
            ):
                raise RuntimeError(
                    "Dr. Demo 05 is not eligible."
                )

            print("PASS: Specialist eligible")

            heading("STEP 5: VALIDATE APPOINTMENT WINDOW")

            earliest = datetime.fromisoformat(EARLIEST)
            latest = datetime.fromisoformat(LATEST)
            now = datetime.now(timezone.utc)

            if earliest <= now or latest <= earliest:
                raise RuntimeError(
                    "Appointment window is invalid."
                )

            payload = {
                "doctor_id": DOCTOR_ID,
                "earliest_at": EARLIEST,
                "latest_at": LATEST,
            }

            print(json.dumps(payload, indent=2))

            heading("STEP 6: REQUEST NEW CONSULTATION")

            confirmation = input(
                "Type RETRY to request a fresh consultation: "
            ).strip()

            if confirmation != "RETRY":
                print("Operation cancelled.")
                return

            response = client.post(
                f"{CASE_PATH}/consultations",
                headers=headers,
                json=payload,
            )

            print("HTTP Status:", response.status_code)

            try:
                print(json.dumps(response.json(), indent=2))
            except ValueError:
                print(response.text)

            if not response.is_success:

                print("\nCONSULTATION RETRY REJECTED")
                print("Backend eligibility rules remain unchanged.")
                return

            heading("STEP 7: VERIFY NEW CONSULTATION")

            response = client.get(
                CASE_PATH,
                headers=headers,
            )

            response.raise_for_status()

            updated = response.json()
            consultation = updated.get("consultation") or {}

            heading("FINAL CONSULTATION RETRY REPORT")

            print("Case ID:", updated.get("case_id"))
            print("Case state:", updated.get("state"))
            print("Old consultation:", OLD_CONSULTATION_ID)
            print("New consultation:", consultation.get("id"))
            print("Doctor ID:", consultation.get("doctor_id"))
            print("Decision:", consultation.get("decision"))
            print("Deadline:", consultation.get("deadline"))

            if (
                consultation.get("id") is not None
                and consultation.get("id") != OLD_CONSULTATION_ID
                and consultation.get("doctor_id") == DOCTOR_ID
                and consultation.get("decision") == "pending"
                and updated.get("state") == "awaiting_doctor_acceptance"
            ):
                print("\nCONSULTATION RETRY SUCCESSFUL")
            else:
                print("\nUNEXPECTED CONSULTATION STATE")
                print("Review before taking further action.")

        finally:

            logout = client.post(
                "/api/v1/auth/logout",
                headers=headers,
            )

            print("Diagnostic logout:", logout.status_code)


if __name__ == "__main__":
    main()

