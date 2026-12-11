"""Read-only compatibility check for Phases 5, 6 and 7."""

import json

from sqlalchemy import inspect, text

from sqlalchemy.orm import Session

from app.core.config import settings

from app.database.connection import engine

from app.models import (
    Appointment,
    AppointmentSlot,
    ApprovalRequest,
    ClinicalReview,
    Department,
    Doctor,
    IntakeSession,
    PatientVisit,
    PriorityQueue,
    User,
)

from app.services.scheduling_service import (
    review_options,
)


REQUIRED = {
    Appointment: (
        "id appointment_code visit_id slot_id "
        "approval_id approval_decision status created_at"
    ),

    AppointmentSlot: (
        "id doctor_id starts_at ends_at is_blocked"
    ),

    ApprovalRequest: (
        "id visit_id review_id review_disposition "
        "slot_id doctor_id requested_by_id decision "
        "decided_by_id decided_at decision_notes"
    ),

    ClinicalReview: (
        "id visit_id reviewer_user_id "
        "priority disposition review_notes"
    ),

    Department: "id",

    Doctor: "id department_id user_id",

    IntakeSession: "id visit_id status draft_data",

    PatientVisit: (
        "id patient_id visit_code status complaint "
        "symptom_duration medical_history_status "
        "medication_status allergy_status created_at"
    ),

    PriorityQueue: (
        "id appointment_id queue_token status"
    ),

    User: "id is_active password_hash",
}


def main():

    if (
        not settings.poc_mode
        or not settings.synthetic_data_only
    ):

        raise RuntimeError(
            "Synthetic POC mode is required."
        )

    if settings.db_name not in {
        "mediagent_hospital",
        "mediagent_hospital_test",
    }:

        raise RuntimeError(
            "Unexpected database name."
        )

    with engine.connect() as connection:

        connection.execute(
            text("SET TRANSACTION READ ONLY")
        )

        actual_database = connection.scalar(
            text("SELECT current_database()")
        )

        assert actual_database == settings.db_name

        print(
            "Connected database:",
            actual_database,
        )

        inspector = inspect(connection)

        errors = []

        # Prevent silently bypassing unresolved approvals
        # from the previous single-stage implementation.

        if inspector.has_table(
            "scheduling_cases"
        ):

            pending = connection.scalar(
                text(
                    """
                    SELECT count(*)
                    FROM scheduling_cases
                    WHERE pending_approval_id IS NOT NULL
                    """
                )
            )

            if pending:

                raise RuntimeError(
                    "Legacy pending approvals exist. "
                    "Resolve them with staff before upgrading."
                )

        for model, expected in REQUIRED.items():

            table = model.__tablename__

            columns = {
                column["name"]

                for column in inspector.get_columns(
                    table
                )
            }

            mapped = set(
                model.__table__.columns.keys()
            )

            missing = (
                set(expected.split())
                - (columns & mapped)
            )

            if missing:

                errors.append(
                    f"{table}: missing {sorted(missing)}"
                )

            print(
                f"{table}: "
                f"{', '.join(sorted(columns))}"
            )

        if errors:

            raise RuntimeError(
                "\n".join(errors)
            )

        for model in (
            ClinicalReview,
            ApprovalRequest,
            Appointment,
            PriorityQueue,
        ):

            table = model.__tablename__

            print(
                "\nConstraints for",
                table,
            )

            for constraint in (
                inspector.get_check_constraints(table)
            ):

                print(
                    constraint["name"],
                    constraint["sqltext"],
                )

            print(
                "Required columns without server default:"
            )

            print([
                column["name"]

                for column in inspector.get_columns(
                    table
                )

                if not column["nullable"]

                and column.get("default") is None

                and not column.get("identity")
            ])

            print(
                "Unique constraints:",
                inspector.get_unique_constraints(table),
            )

        with Session(
            bind=connection
        ) as db:

            options = review_options(db)

            print(
                "\nAvailable human review options:"
            )

            print(
                json.dumps(
                    options,
                    indent=2,
                )
            )

            if (
                not options["appointment_priorities"]
                or not options["handoff_priorities"]
            ):

                raise RuntimeError(
                    "No compatible seeded priority values. "
                    "Inspect original enum definitions "
                    "before proceeding."
                )

        print(
            "\nRead-only column and seeded-priority "
            "preflight PASSED."
        )

        print(
            "Write compatibility must still be "
            "verified through integration testing."
        )


if __name__ == "__main__":

    main()