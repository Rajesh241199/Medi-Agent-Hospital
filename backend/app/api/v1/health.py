from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core.config import settings

from app.database.connection import (
    check_database_connection,
)

from app.services.llm_service import llm_service


router = APIRouter(
    tags=["Health"]
)


# ==================================================
# LIVENESS
# ==================================================

@router.get("/health")
def health():

    return {
        "status": "healthy",
        "application": settings.app_name,
        "version": settings.app_version,
        "environment": settings.app_env,
        "poc_mode": settings.poc_mode,
        "synthetic_data_only": settings.synthetic_data_only,
    }


# ==================================================
# READINESS
# ==================================================

@router.get("/ready")
def readiness():

    database_ready = check_database_connection()

    ollama_ready = llm_service.health_check()

    ready = database_ready and ollama_ready

    return JSONResponse(

        status_code=200 if ready else 503,

        content={

            "status": "ready" if ready else "not_ready",

            "services": {

                "postgresql": (
                    "available"
                    if database_ready
                    else "unavailable"
                ),

                "ollama": (
                    "model_available"
                    if ollama_ready
                    else "unavailable"
                ),
            },

            "model": settings.ollama_model,

            "deployment": "local",

            "poc_mode": True,
        },
    )