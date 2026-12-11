import httpx
import json

from datetime import datetime, timezone
from getpass import getpass

BASE_URL = "http://127.0.0.1:8001"

CASE_ID = 37
CONSULTATION_ID = 37
VISIT_CODE = "VIS-e3153b8cc1a34125"

CASE_PATH = f"/api/v1/scheduling/cases/{CASE_ID}"


def heading(message):
    print("\n" + "=" * 65)
    print(message)
    print("=" * 65)


def display(response):
    print("HTTP Status:", response.status_code)

    try:
        data = response.json()
        print(json.dumps(data, indent=2))
    except ValueError:
        print(response.text)
        response.raise_for_status()
        raise RuntimeError("Expected a JSON response.")

    response.raise_for_status()

    return data


def main():

    with httpx.Client(
        base_url=BASE_URL,
        timeout=30,
    ) as client:

        heading("STEP 1: BACKEND READINESS")

        ready = client.get("/ready")
        ready.raise_for_status()

        if ready.json().get("poc_mode") is not True:
            raise RuntimeError(
                "Synthetic POC mode is required."
            )

        print("PASS: Backend ready")

        heading("STEP 2: CLINICAL ASSISTANT LOGIN")

        password = getpass(
            "Enter assistant01 password: "
        )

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
                raise RuntimeError(
                    "Unexpected account role."
                )

            print("PASS: Authentication successful")

            heading("STEP 3: VERIFY SCHEDULING CASE")

            case = display(
                client.get(
                    CASE_PATH,
                    headers=headers,
                )
            )

            if case.get("case_id") != CASE_ID:
                raise RuntimeError(
                    "Scheduling case identity mismatch."
                )

            summary = case.get("clinical_summary") or {}

            if summary.get("visit_code") != VISIT_CODE:
                raise RuntimeError(
                    "Patient visit identity mismatch."
                )

            consultation = case.get("consultation") or {}

            if consultation.get("id") != CONSULTATION_ID:
                raise RuntimeError(
                    "Consultation identity mismatch."
                )

            if consultation.get("decision") != "pending":
                raise RuntimeError(
                    "Consultation is no longer pending."
                )

            if case.get("state") != "awaiting_doctor_acceptance":
                raise RuntimeError(
                    "Case is not awaiting doctor acceptance."
                )

            deadline_value = consultation.get("deadline")

            if not deadline_value:
                raise RuntimeError(
                    "Consultation deadline unavailable."
                )

            deadline = datetime.fromisoformat(
                deadline_value.replace("Z", "+00:00")
            )

            if deadline.tzinfo is None:
                raise RuntimeError(
                    "Consultation deadline has no timezone."
                )

            now = datetime.now(timezone.utc)

            print("\nConsultation deadline:", deadline)
            print("Current UTC time:", now)

            if deadline > now:
                raise RuntimeError(
                    "Consultation has not expired."
                )

            print("PASS: Consultation deadline expired")

            heading("STEP 4: PROCESS EXPIRED CONSULTATION")

            confirmation = input(
                "Type EXPIRE to process consultation 37: "
            ).strip()

            if confirmation != "EXPIRE":
                print("Operation cancelled.")
                return

            response = client.post(
                f"{CASE_PATH}/consultations/"
                f"{CONSULTATION_ID}/expire",
                headers=headers,
            )

            display(response)

            print("PASS: Expiration request processed")

            heading("STEP 5: VERIFY UPDATED CASE")

            updated = display(
                client.get(
                    CASE_PATH,
                    headers=headers,
                )
            )

            print(
                "\nCurrent case state:",
                updated.get("state"),
            )

            print(
                "Current consultation:",
                json.dumps(
                    updated.get("consultation"),
                    indent=2,
                ),
            )

            heading("STEP 6: CHECK ELIGIBLE SPECIALISTS")

            specialists = display(
                client.get(
                    f"{CASE_PATH}/doctors",
                    headers=headers,
                )
            )

            heading("FINAL CONSULTATION RECOVERY REPORT")

            print("Scheduling case:", CASE_ID)
            print("Patient visit:", VISIT_CODE)
            print("Original consultation:", CONSULTATION_ID)
            print("Updated case state:", updated.get("state"))
            print(
                "Returned specialists:",
                len(specialists.get("doctors") or []),
            )

            print("\nCONSULTATION EXPIRATION PROCESSED")

            print(
                "Verify the returned case state before "
                "creating another consultation."
            )

        finally:

            logout = client.post(
                "/api/v1/auth/logout",
                headers=headers,
            )

            print(
                "\nDiagnostic logout:",
                logout.status_code,
            )


if __name__ == "__main__":
    main()

