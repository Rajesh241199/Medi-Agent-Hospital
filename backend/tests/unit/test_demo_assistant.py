from fastapi.testclient import TestClient
import pytest

from app.api import demo_assistant
from app.main import app
from app.services import demo_knowledge, demo_voice


def test_no_match_does_not_call_ollama(monkeypatch):
    def unexpected(*args):
        pytest.fail("Out-of-guide questions must not reach Ollama")
    monkeypatch.setattr(demo_knowledge.llm_service, "generate_structured", unexpected)
    assert demo_knowledge.answer_demo_question("What is the parking fee?")["source"] is None


def test_only_returns_verbatim_document_content(monkeypatch):
    monkeypatch.setattr(
        demo_knowledge.llm_service, "generate_structured",
        lambda *args: demo_knowledge.PassageChoice(passage=0),
    )
    result = demo_knowledge.answer_demo_question("Where do I check in?")
    assert result["source"] == "Synthetic Visitor Guide: Reception check-in"
    assert result["answer"].startswith("For the synthetic outpatient demo, check in")
    monkeypatch.setattr(
        demo_knowledge.llm_service, "generate_structured",
        lambda *args: demo_knowledge.PassageChoice(passage=99),
    )
    assert demo_knowledge.answer_demo_question("Where do I check in?")["source"] is None


def test_large_voice_input_never_loads_model(monkeypatch):
    def unexpected():
        pytest.fail("Oversized clips must not reach the model")
    monkeypatch.setattr(demo_voice, "load_model", unexpected)
    with pytest.raises(Exception) as error:
        demo_voice.transcribe_demo_audio(b"0" * (demo_voice.MAX_AUDIO_BYTES + 1))
    assert error.value.status_code == 413


def test_demo_routes_reject_requests_without_tokens():
    with TestClient(app) as client:
        root = "/api/v1/intake/INT-DEMO"
        assert client.post(root + "/demo-knowledge", json={"question": "Where do I check in?"}).status_code == 401
        assert client.post(root + "/demo-voice", files={"audio": ("test.webm", b"clip")}).status_code == 401


def test_demo_upload_and_question_routes(monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, demo_assistant.get_db, lambda: object())
    def verify(db, token, code, intake, action):
        assert (token, code, intake) == ("staff-or-kiosk-demo-token", "INT-DEMO", "12345678901234567890123456789012")
    monkeypatch.setattr(demo_assistant, "authorize_demo", verify)
    monkeypatch.setattr(demo_assistant, "transcribe_demo_audio", lambda audio: audio.decode())
    monkeypatch.setattr(demo_assistant, "answer_demo_question", lambda question: {"answer": question, "source": "demo"})
    headers = {"Authorization": "Bearer staff-or-kiosk-demo-token", "X-Intake-Token": "12345678901234567890123456789012"}
    with TestClient(app) as client:
        root = "/api/v1/intake/INT-DEMO"
        assert client.post(root + "/demo-voice", files={"audio": ("test.webm", b"synthetic")}, headers=headers).json() == {"transcript": "synthetic"}
        assert client.post(root + "/demo-knowledge", json={"question": "Where do I check in?"}, headers=headers).json()["source"] == "demo"