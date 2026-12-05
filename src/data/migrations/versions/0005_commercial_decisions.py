"""commercial_decisions

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "campaign_budgets",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("limit_minor", sa.BigInteger(), nullable=False),
        sa.Column("reserved_minor", sa.BigInteger(), nullable=False),
        sa.Column("spent_minor", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "limit_minor >= 0 AND reserved_minor >= 0 AND spent_minor >= 0 AND reserved_minor <= limit_minor - spent_minor",
            name=op.f("ck_campaign_budgets_budget_capacity"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_campaign_budgets_tenant_id_tenants"),
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f("pk_campaign_budgets")),
    )
    op.create_table(
        "financial_policy_editions",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.String(length=160), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("body", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_financial_policy_editions_tenant_id_tenants"),
        ),
        sa.PrimaryKeyConstraint(
            "tenant_id", "id", name=op.f("pk_financial_policy_editions")
        ),
        sa.UniqueConstraint("tenant_id", "version", name="uq_finance_version"),
    )
    op.create_index(
        "ix_finance_edition_cut",
        "financial_policy_editions",
        ["tenant_id", "effective_from", "published_at"],
        unique=False,
    )
    op.create_table(
        "commercial_decisions",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("policy_id", sa.Uuid(), nullable=True),
        sa.Column("budget_id", sa.Uuid(), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("channel", sa.String(length=8), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("known_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("request", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "result",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("error", sa.String(length=200), nullable=True),
        sa.CheckConstraint(
            "state IN ('queued','completed','failed')",
            name=op.f("ck_commercial_decisions_decision_state"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["accounts.tenant_id", "accounts.id"],
            name=op.f("fk_commercial_decisions_tenant_id_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "budget_id"],
            ["campaign_budgets.tenant_id", "campaign_budgets.id"],
            name=op.f("fk_commercial_decisions_tenant_id_campaign_budgets"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "policy_id"],
            ["financial_policy_editions.tenant_id", "financial_policy_editions.id"],
            name=op.f("fk_commercial_decisions_tenant_id_financial_policy_editions"),
        ),
        sa.PrimaryKeyConstraint(
            "tenant_id", "id", name=op.f("pk_commercial_decisions")
        ),
        sa.UniqueConstraint("tenant_id", "id", "budget_id", name="uq_decision_budget"),
    )
    op.create_index(
        "ix_decision_account",
        "commercial_decisions",
        ["tenant_id", "account_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_decision_work",
        "commercial_decisions",
        ["state", "created_at", "tenant_id"],
        unique=False,
    )
    op.create_table(
        "budget_reservations",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("decision_id", sa.Uuid(), nullable=False),
        sa.Column("budget_id", sa.Uuid(), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.String(length=12), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "amount_minor >= 0 AND state IN ('reserved','spent','released')",
            name=op.f("ck_budget_reservations_valid_reservation"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "decision_id", "budget_id"],
            [
                "commercial_decisions.tenant_id",
                "commercial_decisions.id",
                "commercial_decisions.budget_id",
            ],
            name=op.f("fk_budget_reservations_tenant_id_commercial_decisions"),
        ),
        sa.PrimaryKeyConstraint(
            "tenant_id", "decision_id", name=op.f("pk_budget_reservations")
        ),
    )


def downgrade():
    op.drop_table("budget_reservations")
    op.drop_index("ix_decision_work", table_name="commercial_decisions")
    op.drop_index("ix_decision_account", table_name="commercial_decisions")
    op.drop_table("commercial_decisions")
    op.drop_index("ix_finance_edition_cut", table_name="financial_policy_editions")
    op.drop_table("financial_policy_editions")
    op.drop_table("campaign_budgets")
