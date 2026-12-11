import argparse
import json

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.base import Base
from app.database.connection import SessionLocal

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

from app.models import (
    Role,
    User,
    Department,
    Doctor,
    Patient,
    Kiosk,
    PatientVisit,
    MedicalHistory,
    PatientAllergy,
    PatientMedication,
    DoctorSchedule,
    AppointmentSlot,
    IntakeSession,
    ClinicalReview,
    ApprovalRequest,
    Appointment,
    PriorityQueue,
    Notification,
    AuditLog,
)


# ==========================================================
# SEED CONFIGURATION
# ==========================================================

SEED_EVENT_KEY = "mediagent-hospital-demo-v1"

ALLOWED_DATABASES = {
    "mediagent_hospital",
    "mediagent_hospital_test",
}

DEPARTMENTS = [
    ("CARD", "Cardiology"),
    ("NEUR", "Neurology"),
    ("ORTH", "Orthopaedics"),
    ("DERM", "Dermatology"),
    ("GAST", "Gastroenterology"),
    ("GENM", "General Medicine"),
]


# ==========================================================
# DATABASE SAFETY VALIDATION
# ==========================================================

def validate_seed_environment() -> None:

    if settings.db_name not in ALLOWED_DATABASES:
        raise RuntimeError(
            "Synthetic seeding is not permitted "
            "for this database."
        )

    if not settings.poc_mode:
        raise RuntimeError(
            "POC mode must be enabled."
        )

    if not settings.synthetic_data_only:
        raise RuntimeError(
            "Synthetic data restrictions must be enabled."
        )


# ==========================================================
# COMMON DATABASE HELPERS
# ==========================================================

def add_record(db: Session, record):

    db.add(record)
    db.flush()

    return record


def get_database_counts(db: Session) -> dict[str, int]:

    counts = {}

    for table in Base.metadata.sorted_tables:

        count = db.scalar(
            select(func.count()).select_from(table)
        )

        counts[table.name] = int(count or 0)

    return counts


# ==========================================================
# WORKING DAY GENERATOR
# ==========================================================

def get_working_days(
    start_date: date,
    number_of_days: int = 5,
) -> list[date]:

    days = []
    current = start_date

    while len(days) < number_of_days:

        # Monday to Friday only.

        if current.weekday() < 5:
            days.append(current)

        current += timedelta(days=1)

    return days


# ==========================================================
# 1. SEED USER ROLES
# ==========================================================

def seed_roles(db: Session) -> dict[str, Role]:

    roles = {}

    for role_code in UserRole:

        role = add_record(
            db,
            Role(
                code=role_code.value,
                name=role_code.value.replace(
                    "_", " "
                ).title(),
            ),
        )

        roles[role_code.value] = role

    return roles


# ==========================================================
# STAFF ACCOUNT CREATION HELPER
# ==========================================================

def create_demo_user(
    db: Session,
    role: Role,
    username: str,
    full_name: str,
) -> User:

    # Accounts remain disabled until authentication
    # and password management are implemented.

    return add_record(
        db,
        User(
            role_id=role.id,
            username=username,
            full_name=full_name,
            password_hash=None,
            is_active=False,
        ),
    )


# ==========================================================
# 2. SEED HOSPITAL DEPARTMENTS
# ==========================================================

def seed_departments(
    db: Session,
) -> list[Department]:

    departments = []

    for code, name in DEPARTMENTS:

        department = add_record(
            db,
            Department(
                code=code,
                name=name,
                description=(
                    f"Synthetic {name} department "
                    "for hospital demonstration."
                ),
                is_active=True,
            ),
        )

        departments.append(department)

    return departments


# ==========================================================
# 3. SEED SPECIALIST DOCTORS
# ==========================================================

def seed_doctors(
    db: Session,
    roles: dict[str, Role],
    departments: list[Department],
) -> list[Doctor]:

    doctors = []

    doctor_number = 1

    for department in departments:

        # Two fictional doctors per department.

        for _ in range(2):

            full_name = f"Dr. Demo {doctor_number:02d}"

            user = create_demo_user(
                db=db,
                role=roles[UserRole.DOCTOR.value],
                username=f"doctor{doctor_number:02d}",
                full_name=full_name,
            )

            doctor = add_record(
                db,
                Doctor(
                    department_id=department.id,
                    user_id=user.id,
                    doctor_code=f"DOC-{doctor_number:03d}",
                    full_name=full_name,
                    specialization=department.name,
                    room_number=f"OPD-{doctor_number:02d}",
                    is_available=True,
                ),
            )

            doctors.append(doctor)

            doctor_number += 1

    return doctors


# ==========================================================
# 4. SEED CLINICAL ASSISTANTS
# ==========================================================

def seed_clinical_assistants(
    db: Session,
    roles: dict[str, Role],
) -> list[User]:

    assistants = []

    for number in range(1, 7):

        assistant = create_demo_user(
            db=db,
            role=roles[
                UserRole.CLINICAL_ASSISTANT.value
            ],
            username=f"assistant{number:02d}",
            full_name=(
                f"Demo Clinical Assistant {number:02d}"
            ),
        )

        assistants.append(assistant)

    return assistants


# ==========================================================
# 5. SEED SYNTHETIC PATIENTS
# ==========================================================

def seed_patients(
    db: Session,
) -> list[Patient]:

    patients = []

    for number in range(1, 101):

        birth_date = date(
            1945 + (number * 7) % 55,
            (number % 12) + 1,
            (number % 28) + 1,
        )

        patient = add_record(
            db,
            Patient(
                patient_code=f"PAT-{number:05d}",
                full_name=f"Demo Patient {number:03d}",
                date_of_birth=birth_date,
                preferred_language=(
                    "ta" if number % 3 == 0 else "en"
                ),
                is_synthetic=True,
            ),
        )

        patients.append(patient)

    return patients


# ==========================================================
# 6. SEED PATIENT KIOSKS
# ==========================================================

def seed_kiosks(
    db: Session,
) -> list[Kiosk]:

    kiosks = []

    for number in range(1, 4):

        kiosk = add_record(
            db,
            Kiosk(
                kiosk_code=f"KIOSK-{number:02d}",
                name=f"Patient Intake Kiosk {number}",
                location="Main reception",
                status=KioskStatus.ACTIVE.value,
            ),
        )

        kiosks.append(kiosk)

    return kiosks


# ==========================================================
# 7. SEED HISTORICAL PATIENT VISITS
# ==========================================================

def seed_historical_visits(
    db: Session,
    patients: list[Patient],
    departments: list[Department],
    demo_date: date,
    timezone: ZoneInfo,
) -> None:

    complaints = [
        "Previous general consultation",
        "Previous follow-up visit",
        "Previous outpatient consultation",
        "Previous health review",
    ]

    for number, patient in enumerate(
        patients,
        start=1,
    ):

        visit_date = demo_date - timedelta(
            days=15 + (number * 3)
        )

        visit_time = datetime.combine(
            visit_date,
            time(10, 0),
            tzinfo=timezone,
        )

        has_history = number % 4 == 0

        has_allergy = number % 10 == 0

        department = departments[
            (number - 1) % len(departments)
        ]

        complaint = complaints[
            (number - 1) % len(complaints)
        ]

        visit = add_record(
            db,
            PatientVisit(
                visit_code=f"HIST-{number:05d}",
                patient_id=patient.id,
                requested_department_id=department.id,
                complaint=complaint,
                symptom_duration=None,
                status=VisitStatus.COMPLETED.value,

                medical_history_status=(
                    MedicalInformationStatus.PRESENT.value
                    if has_history
                    else
                    MedicalInformationStatus.NOT_REPORTED.value
                ),

                medication_status=(
                    MedicalInformationStatus.PRESENT.value
                    if has_history
                    else
                    MedicalInformationStatus.NOT_REPORTED.value
                ),

                allergy_status=(
                    MedicalInformationStatus.PRESENT.value
                    if has_allergy
                    else
                    MedicalInformationStatus.UNKNOWN.value
                ),

                created_at=visit_time,
            ),
        )

        # --------------------------------------------------
        # Historical medical conditions
        # --------------------------------------------------

        if has_history:

            db.add(
                MedicalHistory(
                    visit_id=visit.id,
                    condition_name="Diabetes",
                    notes=(
                        "Fictional patient-reported history."
                    ),
                    created_at=visit_time,
                )
            )

            # ----------------------------------------------
            # Historical medication records
            # ----------------------------------------------

            db.add(
                PatientMedication(
                    visit_id=visit.id,
                    medication_name="Metformin",
                    reported_dosage=None,
                    reported_frequency=None,
                    created_at=visit_time,
                )
            )

        # --------------------------------------------------
        # Historical allergy records
        # --------------------------------------------------

        if has_allergy:

            db.add(
                PatientAllergy(
                    visit_id=visit.id,
                    allergen="Penicillin",
                    reported_reaction=None,
                    created_at=visit_time,
                )
            )

    db.flush()


# ==========================================================
# 8. SEED DOCTOR SCHEDULES AND APPOINTMENT SLOTS
# ==========================================================

def seed_schedules_and_slots(
    db: Session,
    doctors: list[Doctor],
    working_days: list[date],
    timezone: ZoneInfo,
) -> dict[int, AppointmentSlot]:

    first_slots = {}

    for doctor in doctors:

        for working_day in working_days:

            # Fictional OPD schedule:
            # 09:00 AM to 12:00 PM.

            starts_at = datetime.combine(
                working_day,
                time(9, 0),
                tzinfo=timezone,
            )

            ends_at = datetime.combine(
                working_day,
                time(12, 0),
                tzinfo=timezone,
            )

            schedule = add_record(
                db,
                DoctorSchedule(
                    doctor_id=doctor.id,
                    starts_at=starts_at,
                    ends_at=ends_at,
                    is_active=True,
                ),
            )

            slots = []

            slot_start = starts_at

            while slot_start < ends_at:

                slot_end = slot_start + timedelta(
                    minutes=15
                )

                slot = AppointmentSlot(
                    schedule_id=schedule.id,
                    doctor_id=doctor.id,
                    starts_at=slot_start,
                    ends_at=slot_end,
                    is_blocked=False,
                )

                slots.append(slot)

                slot_start = slot_end

            db.add_all(slots)
            db.flush()

            # Save the first consultation slot for
            # each doctor on the first working day.

            if working_day == working_days[0]:

                first_slots[doctor.id] = slots[0]

    return first_slots


# ==========================================================
# 9. SEED CURRENT DEMONSTRATION WORKFLOWS
# ==========================================================

def seed_demo_visits(
    db: Session,
    patients: list[Patient],
    departments: list[Department],
    doctors: list[Doctor],
    assistants: list[User],
    kiosks: list[Kiosk],
    receptionist: User,
    first_slots: dict[int, AppointmentSlot],
    demo_date: date,
    timezone: ZoneInfo,
) -> None:

    demo_time = datetime.combine(
        demo_date,
        time(8, 45),
        tzinfo=timezone,
    )

    check_in_time = demo_time + timedelta(
        minutes=10
    )

    # Scripted fictional workflow scenarios.
    #
    # Clinical priority values below are simulation data.
    # They are not inferred from patient symptoms.

    cases = [
        "Routine follow-up consultation requested",
        "Specialist follow-up consultation requested",
        "Knee discomfort",
        "Non-urgent skin consultation requested",
        "Digestive health consultation requested",
        "Synthetic urgent handoff scenario",
    ]

    for index, complaint in enumerate(cases):

        number = index + 1

        patient = patients[index]

        department = departments[index]

        doctor = doctors[index * 2]

        assistant = assistants[index]

        kiosk = kiosks[
            index % len(kiosks)
        ]

        is_urgent_demo = index == 5

        is_pending_demo = index == 4

        is_checked_in_demo = index < 2

        # --------------------------------------------------
        # Determine scripted visit status
        # --------------------------------------------------

        if is_urgent_demo:

            visit_status = (
                VisitStatus.URGENT_HANDOFF.value
            )

        elif is_pending_demo:

            visit_status = (
                VisitStatus.AWAITING_APPROVAL.value
            )

        else:

            visit_status = VisitStatus.BOOKED.value

        # --------------------------------------------------
        # Create patient visit
        # --------------------------------------------------

        visit = add_record(
            db,
            PatientVisit(
                visit_code=(
                    f"DEMO-VISIT-{number:03d}"
                ),
                patient_id=patient.id,
                requested_department_id=department.id,
                complaint=complaint,
                symptom_duration=None,
                status=visit_status,

                medical_history_status=(
                    MedicalInformationStatus.NOT_REPORTED.value
                ),

                medication_status=(
                    MedicalInformationStatus.NOT_REPORTED.value
                ),

                allergy_status=(
                    MedicalInformationStatus.UNKNOWN.value
                ),

                created_at=demo_time,
            ),
        )

        # --------------------------------------------------
        # Simulated patient intake confirmation
        # --------------------------------------------------

        add_record(
            db,
            IntakeSession(
                visit_id=visit.id,
                kiosk_id=kiosk.id,

                session_code=(
                    f"DEMO-SESSION-{number:03d}"
                ),

                language=patient.preferred_language,

                status=IntakeStatus.CONFIRMED.value,

                draft_data={
                    "synthetic": True,
                    "complaint": complaint,
                    "allergy_status": "unknown",
                },

                confirmed_at=demo_time,
                created_at=demo_time,
            ),
        )

        # --------------------------------------------------
        # Simulated clinical assistant review
        # --------------------------------------------------

        if is_urgent_demo:

            priority = ClinicalPriority.URGENT.value

            disposition = (
                ClinicalDisposition.URGENT_HANDOFF.value
            )

        else:

            priority = (
                ClinicalPriority.EXPEDITED.value
                if index == 1
                else ClinicalPriority.ROUTINE.value
            )

            disposition = (
                ClinicalDisposition.APPOINTMENT.value
            )

        review = add_record(
            db,
            ClinicalReview(
                visit_id=visit.id,
                reviewer_user_id=assistant.id,
                priority=priority,
                disposition=disposition,

                review_notes=(
                    "Simulated human review for "
                    "synthetic demonstration data."
                ),

                reviewed_at=demo_time,
                created_at=demo_time,
            ),
        )

        # --------------------------------------------------
        # Urgent handoff workflow
        # --------------------------------------------------

        # Urgent scenarios bypass routine appointment
        # approval and create a separate staff alert.

        if is_urgent_demo:

            db.add(
                Notification(
                    visit_id=visit.id,
                    recipient_user_id=assistant.id,

                    notification_type=(
                        NotificationType.URGENT_HANDOFF.value
                    ),

                    message=(
                        "Synthetic urgent handoff scenario. "
                        "Staff acknowledgement required."
                    ),

                    created_at=demo_time,
                )
            )

            continue

        # --------------------------------------------------
        # Select doctor appointment slot
        # --------------------------------------------------

        slot = first_slots[doctor.id]

        # --------------------------------------------------
        # Doctor approval request
        # --------------------------------------------------

        approval = add_record(
            db,
            ApprovalRequest(
                visit_id=visit.id,
                review_id=review.id,
                review_disposition="appointment",
                slot_id=slot.id,
                doctor_id=doctor.id,
                requested_by_id=assistant.id,

                decision=(
                    ApprovalStatus.PENDING.value
                    if is_pending_demo
                    else ApprovalStatus.APPROVED.value
                ),

                decided_by_id=(
                    None
                    if is_pending_demo
                    else doctor.user_id
                ),

                decided_at=(
                    None
                    if is_pending_demo
                    else demo_time
                ),

                decision_notes=(
                    None
                    if is_pending_demo
                    else "Simulated doctor approval."
                ),

                created_at=demo_time,
            ),
        )

        # --------------------------------------------------
        # Pending doctor approval notification
        # --------------------------------------------------

        if is_pending_demo:

            db.add(
                Notification(
                    visit_id=visit.id,
                    recipient_user_id=doctor.user_id,

                    notification_type=(
                        NotificationType.APPROVAL_REQUEST.value
                    ),

                    message=(
                        "Synthetic appointment "
                        "approval pending."
                    ),

                    created_at=demo_time,
                )
            )

            continue

        # --------------------------------------------------
        # Create approved appointment
        # --------------------------------------------------

        appointment = add_record(
            db,
            Appointment(
                appointment_code=(
                    f"APT-{number:05d}"
                ),

                visit_id=visit.id,
                slot_id=slot.id,
                approval_id=approval.id,
                approval_decision="approved",

                status=(
                    AppointmentStatus.CHECKED_IN.value
                    if is_checked_in_demo
                    else AppointmentStatus.BOOKED.value
                ),

                created_at=demo_time,
            ),
        )

        # --------------------------------------------------
        # Create patient queue record
        # --------------------------------------------------

        if is_checked_in_demo:

            db.add(
                PriorityQueue(
                    appointment_id=appointment.id,
                    queue_token=f"QUEUE-{number:04d}",
                    status=QueueStatus.WAITING.value,
                    checked_in_at=check_in_time,
                    created_at=check_in_time,
                )
            )

        # --------------------------------------------------
        # Appointment confirmation notification
        # --------------------------------------------------

        db.add(
            Notification(
                visit_id=visit.id,
                recipient_user_id=receptionist.id,

                notification_type=(
                    NotificationType.APPOINTMENT_CONFIRMED.value
                ),

                message=(
                    "Synthetic appointment confirmed."
                ),

                created_at=demo_time,
            )
        )

    db.flush()


# ==========================================================
# 10. MAIN SYNTHETIC DATA SEEDER
# ==========================================================

def seed_demo(
    start_date: date | None = None,
) -> dict[str, int]:

    validate_seed_environment()

    timezone = ZoneInfo(
        settings.hospital_timezone
    )

    if start_date is None:

        start_date = datetime.now(
            timezone
        ).date()

    working_days = get_working_days(
        start_date=start_date,
        number_of_days=5,
    )

    demo_date = working_days[0]

    print(
        "Starting synthetic hospital data generation..."
    )

    print(
        f"Database: {settings.db_name}"
    )

    print(
        f"Simulation date: {demo_date.isoformat()}"
    )

    # All seed operations use one transaction.
    # Any exception rolls back the entire seed operation.

    with SessionLocal.begin() as db:

        # Verify the actual connected database.

        actual_database = db.scalar(
            text("SELECT current_database()")
        )

        if (
            actual_database not in ALLOWED_DATABASES
            or actual_database != settings.db_name
        ):

            raise RuntimeError(
                "Connected database does not match "
                "the permitted seed configuration."
            )

        # --------------------------------------------------
        # Prevent concurrent seed execution
        # --------------------------------------------------

        db.execute(
            text(
                "SELECT pg_advisory_xact_lock(762026)"
            )
        )

        # --------------------------------------------------
        # Prevent duplicate synthetic datasets
        # --------------------------------------------------

        existing_seed = db.scalar(
            select(AuditLog.id).where(
                AuditLog.event_key == SEED_EVENT_KEY
            )
        )

        if existing_seed is not None:

            print(
                "Demo data already exists. "
                "No duplicate records created."
            )

            return get_database_counts(db)

        # --------------------------------------------------
        # Protect existing business records
        # --------------------------------------------------

        existing_counts = get_database_counts(db)

        if any(existing_counts.values()):

            raise RuntimeError(
                "Database contains existing business "
                "records without the expected seed marker. "
                "Automatic seeding has been stopped."
            )

        # --------------------------------------------------
        # Generate user roles
        # --------------------------------------------------

        print("Seeding user roles...")

        roles = seed_roles(db)

        # --------------------------------------------------
        # Generate departments
        # --------------------------------------------------

        print("Seeding hospital departments...")

        departments = seed_departments(db)

        # --------------------------------------------------
        # Generate doctors
        # --------------------------------------------------

        print("Seeding specialist doctors...")

        doctors = seed_doctors(
            db=db,
            roles=roles,
            departments=departments,
        )

        # --------------------------------------------------
        # Generate clinical assistants
        # --------------------------------------------------

        print("Seeding clinical assistants...")

        assistants = seed_clinical_assistants(
            db=db,
            roles=roles,
        )

        # --------------------------------------------------
        # Generate administrator account
        # --------------------------------------------------

        print("Seeding administrator account...")

        admin = create_demo_user(
            db=db,
            role=roles[UserRole.ADMIN.value],
            username="demo_admin",
            full_name="Demo Administrator",
        )

        # --------------------------------------------------
        # Generate receptionist account
        # --------------------------------------------------

        print("Seeding receptionist account...")

        receptionist = create_demo_user(
            db=db,
            role=roles[
                UserRole.RECEPTIONIST.value
            ],
            username="demo_receptionist",
            full_name="Demo Receptionist",
        )

        # --------------------------------------------------
        # Generate synthetic patients
        # --------------------------------------------------

        print("Seeding 100 synthetic patients...")

        patients = seed_patients(db)

        # --------------------------------------------------
        # Generate kiosks
        # --------------------------------------------------

        print("Seeding patient intake kiosks...")

        kiosks = seed_kiosks(db)

        # --------------------------------------------------
        # Generate historical patient records
        # --------------------------------------------------

        print(
            "Seeding historical patient visits, "
            "medical history, medications and allergies..."
        )

        seed_historical_visits(
            db=db,
            patients=patients,
            departments=departments,
            demo_date=demo_date,
            timezone=timezone,
        )

        # --------------------------------------------------
        # Generate doctor schedules and appointment slots
        # --------------------------------------------------

        print(
            "Seeding doctor schedules "
            "and 720 appointment slots..."
        )

        first_slots = seed_schedules_and_slots(
            db=db,
            doctors=doctors,
            working_days=working_days,
            timezone=timezone,
        )

        # --------------------------------------------------
        # Generate demonstration workflows
        # --------------------------------------------------

        print(
            "Seeding clinical reviews, approval requests, "
            "appointments, queues and notifications..."
        )

        seed_demo_visits(
            db=db,
            patients=patients,
            departments=departments,
            doctors=doctors,
            assistants=assistants,
            kiosks=kiosks,
            receptionist=receptionist,
            first_slots=first_slots,
            demo_date=demo_date,
            timezone=timezone,
        )

        # --------------------------------------------------
        # Record seed completion audit event
        # --------------------------------------------------

        print("Creating seed audit record...")

        db.add(
            AuditLog(
                event_key=SEED_EVENT_KEY,
                actor_user_id=None,
                event_type="SYNTHETIC_DEMO_SEEDED",
                entity_type="database",
                entity_id=None,

                event_data={
                    "synthetic": True,

                    "demo_date": (
                        demo_date.isoformat()
                    ),

                    "working_days": [
                        day.isoformat()
                        for day in working_days
                    ],

                    "slot_duration_minutes": 15,

                    "staff_accounts_enabled": False,

                    "demo_admin_id": admin.id,
                },
            )
        )

        db.flush()

        counts = get_database_counts(db)

    print(
        "Database transaction committed successfully."
    )

    return counts


# ==========================================================
# 11. COMMAND LINE ENTRY POINT
# ==========================================================

def main() -> None:

    parser = argparse.ArgumentParser(
        description=(
            "Generate fictional hospital records "
            "for the MediAgent Hospital AI POC."
        )
    )

    parser.add_argument(
        "--start-date",
        type=date.fromisoformat,
        default=None,
        help=(
            "Simulation start date in YYYY-MM-DD format."
        ),
    )

    args = parser.parse_args()

    counts = seed_demo(
        start_date=args.start_date
    )

    print("\n" + "=" * 65)

    print(
        "MEDIAGENT HOSPITAL AI - SYNTHETIC DATA REPORT"
    )

    print("=" * 65)

    print(
        json.dumps(
            counts,
            indent=2,
            sort_keys=True,
        )
    )

    print("=" * 65)

    print(
        "Synthetic hospital data seeding completed."
    )


# ==========================================================
# MODULE EXECUTION
# ==========================================================

if __name__ == "__main__":
    main()