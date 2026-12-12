"""
MediAgent Hospital AI

Phase 1: Local Infrastructure
Phase 2: Hospital Database Architecture
Phase 3: Authentication and RBAC
Phase 4: Conversational Patient Intake
Phase 5: Clinical Screening and Doctor Acceptance
Phase 6: Calendar Management and Scheduling Negotiation
Phase 7: LangGraph Human-in-the-Loop Orchestration
"""

from fastapi import FastAPI

from app import main_phase2
from app.api.demo_assistant import router as demo_assistant_router

from app.api.hospital import (
    router as hospital_router,
)

from app.api.scheduling import (
    router as scheduling_router,
)


# ==========================================================
# API REGISTRATION
# ==========================================================

def register_hospital_routes(
    application: FastAPI,
) -> FastAPI:

    application.include_router(
        hospital_router
    )

    application.include_router(
        scheduling_router
    )

    application.include_router(demo_assistant_router)

    return application


# ==========================================================
# APPLICATION FACTORY
# ==========================================================

def create_app(
    *args,
    **kwargs,
) -> FastAPI:

    application = main_phase2.create_app(
        *args,
        **kwargs,
    )

    return register_hospital_routes(
        application
    )


# ==========================================================
# FASTAPI APPLICATION
# ==========================================================

app = register_hospital_routes(
    main_phase2.app
)


# ==========================================================
# EXISTING APPLICATION COMPONENTS
# ==========================================================

def __getattr__(name: str):

    return getattr(
        main_phase2,
        name,
    )