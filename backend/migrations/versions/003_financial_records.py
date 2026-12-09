"""Install the shared categories and financial records schema."""

from pathlib import Path

from alembic import op

revision = "003_financial_records"
down_revision = "002_invitation_delivery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create both tables without changing the identity schema."""
    script = Path(__file__).resolve().parents[1] / "002_financial_records.sql"
    for statement in script.read_text(encoding="utf-8").split(";"):
        if statement.strip():
            op.execute(statement.strip())


def downgrade() -> None:
    """Remove financial records before removing referenced categories."""
    op.drop_table("finance_transaction")
    op.drop_table("finance_category")
