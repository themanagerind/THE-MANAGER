"""
Alembic environment — wired to the app's async engine and settings
(app.core.config) rather than a hardcoded URL, and imports every model
module (via app.models) so autogenerate sees all 32 tables.
"""
import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import get_settings
from app.core.db import Base
import app.models  # noqa: F401 — side-effect import registers all 32 tables

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Use the app's real DATABASE_URL (from env/.env) instead of alembic.ini's
# placeholder — single source of truth for the connection string.
config.set_main_option("sqlalchemy.url", get_settings().database_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        # Each migration file gets its own transaction rather than the whole
        # `alembic upgrade` run sharing one — without this, two migrations
        # applied together (e.g. 0033 adding a Postgres enum value, 0034
        # using it in an index's WHERE clause) hit "unsafe use of new value"
        # even though each is fine on its own, since Postgres refuses to use
        # a brand-new enum value anywhere in the same transaction that added
        # it (not just the same migration/file).
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
