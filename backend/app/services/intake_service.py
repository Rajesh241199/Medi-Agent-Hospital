import re
import secrets

from datetime import timedelta
from uuid import uuid4

from fastapi import HTTPException

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.hospital_security import (
    INTAKE_ACCESS_MINUTES,
    Principal,
    audit_event,
    random_token,
    token_digest,
    utc_now,
)

from app.models import (
    AuthSession,
    IntakeAccess,
    IntakeSession,
    Kiosk,
    MedicalHistory,
    Notification,
    Patient,
    PatientAllergy,
    PatientMedication,
    PatientVisit,
    Role,
    User,
)

from app.schemas.hospital_intake import (
    ConfirmIntakeRequest,
    StartIntakeRequest,
)


# ==========================================================
# IMMEDIATE STAFF ASSISTANCE SCREENING
# ==========================================================

# Preliminary English-language demonstration phrases.
#
# These are NOT a validated clinical triage protocol.
# A match requests human assistance, not a diagnosis.
#
# Clinical priority must be determined by qualified
# hospital staff.

HELP_PATTERN = re.compile(
    r"\b("
    r"chest pain|"
    r"chest pressure|"
    r"cannot breathe|"
    r"can't breathe|"
    r"difficulty breathing|"
    r"severe shortness of breath|"
    r"unconscious|"
    r"fainted|"
    r"heavy bleeding|"
    r"severe bleeding|"
    r"sudden weakness|"
    r"face drooping|"
    r"suicidal|"
    r"want to die|"
    r"need immediate help"
    r")\b",
    flags=re.IGNORECASE,
)


# ==========================================================
# ALLERGY CONVERSATION STATE PATTERNS
# ==========================================================

ALLERGY_REFERENCE_PATTERN = re.compile(
    r"\ballerg(?:y|ies|ic|en|ens)\b",
    flags=re.IGNORECASE,
)

UNKNOWN_ALLERGY_PATTERN = re.compile(
    r"(?:"
    r"(?:"
    r"i\s+(?:do not know|don't know|"
    r"am not sure|am unsure)"
    r"|i'm\s+(?:not sure|unsure)"
    r")"
    r"\s+(?:whether|if)\s+"
    r"i\s+have\s+(?:any\s+)?allergies"
    r"|(?:my\s+)?allergy status is unknown"
    r"|(?:my\s+)?allergies are unknown"
    r")",
    flags=re.IGNORECASE,
)


# ==========================================================
# COMMON HELPERS
# ==========================================================

def new_code(prefix: str) -> str:

    return f"{prefix}-{uuid4().hex[:16]}"


def conflict(message: str) -> HTTPException:

    return HTTPException(
        status_code=409,
        detail=message,
    )


def hidden_not_found() -> HTTPException:

    return HTTPException(
        status_code=404,
        detail="Intake session not available.",
    )


# ==========================================================
# IMMEDIATE STAFF HELP DETECTION
# ==========================================================

def needs_staff_help(message: str) -> bool:

    normalized = message.replace(
        "\u2019",
        "'",
    )

    return bool(
        HELP_PATTERN.search(normalized)
    )


# ==========================================================
# INTAKE VERSION MANAGEMENT
# ==========================================================

def current_version(
    session: IntakeSession,
) -> int:

    return int(
        (session.draft_data or {}).get(
            "version",
            0,
        )
    )


def ensure_version(
    session: IntakeSession,
    expected_version: int,
) -> None:

    if current_version(session) != expected_version:

        raise conflict(
            "Intake has changed. Reload before continuing."
        )


# ==========================================================
# EXPLICIT UNKNOWN ALLERGY STATUS
# ==========================================================

def explicitly_unknown_allergies(
    messages: list[str],
) -> bool:

    """
    Distinguish explicitly unknown allergy information
    from allergy information that has not been reported.

    Examples of explicitly unknown information:

        I do not know whether I have any allergies.
        I don't know if I have allergies.
        I am not sure whether I have allergies.
        I'm unsure if I have any allergies.
        My allergy status is unknown.
        My allergies are unknown.

    This helper does not change extracted medical data.

    Unknown allergies must never be converted into
    an assertion that the patient has no allergies.
    """

    # Examine the latest allergy-related message first.
    # Recent information takes precedence for detecting
    # whether the patient has explicitly answered.

    for message in reversed(messages):

        normalized = message.replace(
            "\u2019",
            "'",
        )

        sentences = re.split(
            r"[.!?;\n]+",
            normalized,
        )

        relevant_sentences = [

            sentence.strip()

            for sentence in sentences

            if ALLERGY_REFERENCE_PATTERN.search(
                sentence
            )

        ]

        if not relevant_sentences:

            continue

        # Every allergy-related sentence in the latest
        # relevant message must explicitly indicate
        # unknown status.
        #
        # Mixed or contradictory statements must remain
        # available for clarification.

        return all(

            UNKNOWN_ALLERGY_PATTERN.fullmatch(
                sentence
            ) is not None

            for sentence in relevant_sentences

        )

    # No explicit unknown allergy statement was found.

    return False


# ==========================================================
# CATEGORY-LEVEL FOLLOW-UP QUESTIONS
# ==========================================================

def category_question(
    field: str,
    suggested: dict,
) -> str | None:

    # None means the extracted field has no reported
    # value. An empty list is distinct from None.

    if suggested.get(field) is not None:

        return None

    questions = {

        "medical_history": (
            "Do you have any known medical conditions?"
        ),

        "medications": (
            "Are you currently taking any medicines?"
        ),

        "allergies": (
            "Do you have any known allergies, "
            "or is your allergy status unknown?"
        ),

    }

    return questions[field]


# ==========================================================
# ADAPTIVE FOLLOW-UP QUESTION GENERATION
# ==========================================================

# Context-aware conversational answers. Values remain provisional until confirm_intake.
CATEGORY_FIELDS = ("medical_history", "medications", "allergies")
QUESTION_FIELDS = ("complaint", "symptom_duration", *CATEGORY_FIELDS)

SHORT_NEGATIVE = {"no", "none", "nope", "nothing", "not at all"}
SHORT_UNKNOWN = {"unknown", "not sure", "unsure", "i don't know", "i do not know", "don't know", "do not know", "i am not sure", "i'm not sure", "i am unsure", "i'm unsure", "cannot remember", "i cannot remember", "i can't remember"}
SHORT_POSITIVE = {"yes", "yeah", "yep", "i do", "yes i do"}
NEGATIVE_ANSWERS = {
    "medical_history": {"no known medical conditions", "no medical conditions", "i have no known medical conditions", "i have no medical conditions", "i have no existing medical conditions", "i have no chronic medical conditions", "i don't have any known medical conditions", "i do not have any known medical conditions", "i don't have any medical conditions", "i do not have any medical conditions", "no known conditions"},
    "medications": {"no medications", "no medicines", "no current medications", "i take no medications", "i do not take any medications", "i don't take any medications", "i am not taking any medications", "i am not on any medications", "i do not take any medicines", "i don't take any medicines", "i am not taking any medicines", "i am not taking any medication", "i don't take any medicine"},
    "allergies": {"no known allergies", "no allergies", "i have no known allergies", "i have no allergies", "i do not have any known allergies", "i don't have any known allergies", "i do not have any allergies", "i don't have any allergies"},
}
UNKNOWN_ANSWERS = {
    "medical_history": {"my medical history is unknown", "i do not know my medical history", "i don't know my medical history", "i am not sure about my medical history", "i don't know whether i have any medical conditions", "i do not know whether i have any medical conditions"},
    "medications": {"my medications are unknown", "i do not know which medications i take", "i don't know which medications i take", "i do not know the medications i take", "i don't know the medications i take", "i am not sure which medicines i take"},
    "allergies": {"i am not sure about my allergies", "i'm not sure about my allergies", "my allergy status is unknown", "my allergies are unknown"},
    "symptom_duration": {"i do not know how long", "i don't know how long", "i don't remember when it started", "i do not remember when it started", "i am not sure how long", "the duration is unknown"},
}
CANONICAL_NEGATIVE = {
    "medical_history": "I have no known medical conditions.",
    "medications": "I do not take any medications.",
    "allergies": "I have no known allergies.",
}
CANONICAL_UNKNOWN = {
    "medical_history": "My medical history is unknown.",
    "medications": "My medications are unknown.",
    "allergies": "My allergy status is unknown.",
    "symptom_duration": "The duration of my symptoms is unknown.",
}
DETAIL_QUESTIONS = {
    "medical_history": "Which medical conditions have you been diagnosed with?",
    "medications": "Which medicines are you currently taking?",
    "allergies": "Which substances or medicines are you allergic to?",
}
REVIEW_QUESTION = "Please review and explicitly confirm the collected information. Correct missing or uncertain information manually or ask staff for help."


def answer_kind(field, message):
    # Whole-answer matching only: never treat 'No, but ...' as absence.
    if not field or message.strip().endswith("?"):
        return None
    value = " ".join(message.casefold().replace("\u2019", "'").strip().rstrip(".!").split())
    if value in SHORT_UNKNOWN and field != "complaint":
        return "unknown"
    if value in UNKNOWN_ANSWERS.get(field, set()):
        return "unknown"
    if field == "allergies" and UNKNOWN_ALLERGY_PATTERN.fullmatch(value):
        return "unknown"
    if field in CATEGORY_FIELDS:
        if value in SHORT_NEGATIVE or value in NEGATIVE_ANSWERS[field]:
            return "none_reported"
        if value in SHORT_POSITIVE:
            return "details_needed"
    return None


def next_field(suggested, unknown_fields=()):
    for field in QUESTION_FIELDS:
        if field in unknown_fields:
            continue
        if field in CATEGORY_FIELDS:
            if suggested.get(field) is None:
                return field
        elif not suggested.get(field):
            return field
    return None


def draft_unknown_fields(draft):
    suggested = draft.get("suggested", {})
    unknown = {f for f in draft.get("explicitly_unknown_fields", [])
               if f in QUESTION_FIELDS and f != "complaint" and suggested.get(f) is None}
    if suggested and not draft.get("extraction_pending", False):
        # Backward compatibility for previously saved sessions and multi-field replies.
        if suggested.get("allergies") is None and explicitly_unknown_allergies(draft.get("messages", [])):
            unknown.add("allergies")
    return unknown


def next_question(
    suggested: dict,
    *,
    allergy_answered_unknown: bool = False,
    explicitly_unknown_fields=(),
    details_needed=None,
) -> str:
    unknown = set(explicitly_unknown_fields)
    if allergy_answered_unknown and suggested.get("allergies") is None:
        unknown.add("allergies")
    field = next_field(suggested, unknown)
    if field == "complaint":
        return "What is the main reason for your hospital visit today?"
    if field == "symptom_duration":
        return "How long have you experienced this concern? You can indicate if you do not know."
    if field in CATEGORY_FIELDS:
        if details_needed == field:
            return DETAIL_QUESTIONS[field]
        return category_question(field, suggested)
    return "Please review and explicitly confirm the collected information."


# ==========================================================
# PRESENT CURRENT INTAKE DRAFT
# ==========================================================

def present_draft(session: IntakeSession) -> dict:
    draft = session.draft_data or {}
    suggested = draft.get("suggested", {})
    pending = draft.get("extraction_pending", False)
    unknown = draft_unknown_fields(draft)
    manual = draft.get("manual_review_required", False)
    return {
        "session_code": session.session_code,
        "status": session.status,
        "version": current_version(session),
        "suggested": suggested,
        "extraction_pending": pending,
        "manual_entry_available": True,
        "explicitly_unknown_fields": [f for f in QUESTION_FIELDS if f in unknown],
        "next_question": REVIEW_QUESTION if manual else next_question(
            suggested,
            explicitly_unknown_fields=unknown,
            details_needed=draft.get("details_needed"),
        ),
        "notice": ("Automatic conversation needs manual review. Verify every field or ask staff."
                   if manual else "All extracted information is provisional. Review and correct it before confirmation."),
    }


# ==========================================================
# START PATIENT INTAKE
# ==========================================================

def start_intake(
    db: Session,
    principal: Principal,
    request: StartIntakeRequest,
) -> dict:

    # ------------------------------------------------------
    # Validate and lock the kiosk
    # ------------------------------------------------------

    kiosk = db.scalar(

        select(Kiosk)

        .where(
            Kiosk.id == principal.kiosk_id
        )

        .with_for_update()

    )

    if kiosk is None or kiosk.status != "active":

        raise HTTPException(

            status_code=403,

            detail="Kiosk is unavailable.",

        )

    # ------------------------------------------------------
    # Prevent multiple active sessions on one kiosk
    # ------------------------------------------------------

    existing = db.scalar(

        select(IntakeSession.id)

        .where(

            IntakeSession.kiosk_id == kiosk.id,

            IntakeSession.status == "in_progress",

        )

    )

    if existing is not None:

        raise conflict(

            "This kiosk has an unfinished intake. "
            "Ask reception staff to reset it."

        )

    # ======================================================
    # RETURNING PATIENT REGISTRATION
    # ======================================================

    if request.mode == "returning":

        patient = db.scalar(

            select(Patient)

            .where(

                Patient.patient_code
                == request.patient_code,

                Patient.date_of_birth
                == request.date_of_birth,

                Patient.is_synthetic.is_(True),

            )

            .with_for_update()

        )

        if patient is None:

            raise HTTPException(

                status_code=404,

                detail=(

                    "Demo patient could not be verified. "
                    "Ask reception staff for assistance."

                ),

            )

        # --------------------------------------------------
        # Prevent simultaneous active intake sessions
        # for the same fictional patient.
        # --------------------------------------------------

        active_visit = db.scalar(

            select(IntakeSession.id)

            .join(

                PatientVisit,

                PatientVisit.id
                == IntakeSession.visit_id,

            )

            .where(

                PatientVisit.patient_id
                == patient.id,

                IntakeSession.status
                == "in_progress",

            )

        )

        if active_visit is not None:

            raise conflict(

                "Patient already has an active intake."

            )

    # ======================================================
    # NEW PATIENT REGISTRATION
    # ======================================================

    else:

        # Generate fictional patient identity.
        #
        # Do not collect real patient identities in
        # the current synthetic-data POC.

        code = new_code("PAT-NEW")

        patient = Patient(

            patient_code=code,

            full_name=(
                f"Demo Walk-in {code[-8:]}"
            ),

            date_of_birth=request.date_of_birth,

            preferred_language=request.language,

            is_synthetic=True,

        )

        db.add(patient)

        db.flush()

    # ======================================================
    # CREATE PATIENT VISIT
    # ======================================================

    visit = PatientVisit(

        visit_code=new_code("VIS"),

        patient_id=patient.id,

        status="intake",

        medical_history_status="not_reported",

        medication_status="not_reported",

        allergy_status="not_reported",

    )

    db.add(visit)

    db.flush()

    # ======================================================
    # CREATE INDEPENDENT INTAKE SESSION
    # ======================================================

    session = IntakeSession(

        visit_id=visit.id,

        kiosk_id=kiosk.id,

        session_code=new_code("INT"),

        language=request.language,

        status="in_progress",

        draft_data={

            "synthetic": True,

            "version": 0,

            "messages": [],

            "suggested": {},

            "extraction_pending": False,

        },

    )

    db.add(session)

    db.flush()

    # ======================================================
    # CREATE PATIENT-SPECIFIC ACCESS TOKEN
    # ======================================================

    auth_session = db.get(

        AuthSession,

        principal.session_id,

    )

    token = random_token()

    access = IntakeAccess(

        intake_session_id=session.id,

        auth_session_id=principal.session_id,

        token_hash=token_digest(token),

        expires_at=min(

            utc_now() + timedelta(
                minutes=INTAKE_ACCESS_MINUTES
            ),

            auth_session.expires_at,

        ),

    )

    db.add(access)

    # ======================================================
    # AUDIT INTAKE SESSION CREATION
    # ======================================================

    audit_event(

        db,

        "INTAKE_STARTED",

        "intake_session",

        session.id,

        event_data={

            "kiosk_id": kiosk.id,

            "registration_mode": request.mode,

        },

    )

    # ======================================================
    # RETURN INTAKE INFORMATION
    # ======================================================

    return {

        **present_draft(session),

        "visit_code": visit.visit_code,

        "patient_code": patient.patient_code,

        "intake_token": token,

        "language": session.language,

    }


# ==========================================================
# VALIDATE AND RETRIEVE ACTIVE INTAKE SESSION
# ==========================================================

def get_active_intake(
    db: Session,
    principal: Principal,
    session_code: str,
    intake_token: str,
) -> tuple[
    IntakeSession,
    IntakeAccess,
    PatientVisit,
]:

    # ------------------------------------------------------
    # Validate session ownership
    # ------------------------------------------------------

    session = db.scalar(

        select(IntakeSession)

        .where(

            IntakeSession.session_code
            == session_code,

            IntakeSession.kiosk_id
            == principal.kiosk_id,

        )

        .with_for_update()

    )

    if (

        session is None

        or session.status != "in_progress"

    ):

        raise hidden_not_found()

    # ------------------------------------------------------
    # Validate patient-specific access
    # ------------------------------------------------------

    access = db.scalar(

        select(IntakeAccess)

        .where(

            IntakeAccess.intake_session_id
            == session.id

        )

        .with_for_update()

    )

    if (

        access is None

        or access.auth_session_id
        != principal.session_id

        or access.revoked_at is not None

        or access.expires_at <= utc_now()

        or not secrets.compare_digest(

            access.token_hash,

            token_digest(intake_token),

        )

    ):

        raise hidden_not_found()

    # ------------------------------------------------------
    # Validate associated patient visit
    # ------------------------------------------------------

    visit = db.scalar(

        select(PatientVisit)

        .where(

            PatientVisit.id == session.visit_id

        )

        .with_for_update()

    )

    if (

        visit is None

        or visit.status != "intake"

    ):

        raise hidden_not_found()

    return session, access, visit


# ==========================================================
# PREPARE CONVERSATIONAL PATIENT MESSAGE
# ==========================================================

def prepare_message(
    session: IntakeSession,
    message: str,
    expected_version: int,
) -> tuple[str, int]:

    # ------------------------------------------------------
    # Prevent stale updates
    # ------------------------------------------------------

    ensure_version(

        session,

        expected_version,

    )

    draft = dict(

        session.draft_data or {}

    )

    messages = list(

        draft.get("messages", [])

    )

    # ------------------------------------------------------
    # Enforce conversation limits
    # ------------------------------------------------------

    if len(messages) >= 8:

        raise conflict(

            "Conversation limit reached. "
            "Use manual confirmation or ask staff for help."

        )

    # ------------------------------------------------------
    # Append new patient message
    # ------------------------------------------------------

    previous = dict(draft.get("suggested", {}))
    unknown = draft_unknown_fields(draft)
    field = next_field(previous, unknown)
    kind = answer_kind(field, message) if not draft.get("manual_review_required") else None
    extraction_messages = list(draft.get("extraction_messages", messages))
    messages.append(message)
    normalized = message
    if kind == "none_reported":
        normalized = CANONICAL_NEGATIVE[field]
    elif kind == "unknown":
        normalized = CANONICAL_UNKNOWN[field]
    elif kind == "details_needed":
        # A yes is not a named condition, drug or allergen.
        normalized = message
    elif field in CATEGORY_FIELDS:
        # Label the answer context without inventing patient information.
        normalized = f"Answer about {field.replace(chr(95), chr(32))}: {message}"
    extraction_messages.append(normalized)
    combined = "\n".join(extraction_messages)
    if len("\n".join(messages)) > 6000 or len(combined) > 6000:
        raise conflict("Intake text limit reached. Use manual confirmation.")
    version = current_version(session) + 1
    draft.update({
        "version": version,
        "messages": messages,
        "extraction_messages": extraction_messages,
        "extraction_pending": True,
        "suggested": previous,
        "explicitly_unknown_fields": list(unknown),
        "answer_field": field,
        "answer_kind": kind,
    })
    session.draft_data = draft

    return combined, version


# ==========================================================
# SAVE LOCAL LLM EXTRACTION RESULT
# ==========================================================

def save_extraction(
    session: IntakeSession,
    version: int,
    suggested: dict | None,
) -> dict:

    # Reject extraction results generated from an
    # outdated conversation version.

    ensure_version(

        session,

        version,

    )

    draft = dict(

        session.draft_data or {}

    )

    previous = dict(draft.get("suggested", {}))
    field = draft.get("answer_field")
    kind = draft.get("answer_kind")
    unknown = set(draft.get("explicitly_unknown_fields", []))
    manual = bool(draft.get("manual_review_required"))
    latest = (draft.get("messages") or [""])[-1]
    if suggested is None:
        # Keep earlier provisional facts, but require manual review after inference failure.
        merged = previous
        manual = True
    elif kind in {"none_reported", "unknown", "details_needed"}:
        # The exact contextual answer cannot authorize changes to unrelated fields.
        merged = previous
    else:
        merged = dict(suggested)
        # Re-extraction is over the whole conversation. Do not silently lose or
        # change earlier provisional information: flag discrepancies for review.
        for key in QUESTION_FIELDS:
            old = previous.get(key)
            new = merged.get(key)
            if old is not None and new != old and key != field:
                if new is None:
                    merged[key] = old
                elif isinstance(old, list) and isinstance(new, list) and set(map(str.casefold, old)) == set(map(str.casefold, new)):
                    merged[key] = old
                else:
                    manual = True
        # Unknown answers remain separate from the value. New positive evidence
        # removes unknown status; corrections/ambiguity go to manual review.
        for key in tuple(unknown):
            if merged.get(key) is not None:
                unknown.discard(key)
                manual = True
        if re.search(r"\b(actually|correction|i was wrong|i meant|forgot to mention|instead)\b", latest, re.I):
            manual = True
    if kind == "none_reported" and field in CATEGORY_FIELDS:
        merged[field] = []
        unknown.discard(field)
    elif kind == "unknown" and field in QUESTION_FIELDS:
        merged[field] = None
        unknown.add(field)
    elif kind == "details_needed" and field in CATEGORY_FIELDS:
        merged[field] = None
        unknown.discard(field)
    draft["suggested"] = merged
    draft["explicitly_unknown_fields"] = list(unknown)
    draft["extraction_pending"] = False
    draft["details_needed"] = field if kind == "details_needed" else None
    # If a field cannot be resolved in two attempts, offer the existing review
    # form instead of looping until the hard conversation limit is reached.
    next_missing = next_field(merged, draft_unknown_fields(draft))
    counts = dict(draft.get("unresolved_attempts", {}))
    if field and next_missing == field:
        counts[field] = int(counts.get(field, 0)) + 1
        if counts[field] >= 2:
            manual = True
    if len(draft.get("messages", [])) >= 8 and next_missing:
        manual = True
    draft["unresolved_attempts"] = counts
    draft["manual_review_required"] = manual
    session.draft_data = draft
    result = present_draft(session)
    if suggested is None:
        result["notice"] = "Automatic extraction is unavailable. Enter the information manually or ask staff."
    return result


# ==========================================================
# CONFIRM PATIENT INTAKE
# ==========================================================

def confirm_intake(
    db: Session,
    session: IntakeSession,
    access: IntakeAccess,
    visit: PatientVisit,
    request: ConfirmIntakeRequest,
) -> dict:

    # ------------------------------------------------------
    # Validate conversation version
    # ------------------------------------------------------

    ensure_version(

        session,

        request.version,

    )

    # ======================================================
    # SAVE EXPLICITLY CONFIRMED PATIENT INFORMATION
    # ======================================================

    # Never automatically copy unconfirmed LLM output
    # into the patient's medical record.

    visit.complaint = request.complaint

    visit.symptom_duration = (

        request.symptom_duration or None

    )

    visit.medical_history_status = (

        request.medical_history.status

    )

    visit.medication_status = (

        request.medications.status

    )

    visit.allergy_status = (

        request.allergies.status

    )

    # ======================================================
    # SAVE MEDICAL HISTORY
    # ======================================================

    for item in request.medical_history.items:

        db.add(

            MedicalHistory(

                visit_id=visit.id,

                condition_name=item,

                notes=(

                    "Patient-reported; "
                    "clinical review pending."

                ),

            )

        )

    # ======================================================
    # SAVE MEDICATION INFORMATION
    # ======================================================

    for item in request.medications.items:

        db.add(

            PatientMedication(

                visit_id=visit.id,

                medication_name=item,

            )

        )

    # ======================================================
    # SAVE ALLERGY INFORMATION
    # ======================================================

    # If the explicitly confirmed status is unknown,
    # the allergy list remains empty while the status
    # is stored as "unknown".
    #
    # Unknown must never be interpreted as no allergies.

    for item in request.allergies.items:

        db.add(

            PatientAllergy(

                visit_id=visit.id,

                allergen=item,

            )

        )

    # ======================================================
    # UPDATE WORKFLOW STATUS
    # ======================================================

    now = utc_now()

    visit.status = "awaiting_review"

    session.status = "confirmed"

    session.confirmed_at = now

    # ------------------------------------------------------
    # Remove temporary conversational information
    # after confirmed records have been persisted.
    # ------------------------------------------------------

    session.draft_data = {

        "synthetic": True,

        "version": current_version(session) + 1,

        "patient_confirmed": True,

        "clinical_verification": "pending",

    }

    # ------------------------------------------------------
    # Revoke patient-specific intake access
    # ------------------------------------------------------

    access.revoked_at = now

    # ======================================================
    # AUDIT PATIENT CONFIRMATION
    # ======================================================

    audit_event(

        db,

        "INTAKE_CONFIRMED",

        "patient_visit",

        visit.id,

        event_data={

            "kiosk_id": session.kiosk_id,

            "clinical_verification": "pending",

        },

    )

    db.flush()

    # ======================================================
    # RETURN CONFIRMATION
    # ======================================================

    return {

        "visit_code": visit.visit_code,

        "status": visit.status,

        "patient_confirmed": True,

        "clinical_verification": "pending",

        "message": (

            "Information submitted for staff review. "
            "This does not confirm an appointment "
            "or establish that waiting is medically safe."

        ),

    }


# ==========================================================
# IMMEDIATE HUMAN STAFF ASSISTANCE
# ==========================================================

def request_staff_help(
    db: Session,
    session: IntakeSession,
    access: IntakeAccess,
    visit: PatientVisit,
    reported_message: str | None = None,
) -> dict:

    now = utc_now()

    # ======================================================
    # INTERRUPT ROUTINE PATIENT INTAKE
    # ======================================================

    # Clinical staff determine actual medical priority.
    # The AI does not make an autonomous diagnosis.

    visit.status = "urgent_handoff"

    session.status = "abandoned"

    session.confirmed_at = None

    session.draft_data = {

        "synthetic": True,

        "version": current_version(session) + 1,

        "handoff_requested": True,

        "reported_message": reported_message,

        "clinical_verification": "pending",

    }

    # ======================================================
    # REVOKE ROUTINE INTAKE ACCESS
    # ======================================================

    access.revoked_at = now

    # ======================================================
    # IDENTIFY ACTIVE CLINICAL ASSISTANTS
    # ======================================================

    assistants = db.scalars(

        select(User)

        .join(

            Role,

            Role.id == User.role_id,

        )

        .where(

            Role.code == "clinical_assistant",

            User.is_active.is_(True),

        )

    ).all()

    # ======================================================
    # CREATE STAFF NOTIFICATION RECORDS
    # ======================================================

    for assistant in assistants:

        db.add(

            Notification(

                visit_id=visit.id,

                recipient_user_id=assistant.id,

                notification_type="urgent_handoff",

                message=(

                    "Immediate staff assistance requested "
                    "at a patient intake kiosk."

                ),

            )

        )

    # ======================================================
    # AUDIT IMMEDIATE STAFF HELP REQUEST
    # ======================================================

    audit_event(

        db,

        "IMMEDIATE_STAFF_HELP_REQUESTED",

        "patient_visit",

        visit.id,

        event_data={

            "kiosk_id": session.kiosk_id,

            "notification_records": len(assistants),

        },

    )

    db.flush()

    # ======================================================
    # RETURN IMMEDIATE ASSISTANCE RESPONSE
    # ======================================================

    return {

        "visit_code": visit.visit_code,

        "status": "urgent_handoff",

        "clinical_priority": "unassigned",

        "staff_notification_records": len(assistants),

        "message": (

            "Stop the kiosk intake and alert nearby "
            "clinical staff immediately. Do not wait "
            "for a chatbot response or appointment."

        ),

    }


# ==========================================================
# ADMINISTRATIVE KIOSK RESET
# ==========================================================

def reset_kiosk(
    db: Session,
    kiosk_code: str,
    actor_user_id: int,
) -> dict:

    # ======================================================
    # VALIDATE AND LOCK KIOSK
    # ======================================================

    kiosk = db.scalar(

        select(Kiosk)

        .where(

            Kiosk.kiosk_code == kiosk_code

        )

        .with_for_update()

    )

    if kiosk is None:

        raise HTTPException(

            status_code=404,

            detail="Kiosk not found.",

        )

    # ======================================================
    # RETRIEVE ACTIVE INTAKE SESSION
    # ======================================================

    session = db.scalar(

        select(IntakeSession)

        .where(

            IntakeSession.kiosk_id == kiosk.id,

            IntakeSession.status == "in_progress",

        )

        .with_for_update()

    )

    # Kiosk does not have an active intake.

    if session is None:

        return {

            "kiosk_code": kiosk_code,

            "reset": False,

        }

    # ======================================================
    # VALIDATE ASSOCIATED PATIENT VISIT
    # ======================================================

    visit = db.get(

        PatientVisit,

        session.visit_id,

        with_for_update=True,

    )

    # Administrative reset must never cancel an
    # urgent handoff or completed clinical record.

    if (

        visit is None

        or visit.status != "intake"

    ):

        raise conflict(

            "Clinical workflow requires staff review."

        )

    # ======================================================
    # RETRIEVE PATIENT ACCESS RECORD
    # ======================================================

    access = db.scalar(

        select(IntakeAccess)

        .where(

            IntakeAccess.intake_session_id
            == session.id

        )

        .with_for_update()

    )

    # ======================================================
    # CLOSE ABANDONED INTAKE SESSION
    # ======================================================

    session.status = "abandoned"

    session.confirmed_at = None

    session.draft_data = {

        "synthetic": True,

        "reset_by_staff": True,

    }

    visit.status = "cancelled"

    # ======================================================
    # REVOKE PATIENT ACCESS
    # ======================================================

    if access is not None:

        access.revoked_at = utc_now()

    # ======================================================
    # AUDIT ADMINISTRATIVE KIOSK RESET
    # ======================================================

    audit_event(

        db,

        "KIOSK_INTAKE_RESET",

        "kiosk",

        kiosk.id,

        actor_user_id=actor_user_id,

    )

    # ======================================================
    # RETURN RESET RESULT
    # ======================================================

    return {

        "kiosk_code": kiosk_code,

        "reset": True,

    }
