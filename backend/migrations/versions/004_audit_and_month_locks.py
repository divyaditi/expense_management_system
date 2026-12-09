"""Add transaction evidence and reporting-month mutex rows."""

from pathlib import Path

from alembic import context, op
from alembic.util import CommandError

revision = "004_audit_and_month_locks"
down_revision = "003_financial_records"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Install both tables without changing existing financial records."""
    script = Path(__file__).parents[1] / "003_audit_and_month_locks.sql"
    for statement in script.read_text(encoding="utf-8").split(";"):
        if statement.strip():
            op.execute(statement.strip())


def downgrade() -> None:
    """Remove the schema online only if no audit evidence exists."""
    if context.is_offline_mode():
        raise CommandError("This downgrade requires a live audit check.")

    connection = op.get_bind()
    connection.exec_driver_sql(
        "LOCK TABLES finance_transaction_audit WRITE, finance_month_lock WRITE"
    )
    try:
        evidence = connection.exec_driver_sql(
            "SELECT 1 FROM finance_transaction_audit LIMIT 1"
        ).scalar()
        if evidence is not None:
            raise CommandError("Retained evidence prevents schema downgrade.")
        connection.exec_driver_sql(
            "DROP TABLE finance_transaction_audit, finance_month_lock"
        )
    finally:
        connection.exec_driver_sql("UNLOCK TABLES")
