import logging

from collections.abc import Generator

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Request,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
)

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.hospital_security import (
    audit_event,
    authenticate,
    create_auth_session,
    forbidden,
    require_roles,
    rotate_refresh_token,
    throttle,
    token_digest,
    unauthorized,
    utc_now,
    verify_password,
)

from app.database.connection import SessionLocal
from app.database.connection import get_db

from app.models import (
    Appointment,
    AppointmentSlot,
    ApprovalRequest,
    AuthSession,
    Department,
    Doctor,
    IntakeSession,
    Kiosk,
    KioskCredential,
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
    IntakeMessageRequest,
    KioskLogin,
    RefreshRequest,
    StaffLogin,
    StartIntakeRequest,
)

from app.services.patient_extraction import (
    extract_patient,
)

from app.services.intake_service import (
    confirm_intake,
    get_active_intake,
    needs_staff_help,
    prepare_message,
    present_draft,
    request_staff_help,
    reset_kiosk,
    save_extraction,
    start_intake,
)


logger = logging.getLogger(__name__)

bearer = HTTPBearer(auto_error=False)


# ==========================================================
# PROTECT SENSITIVE HTTP RESPONSES
# ==========================================================

class ProtectedRoute(APIRoute):
    def get_route_handler(self):
        original_handler = super().get_route_handler()

        async def handler(request: Request):
            try:
                response = await original_handler(
                    request
                )

            except RequestValidationError:
                # Avoid echoing submitted passwords,
                # tokens or patient information.

                response = JSONResponse(
                    status_code=422,
                    content={
                        "detail": "Invalid request fields."
                    },
                )

            except HTTPException as exc:
                response = JSONResponse(
                    status_code=exc.status_code,
                    content={"detail": exc.detail},
                    headers=exc.headers,
                )

            response.headers[
                "Cache-Control"
            ] = "no-store"

            response.headers[
                "Pragma"
            ] = "no-cache"

            return response

        return handler


router = APIRouter(
    prefix="/api/v1",
    route_class=ProtectedRoute,
)


# ==========================================================
# DATABASE DEPENDENCY
# ==========================================================

def get_db() -> Generator[Session, None, None]:
    if (
        not settings.poc_mode
        or not settings.synthetic_data_only
        or settings.db_name not in {
            "mediagent_hospital",
            "mediagent_hospital_test",
        }
    ):
        raise HTTPException(
            status_code=503,
            detail="Synthetic POC configuration required.",
        )

    with SessionLocal() as db:
        with db.begin():
            actual = db.scalar(
                text("SELECT current_database()")
            )

            if actual != settings.db_name:
                raise HTTPException(
                    status_code=503,
                    detail="Database configuration mismatch.",
                )

        yield db


def get_token(
    credentials: HTTPAuthorizationCredentials | None = (
        Depends(bearer)
    ),
) -> str:
    if credentials is None:
        raise unauthorized()

    if len(credentials.credentials) > 4096:
        raise unauthorized()

    return credentials.credentials


def get_intake_token(
    token: str = Header(
        alias="X-Intake-Token",
        min_length=32,
        max_length=200,
    ),
) -> str:
    return token


def request_origin(request: Request) -> str:
    return (
        request.client.host
        if request.client
        else "local"
    )


# ==========================================================
# PHASE 3 - STAFF LOGIN
# ==========================================================

@router.post("/auth/login", tags=["Authentication"])
def staff_login(
    payload: StaffLogin,
    request: Request,
    db: Session = Depends(get_db),
):
    throttle(
        f"staff-login-ip:{request_origin(request)}",
        limit=30,
    )

    throttle(
        "staff-login-user:"
        + token_digest(payload.username.casefold()),
        limit=5,
    )

    with db.begin():
        user = db.scalar(
            select(User)
            .where(
                User.username == payload.username
            )
            .with_for_update()
        )

        valid = verify_password(
            payload.password.get_secret_value(),
            user.password_hash if user else None,
        )

        if not valid or user is None or not user.is_active:
            logger.warning(
                "Staff authentication failed"
            )
            raise unauthorized()

        role = db.get(Role, user.role_id)

        if role is None:
            raise unauthorized()

        result = create_auth_session(
            db,
            user_id=user.id,
        )

        audit_event(
            db,
            "STAFF_LOGIN",
            "user",
            user.id,
            actor_user_id=user.id,
        )

        return {
            **result,
            "role": role.code,
            "username": user.username,
        }


# ==========================================================
# KIOSK AUTHENTICATION
# ==========================================================

@router.post(
    "/auth/kiosk/login",
    tags=["Authentication"],
)
def kiosk_login(
    payload: KioskLogin,
    request: Request,
    db: Session = Depends(get_db),
):
    throttle(
        f"kiosk-login-ip:{request_origin(request)}",
        limit=30,
    )

    throttle(
        "kiosk-login-device:"
        + token_digest(payload.kiosk_code),
        limit=5,
    )

    with db.begin():
        kiosk = db.scalar(
            select(Kiosk)
            .where(
                Kiosk.kiosk_code == payload.kiosk_code
            )
            .with_for_update()
        )

        credential = None

        if kiosk is not None:
            credential = db.scalar(
                select(KioskCredential).where(
                    KioskCredential.kiosk_id == kiosk.id
                )
            )

        valid = verify_password(
            payload.password.get_secret_value(),
            (
                credential.password_hash
                if credential
                else None
            ),
        )

        if (
            not valid
            or kiosk is None
            or kiosk.status != "active"
            or credential is None
            or not credential.is_active
        ):
            raise unauthorized()

        result = create_auth_session(
            db,
            kiosk_id=kiosk.id,
        )

        audit_event(
            db,
            "KIOSK_LOGIN",
            "kiosk",
            kiosk.id,
        )

        return {
            **result,
            "kiosk_code": kiosk.kiosk_code,
        }


# ==========================================================
# REFRESH TOKEN ROTATION
# ==========================================================

@router.post(
    "/auth/refresh",
    tags=["Authentication"],
)
def refresh_access(
    payload: RefreshRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    throttle(
        f"refresh:{request_origin(request)}",
        limit=30,
    )

    with db.begin():
        return rotate_refresh_token(
            db,
            payload.refresh_token.get_secret_value(),
        )


# ==========================================================
# CURRENT STAFF IDENTITY
# ==========================================================

@router.get(
    "/auth/me",
    tags=["Authentication"],
)
def current_staff(
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):
    with db.begin():
        principal = authenticate(
            db,
            token,
            expected_kind="staff",
        )

        user = db.get(User, principal.user_id)

        return {
            "user_id": user.id,
            "username": user.username,
            "full_name": user.full_name,
            "role": principal.role,
        }


# ==========================================================
# LOGOUT
# ==========================================================

@router.post(
    "/auth/logout",
    tags=["Authentication"],
)
def logout(
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):
    with db.begin():
        principal = authenticate(db, token)

        session = db.get(
            AuthSession,
            principal.session_id,
        )

        session.revoked_at = utc_now()

        audit_event(
            db,
            "AUTH_LOGOUT",
            "auth_session",
            session.id,
            actor_user_id=principal.user_id,
        )

        return {"logged_out": True}


# ==========================================================
# ROLE-PROTECTED OPERATIONAL STATISTICS
# ==========================================================

@router.get(
    "/staff/operations",
    tags=["Hospital Staff"],
)
def operations(
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):
    with db.begin():
        principal = authenticate(
            db,
            token,
            expected_kind="staff",
        )

        require_roles(
            principal,
            "admin",
            "receptionist",
        )

        counts = {}

        for name, model in (
            ("patients", Patient),
            ("doctors", Doctor),
            ("departments", Department),
            ("slots", AppointmentSlot),
            ("appointments", Appointment),
        ):
            counts[name] = db.scalar(
                select(func.count())
                .select_from(model)
            )

        return counts


# ==========================================================
# PHASE 4 - START PATIENT INTAKE
# ==========================================================

@router.post(
    "/intake/start",
    status_code=201,
    tags=["Patient Intake"],
)
def begin_patient_intake(
    payload: StartIntakeRequest,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):
    with db.begin():
        principal = authenticate(
            db,
            token,
            expected_kind="kiosk",
        )

        throttle(
            f"intake-start:{principal.kiosk_id}",
            limit=10,
        )

        return start_intake(
            db,
            principal,
            payload,
        )


# ==========================================================
# READ CURRENT INTAKE DRAFT
# ==========================================================

@router.get(
    "/intake/{session_code}",
    tags=["Patient Intake"],
)
def read_intake(
    session_code: str,
    token: str = Depends(get_token),
    intake_token: str = Depends(get_intake_token),
    db: Session = Depends(get_db),
):
    with db.begin():
        principal = authenticate(
            db,
            token,
            expected_kind="kiosk",
        )

        session, _, _ = get_active_intake(
            db,
            principal,
            session_code,
            intake_token,
        )

        return present_draft(session)


# ==========================================================
# CONVERSATIONAL PATIENT INTAKE
# ==========================================================

@router.post(
    "/intake/{session_code}/message",
    tags=["Patient Intake"],
)
def intake_message(
    session_code: str,
    payload: IntakeMessageRequest,
    token: str = Depends(get_token),
    intake_token: str = Depends(get_intake_token),
    db: Session = Depends(get_db),
):
    # Short database transaction before LLM inference.

    with db.begin():
        principal = authenticate(
            db,
            token,
            expected_kind="kiosk",
        )

        session, access, visit = get_active_intake(
            db,
            principal,
            session_code,
            intake_token,
        )

        # Safety screening runs before the local LLM.

        if needs_staff_help(payload.message):
            return request_staff_help(
                db,
                session,
                access,
                visit,
                reported_message=payload.message,
            )

        throttle(
            f"intake-message:{principal.session_id}",
            limit=30,
        )

        combined, version = prepare_message(
            session,
            payload.message,
            payload.version,
        )

        language = session.language

    # The database transaction is now closed.
    # Never hold database locks while Ollama generates.

    suggested = None

    if language == "en":
        try:
            extraction = extract_patient(combined)

            suggested = extraction.model_dump(
                include={
                    "complaint",
                    "symptom_duration",
                    "medical_history",
                    "medications",
                    "allergies",
                }
            )

        except Exception as exc:
            logger.warning(
                "Intake extraction unavailable: %s",
                type(exc).__name__,
            )

    # Tamil is reserved for the later multilingual phase.
    # Manual structured entry remains available.

    # Re-authenticate and check session version before
    # saving the result of the potentially slow LLM call.

    with db.begin():
        principal = authenticate(
            db,
            token,
            expected_kind="kiosk",
        )

        session, _, _ = get_active_intake(
            db,
            principal,
            session_code,
            intake_token,
        )

        return save_extraction(
            session,
            version,
            suggested,
        )


# ==========================================================
# EXPLICIT PATIENT CONFIRMATION
# ==========================================================

@router.post(
    "/intake/{session_code}/confirm",
    tags=["Patient Intake"],
)
def complete_patient_intake(
    session_code: str,
    payload: ConfirmIntakeRequest,
    token: str = Depends(get_token),
    intake_token: str = Depends(get_intake_token),
    db: Session = Depends(get_db),
):
    with db.begin():
        principal = authenticate(
            db,
            token,
            expected_kind="kiosk",
        )

        session, access, visit = get_active_intake(
            db,
            principal,
            session_code,
            intake_token,
        )

        reported_text = " ".join(
            [
                payload.complaint,
                payload.symptom_duration or "",
            ]
        )

        if needs_staff_help(reported_text):
            return request_staff_help(
                db,
                session,
                access,
                visit,
                reported_message=reported_text,
            )

        return confirm_intake(
            db,
            session,
            access,
            visit,
            payload,
        )


# ==========================================================
# IMMEDIATE HUMAN ASSISTANCE
# ==========================================================

@router.post(
    "/intake/{session_code}/staff-help",
    tags=["Patient Intake"],
)
def immediate_staff_help(
    session_code: str,
    token: str = Depends(get_token),
    intake_token: str = Depends(get_intake_token),
    db: Session = Depends(get_db),
):
    with db.begin():
        principal = authenticate(
            db,
            token,
            expected_kind="kiosk",
        )

        session, access, visit = get_active_intake(
            db,
            principal,
            session_code,
            intake_token,
        )

        return request_staff_help(
            db,
            session,
            access,
            visit,
        )


# ==========================================================
# CLINICAL ASSISTANT INTAKE QUEUE
# ==========================================================

@router.get(
    "/staff/intake-queue",
    tags=["Hospital Staff"],
)
def clinical_intake_queue(
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):
    with db.begin():
        principal = authenticate(
            db,
            token,
            expected_kind="staff",
        )

        require_roles(
            principal,
            "clinical_assistant",
        )

        result = []

        # Separate urgent handoff records from
        # ordinary confirmed intake requests.

        for status in (
            "urgent_handoff",
            "awaiting_review",
        ):
            visits = db.scalars(
                select(PatientVisit)
                .where(
                    PatientVisit.status == status
                )
                .order_by(PatientVisit.created_at)
                .limit(50)
            ).all()

            result.extend(
                {
                    "visit_code": visit.visit_code,
                    "status": visit.status,
                    "created_at": visit.created_at,
                }
                for visit in visits
            )

        return {"visits": result}


# ==========================================================
# AUTHORIZED CLINICAL VISIT DETAILS
# ==========================================================

@router.get(
    "/staff/visits/{visit_code}",
    tags=["Hospital Staff"],
)
def clinical_visit_details(
    visit_code: str,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):
    with db.begin():
        principal = authenticate(
            db,
            token,
            expected_kind="staff",
        )

        require_roles(
            principal,
            "doctor",
            "clinical_assistant",
        )

        visit = db.scalar(
            select(PatientVisit).where(
                PatientVisit.visit_code == visit_code
            )
        )

        if visit is None:
            raise HTTPException(
                status_code=404,
                detail="Visit not available.",
            )

        # Doctors can read only visits linked to an
        # appointment approval assigned to that doctor.

        if principal.role == "doctor":
            assigned = db.scalar(
                select(ApprovalRequest.id)
                .join(
                    Doctor,
                    Doctor.id
                    == ApprovalRequest.doctor_id,
                )
                .where(
                    ApprovalRequest.visit_id
                    == visit.id,
                    Doctor.user_id
                    == principal.user_id,
                    ApprovalRequest.decision.in_(
                        ["pending", "approved"]
                    ),
                )
                .limit(1)
            )

            if assigned is None:
                raise HTTPException(
                    status_code=404,
                    detail="Visit not available.",
                )

        intake = db.scalar(
            select(IntakeSession)
            .where(
                IntakeSession.visit_id == visit.id,
                IntakeSession.status.in_(
                    ["confirmed", "abandoned"]
                ),
            )
            .order_by(IntakeSession.id.desc())
            .limit(1)
        )

        if (
            intake is None
            or (
                intake.status != "confirmed"
                and visit.status != "urgent_handoff"
            )
        ):
            raise HTTPException(
                status_code=404,
                detail="Visit not available.",
            )

        patient = db.get(
            Patient,
            visit.patient_id,
        )

        history = db.scalars(
            select(MedicalHistory.condition_name)
            .where(
                MedicalHistory.visit_id == visit.id
            )
        ).all()

        medications = db.scalars(
            select(PatientMedication.medication_name)
            .where(
                PatientMedication.visit_id == visit.id
            )
        ).all()

        allergies = db.scalars(
            select(PatientAllergy.allergen)
            .where(
                PatientAllergy.visit_id == visit.id
            )
        ).all()

        audit_event(
            db,
            "CLINICAL_INTAKE_ACCESSED",
            "patient_visit",
            visit.id,
            actor_user_id=principal.user_id,
        )

        return {
            "visit_code": visit.visit_code,
            "patient_code": patient.patient_code,
            "patient_name": patient.full_name,
            "date_of_birth": patient.date_of_birth,
            "status": visit.status,
            "complaint": visit.complaint,
            "symptom_duration": visit.symptom_duration,
            "medical_history": {
                "status": visit.medical_history_status,
                "items": list(history),
            },
            "medications": {
                "status": visit.medication_status,
                "items": list(medications),
            },
            "allergies": {
                "status": visit.allergy_status,
                "items": list(allergies),
            },
            "patient_confirmed": (
                intake.status == "confirmed"
            ),
            "clinical_verification": "pending",
            "reported_handoff_message": (
                (intake.draft_data or {}).get(
                    "reported_message"
                )
                if visit.status == "urgent_handoff"
                else None
            ),
        }


# ==========================================================
# STAFF NOTIFICATIONS
# ==========================================================

@router.get(
    "/staff/notifications",
    tags=["Hospital Staff"],
)
def staff_notifications(
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):
    with db.begin():
        principal = authenticate(
            db,
            token,
            expected_kind="staff",
        )

        records = db.scalars(
            select(Notification)
            .where(
                Notification.recipient_user_id
                == principal.user_id
            )
            .order_by(
                Notification.created_at.desc()
            )
            .limit(100)
        ).all()

        return {
            "notifications": [
                {
                    "id": item.id,
                    "type": item.notification_type,
                    "message": item.message,
                    "visit_id": item.visit_id,
                    "acknowledged_at": (
                        item.acknowledged_at
                    ),
                }
                for item in records
            ]
        }


@router.post(
    "/staff/notifications/{notification_id}/ack",
    tags=["Hospital Staff"],
)
def acknowledge_notification(
    notification_id: int,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):
    with db.begin():
        principal = authenticate(
            db,
            token,
            expected_kind="staff",
        )

        notification = db.scalar(
            select(Notification)
            .where(
                Notification.id == notification_id,
                Notification.recipient_user_id
                == principal.user_id,
            )
            .with_for_update()
        )

        if notification is None:
            raise HTTPException(
                status_code=404,
                detail="Notification not available.",
            )

        if notification.acknowledged_at is None:
            notification.acknowledged_at = utc_now()

            audit_event(
                db,
                "NOTIFICATION_ACKNOWLEDGED",
                "notification",
                notification.id,
                actor_user_id=principal.user_id,
            )

        return {
            "acknowledged": True,
            "notice": (
                "Acknowledgement does not complete "
                "the clinical assessment."
            ),
        }


# ==========================================================
# ADMINISTRATIVE KIOSK RESET
# ==========================================================

@router.post(
    "/staff/kiosks/{kiosk_code}/reset",
    tags=["Hospital Staff"],
)
def administrative_kiosk_reset(
    kiosk_code: str,
    token: str = Depends(get_token),
    db: Session = Depends(get_db),
):
    with db.begin():
        principal = authenticate(
            db,
            token,
            expected_kind="staff",
        )

        require_roles(
            principal,
            "admin",
            "receptionist",
        )

        return reset_kiosk(
            db,
            kiosk_code,
            principal.user_id,
        )
# ==========================================================
# KIOSK IDENTITY VERIFICATION
# ==========================================================

@router.get("/auth/kiosk/me")
def kiosk_identity(
    db=Depends(get_db),
    token: str = Depends(get_token),
):
    """
    Verify the authenticated kiosk session.

    Staff accounts cannot access this endpoint.
    Kiosk accounts remain restricted from staff endpoints.
    """

    authenticate(
        db,
        token,
        expected_kind="kiosk",
    )

    return {
        "principal_type": "kiosk",
        "role": "kiosk",
        "display_name": "Authorized Patient Kiosk",
    }