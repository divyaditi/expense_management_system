"""Share the migrated MySQL schema fixture across identity tests."""

from os import getenv
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool


@pytest.fixture
def mysql_identity_engine():
    """Migrate an isolated schema on an explicitly configured test server."""
    server_url = getenv("EXPENSE_TEST_MYSQL_URL")
    if not server_url:
        pytest.skip("Set EXPENSE_TEST_MYSQL_URL for MySQL identity tests.")
    url = make_url(server_url)
    if url.drivername != "mysql+pymysql" or url.database:
        pytest.fail("Use a mysql+pymysql URL without a database name.")
    schema = f"expense_identity_test_{uuid4().hex}"
    server = create_engine(url, poolclass=NullPool, hide_parameters=True)
    engine = create_engine(
        url.set(database=schema),
        poolclass=NullPool,
        connect_args={"binary_prefix": True},
        isolation_level="REPEATABLE READ",
        hide_parameters=True,
    )
    try:
        with server.begin() as connection:
            connection.exec_driver_sql(f"CREATE DATABASE `{schema}`")
        try:
            config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
            with engine.connect() as connection:
                config.attributes["connection"] = connection
                command.upgrade(config, "head")
            yield engine
        finally:
            engine.dispose()
            with server.begin() as connection:
                connection.exec_driver_sql(f"DROP DATABASE `{schema}`")
    finally:
        server.dispose()
