"""Pin a sender identity for idempotent retries after provider configuration changes."""

from alembic import op
from sqlalchemy import Column
from sqlalchemy.dialects.postgresql import JSONB

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("outbound_messages", Column("sender_profile", JSONB(), nullable=True))


def downgrade():
    op.drop_column("outbound_messages", "sender_profile")
