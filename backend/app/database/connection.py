from collections.abc import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.core.logging import get_logger


logger = get_logger(__name__)


# ==================================================
# DATABASE ENGINE
# ==================================================

engine = create_engine(

    settings.database_url,

    pool_size=settings.db_pool_size,

    max_overflow=settings.db_max_overflow,

    pool_timeout=settings.db_pool_timeout,

    pool_recycle=settings.db_pool_recycle,

    pool_pre_ping=True,

    echo=False,

    hide_parameters=True,

    connect_args={
        "connect_timeout": settings.db_connect_timeout,
        "options": "-c statement_timeout=10000",
    },
)


# ==================================================
# SESSION FACTORY
# ==================================================

SessionLocal = sessionmaker(

    bind=engine,

    class_=Session,

    autoflush=False,

    expire_on_commit=False,
)


# ==================================================
# DATABASE SESSION DEPENDENCY
# ==================================================

def get_db() -> Generator[Session, None, None]:

    session = SessionLocal()

    try:

        yield session

    except Exception:

        session.rollback()

        raise

    finally:

        session.close()


# ==================================================
# DATABASE HEALTH CHECK
# ==================================================

def check_database_connection() -> bool:

    try:

        with engine.connect() as connection:

            result = connection.execute(
                text("SELECT 1")
            ).scalar_one()

            return result == 1

    except SQLAlchemyError as exc:

        logger.warning(
            "Database connection check failed: %s",
            type(exc).__name__,
        )

        return False


# ==================================================
# DATABASE SHUTDOWN
# ==================================================

def close_database_connections() -> None:

    engine.dispose()

    logger.info(
        "Database connection pool closed"
    )