"""Install monthly limits and independent threshold deduplication evidence."""

from pathlib import Path

from alembic import context, op
from alembic.util import CommandError

revision = "005_budgets_and_alerts"
down_revision = "004_audit_and_month_locks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the additive budget and event tables."""
    script = Path(__file__).parents[1] / "004_budgets_and_alerts.sql"
    for statement in script.read_text(encoding="utf-8").split(";"):
        if statement.strip():
            op.execute(statement.strip())


def downgrade() -> None:
    """Remove the empty schema without discarding limits or evidence."""
    if context.is_offline_mode():
        raise CommandError("This downgrade requires a live budget check.")

    connection = op.get_bind()
    connection.exec_driver_sql(
        "LOCK TABLES finance_budget WRITE, finance_budget_event WRITE"
    )
    try:
        for sql in (
            "SELECT 1 FROM finance_budget LIMIT 1",
            "SELECT 1 FROM finance_budget_event LIMIT 1",
        ):
            if connection.exec_driver_sql(sql).scalar() is not None:
                raise CommandError("Retained budgets or events prevent downgrade.")
        connection.exec_driver_sql(
            "DROP TABLE finance_budget_event, finance_budget"
        )
    finally:
        connection.exec_driver_sql("UNLOCK TABLES")
