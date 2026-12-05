"""versioned_knowledge

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_unique_constraint(
        "uq_operators_tenant_id_id", "operators", ["tenant_id", "id"]
    )
    op.create_table(
        "knowledge_features",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("terms", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_knowledge_features_tenant_id_tenants"),
        ),
        sa.PrimaryKeyConstraint("tenant_id", "key", name=op.f("pk_knowledge_features")),
    )
    op.create_table(
        "knowledge_sources",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_knowledge_sources_tenant_id_tenants"),
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f("pk_knowledge_sources")),
        sa.UniqueConstraint("tenant_id", "key", name="uq_knowledge_source_key"),
    )
    op.create_table(
        "knowledge_documents",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("external_id", sa.String(length=200), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id"],
            ["knowledge_sources.tenant_id", "knowledge_sources.id"],
            name=op.f("fk_knowledge_documents_tenant_id_knowledge_sources"),
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f("pk_knowledge_documents")),
        sa.UniqueConstraint(
            "tenant_id",
            "source_id",
            "external_id",
            name="uq_knowledge_document_external",
        ),
    )
    op.create_table(
        "offer_drafts",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("review_required_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_reason", sa.String(length=40), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id", "account_id"],
            ["accounts.tenant_id", "accounts.id"],
            name=op.f("fk_offer_drafts_tenant_id_accounts"),
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f("pk_offer_drafts")),
    )
    op.create_index(
        "ix_offer_drafts_account",
        "offer_drafts",
        ["tenant_id", "account_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "knowledge_versions",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=120), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("source_published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "default_scope", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column(
            "imported_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_reason", sa.String(length=32), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["knowledge_documents.tenant_id", "knowledge_documents.id"],
            name=op.f("fk_knowledge_versions_tenant_id_knowledge_documents"),
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f("pk_knowledge_versions")),
        sa.UniqueConstraint(
            "tenant_id", "document_id", "key", name="uq_knowledge_version_key"
        ),
        sa.UniqueConstraint(
            "tenant_id", "document_id", "ordinal", name="uq_knowledge_version_ordinal"
        ),
    )
    op.create_index(
        "uq_knowledge_active_version",
        "knowledge_versions",
        ["tenant_id", "document_id"],
        unique=True,
        postgresql_where=sa.text("activated_at IS NOT NULL AND ended_at IS NULL"),
    )
    op.create_table(
        "knowledge_fragments",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "version_id"],
            ["knowledge_versions.tenant_id", "knowledge_versions.id"],
            name=op.f("fk_knowledge_fragments_tenant_id_knowledge_versions"),
        ),
        sa.PrimaryKeyConstraint(
            "tenant_id", "version_id", "number", name=op.f("pk_knowledge_fragments")
        ),
    )
    op.create_table(
        "knowledge_facts",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("fragment_no", sa.Integer(), nullable=False),
        sa.Column("feature_ref", sa.String(length=200), nullable=False),
        sa.Column("candidate_text", sa.Text(), nullable=False),
        sa.Column("approved_text", sa.Text(), nullable=True),
        sa.Column("scope", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by", sa.Uuid(), nullable=True),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("withdrawal_reason", sa.String(length=32), nullable=True),
        sa.CheckConstraint(
            "(approved_at IS NULL) = (approved_text IS NULL) AND (approved_at IS NULL) = (approved_by IS NULL)",
            name=op.f("ck_knowledge_facts_fact_approval"),
        ),
        sa.CheckConstraint(
            "valid_until IS NULL OR valid_from < valid_until",
            name=op.f("ck_knowledge_facts_fact_valid_window"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "approved_by"],
            ["operators.tenant_id", "operators.id"],
            name=op.f("fk_knowledge_facts_tenant_id_operators"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "feature_ref"],
            ["knowledge_features.tenant_id", "knowledge_features.key"],
            name=op.f("fk_knowledge_facts_tenant_id_knowledge_features"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "version_id", "fragment_no"],
            [
                "knowledge_fragments.tenant_id",
                "knowledge_fragments.version_id",
                "knowledge_fragments.number",
            ],
            name=op.f("fk_knowledge_facts_tenant_id_knowledge_fragments"),
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f("pk_knowledge_facts")),
    )
    op.create_index(
        "ix_knowledge_facts_feature",
        "knowledge_facts",
        ["tenant_id", "feature_ref", "approved_at"],
        unique=False,
    )
    op.create_index(
        "ix_knowledge_facts_version",
        "knowledge_facts",
        ["tenant_id", "version_id"],
        unique=False,
    )
    op.create_table(
        "offer_fact_snapshots",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("draft_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("fact_id", sa.Uuid(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "draft_id"],
            ["offer_drafts.tenant_id", "offer_drafts.id"],
            name=op.f("fk_offer_fact_snapshots_tenant_id_offer_drafts"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fact_id"],
            ["knowledge_facts.tenant_id", "knowledge_facts.id"],
            name=op.f("fk_offer_fact_snapshots_tenant_id_knowledge_facts"),
        ),
        sa.PrimaryKeyConstraint(
            "tenant_id",
            "draft_id",
            "revision",
            "fact_id",
            name=op.f("pk_offer_fact_snapshots"),
        ),
    )
    op.create_index(
        "ix_offer_fact_dependents",
        "offer_fact_snapshots",
        ["tenant_id", "fact_id", "draft_id"],
        unique=False,
    )


def downgrade():
    op.drop_index("ix_offer_fact_dependents", table_name="offer_fact_snapshots")
    op.drop_table("offer_fact_snapshots")
    op.drop_index("ix_knowledge_facts_version", table_name="knowledge_facts")
    op.drop_index("ix_knowledge_facts_feature", table_name="knowledge_facts")
    op.drop_table("knowledge_facts")
    op.drop_table("knowledge_fragments")
    op.drop_index(
        "uq_knowledge_active_version",
        table_name="knowledge_versions",
        postgresql_where=sa.text("activated_at IS NOT NULL AND ended_at IS NULL"),
    )
    op.drop_table("knowledge_versions")
    op.drop_index("ix_offer_drafts_account", table_name="offer_drafts")
    op.drop_table("offer_drafts")
    op.drop_table("knowledge_documents")
    op.drop_table("knowledge_sources")
    op.drop_table("knowledge_features")
    op.drop_constraint("uq_operators_tenant_id_id", "operators", type_="unique")
