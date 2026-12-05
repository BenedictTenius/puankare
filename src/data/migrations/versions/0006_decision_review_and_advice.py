"""decision_review_and_advice

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "commercial_model_advice",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("policy_id", sa.Uuid(), nullable=False),
        sa.Column("context", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("input_digest", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=160), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "choice",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["accounts.tenant_id", "accounts.id"],
            name=op.f("fk_commercial_model_advice_tenant_id_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "policy_id"],
            ["financial_policy_editions.tenant_id", "financial_policy_editions.id"],
            name=op.f("fk_commercial_model_advice_tenant_id_financial_policy_editions"),
        ),
        sa.PrimaryKeyConstraint(
            "tenant_id", "id", name=op.f("pk_commercial_model_advice")
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "account_id",
            "policy_id",
            "input_digest",
            name="uq_advice_input",
        ),
    )
    op.add_column(
        "commercial_decisions",
        sa.Column("offer_state", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "commercial_decisions",
        sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "commercial_decisions",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "commercial_decisions",
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "commercial_decisions", sa.Column("approved_by", sa.Uuid(), nullable=True)
    )
    op.add_column(
        "commercial_decisions", sa.Column("advice_id", sa.Uuid(), nullable=True)
    )
    op.add_column(
        "commercial_decisions",
        sa.Column("next_check_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "commercial_decisions", sa.Column("payment_event_id", sa.Uuid(), nullable=True)
    )
    op.add_column(
        "commercial_decisions",
        sa.Column("linked_order_ref", sa.String(length=240), nullable=True),
    )
    op.add_column(
        "commercial_decisions",
        sa.Column("settlement_issue", sa.String(length=300), nullable=True),
    )
    op.add_column(
        "commercial_decisions",
        sa.Column("resumed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "commercial_decisions",
        sa.Column(
            "resumed_contract",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
    )
    op.create_check_constraint(
        op.f("ck_commercial_decisions_offer_state"),
        "commercial_decisions",
        "offer_state IN ('awaiting_approval','needs_review','ready','paid','rejected','canceled','expired')",
    )
    op.create_index(
        "ix_decision_settlement",
        "commercial_decisions",
        ["next_check_at", "tenant_id"],
        unique=False,
    )
    op.create_foreign_key(
        op.f("fk_commercial_decisions_tenant_id_operators"),
        "commercial_decisions",
        "operators",
        ["tenant_id", "approved_by"],
        ["tenant_id", "id"],
    )
    op.create_foreign_key(
        op.f("fk_commercial_decisions_tenant_id_commercial_model_advice"),
        "commercial_decisions",
        "commercial_model_advice",
        ["tenant_id", "advice_id"],
        ["tenant_id", "id"],
    )


def downgrade():
    op.drop_constraint(
        op.f("ck_commercial_decisions_offer_state"),
        "commercial_decisions",
        type_="check",
    )
    op.drop_constraint(
        op.f("fk_commercial_decisions_tenant_id_commercial_model_advice"),
        "commercial_decisions",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_commercial_decisions_tenant_id_operators"),
        "commercial_decisions",
        type_="foreignkey",
    )
    op.drop_index("ix_decision_settlement", table_name="commercial_decisions")
    op.drop_column("commercial_decisions", "resumed_contract")
    op.drop_column("commercial_decisions", "resumed_at")
    op.drop_column("commercial_decisions", "settlement_issue")
    op.drop_column("commercial_decisions", "linked_order_ref")
    op.drop_column("commercial_decisions", "payment_event_id")
    op.drop_column("commercial_decisions", "next_check_at")
    op.drop_column("commercial_decisions", "advice_id")
    op.drop_column("commercial_decisions", "approved_by")
    op.drop_column("commercial_decisions", "approved_at")
    op.drop_column("commercial_decisions", "expires_at")
    op.drop_column("commercial_decisions", "finalized_at")
    op.drop_column("commercial_decisions", "offer_state")
    op.drop_table("commercial_model_advice")
