from alembic import context

from sqlalchemy import create_engine, pool

from app.core.config import settings
from app.database.base import Base

# Register all SQLAlchemy models.
import app.models


target_metadata = Base.metadata


# ==================================================
# OFFLINE MIGRATIONS
# ==================================================

def run_migrations_offline() -> None:

    context.configure(
        url=settings.database_url.render_as_string(
            hide_password=False
        ),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        transactional_ddl=True,
    )

    with context.begin_transaction():
        context.run_migrations()


# ==================================================
# ONLINE MIGRATIONS
# ==================================================

def run_migrations_online() -> None:

    migration_engine = create_engine(
        settings.database_url,
        poolclass=pool.NullPool,
        echo=False,
        hide_parameters=True,
        connect_args={
            "connect_timeout": settings.db_connect_timeout,
        },
    )

    try:

        with migration_engine.connect() as connection:

            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                transactional_ddl=True,
            )

            with context.begin_transaction():
                context.run_migrations()

    finally:

        migration_engine.dispose()


# ==================================================
# MIGRATION ENTRY POINT
# ==================================================

if context.is_offline_mode():

    run_migrations_offline()

else:

    run_migrations_online()