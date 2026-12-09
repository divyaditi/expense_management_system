"""Run versioned migrations only through an explicit Alembic command."""

from alembic import context
from alembic.util import CommandError
from pydantic_settings import BaseSettings, SettingsConfigDict, SettingsError
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from api.config import DatabaseSettings, Environment, require_managed_database
from api.db import create_mysql_engine


class MigrationSettings(BaseSettings):
    """Use separate migration credentials, never the runtime account."""

    model_config = SettingsConfigDict(
        env_prefix="EXPENSE_",
        env_nested_delimiter="__",
        hide_input_in_errors=True,
    )

    environment: Environment = "local"
    migration_database: DatabaseSettings


def migrate(connection: Connection) -> None:
    """Apply reviewed revisions against the supplied connection."""
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


def migrate_online() -> None:
    """Use a supplied connection or connect with deployment settings."""
    supplied_connection = context.config.attributes.get("connection")
    if supplied_connection is not None:
        migrate(supplied_connection)
        return

    settings = MigrationSettings()
    require_managed_database(settings.environment, settings.migration_database)
    engine = create_mysql_engine(
        settings.migration_database, pool_size=0, pool_timeout=5
    )
    try:
        with engine.connect() as connection:
            migrate(connection)
    finally:
        engine.dispose()


if context.is_offline_mode():
    context.configure(dialect_name="mysql", literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    try:
        migrate_online()
    except (CommandError, OSError, SettingsError, SQLAlchemyError, ValueError):
        raise CommandError(
            "Migration failed. Check migration settings, access, and revision."
        ) from None
