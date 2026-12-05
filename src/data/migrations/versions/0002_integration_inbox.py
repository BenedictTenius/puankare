"""integration_inbox

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "integrations",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=80), nullable=False),
        sa.Column("label", sa.String(length=160), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column(
            "adapter", sa.String(length=30), server_default="batch", nullable=False
        ),
        sa.Column("key_digest", sa.String(length=64), nullable=True),
        sa.Column("generation", sa.Integer(), server_default="1", nullable=False),
        sa.Column("cursor", sa.String(length=1600), nullable=True),
        sa.Column(
            "stale_after_hours", sa.Integer(), server_default="24", nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("history_complete_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("coverage_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "kind IN ('billing','crm','usage','combined')",
            name=op.f("ck_integrations_known_kind"),
        ),
        sa.CheckConstraint(
            "generation > 0 AND stale_after_hours > 0",
            name=op.f("ck_integrations_positive_settings"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_integrations_tenant_id_tenants"),
        ),
        sa.PrimaryKeyConstraint("tenant_id", "source", name=op.f("pk_integrations")),
        sa.UniqueConstraint("key_digest", name=op.f("uq_integrations_key_digest")),
    )
    op.create_table(
        "import_batches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=80), nullable=False),
        sa.Column("batch_id", sa.String(length=200), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("body", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "state", sa.String(length=16), server_default="queued", nullable=False
        ),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.String(length=320), nullable=True),
        sa.Column("added", sa.Integer(), server_default="0", nullable=False),
        sa.Column("duplicates", sa.Integer(), server_default="0", nullable=False),
        sa.CheckConstraint(
            "state IN ('queued','applied','failed','superseded')",
            name=op.f("ck_import_batches_known_state"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source"],
            ["integrations.tenant_id", "integrations.source"],
            name=op.f("fk_import_batches_tenant_id_integrations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_batches")),
        sa.UniqueConstraint(
            "tenant_id", "source", "batch_id", name="uq_import_batches_delivery"
        ),
    )
    op.create_index(
        "ix_import_batches_queue",
        "import_batches",
        ["received_at", "id"],
        unique=False,
        postgresql_where=sa.text("state = 'queued'"),
    )
    op.create_index(
        "ix_import_batches_source",
        "import_batches",
        ["tenant_id", "source", "received_at"],
        unique=False,
    )
    op.create_table(
        "order_owners",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("order_ref", sa.String(length=200), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column(
            "linked_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["accounts.tenant_id", "accounts.id"],
            name=op.f("fk_order_owners_tenant_id_accounts"),
        ),
        sa.PrimaryKeyConstraint("tenant_id", "order_ref", name=op.f("pk_order_owners")),
    )
    op.create_index(
        "ix_order_owners_account",
        "order_owners",
        ["tenant_id", "account_id"],
        unique=False,
    )
    op.create_table(
        "payment_orders",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=80), nullable=False),
        sa.Column("payment_ref", sa.String(length=200), nullable=False),
        sa.Column("order_ref", sa.String(length=200), nullable=False),
        sa.Column(
            "linked_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source"],
            ["integrations.tenant_id", "integrations.source"],
            name=op.f("fk_payment_orders_tenant_id_integrations"),
        ),
        sa.PrimaryKeyConstraint(
            "tenant_id", "source", "payment_ref", name=op.f("pk_payment_orders")
        ),
    )
    op.create_index(
        "ix_payment_orders_order",
        "payment_orders",
        ["tenant_id", "order_ref"],
        unique=False,
    )
    op.add_column(
        "source_events",
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_source_events_kind",
        "source_events",
        ["tenant_id", "event_type", "source"],
        unique=False,
    )
    op.add_column("contacts", sa.Column("phone", sa.String(length=32), nullable=True))
    op.create_unique_constraint(
        "uq_import_batches_trace", "import_batches", ["tenant_id", "source", "id"]
    )
    op.add_column(
        "source_events", sa.Column("import_batch_id", sa.Uuid(), nullable=True)
    )
    op.create_foreign_key(
        "fk_source_events_import_batch",
        "source_events",
        "import_batches",
        ["tenant_id", "source", "import_batch_id"],
        ["tenant_id", "source", "id"],
    )
    # Stage 1 wrote directly to the journal. Its possession of rows says nothing
    # about the completeness of a company's historical billing feeds.
    op.execute("UPDATE source_events SET available_at = received_at")
    op.execute("""
        INSERT INTO integrations (tenant_id, source, label, kind, created_at)
        SELECT tenant_id, source, source,
               CASE WHEN count(DISTINCT category) = 1 AND min(category) IN ('billing','crm','usage')
                    THEN min(category) ELSE 'combined' END, min(received_at)
        FROM source_events GROUP BY tenant_id, source
    """)
    op.execute("""
        INSERT INTO order_owners (tenant_id, order_ref, account_id, linked_at)
        SELECT e.tenant_id, e.payload->>'order_ref', min(r.account_id::text)::uuid,
               min(greatest(r.linked_at, e.received_at))
        FROM source_events e JOIN account_references r
          ON (r.tenant_id,r.source,r.external_id) = (e.tenant_id,e.source,e.account_ref)
        WHERE e.category = 'billing' AND length(e.payload->>'order_ref') BETWEEN 1 AND 200
        GROUP BY e.tenant_id, e.payload->>'order_ref'
        HAVING count(DISTINCT r.account_id) = 1
    """)


def downgrade():
    op.drop_constraint(
        "fk_source_events_import_batch", "source_events", type_="foreignkey"
    )
    op.drop_column("source_events", "import_batch_id")
    op.drop_column("contacts", "phone")
    op.drop_index("ix_source_events_kind", table_name="source_events")
    op.drop_column("source_events", "available_at")
    op.drop_index("ix_payment_orders_order", table_name="payment_orders")
    op.drop_table("payment_orders")
    op.drop_index("ix_order_owners_account", table_name="order_owners")
    op.drop_table("order_owners")
    op.drop_index("ix_import_batches_source", table_name="import_batches")
    op.drop_index(
        "ix_import_batches_queue",
        table_name="import_batches",
        postgresql_where=sa.text("state = 'queued'"),
    )
    op.drop_table("import_batches")
    op.drop_table("integrations")
