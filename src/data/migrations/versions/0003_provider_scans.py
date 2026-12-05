"""provider_scans

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "provider_scans",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=80), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column(
            "state", sa.String(length=16), server_default="queued", nullable=False
        ),
        sa.Column(
            "attests_full_history",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_id", sa.Uuid(), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.String(length=260), nullable=True),
        sa.CheckConstraint(
            "state IN ('queued','reading','failed','complete')",
            name=op.f("ck_provider_scans_known_state"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source"],
            ["integrations.tenant_id", "integrations.source"],
            name=op.f("fk_provider_scans_tenant_id_integrations"),
        ),
        sa.PrimaryKeyConstraint(
            "tenant_id", "source", "generation", name=op.f("pk_provider_scans")
        ),
    )
    op.create_index(
        "ix_provider_scans_work",
        "provider_scans",
        ["state", "lease_until"],
        unique=False,
    )


def downgrade():
    op.drop_index("ix_provider_scans_work", table_name="provider_scans")
    op.drop_table("provider_scans")
