"""Durable calendar negotiation and transactional booking."""

from datetime import timedelta, timezone
from uuid import uuid4

from sqlalchemy import select

from fastapi import HTTPException

from app.core.hospital_security import (
    audit_event,
    utc_now,
)

from app.models import (
    Appointment,
    AppointmentSlot,
    ApprovalRequest,
    ClinicalReview,
    Doctor,
    PatientVisit,
    PriorityQueue,
    User,
)

from app.models.negotiation import (
    AppointmentProposal as Proposal,
    ConsultationRequest as Consultation,
    DoctorCalendarEvent as Event,
    DoctorPreference as Preference,
)

from app.services import scheduling_service as svc

from app.services.scheduling_policy import (
    parse_after_time,
)


# ==========================================================
# LOCAL POC CONFIGURATION
# ==========================================================

LOCAL_TZ = timezone(
    timedelta(hours=5, minutes=30)
)

LIMIT = 3

WAIT = timedelta(minutes=15)

HORIZON = timedelta(days=30)

OPEN = {
    "awaiting_doctor_acceptance",
    "awaiting_slot_approval",
    "awaiting_patient_confirmation",
    "checking_calendar",
}


# ==========================================================
# AUDIT HELPER
# ==========================================================

def audit(
    db,
    actor,
    case,
    event,
    **data,
):

    audit_event(
        db,
        event,
        "scheduling_case",
        case.id,
        actor_user_id=actor.user_id,
        event_data=data,
    )


# ==========================================================
# DOCTOR AUTHORIZATION AND LOCKING
# ==========================================================

def doctor_lock(
    db,
    doctor_id,
    actor=None,
):

    doctor = db.scalar(
        select(Doctor)
        .where(Doctor.id == doctor_id)
        .with_for_update()
    )

    if (
        doctor is None
        or (
            actor is not None
            and doctor.user_id != actor.user_id
        )
    ):

        raise svc.not_found()

    if not svc.active_doctor(
        db,
        doctor,
    ):

        raise svc.conflict(
            "Doctor is unavailable."
        )

    return doctor


def my_doctor(db, actor):

    doctor = db.scalar(
        select(Doctor)
        .where(
            Doctor.user_id == actor.user_id
        )
    )

    if doctor is None:
        raise svc.not_found()

    return doctor_lock(
        db,
        doctor.id,
        actor,
    )


# ==========================================================
# PERSISTENT WORKFLOW STATE
# ==========================================================

def current(db, case):

    return db.scalar(
        select(Consultation)
        .where(
            Consultation.case_id == case.id
        )
        .order_by(
            Consultation.id.desc()
        )
        .limit(1)
        .with_for_update()
    )


def proposals(db, consultation):

    return list(
        db.scalars(
            select(Proposal)
            .where(
                Proposal.consultation_id
                == consultation.id
            )
            .order_by(
                Proposal.sequence
            )
        )
    )


def latest(db, consultation):

    rows = proposals(
        db,
        consultation,
    )

    return rows[-1] if rows else None


def view(db, case, consultation=None):

    result = svc.case_view(case)

    result["booking_state"] = result.pop(
        "state"
    )

    result["state"] = (
        consultation.state
        if consultation
        else result["booking_state"]
    )

    result["consultation"] = None

    result["proposals"] = []

    if consultation:

        result["consultation"] = {
            key: getattr(consultation, key)
            for key in (
                "id",
                "doctor_id",
                "decision",
                "deadline",
                "earliest_at",
                "latest_at",
                "is_reschedule",
                "decision_notes",
            )
        }

        for proposal in proposals(
            db,
            consultation,
        ):

            slot = db.get(
                AppointmentSlot,
                proposal.slot_id,
            )

            result["proposals"].append({
                **{
                    key: getattr(proposal, key)
                    for key in (
                        "id",
                        "slot_id",
                        "sequence",
                        "state",
                        "expires_at",
                        "doctor_notes",
                        "doctor_decided_at",
                        "patient_confirmed_at",
                        "appointment_id",
                    )
                },

                "starts_at": slot.starts_at,

                "ends_at": slot.ends_at,
            })

    if case.current_appointment_id:

        appointment = db.get(
            Appointment,
            case.current_appointment_id,
        )

        queue = svc.queue_for(
            db,
            appointment.id,
        )

        result.update(
            appointment_code=(
                appointment.appointment_code
            ),

            appointment_status=(
                appointment.status
            ),

            queue_token=(
                queue.queue_token
                if queue
                else None
            ),
        )

    return result


# ==========================================================
# CLINICAL AUTHORIZATION GATE
# ==========================================================

def clinical_gate(db, case):

    visit = db.get(
        PatientVisit,
        case.visit_id,
        with_for_update=True,
    )

    review = db.get(
        ClinicalReview,
        case.review_id,
    )

    if (
        not visit
        or visit.status != "awaiting_review"
        or not review
        or review.visit_id != case.visit_id
        or review.disposition != "appointment"
        or case.state not in {
            "reviewed",
            "booked",
        }
        or case.pending_approval_id is not None
    ):

        raise svc.conflict(
            "Human outpatient authorization required; "
            "urgent cases must go directly to staff."
        )

    svc.priority_rank(
        review.priority
    )

    return visit, review


# ==========================================================
# DOCTOR SELECTION
# ==========================================================

def eligible(db, case):

    clinical_gate(
        db,
        case,
    )

    doctors = db.scalars(
        select(Doctor)
        .where(
            Doctor.department_id
            == case.department_id
        )
        .order_by(Doctor.id)
    )

    return [
        {
            "doctor_id": doctor.id,

            "doctor_name": svc.label(
                db.get(
                    User,
                    doctor.user_id,
                )
            ),
        }

        for doctor in doctors

        if svc.active_doctor(
            db,
            doctor,
        )
    ]


# ==========================================================
# STAGE 1 — CREATE CONSULTATION REQUEST
# ==========================================================

def start(
    db,
    actor,
    case,
    payload,
):

    clinical_gate(
        db,
        case,
    )

    previous = current(
        db,
        case,
    )

    if (
        previous
        and previous.state in OPEN
    ):

        raise svc.conflict(
            "Consultation already in progress; "
            "review or expire it first."
        )

    doctor = doctor_lock(
        db,
        payload.doctor_id,
    )

    if (
        doctor.department_id
        != case.department_id
    ):

        raise svc.conflict(
            "Doctor outside human-approved department."
        )

    if case.state == "booked":

        appointment = db.get(
            Appointment,
            case.current_appointment_id,
        )

        old_slot = db.get(
            AppointmentSlot,
            appointment.slot_id,
        )

        if old_slot.doctor_id != doctor.id:

            raise svc.conflict(
                "Rescheduling must use the original doctor."
            )

        queue = svc.queue_for(
            db,
            appointment.id,
        )

        if (
            appointment.status != "booked"
            or not queue
            or queue.status != "waiting"
        ):

            raise svc.conflict(
                "Existing appointment cannot be rescheduled."
            )

    now = utc_now()

    if (
        payload.latest_at
        and payload.latest_at <= now
    ):

        raise HTTPException(
            422,
            "Scheduling window is in the past.",
        )

    consultation = Consultation(
        case_id=case.id,
        doctor_id=doctor.id,
        requested_by_id=actor.user_id,
        decision="pending",
        state="awaiting_doctor_acceptance",
        deadline=now + WAIT,
        earliest_at=payload.earliest_at,
        latest_at=payload.latest_at,
        is_reschedule=(
            case.state == "booked"
        ),
    )

    db.add(consultation)
    db.flush()

    audit(
        db,
        actor,
        case,
        "CONSULTATION_REQUESTED",
        consultation_id=consultation.id,
        doctor_id=doctor.id,
    )

    return consultation


# ==========================================================
# CALENDAR AGENT — PREFERENCES AND EXISTING BOOKINGS
# ==========================================================

def preference(db, doctor_id):

    return db.scalar(
        select(Preference)
        .where(
            Preference.doctor_id == doctor_id
        )
    )


def booked_rows(db, doctor):

    return list(
        db.execute(
            select(
                Appointment,
                AppointmentSlot,
            )
            .join(
                AppointmentSlot,
                AppointmentSlot.id
                == Appointment.slot_id,
            )
            .where(
                AppointmentSlot.doctor_id
                == doctor.id,

                Appointment.status
                != "cancelled",

                AppointmentSlot.ends_at
                >= utc_now() - timedelta(days=1),
            )
        )
    )


def calendar_allows(
    db,
    doctor,
    slot,
    old_id=None,
    now=None,
    rows=None,
    blocks=None,
    pref=None,
):

    now = now or utc_now()

    if (
        slot.doctor_id != doctor.id
        or slot.is_blocked
        or slot.starts_at <= now
        or slot.ends_at <= slot.starts_at
    ):

        return False

    if pref is None:

        pref = preference(
            db,
            doctor.id,
        )

    buffer = timedelta(
        minutes=(
            pref.buffer_minutes
            if pref
            else 0
        )
    )

    if blocks is None:

        blocks = list(
            db.scalars(
                select(Event)
                .where(
                    Event.doctor_id == doctor.id,
                    Event.active.is_(True),
                    Event.ends_at > now,
                )
            )
        )

    # Reject slots overlapping blocked events,
    # including the configured buffer.

    if any(
        event.starts_at < slot.ends_at + buffer
        and event.ends_at > slot.starts_at - buffer
        for event in blocks
    ):

        return False

    if rows is None:

        rows = booked_rows(
            db,
            doctor,
        )

    local_start = slot.starts_at.astimezone(
        LOCAL_TZ
    )

    local_end = slot.ends_at.astimezone(
        LOCAL_TZ
    )

    start_minute = (
        local_start.hour * 60
        + local_start.minute
    )

    end_minute = (
        local_end.hour * 60
        + local_end.minute
    )

    if (
        local_start.date()
        != local_end.date()
    ):

        return False

    if pref and not (
        pref.preferred_start_minute
        <= start_minute

        and end_minute
        <= pref.preferred_end_minute
    ):

        return False

    daily_count = 0

    for appointment, booked_slot in rows:

        # The original appointment remains reserved
        # until an atomic replacement is committed.

        if appointment.slot_id == slot.id:

            return False

        if (
            booked_slot.starts_at
            < slot.ends_at + buffer

            and booked_slot.ends_at
            > slot.starts_at - buffer
        ):

            return False

        if (
            appointment.id != old_id
            and booked_slot.starts_at.astimezone(
                LOCAL_TZ
            ).date() == local_start.date()
        ):

            daily_count += 1

    maximum = (
        pref.max_daily
        if pref
        else 40
    )

    return daily_count < maximum


# ==========================================================
# MANUAL INTERVENTION
# ==========================================================

def set_manual(
    db,
    actor,
    case,
    consultation,
    reason,
):

    consultation.state = (
        "manual_intervention_required"
    )

    audit(
        db,
        actor,
        case,
        "SCHEDULING_MANUAL_INTERVENTION",
        consultation_id=consultation.id,
        reason=reason,
    )

    db.flush()


# ==========================================================
# SCHEDULING NEGOTIATION AGENT
# ==========================================================

def propose(
    db,
    actor,
    case,
    consultation,
):

    clinical_gate(
        db,
        case,
    )

    if (
        consultation.decision != "accepted"
        or consultation.state != "checking_calendar"
    ):

        raise svc.conflict(
            "Doctor case acceptance required."
        )

    doctor = doctor_lock(
        db,
        consultation.doctor_id,
    )

    if (
        doctor.department_id
        != case.department_id
    ):

        raise svc.conflict(
            "Doctor outside approved department."
        )

    existing = proposals(
        db,
        consultation,
    )

    if len(existing) >= LIMIT:

        set_manual(
            db,
            actor,
            case,
            consultation,
            "proposal_limit",
        )

        return

    now = utc_now()

    end = min(
        now + HORIZON,
        consultation.latest_at
        or now + HORIZON,
    )

    excluded = [
        proposal.slot_id
        for proposal in existing
    ]

    query = (
        select(AppointmentSlot)
        .where(
            AppointmentSlot.doctor_id
            == doctor.id,

            AppointmentSlot.is_blocked.is_(False),

            AppointmentSlot.starts_at > now,

            AppointmentSlot.ends_at <= end,
        )
    )

    if consultation.earliest_at:

        query = query.where(
            AppointmentSlot.starts_at
            >= consultation.earliest_at
        )

    if excluded:

        query = query.where(
            AppointmentSlot.id.not_in(excluded)
        )

    rows = booked_rows(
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
            )
        )
    )

    pref = preference(
        db,
        doctor.id,
    )

    candidates = db.scalars(
        query.order_by(
            AppointmentSlot.starts_at,
            AppointmentSlot.id,
        )
    )

    for slot in candidates:

        if not calendar_allows(
            db,
            doctor,
            slot,
            case.current_appointment_id,
            now,
            rows,
            blocks,
            pref,
        ):

            continue

        proposal = Proposal(
            consultation_id=consultation.id,
            slot_id=slot.id,
            sequence=len(existing) + 1,
            state="pending",
            expires_at=min(
                now + WAIT,
                slot.starts_at,
            ),
        )

        db.add(proposal)

        consultation.state = (
            "awaiting_slot_approval"
        )

        consultation.deadline = (
            proposal.expires_at
        )

        db.flush()

        audit(
            db,
            actor,
            case,
            "SLOT_PROPOSED",
            consultation_id=consultation.id,
            proposal_id=proposal.id,
            slot_id=slot.id,
        )

        return

    set_manual(
        db,
        actor,
        case,
        consultation,
        "no_available_slot",
    )


# ==========================================================
# PREVENT STALE OR SUPERSEDED DECISIONS
# ==========================================================

def match_current(
    db,
    case,
    consultation_id,
    proposal_id=None,
):

    consultation = current(
        db,
        case,
    )

    if (
        not consultation
        or consultation.id != consultation_id
    ):

        raise svc.not_found()

    proposal = latest(
        db,
        consultation,
    )

    if proposal_id is not None:

        if (
            not proposal
            or proposal.id != proposal_id
        ):

            raise svc.conflict(
                "Proposal superseded. "
                "Reload current workflow."
            )

    return consultation, proposal


# ==========================================================
# APPROVAL DEADLINE VALIDATION
# ==========================================================

def check_deadline(
    db,
    actor,
    case,
    consultation,
    proposal,
):

    if consultation.deadline > utc_now():

        return False

    if (
        consultation.state
        == "awaiting_doctor_acceptance"
    ):

        consultation.decision = "expired"

        consultation.state = "expired"

    elif consultation.state in {
        "awaiting_slot_approval",
        "awaiting_patient_confirmation",
    }:

        if proposal:

            proposal.state = "expired"

        set_manual(
            db,
            actor,
            case,
            consultation,
            "approval_timeout",
        )

    else:

        return False

    audit(
        db,
        actor,
        case,
        "SCHEDULING_TIMEOUT",
        consultation_id=consultation.id,
    )

    return True


# ==========================================================
# STAGE 1 — DOCTOR ACCEPTS THE CONSULTATION
# ==========================================================

def accept_case(
    db,
    actor,
    case,
    consultation,
    proposal,
    payload,
):

    doctor_lock(
        db,
        consultation.doctor_id,
        actor,
    )

    if (
        consultation.state
        != "awaiting_doctor_acceptance"

        or consultation.decision
        != "pending"
    ):

        raise svc.conflict(
            "Consultation decision already processed."
        )

    if check_deadline(
        db,
        actor,
        case,
        consultation,
        proposal,
    ):

        return

    clinical_gate(
        db,
        case,
    )

    consultation.decision = (
        payload.decision
    )

    consultation.decided_by_id = (
        actor.user_id
    )

    consultation.decided_at = utc_now()

    consultation.decision_notes = (
        payload.notes
    )

    consultation.state = (
        "checking_calendar"
        if consultation.decision == "accepted"
        else "consultation_rejected"
    )

    audit(
        db,
        actor,
        case,
        "CONSULTATION_DECIDED",
        consultation_id=consultation.id,
        decision=consultation.decision,
    )


# ==========================================================
# INTERPRET REVISED TIMING PREFERENCES
# ==========================================================

def apply_earliest(
    db,
    consultation,
    proposal,
    payload,
):

    earliest = payload.earliest_at

    if payload.time_preference:

        minute = parse_after_time(
            payload.time_preference
        )

        slot = db.get(
            AppointmentSlot,
            proposal.slot_id,
        )

        local_date = (
            slot.starts_at.astimezone(
                LOCAL_TZ
            )
        )

        earliest = local_date.replace(
            hour=minute // 60,
            minute=minute % 60,
            second=0,
            microsecond=0,
        )

    if earliest:

        consultation.earliest_at = max(
            consultation.earliest_at
            or earliest,

            earliest,
        )


# ==========================================================
# STAGE 2 — DOCTOR APPROVES OR REJECTS THE TIME
# ==========================================================

def decide_slot(
    db,
    actor,
    case,
    consultation,
    proposal,
    payload,
):

    doctor = doctor_lock(
        db,
        consultation.doctor_id,
        actor,
    )

    if (
        consultation.state
        != "awaiting_slot_approval"

        or not proposal

        or proposal.state != "pending"

        or consultation.decision != "accepted"
    ):

        raise svc.conflict(
            "Slot approval is no longer pending."
        )

    if check_deadline(
        db,
        actor,
        case,
        consultation,
        proposal,
    ):

        return

    clinical_gate(
        db,
        case,
    )

    proposal.doctor_user_id = (
        actor.user_id
    )

    proposal.doctor_decided_at = (
        utc_now()
    )

    proposal.doctor_notes = (
        payload.notes
    )

    if payload.decision == "rejected":

        proposal.state = "doctor_rejected"

        apply_earliest(
            db,
            consultation,
            proposal,
            payload,
        )

        consultation.state = (
            "checking_calendar"
        )

    elif not calendar_allows(
        db,
        doctor,
        db.get(
            AppointmentSlot,
            proposal.slot_id,
        ),
        case.current_appointment_id,
    ):

        proposal.state = "unavailable"

        consultation.state = (
            "checking_calendar"
        )

    else:

        proposal.state = "doctor_accepted"

        consultation.state = (
            "awaiting_patient_confirmation"
        )

        slot = db.get(
            AppointmentSlot,
            proposal.slot_id,
        )

        consultation.deadline = min(
            utc_now() + WAIT,
            slot.starts_at,
        )

        proposal.expires_at = (
            consultation.deadline
        )

    audit(
        db,
        actor,
        case,
        "DOCTOR_SLOT_DECIDED",
        proposal_id=proposal.id,
        decision=payload.decision,
        result=proposal.state,
    )


# ==========================================================
# PATIENT AVAILABILITY CONFIRMATION
# ==========================================================

def decide_patient(
    db,
    actor,
    case,
    consultation,
    proposal,
    payload,
):

    if (
        consultation.state
        != "awaiting_patient_confirmation"

        or not proposal

        or proposal.state
        != "doctor_accepted"

        or consultation.decision
        != "accepted"
    ):

        raise svc.conflict(
            "Patient confirmation is not pending."
        )

    if check_deadline(
        db,
        actor,
        case,
        consultation,
        proposal,
    ):

        return False

    clinical_gate(
        db,
        case,
    )

    proposal.patient_confirmed_by_id = (
        actor.user_id
    )

    proposal.patient_confirmed_at = (
        utc_now()
    )

    proposal.patient_notes = (
        payload.notes
    )

    audit(
        db,
        actor,
        case,
        "PATIENT_AVAILABILITY_RECORDED",
        proposal_id=proposal.id,
        decision=payload.decision,
    )

    if payload.decision == "rejected":

        proposal.state = "patient_rejected"

        apply_earliest(
            db,
            consultation,
            proposal,
            payload,
        )

        consultation.state = (
            "checking_calendar"
        )

        return False

    return True


# ==========================================================
# APPOINTMENT BOOKING AGENT
# ==========================================================

def book(
    db,
    actor,
    case,
    consultation,
    proposal,
):

    visit, review = clinical_gate(
        db,
        case,
    )

    doctor = doctor_lock(
        db,
        consultation.doctor_id,
    )

    # Mandatory authorization conditions.

    if (
        consultation.decision != "accepted"

        or consultation.decided_by_id
        != doctor.user_id

        or proposal.state
        != "doctor_accepted"

        or proposal.doctor_user_id
        != doctor.user_id

        or not proposal.patient_confirmed_at

        or proposal.patient_confirmed_by_id
        != actor.user_id

        or doctor.department_id
        != case.department_id
    ):

        raise svc.conflict(
            "Both doctor approvals and patient "
            "availability confirmation required."
        )

    old = (
        db.get(
            Appointment,
            case.current_appointment_id,
        )
        if case.current_appointment_id
        else None
    )

    # Lock old and new slots in a consistent order.

    slot_ids = sorted(
        {proposal.slot_id}
        | (
            {old.slot_id}
            if old
            else set()
        )
    )

    locked = {
        slot_id: svc.lock_slot(
            db,
            slot_id,
        )
        for slot_id in slot_ids
    }

    slot = locked[
        proposal.slot_id
    ]

    # Recheck actual availability while holding
    # the doctor and appointment slot locks.

    if not calendar_allows(
        db,
        doctor,
        slot,
        case.current_appointment_id,
    ):

        proposal.state = "unavailable"

        consultation.state = (
            "checking_calendar"
        )

        return

    # During rescheduling, release the original booking
    # only inside the successful replacement transaction.

    if old:

        svc.cancel_existing(
            db,
            case,
        )

    approval = ApprovalRequest(
        visit_id=visit.id,
        review_id=review.id,
        review_disposition="appointment",
        slot_id=slot.id,
        doctor_id=doctor.id,
        requested_by_id=(
            consultation.requested_by_id
        ),
        decision="pending",
        decided_by_id=None,
        decided_at=None,
        decision_notes=None,
    )

    db.add(approval)
    db.flush()

    approval.decision = "approved"

    approval.decided_by_id = (
        proposal.doctor_user_id
    )

    approval.decided_at = (
        proposal.doctor_decided_at
    )

    approval.decision_notes = (
        proposal.doctor_notes
    )

    db.flush()

    appointment = Appointment(
        appointment_code=(
            "APT-" + uuid4().hex[:16]
        ),
        visit_id=visit.id,
        slot_id=slot.id,
        approval_id=approval.id,
        approval_decision="approved",
        status="booked",
    )

    db.add(appointment)
    db.flush()

    queue = PriorityQueue(
        appointment_id=appointment.id,
        queue_token=(
            "Q-" + uuid4().hex[:12]
        ),
        status="waiting",
    )

    db.add(queue)

    case.current_appointment_id = (
        appointment.id
    )

    case.state = "booked"

    proposal.appointment_id = (
        appointment.id
    )

    proposal.state = "booked"

    consultation.state = (
        "appointment_confirmed"
    )

    audit(
        db,
        actor,
        case,
        (
            "APPOINTMENT_RESCHEDULED"
            if old
            else "APPOINTMENT_BOOKED"
        ),
        appointment_id=appointment.id,
        proposal_id=proposal.id,
        doctor_user_id=proposal.doctor_user_id,
        patient_confirmation_staff_id=actor.user_id,
    )

    db.flush()


# ==========================================================
# ABORT AN ACTIVE NEGOTIATION
# ==========================================================

def abort(
    db,
    actor,
    case,
    consultation,
    proposal,
):

    if consultation.state not in OPEN:

        raise svc.conflict(
            "No active negotiation."
        )

    if (
        proposal
        and proposal.state in {
            "pending",
            "doctor_accepted",
        }
    ):

        proposal.state = "cancelled"

    consultation.state = "cancelled"

    audit(
        db,
        actor,
        case,
        "NEGOTIATION_CANCELLED",
        consultation_id=consultation.id,
    )


# ==========================================================
# DOCTOR CALENDAR BLOCK MANAGEMENT
# ==========================================================

def add_block(
    db,
    actor,
    payload,
):

    doctor = my_doctor(
        db,
        actor,
    )

    if any(
        slot.starts_at < payload.ends_at
        and slot.ends_at > payload.starts_at
        for _, slot in booked_rows(
            db,
            doctor,
        )
    ):

        raise svc.conflict(
            "Block overlaps an existing booking; "
            "arrange rescheduling first."
        )

    event = Event(
        doctor_id=doctor.id,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        kind=payload.kind,
        active=True,
    )

    db.add(event)
    db.flush()

    audit_event(
        db,
        "DOCTOR_CALENDAR_BLOCK_CREATED",
        "doctor_calendar_event",
        event.id,
        actor_user_id=actor.user_id,
    )

    return {
        "event_id": event.id,
        "active": True,
    }


# ==========================================================
# DOCTOR WORKING PREFERENCES
# ==========================================================

def update_preferences(
    db,
    actor,
    payload,
):

    doctor = my_doctor(
        db,
        actor,
    )

    pref = preference(
        db,
        doctor.id,
    )

    if not pref:

        pref = Preference(
            doctor_id=doctor.id
        )

        db.add(pref)

    for key, value in payload.model_dump().items():

        setattr(
            pref,
            key,
            value,
        )

    db.flush()

    audit_event(
        db,
        "DOCTOR_PREFERENCES_UPDATED",
        "doctor",
        doctor.id,
        actor_user_id=actor.user_id,
    )

    return payload.model_dump()