"""Side-effect-free helpers bound to an authorized synthetic intake session."""
from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel, StringConstraints
from sqlalchemy.orm import Session

from app.api.hospital import ProtectedRoute, get_db, get_intake_token, get_token
from app.core.hospital_security import authenticate, throttle
from app.services.demo_knowledge import answer_demo_question
from app.services.demo_voice import MAX_AUDIO_BYTES, transcribe_demo_audio
from app.services.intake_service import get_active_intake

router = APIRouter(prefix="/api/v1", route_class=ProtectedRoute, tags=["Synthetic Demo"])


class DemoQuestion(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]


def authorize_demo(db: Session, token: str, session_code: str, intake_token: str, action: str):
    with db.begin():
        principal = authenticate(db, token, expected_kind="kiosk")
        get_active_intake(db, principal, session_code, intake_token)
        throttle(f"demo-{action}:{principal.kiosk_id}", limit=12)


@router.post("/intake/{session_code}/demo-voice")
def voice(
    session_code: str,
    audio: UploadFile = File(...),
    token: str = Depends(get_token),
    intake_token: str = Depends(get_intake_token),
    db: Session = Depends(get_db),
):
    authorize_demo(db, token, session_code, intake_token, "voice")
    return {"transcript": transcribe_demo_audio(audio.file.read(MAX_AUDIO_BYTES + 1))}


@router.post("/intake/{session_code}/demo-knowledge")
def knowledge(
    session_code: str,
    payload: DemoQuestion,
    token: str = Depends(get_token),
    intake_token: str = Depends(get_intake_token),
    db: Session = Depends(get_db),
):
    authorize_demo(db, token, session_code, intake_token, "knowledge")
    return answer_demo_question(payload.question)