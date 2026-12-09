"""Provide bounded MySQL access and explicit transaction boundaries."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import URL, Connection, Engine, create_engine
from sqlalchemy.pool import NullPool

from .config import DatabaseSettings, Settings
from .errors import ServiceUnavailable


def create_mysql_engine(
    settings: DatabaseSettings, *, pool_size: int, pool_timeout: float
) -> Engine:
    """Build an engine without connecting; use no pool for migrations."""
    url = URL.create(
        "mysql+pymysql",
        username=settings.user,
        password=settings.password.get_secret_value(),
        host=settings.host,
        port=settings.port,
        database=settings.name,
        query={"charset": "utf8mb4"},
    )
    connect_args: dict[str, int | str | bool] = {
        "binary_prefix": True,
        "connect_timeout": 5,
        "read_timeout": settings.read_timeout,
        "write_timeout": settings.write_timeout,
    }
    if settings.tls_ca_file is not None:
        connect_args.update(
            ssl_ca=str(settings.tls_ca_file),
            ssl_verify_cert=True,
            ssl_verify_identity=True,
        )
    pool_options = (
        {
            "pool_size": pool_size,
            "max_overflow": 0,
            "pool_timeout": pool_timeout,
            "pool_pre_ping": True,
            "pool_recycle": 1800,
        }
        if pool_size
        else {"poolclass": NullPool}
    )
    return create_engine(
        url,
        connect_args=connect_args,
        isolation_level="REPEATABLE READ",
        hide_parameters=True,
        **pool_options,
    )


class Database:
    """Own the runtime pool and yield one connection per unit of work."""

    def __init__(
        self, engine: Engine | None, *, finance_writes_enabled: bool
    ) -> None:
        self._engine = engine
        self._finance_writes_enabled = finance_writes_enabled

    @classmethod
    def from_settings(cls, settings: Settings) -> "Database":
        """Create the application pool if a database is configured."""
        engine = None
        if settings.database is not None:
            engine = create_mysql_engine(
                settings.database,
                pool_size=settings.pool_size,
                pool_timeout=settings.pool_timeout,
            )
        return cls(
            engine, finance_writes_enabled=settings.finance_writes_enabled
        )

    def _require_engine(self) -> Engine:
        if self._engine is None:
            raise ServiceUnavailable("database_unavailable")
        return self._engine

    @contextmanager
    def command(
        self, *, finance: bool = True
    ) -> Iterator[Connection]:
        """Commit one command or roll it back before returning the lease."""
        if finance and not self._finance_writes_enabled:
            raise ServiceUnavailable("finance_writes_disabled")

        with self._require_engine().connect() as connection:
            try:
                connection.begin()
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise

    @contextmanager
    def read_snapshot(self) -> Iterator[Connection]:
        """Pin one read-only InnoDB snapshot and release it on exit."""
        with self._require_engine().connect() as connection:
            try:
                connection.exec_driver_sql(
                    "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY"
                )
                yield connection
            finally:
                connection.rollback()

    def close(self) -> None:
        """Dispose of the pool at application shutdown."""
        if self._engine is not None:
            self._engine.dispose()
