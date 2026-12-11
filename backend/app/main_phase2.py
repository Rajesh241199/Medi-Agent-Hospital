from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

from fastapi.responses import JSONResponse

from fastapi.exceptions import RequestValidationError

from fastapi.middleware.cors import CORSMiddleware

from fastapi.concurrency import run_in_threadpool

from starlette.middleware.trustedhost import (
    TrustedHostMiddleware,
)

from app.core.config import (
    settings,
    PROJECT_ROOT,
)

from app.core.logging import (
    configure_logging,
    get_logger,
)

from app.core.exceptions import AppException

from app.database.connection import (
    check_database_connection,
    close_database_connections,
)

from app.services.llm_service import llm_service

from app.api.v1.health import router as health_router
from app.api.hospital import router as hospital_router


logger = get_logger(__name__)


# ==================================================
# APPLICATION LIFECYCLE
# ==================================================

@asynccontextmanager
async def lifespan(app: FastAPI):

    configure_logging(

        log_level=settings.log_level,

        log_directory=PROJECT_ROOT / "logs",
    )

    logger.info(
        "Starting MediAgent Hospital AI"
    )

    logger.info(
        "Local synthetic-data POC mode enabled"
    )

    database_ready = await run_in_threadpool(
        check_database_connection
    )

    if database_ready:

        logger.info(
            "PostgreSQL connection successful"
        )

    else:

        logger.warning(
            "PostgreSQL unavailable at startup"
        )

    ollama_ready = await run_in_threadpool(
        llm_service.health_check
    )

    if ollama_ready:

        logger.info(
            "Local Ollama model available: %s",
            settings.ollama_model,
        )

    else:

        logger.warning(
            "Configured local Ollama model unavailable"
        )

    logger.info(
        "Application startup completed"
    )

    try:

        yield

    finally:

        await run_in_threadpool(
            close_database_connections
        )

        logger.info(
            "MediAgent Hospital AI stopped"
        )


# ==================================================
# FASTAPI APPLICATION
# ==================================================

app = FastAPI(

    title=settings.app_name,

    version=settings.app_version,

    description=(
        "Local proof of concept for intelligent hospital "
        "patient intake, clinical review, appointment "
        "coordination and operational analytics. "
        "Synthetic data only. Not for clinical use."
    ),

    debug=False,

    lifespan=lifespan,
)


# ==================================================
# SECURITY MIDDLEWARE
# ==================================================

app.add_middleware(

    TrustedHostMiddleware,

    allowed_hosts=[

        "localhost",

        "127.0.0.1",

        "testserver",
    ],
)


app.add_middleware(

    CORSMiddleware,

    allow_origins=[
        settings.frontend_url,
    ],

    allow_credentials=False,

    allow_methods=[

        "GET",

        "POST",

        "PUT",

        "PATCH",

        "DELETE",

        "OPTIONS",
    ],

    allow_headers=[

        "Authorization",

        "Content-Type",

        "X-Request-ID",
    ],
)


@app.middleware("http")
async def security_headers(
    request: Request,
    call_next,
):

    response = await call_next(request)

    response.headers["X-Content-Type-Options"] = "nosniff"

    response.headers["X-Frame-Options"] = "DENY"

    response.headers["Referrer-Policy"] = "no-referrer"

    response.headers["Cache-Control"] = "no-store"

    return response


# ==================================================
# APPLICATION EXCEPTION HANDLER
# ==================================================

@app.exception_handler(AppException)
async def handle_application_exception(
    request: Request,
    exc: AppException,
):

    logger.warning(
        "Application error: %s",
        exc.error_code,
    )

    return JSONResponse(

        status_code=exc.status_code,

        content={

            "error_code": exc.error_code,

            "message": exc.message,
        },
    )


# ==================================================
# VALIDATION EXCEPTION HANDLER
# ==================================================

@app.exception_handler(RequestValidationError)
async def handle_validation_exception(
    request: Request,
    exc: RequestValidationError,
):

    return JSONResponse(

        status_code=422,

        content={

            "error_code": "VALIDATION_ERROR",

            "message": (
                "Invalid or missing request fields."
            ),
        },
    )


# ==================================================
# UNEXPECTED EXCEPTION HANDLER
# ==================================================

@app.exception_handler(Exception)
async def handle_unexpected_exception(
    request: Request,
    exc: Exception,
):

    logger.error(
        "Unexpected application error: %s",
        type(exc).__name__,
    )

    return JSONResponse(

        status_code=500,

        content={

            "error_code": "INTERNAL_SERVER_ERROR",

            "message": (
                "An unexpected application error occurred."
            ),
        },
    )


# ==================================================
# ROOT ENDPOINT
# ==================================================

@app.get("/", tags=["Application"])
def root():

    return {

        "application": settings.app_name,

        "version": settings.app_version,

        "hospital": settings.hospital_name,

        "deployment": "local",

        "poc_mode": True,

        "synthetic_data_only": True,

        "clinical_use": False,

        "documentation": "/docs",

        "health": "/health",

        "readiness": "/ready",

        "message": (
            "MediAgent Hospital AI foundation is running."
        ),
    }


# ==================================================
# API ROUTERS
# ==================================================

app.include_router(health_router)