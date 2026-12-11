from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_root_endpoint():

    response = client.get("/")

    assert response.status_code == 200

    data = response.json()

    assert data["deployment"] == "local"

    assert data["poc_mode"] is True

    assert data["synthetic_data_only"] is True

    assert data["clinical_use"] is False


def test_health_endpoint():

    response = client.get("/health")

    assert response.status_code == 200

    assert response.json()["status"] == "healthy"


def test_readiness_success():

    with (
        patch(
            "app.api.v1.health.check_database_connection",
            return_value=True,
        ),

        patch(
            "app.api.v1.health.llm_service.health_check",
            return_value=True,
        ),
    ):

        response = client.get("/ready")

        assert response.status_code == 200

        assert response.json()["status"] == "ready"


def test_database_unavailable():

    with (
        patch(
            "app.api.v1.health.check_database_connection",
            return_value=False,
        ),

        patch(
            "app.api.v1.health.llm_service.health_check",
            return_value=True,
        ),
    ):

        response = client.get("/ready")

        assert response.status_code == 503

        assert (
            response.json()["services"]["postgresql"]
            == "unavailable"
        )


def test_ollama_unavailable():

    with (
        patch(
            "app.api.v1.health.check_database_connection",
            return_value=True,
        ),

        patch(
            "app.api.v1.health.llm_service.health_check",
            return_value=False,
        ),
    ):

        response = client.get("/ready")

        assert response.status_code == 503

        assert (
            response.json()["services"]["ollama"]
            == "unavailable"
        )


def test_security_headers():

    response = client.get("/health")

    assert (
        response.headers["X-Content-Type-Options"]
        == "nosniff"
    )

    assert (
        response.headers["Cache-Control"]
        == "no-store"
    )


def test_untrusted_host():

    response = client.get(

        "/health",

        headers={
            "Host": "untrusted.example"
        },
    )

    assert response.status_code == 400