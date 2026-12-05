"""Company-owned editorial records. Every domain relationship includes the tenant key."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class KnowledgeSource(Base):
    __tablename__ = "knowledge_sources"
    __table_args__ = (
        UniqueConstraint("tenant_id", "key", name="uq_knowledge_source_key"),
    )
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    key: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(160))


class Feature(Base):
    __tablename__ = "knowledge_features"
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    terms: Mapped[list[str]] = mapped_column(JSONB)


class Document(Base):
    __tablename__ = "knowledge_documents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "source_id"],
            ["knowledge_sources.tenant_id", "knowledge_sources.id"],
        ),
        UniqueConstraint(
            "tenant_id",
            "source_id",
            "external_id",
            name="uq_knowledge_document_external",
        ),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    source_id: Mapped[UUID]
    external_id: Mapped[str] = mapped_column(String(200))
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentVersion(Base):
    __tablename__ = "knowledge_versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["knowledge_documents.tenant_id", "knowledge_documents.id"],
        ),
        UniqueConstraint(
            "tenant_id", "document_id", "key", name="uq_knowledge_version_key"
        ),
        UniqueConstraint(
            "tenant_id", "document_id", "ordinal", name="uq_knowledge_version_ordinal"
        ),
        Index(
            "uq_knowledge_active_version",
            "tenant_id",
            "document_id",
            unique=True,
            postgresql_where=text("activated_at IS NOT NULL AND ended_at IS NULL"),
        ),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    document_id: Mapped[UUID]
    key: Mapped[str] = mapped_column(String(120))
    ordinal: Mapped[int]
    title: Mapped[str] = mapped_column(String(240))
    body: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(Text)
    source_published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    default_scope: Mapped[dict] = mapped_column(JSONB)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_reason: Mapped[str | None] = mapped_column(String(32))


class Fragment(Base):
    __tablename__ = "knowledge_fragments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "version_id"],
            ["knowledge_versions.tenant_id", "knowledge_versions.id"],
        ),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    version_id: Mapped[UUID] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str] = mapped_column(Text)


class Fact(Base):
    __tablename__ = "knowledge_facts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "version_id", "fragment_no"],
            [
                "knowledge_fragments.tenant_id",
                "knowledge_fragments.version_id",
                "knowledge_fragments.number",
            ],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "feature_ref"],
            ["knowledge_features.tenant_id", "knowledge_features.key"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "approved_by"], ["operators.tenant_id", "operators.id"]
        ),
        CheckConstraint(
            "valid_until IS NULL OR valid_from < valid_until", name="fact_valid_window"
        ),
        CheckConstraint(
            "(approved_at IS NULL) = (approved_text IS NULL) AND (approved_at IS NULL) = (approved_by IS NULL)",
            name="fact_approval",
        ),
        Index("ix_knowledge_facts_feature", "tenant_id", "feature_ref", "approved_at"),
        Index("ix_knowledge_facts_version", "tenant_id", "version_id"),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    version_id: Mapped[UUID]
    fragment_no: Mapped[int]
    feature_ref: Mapped[str] = mapped_column(String(200))
    candidate_text: Mapped[str] = mapped_column(Text)
    approved_text: Mapped[str | None] = mapped_column(Text)
    scope: Mapped[dict] = mapped_column(JSONB)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[UUID | None]
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    withdrawal_reason: Mapped[str | None] = mapped_column(String(32))


class OfferDraft(Base):
    """The knowledge basis of a future offer. Only a delivery receipt may set sent_at."""

    __tablename__ = "offer_drafts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "account_id"], ["accounts.tenant_id", "accounts.id"]
        ),
        Index("ix_offer_drafts_account", "tenant_id", "account_id", "created_at"),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID]
    revision: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    review_required_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_reason: Mapped[str | None] = mapped_column(String(40))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EvidenceUse(Base):
    __tablename__ = "offer_fact_snapshots"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "draft_id"], ["offer_drafts.tenant_id", "offer_drafts.id"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "fact_id"],
            ["knowledge_facts.tenant_id", "knowledge_facts.id"],
        ),
        Index("ix_offer_fact_dependents", "tenant_id", "fact_id", "draft_id"),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    draft_id: Mapped[UUID] = mapped_column(primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    fact_id: Mapped[UUID] = mapped_column(primary_key=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    snapshot: Mapped[dict] = mapped_column(JSONB)
