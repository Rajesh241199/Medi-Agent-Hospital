"""
MediAgent Hospital AI
Local frontend API contract exporter.

Synthetic-data POC only.
Does not execute HTTP operations or database mutations.
"""

import json
import re
from pathlib import Path

from app.main import app
from app.core.config import settings


ROOT = Path(__file__).resolve().parent.parent

OUTPUT = (
    ROOT
    / "frontend"
    / "public"
    / "hospital-contract.json"
)

METHODS = {"get", "post", "put", "patch", "delete"}

CLINICAL = "clinical_assistant"
DOCTOR = "doctor"
RECEPTION = "receptionist"
ADMIN = "admin"


def classify_operation(
    path: str,
    method: str,
    operation: dict,
) -> tuple[list[str], str]:
    """
    UI presentation mapping only.

    Backend RBAC remains the authorization boundary.
    Unrecognized operations are not exposed automatically.
    """

    relative = path.removeprefix("/api/v1")

    label = " ".join([
        relative,
        operation.get("operationId", ""),
        operation.get("summary", ""),
    ]).lower()

    if relative == "/clinical/options":
        return [CLINICAL], "clinical"

    if relative == "/clinical/worklist":
        return [CLINICAL], "clinical"

    if relative.startswith("/clinical/visits/"):
        return [CLINICAL], "clinical"

    if relative.startswith("/staff/notifications"):
        return [], "notifications"

    if relative == "/staff/intake-queue":
        return [CLINICAL], "clinical"

    if relative.startswith("/staff/visits/"):
        if method == "get":
            return [CLINICAL, DOCTOR], "patient_details"

        return [], "unclassified"

    if relative == "/staff/operations":
        return [ADMIN, RECEPTION], "operations"

    if relative == "/scheduling/operations":
        return [ADMIN, RECEPTION], "operations"

    if not relative.startswith("/scheduling/"):
        return [], "unclassified"

    # Prevent accidental use of the original single-stage
    # appointment approval design.

    if (
        relative.endswith("/request-approval")
        or re.search(
            r"/approvals/\{[^}]+\}/decision$",
            relative,
        )
    ):
        return [], "legacy_approval"

    if relative == "/scheduling/cases" and method == "get":
        return [CLINICAL], "scheduling"

    if "queue" in label and method == "get":
        return [RECEPTION, CLINICAL], "queue"

    if "availability" in label and method == "get":
        return [CLINICAL, DOCTOR], "calendar"

    if "consultation" in label:

        if method == "get":
            if "doctor" in label or "pending" in label:
                return [DOCTOR], "consultation"

            return [CLINICAL, DOCTOR], "consultation"

        if any(
            word in label
            for word in ("decision", "accept", "reject")
        ):
            return [DOCTOR], "consultation"

        if "request" in label:
            return [CLINICAL], "consultation"

    if "proposal" in label or "propose" in label:

        if (
            "patient" in label
            or "confirm-patient" in label
        ):
            return [RECEPTION, CLINICAL], "patient_confirmation"

        if method == "get":
            return [CLINICAL, DOCTOR], "proposal"

        if any(
            word in label
            for word in (
                "decision",
                "doctor",
                "reject",
                "approve",
                "preference",
                "accept",
            )
        ):
            return [DOCTOR], "proposal"

        if any(
            word in label
            for word in (
                "generate",
                "propose",
                "next",
                "request",
            )
        ):
            return [CLINICAL, DOCTOR], "proposal"

    if "patient" in label and "confirm" in label:
        return [RECEPTION, CLINICAL], "patient_confirmation"

    if "calendar" in label:

        if method == "get":
            return [DOCTOR], "calendar"

        if "block" in label:
            return [DOCTOR], "calendar"

    if "reschedul" in label or "cancel" in label:
        return [CLINICAL, RECEPTION], "appointment"

    if "doctor" in label and method == "get":
        if "pending" in label:
            return [DOCTOR], "consultation"

        return [CLINICAL], "scheduling"

    if method == "get":
        return [CLINICAL], "scheduling"

    return [], "unclassified"


def strip_examples(value):
    """
    Keep schema definitions without embedded examples,
    defaults, or external documentation.
    """

    if isinstance(value, list):
        return [strip_examples(item) for item in value]

    if isinstance(value, dict):

        excluded = {
            "example",
            "examples",
            "default",
            "externalDocs",
        }

        return {
            key: strip_examples(item)
            for key, item in value.items()
            if key not in excluded
        }

    return value


def main():

    if not settings.poc_mode:
        raise RuntimeError(
            "Frontend export requires POC mode."
        )

    if not settings.synthetic_data_only:
        raise RuntimeError(
            "Synthetic-data mode is required."
        )

    schema = app.openapi()

    operations = []

    for path, path_item in sorted(
        schema.get("paths", {}).items()
    ):

        if not path.startswith((
            "/api/v1/clinical/",
            "/api/v1/scheduling/",
            "/api/v1/staff/",
        )):
            continue

        for method, operation in path_item.items():

            if method not in METHODS:
                continue

            if not isinstance(operation, dict):
                continue

            roles, group = classify_operation(
                path,
                method,
                operation,
            )

            parameters = {
                (p.get("in"), p.get("name")): p
                for p in path_item.get("parameters", [])
            }

            for parameter in operation.get(
                "parameters",
                [],
            ):
                key = (
                    parameter.get("in"),
                    parameter.get("name"),
                )

                parameters[key] = parameter

            body = (
                operation
                .get("requestBody", {})
                .get("content", {})
                .get("application/json", {})
                .get("schema")
            )

            operations.append({
                "id": f"{method.upper()} {path}",
                "method": method.upper(),
                "path": path,
                "title": operation.get(
                    "summary",
                    operation.get("operationId", path),
                ),
                "group": group,
                "roles": roles,
                "parameters": [
                    p for p in parameters.values()
                    if p.get("in") in {"path", "query"}
                ],
                "body": body,
            })

    result = {
        "version": 1,
        "synthetic_only": True,
        "operations": operations,
        "schemas": schema.get(
            "components", {}
        ).get("schemas", {}),
    }

    OUTPUT.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    OUTPUT.write_text(
        json.dumps(
            strip_examples(result),
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print("=" * 75)
    print("MEDIAGENT FRONTEND CONTRACT")
    print("=" * 75)

    for operation in operations:

        assigned = (
            ", ".join(operation["roles"])
            or "NOT EXPOSED"
        )

        print(
            f"{operation['method']:6} "
            f"{operation['path']}"
        )

        print(
            f"       Group: {operation['group']}"
            f" | Roles: {assigned}"
        )

    print("=" * 75)
    print("Operations discovered:", len(operations))
    print("Output:", OUTPUT)

    for group in (
        "consultation",
        "proposal",
        "patient_confirmation",
        "calendar",
        "queue",
    ):

        matches = [
            operation for operation in operations
            if operation["group"] == group
            and operation["roles"]
        ]

        if not matches:
            print(
                f"REVIEW REQUIRED: no mapped "
                f"{group} operations"
            )

    print("Contract export completed.")


if __name__ == "__main__":
    main()