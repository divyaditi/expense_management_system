"""Record invitation submission outcomes without provider identifiers."""

from alembic import op
from sqlalchemy import Column, String

revision = "002_invitation_delivery"
down_revision = "001_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add a nullable status for previously issued or unconfirmed links."""
    op.add_column("identity_link", Column("delivery_status", String(16)))


def downgrade() -> None:
    """Remove delivery metadata without modifying link validity."""
    op.drop_column("identity_link", "delivery_status")
