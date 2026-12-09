"""Install the additive identity schema."""

from pathlib import Path

from alembic import op

revision = "001_identity"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create account, session, and one-time link tables."""
    script = Path(__file__).resolve().parents[1] / "001_identity.sql"
    for statement in script.read_text(encoding="utf-8").split(";"):
        if statement.strip():
            op.execute(statement.strip())


def downgrade() -> None:
    """Remove the identity schema; this also removes its data."""
    op.drop_table("identity_link")
    op.drop_table("identity_session")
    op.drop_table("identity_account")
