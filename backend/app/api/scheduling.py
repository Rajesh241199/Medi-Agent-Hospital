"""Protected clinical review, calendar and scheduling APIs."""

from fastapi import (
    APIRouter,
    Depends,
    Query,
)

from sqlalchemy import select

from sqlalchemy.orm import Session

from app.api.hospital import (
    ProtectedRoute,
    get_db,
    get_token,
)

from app.core.hospital_security import (
    authenticate,
    require_roles,
    audit_event,
    throttle,
)

from app.models import (
    ClinicalReview,
    PatientVisit,
    Patient,
    AppointmentSlot,
    Doctor,
    IntakeSession,
)

from app.models.negotiation import (
    ConsultationRequest as Consultation,
    DoctorCalendarEvent as Event,
)

from app.schemas.scheduling import (
    ClinicalDecision,
    CancelRequest,
    ConsultationStart,
    DoctorRescheduleRequest,
    ConsultationDecision,
    ProposalDecision,
    PatientDecision,
    CalendarBlock,
    PreferenceUpdate,
)

from app.services import scheduling_service as svc

from app.services import negotiation_service as n

from app.workflows.scheduling_graph import (
    run_event,
)


router = APIRouter(
    prefix="/api/v1",
    route_class=ProtectedRoute,
    tags=[
        "Clinical Review and Scheduling"
    ],
)


# ==========================================================
# STAFF AUTHORIZATION
# ==========================================================

def staff(
    db,
    token,
    *roles,
):

    principal = authenticate(
        db,
        token,
        expected_kind="staff",
    )

    require_roles(
        principal,
        *roles,
    )

    return principal


# ==========================================================
# PHASE 5 — CLINICAL REVIEW OPTIONS
# ==========================================================

@router.get("/clinical/options")
def review_options(
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        staff(
            db,
            token,
            "clinical_assistant",
        )

        return svc.review_options(db)


# ==========================================================
# CLINICAL REVIEW WORKLIST
# ==========================================================

@router.get("/clinical/worklist")
def review_worklist(
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        staff(
            db,
            token,
            "clinical_assistant",
        )

        result = []

        for status in (
            "urgent_handoff",
            "awaiting_review",
        ):

            visits = db.scalars(
                select(PatientVisit)
                .join(
                    Patient,
                    Patient.id == PatientVisit.patient_id,
                )
                .where(
                    Patient.is_synthetic.is_(True),

                    PatientVisit.status == status,

                    ~select(ClinicalReview.id)
                    .where(
                        ClinicalReview.visit_id
                        == PatientVisit.id
                    )
                    .exists(),
                )
                .order_by(
                    PatientVisit.created_at,
                    PatientVisit.id,
                )
                .limit(100)
            ).all()

            result.extend(
                {
                    "visit_code": visit.visit_code,
                    "intake_status": visit.status,
                    "created_at": visit.created_at,
                }
                for visit in visits
            )

        return {
            "visits": result,
            "notice": (
                "Handoff entries require immediate "
                "human attention; list order is not "
                "clinical triage."
            ),
        }


# ==========================================================
# CLINICAL PATIENT SUMMARY
# ==========================================================

@router.get(
    "/clinical/visits/{visit_code}/summary"
)
def summary(
    visit_code: str,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        principal = staff(
            db,
            token,
            "clinical_assistant",
        )

        visit, intake = svc.reviewable_visit(
            db,
            visit_code,
        )

        result = svc.clinical_summary(
            db,
            visit,
            intake,
        )

        audit_event(
            db,
            "CLINICAL_SUMMARY_ACCESSED",
            "patient_visit",
            visit.id,
            actor_user_id=principal.user_id,
        )

        return result


# ==========================================================
# LOCAL SPECIALTY ROUTING AGENT
# ==========================================================

@router.post(
    "/clinical/visits/{visit_code}/suggest-specialty"
)
def suggest_specialty(
    visit_code: str,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        principal = staff(
            db,
            token,
            "clinical_assistant",
        )

        throttle(
            f"specialty-suggestion:{principal.user_id}",
            limit=10,
        )

        visit, intake = svc.reviewable_visit(
            db,
            visit_code,
        )

        if visit.status == "urgent_handoff":

            return {
                "department_id": None,
                "source": "human_handoff",
                "notice": (
                    "Immediate staff assistance; "
                    "do not wait for an AI suggestion."
                ),
            }

        complaint = visit.complaint

        options = svc.departments(db)

    # Never hold database locks while Ollama generates.

    suggestion = svc.suggest_department(
        complaint,
        options,
    )

    with svc.transaction(db):

        principal = staff(
            db,
            token,
            "clinical_assistant",
        )

        visit, _ = svc.reviewable_visit(
            db,
            visit_code,
        )

        if (
            visit.status != "awaiting_review"
            or visit.complaint != complaint
        ):

            raise svc.conflict(
                "Visit changed during inference. "
                "Reload the worklist."
            )

        allowed_departments = {
            department["id"]
            for department in svc.departments(db)
        }

        if suggestion not in allowed_departments:

            suggestion = None

        audit_event(
            db,
            "SPECIALTY_SUGGESTION_GENERATED",
            "patient_visit",
            visit.id,
            actor_user_id=principal.user_id,
            event_data={
                "suggested_department_id": suggestion
            },
        )

        return {
            "department_id": suggestion,

            "source": (
                "local_llm"
                if suggestion
                else "manual_selection"
            ),

            "human_approval_required": True,

            "notice": (
                "Unverified department suggestion only. "
                "No diagnosis, urgency rating or "
                "booking authorization."
            ),
        }


# ==========================================================
# HUMAN CLINICAL REVIEW
# ==========================================================

@router.post(
    "/clinical/visits/{visit_code}/review",
    status_code=201,
)
def submit_review(
    visit_code: str,
    payload: ClinicalDecision,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        principal = staff(
            db,
            token,
            "clinical_assistant",
        )

        return svc.submit_review(
            db,
            principal,
            visit_code,
            payload,
        )


# ==========================================================
# DEPARTMENT PRIORITY QUEUE
# ==========================================================

@router.get(
    "/scheduling/departments/{department_id}/queue"
)
def queue(
    department_id: int,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        principal = staff(
            db,
            token,
            "clinical_assistant",
            "doctor",
        )

        return {
            "waiting": svc.department_queue(
                db,
                department_id,
                principal,
            ),

            "notice": (
                "Only due appointments; staff-authorized "
                "priority then scheduled time. "
                "Not a clinical triage tool."
            ),
        }


# ==========================================================
# OPERATIONS REPORT
# ==========================================================

@router.get(
    "/scheduling/operations"
)
def operations(
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        staff(
            db,
            token,
            "admin",
            "receptionist",
        )

        return svc.operations_report(db)


# ==========================================================
# SCHEDULING CASE WORKLIST
# ==========================================================

@router.get(
    "/scheduling/cases"
)
def cases(
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        staff(
            db,
            token,
            "clinical_assistant",
        )

        rows = db.execute(
            select(
                svc.SchedulingCase,
                PatientVisit.visit_code,
            )
            .join(
                PatientVisit,
                PatientVisit.id
                == svc.SchedulingCase.visit_id,
            )
            .join(
                Patient,
                Patient.id == PatientVisit.patient_id,
            )
            .where(
                Patient.is_synthetic.is_(True)
            )
            .order_by(
                svc.SchedulingCase.id.desc()
            )
            .limit(200)
        ).all()

        return {
            "cases": [
                {
                    **n.view(
                        db,
                        case,
                        n.current(db, case),
                    ),

                    "visit_code": code,
                }

                for case, code in rows
            ],
        }


# ==========================================================
# ELIGIBLE DOCTORS
# ==========================================================

@router.get(
    "/scheduling/cases/{case_id}/doctors"
)
def eligible_doctors(
    case_id: int,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        staff(
            db,
            token,
            "clinical_assistant",
        )

        case = svc.get_case(
            db,
            case_id,
        )

        return {
            "doctors": n.eligible(
                db,
                case,
            )
        }


# ==========================================================
# STAGE 1 — REQUEST DOCTOR ACCEPTANCE
# ==========================================================

@router.post(
    "/scheduling/cases/{case_id}/consultations",
    status_code=201,
)
def start_consultation(
    case_id: int,
    payload: ConsultationStart,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        actor = staff(
            db,
            token,
            "clinical_assistant",
        )

        case = svc.get_case(
            db,
            case_id,
        )

        consultation = n.start(
            db,
            actor,
            case,
            payload,
        )

        return n.view(
            db,
            case,
            consultation,
        )


# ==========================================================
# DOCTOR PENDING APPROVAL INBOX
# ==========================================================

@router.get(
    "/scheduling/doctor/pending"
)
def doctor_pending(
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        actor = staff(
            db,
            token,
            "doctor",
        )

        rows = db.execute(
            select(
                Consultation,
                svc.SchedulingCase,
            )
            .join(
                svc.SchedulingCase,
                svc.SchedulingCase.id
                == Consultation.case_id,
            )
            .join(
                Doctor,
                Doctor.id
                == Consultation.doctor_id,
            )
            .join(
                PatientVisit,
                PatientVisit.id
                == svc.SchedulingCase.visit_id,
            )
            .join(
                Patient,
                Patient.id
                == PatientVisit.patient_id,
            )
            .where(
                Doctor.user_id
                == actor.user_id,

                Patient.is_synthetic.is_(True),

                Consultation.state.in_([
                    "awaiting_doctor_acceptance",
                    "awaiting_slot_approval",
                ]),
            )
            .order_by(
                svc.SchedulingCase.priority_rank.desc(),
                Consultation.id,
            )
            .limit(100)
        ).all()

        return {
            "requests": [
                n.view(
                    db,
                    case,
                    consultation,
                )

                for consultation, case in rows
            ],
        }


# ==========================================================
# AUTHORIZED CASE DETAILS
# ==========================================================

@router.get(
    "/scheduling/cases/{case_id}"
)
def case_detail(
    case_id: int,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        actor = staff(
            db,
            token,
            "clinical_assistant",
            "doctor",
        )

        case = svc.get_case(
            db,
            case_id,
        )

        consultation = n.current(
            db,
            case,
        )

        if actor.role == "doctor":

            if (
                not consultation

                or db.get(
                    Doctor,
                    consultation.doctor_id,
                ).user_id != actor.user_id
            ):

                raise svc.not_found()

        result = n.view(
            db,
            case,
            consultation,
        )

        visit = db.get(
            PatientVisit,
            case.visit_id,
        )

        intake = db.scalar(
            select(IntakeSession)
            .where(
                IntakeSession.visit_id
                == visit.id
            )
            .order_by(
                IntakeSession.id.desc()
            )
            .limit(1)
        )

        if intake:

            result["clinical_summary"] = (
                svc.clinical_summary(
                    db,
                    visit,
                    intake,
                )
            )

        audit_event(
            db,
            "SCHEDULING_CASE_ACCESSED",
            "scheduling_case",
            case.id,
            actor_user_id=actor.user_id,
        )

        return result


# ==========================================================
# LANGGRAPH — DOCTOR CONSULTATION DECISION
# ==========================================================

@router.post(
    "/scheduling/cases/{case_id}/consultations/"
    "{consultation_id}/decision"
)
def consultation_decision(
    case_id: int,
    consultation_id: int,
    payload: ConsultationDecision,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        actor = staff(
            db,
            token,
            "doctor",
        )

        case = svc.get_case(
            db,
            case_id,
        )

        consultation, proposal = n.match_current(
            db,
            case,
            consultation_id,
        )

        return run_event(
            db,
            actor,
            case,
            consultation,
            proposal,
            "doctor_case",
            payload,
        )


# ==========================================================
# LANGGRAPH — DOCTOR TIME SLOT DECISION
# ==========================================================

@router.post(
    "/scheduling/cases/{case_id}/consultations/"
    "{consultation_id}/proposals/"
    "{proposal_id}/doctor-decision"
)
def slot_decision(
    case_id: int,
    consultation_id: int,
    proposal_id: int,
    payload: ProposalDecision,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        actor = staff(
            db,
            token,
            "doctor",
        )

        case = svc.get_case(
            db,
            case_id,
        )

        consultation, proposal = n.match_current(
            db,
            case,
            consultation_id,
            proposal_id,
        )

        return run_event(
            db,
            actor,
            case,
            consultation,
            proposal,
            "doctor_slot",
            payload,
        )


# ==========================================================
# LANGGRAPH — PATIENT AVAILABILITY CONFIRMATION
# ==========================================================

@router.post(
    "/scheduling/cases/{case_id}/consultations/"
    "{consultation_id}/proposals/"
    "{proposal_id}/patient-decision"
)
def patient_decision(
    case_id: int,
    consultation_id: int,
    proposal_id: int,
    payload: PatientDecision,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        actor = staff(
            db,
            token,
            "clinical_assistant",
        )

        case = svc.get_case(
            db,
            case_id,
        )

        consultation, proposal = n.match_current(
            db,
            case,
            consultation_id,
            proposal_id,
        )

        return run_event(
            db,
            actor,
            case,
            consultation,
            proposal,
            "patient",
            payload,
        )


# ==========================================================
# EXPIRE AN UNANSWERED REQUEST
# ==========================================================

@router.post(
    "/scheduling/cases/{case_id}/consultations/"
    "{consultation_id}/expire"
)
def expire(
    case_id: int,
    consultation_id: int,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        actor = staff(
            db,
            token,
            "clinical_assistant",
        )

        case = svc.get_case(
            db,
            case_id,
        )

        consultation, proposal = n.match_current(
            db,
            case,
            consultation_id,
        )

        return run_event(
            db,
            actor,
            case,
            consultation,
            proposal,
            "expire",
        )


# ==========================================================
# ABORT AN ACTIVE NEGOTIATION
# ==========================================================

@router.post(
    "/scheduling/cases/{case_id}/consultations/"
    "{consultation_id}/abort"
)
def abort(
    case_id: int,
    consultation_id: int,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        actor = staff(
            db,
            token,
            "clinical_assistant",
        )

        case = svc.get_case(
            db,
            case_id,
        )

        consultation, proposal = n.match_current(
            db,
            case,
            consultation_id,
        )

        return run_event(
            db,
            actor,
            case,
            consultation,
            proposal,
            "abort",
        )


# ==========================================================
# CANCEL AN EXISTING BOOKING
# ==========================================================

@router.post(
    "/scheduling/cases/{case_id}/cancel"
)
def cancel(
    case_id: int,
    payload: CancelRequest,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        actor = staff(
            db,
            token,
            "clinical_assistant",
            "doctor",
        )

        case = svc.get_case(
            db,
            case_id,
        )

        consultation = n.current(
            db,
            case,
        )

        if (
            consultation
            and consultation.state in n.OPEN
        ):

            raise svc.conflict(
                "Abort active negotiation before "
                "cancelling original booking."
            )

        if case.current_appointment_id:

            appointment = db.get(
                svc.Appointment,
                case.current_appointment_id,
            )

            slot = db.get(
                AppointmentSlot,
                appointment.slot_id,
            )

            n.doctor_lock(
                db,
                slot.doctor_id,
                actor
                if actor.role == "doctor"
                else None,
            )

        svc.cancel_booking(
            db,
            actor,
            case,
            payload.reason,
        )

        if consultation:

            consultation.state = "cancelled"

        db.flush()

        return n.view(
            db,
            case,
            consultation,
        )


# ==========================================================
# DOCTOR'S PERSONAL CALENDAR
# ==========================================================

@router.get(
    "/calendar/me"
)
def calendar(
    days: int = Query(
        14,
        ge=1,
        le=30,
    ),
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        actor = staff(
            db,
            token,
            "doctor",
        )

        doctor = n.my_doctor(
            db,
            actor,
        )

        now = n.utc_now()

        end = now + n.timedelta(
            days=days
        )

        rows = n.booked_rows(
            db,
            doctor,
        )

        blocks = list(
            db.scalars(
                select(Event)
                .where(
                    Event.doctor_id == doctor.id,
                    Event.active.is_(True),
                    Event.ends_at > now,
                    Event.starts_at < end,
                )
            )
        )

        pref = n.preference(
            db,
            doctor.id,
        )

        slots = db.scalars(
            select(AppointmentSlot)
            .where(
                AppointmentSlot.doctor_id
                == doctor.id,

                AppointmentSlot.ends_at
                > now,

                AppointmentSlot.starts_at
                < end,
            )
            .order_by(
                AppointmentSlot.starts_at
            )
        ).all()

        today = now.astimezone(n.LOCAL_TZ).date()
        start_of_today = now.astimezone(n.LOCAL_TZ).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        agenda = db.execute(
            select(svc.Appointment, AppointmentSlot)
            .join(AppointmentSlot, AppointmentSlot.id == svc.Appointment.slot_id)
            .join(PatientVisit, PatientVisit.id == svc.Appointment.visit_id)
            .join(Patient, Patient.id == PatientVisit.patient_id)
            .where(
                AppointmentSlot.doctor_id == doctor.id,
                AppointmentSlot.starts_at >= start_of_today,
                AppointmentSlot.starts_at < end,
                Patient.is_synthetic.is_(True),
                svc.Appointment.status.in_(("booked", "checked_in", "completed", "no_show")),
            )
            .order_by(AppointmentSlot.starts_at, svc.Appointment.id)
        ).all()

        return {
            "doctor_id": doctor.id,

            "timezone": "Asia/Kolkata",
            "today": today.isoformat(),
            "appointments": [
                {
                    "id": appointment.id,
                    "starts_at": slot.starts_at,
                    "ends_at": slot.ends_at,
                    "status": appointment.status,
                }
                for appointment, slot in agenda
            ],

            "slots": [
                {
                    "id": slot.id,

                    "starts_at": slot.starts_at,

                    "ends_at": slot.ends_at,

                    "status": (
                        "booked"

                        if any(
                            appointment.slot_id
                            == slot.id
                            for appointment, _ in rows
                        )

                        else "available"

                        if n.calendar_allows(
                            db,
                            doctor,
                            slot,
                            now=now,
                            rows=rows,
                            blocks=blocks,
                            pref=pref,
                        )

                        else "unavailable"
                    ),
                }

                for slot in slots
            ],

            "blocks": [
                {
                    "id": event.id,
                    "starts_at": event.starts_at,
                    "ends_at": event.ends_at,
                    "kind": event.kind,
                }

                for event in blocks
            ],

            "preferences": (
                {
                    key: getattr(pref, key)

                    for key in (
                        "preferred_start_minute",
                        "preferred_end_minute",
                        "max_daily",
                        "buffer_minutes",
                    )
                }

                if pref

                else {
                    "preferred_start_minute": 0,
                    "preferred_end_minute": 1440,
                    "max_daily": 40,
                    "buffer_minutes": 0,
                }
            ),
        }


@router.post("/calendar/me/appointments/{appointment_id}/reschedule", status_code=201)
def request_doctor_reschedule(
    appointment_id: int,
    payload: DoctorRescheduleRequest,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):
    """Ask the existing scheduling graph to propose a specific replacement slot."""
    with svc.transaction(db):
        actor = staff(db, token, "doctor")
        match = db.execute(
            select(svc.SchedulingCase.id, AppointmentSlot.doctor_id)
            .join(svc.Appointment, svc.Appointment.id == svc.SchedulingCase.current_appointment_id)
            .join(AppointmentSlot, AppointmentSlot.id == svc.Appointment.slot_id)
            .join(Doctor, Doctor.id == AppointmentSlot.doctor_id)
            .where(
                svc.Appointment.id == appointment_id,
                Doctor.user_id == actor.user_id,
            )
        ).one_or_none()
        if match is None:
            raise svc.not_found()

        case = svc.get_case(db, match[0])
        doctor = n.doctor_lock(db, match[1], actor)
        if case.state != "booked" or case.current_appointment_id != appointment_id:
            raise svc.conflict("This appointment is no longer the current booking.")

        slot = db.get(AppointmentSlot, payload.slot_id)
        now = n.utc_now()
        if (
            slot is None
            or slot.doctor_id != doctor.id
            or slot.ends_at > now + n.HORIZON
            or not n.calendar_allows(db, doctor, slot, old_id=appointment_id, now=now)
        ):
            raise svc.conflict("That time is not available. Choose another slot.")

        consultation = n.start(
            db,
            actor,
            case,
            ConsultationStart(
                doctor_id=doctor.id,
                earliest_at=slot.starts_at,
                latest_at=slot.ends_at,
            ),
        )
        # The signed-in doctor explicitly started this request. Treat that as
        # case acceptance, but keep the separate slot and patient approvals.
        run_event(
            db, actor, case, consultation, None, "doctor_case",
            ConsultationDecision(decision="accepted", notes="Doctor requested this timing change."),
        )
        proposal = n.latest(db, consultation)
        if (
            proposal is None
            or proposal.slot_id != slot.id
            or consultation.state != "awaiting_slot_approval"
        ):
            # The transaction rolls back rather than offering another time.
            raise svc.conflict("That exact time is no longer available.")
        return {
            "appointment_id": appointment_id,
            "consultation_id": consultation.id,
            "proposal_id": proposal.id,
            "starts_at": slot.starts_at,
            "ends_at": slot.ends_at,
            "status": consultation.state,
        }


# ==========================================================
# CREATE A CALENDAR BLOCK
# ==========================================================

@router.post(
    "/calendar/me/blocks",
    status_code=201,
)
def calendar_block(
    payload: CalendarBlock,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        actor = staff(
            db,
            token,
            "doctor",
        )

        return n.add_block(
            db,
            actor,
            payload,
        )


# ==========================================================
# REMOVE A CALENDAR BLOCK
# ==========================================================

@router.delete(
    "/calendar/me/blocks/{event_id}"
)
def remove_block(
    event_id: int,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        actor = staff(
            db,
            token,
            "doctor",
        )

        doctor = n.my_doctor(
            db,
            actor,
        )

        event = db.get(
            Event,
            event_id,
        )

        if (
            not event
            or event.doctor_id != doctor.id
        ):

            raise svc.not_found()

        event.active = False

        audit_event(
            db,
            "DOCTOR_CALENDAR_BLOCK_REMOVED",
            "doctor_calendar_event",
            event.id,
            actor_user_id=actor.user_id,
        )

        return {
            "event_id": event.id,
            "active": False,
        }


# ==========================================================
# UPDATE DOCTOR PREFERENCES
# ==========================================================

@router.put(
    "/calendar/me/preferences"
)
def preferences(
    payload: PreferenceUpdate,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):

    with svc.transaction(db):

        actor = staff(
            db,
            token,
            "doctor",
        )

        return n.update_preferences(
            db,
            actor,
            payload,
        )

# ==========================================================
# RECEPTIONIST - DEPARTMENT DIRECTORY
# ==========================================================

@router.get("/scheduling/reception/departments")
def reception_departments(
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):
    with svc.transaction(db):
        staff(db, token, "receptionist")

        return {
            "departments": [
                {
                    "id": department["id"],
                    "name": department["name"],
                }
                for department in svc.departments(db)
            ]
        }


# ==========================================================
# RECEPTIONIST - CONFIRMED APPOINTMENTS
# ==========================================================

@router.get("/scheduling/reception/appointments")
def reception_appointments(
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):
    with svc.transaction(db):
        staff(db, token, "receptionist")

        rows = db.execute(
            select(
                svc.SchedulingCase,
                svc.Appointment,
                PatientVisit,
                AppointmentSlot,
                Doctor,
            )
            .join(
                svc.Appointment,
                svc.Appointment.id
                == svc.SchedulingCase.current_appointment_id,
            )
            .join(
                PatientVisit,
                PatientVisit.id
                == svc.SchedulingCase.visit_id,
            )
            .join(
                Patient,
                Patient.id == PatientVisit.patient_id,
            )
            .join(
                AppointmentSlot,
                AppointmentSlot.id
                == svc.Appointment.slot_id,
            )
            .join(
                Doctor,
                Doctor.id == AppointmentSlot.doctor_id,
            )
            .where(
                Patient.is_synthetic.is_(True),
                svc.Appointment.status == "booked",
                svc.Appointment.visit_id == PatientVisit.id,
            )
            .order_by(
                AppointmentSlot.starts_at,
                svc.Appointment.id,
            )
        ).all()

        return {
            "appointments": [
                {
                    "appointment_id": appointment.id,
                    "appointment_code": appointment.appointment_code,
                    "case_id": case.id,
                    "visit_code": visit.visit_code,
                    "doctor_id": doctor.id,
                    "doctor_name": doctor.full_name,
                    "department_id": case.department_id,
                    "slot_id": slot.id,
                    "starts_at": slot.starts_at,
                    "ends_at": slot.ends_at,
                    "state": appointment.status,
                }
                for case, appointment, visit, slot, doctor in rows
            ]
        }


# ==========================================================
# RECEPTIONIST - DEPARTMENT WAITING QUEUE
# ==========================================================

@router.get(
    "/scheduling/reception/departments/{department_id}/queue"
)
def reception_department_queue(
    department_id: int,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):
    with svc.transaction(db):

        principal = staff(
            db,
            token,
            "receptionist",
        )

        allowed_departments = {
            department["id"]
            for department in svc.departments(db)
        }

        if department_id not in allowed_departments:
            raise svc.not_found()

        records = svc.department_queue(
            db,
            department_id,
            principal,
        )

        return {
            "department_id": department_id,

            "waiting": [
                {
                    "case_id": record["case_id"],
                    "appointment_code": record["appointment_code"],
                    "queue_token": record["queue_token"],
                    "priority_rank": record["priority_rank"],
                    "starts_at": record["starts_at"],
                }
                for record in records
            ],

            "total_waiting": len(records),

            "notice": (
                "Only due appointments are displayed. "
                "Queue ordering follows authorized clinical "
                "priority and scheduled appointment time. "
                "Queue entries do not confirm patient arrival "
                "or consultation completion."
            ),
        }