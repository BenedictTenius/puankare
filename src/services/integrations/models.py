from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class Integration(Base):
    __tablename__ = "integrations"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('billing','crm','usage','combined')", name="known_kind"
        ),
        CheckConstraint(
            "generation > 0 AND stale_after_hours > 0", name="positive_settings"
        ),
    )
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    source: Mapped[str] = mapped_column(String(80), primary_key=True)
    label: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(20))
    adapter: Mapped[str] = mapped_column(String(30), server_default="batch")
    key_digest: Mapped[str | None] = mapped_column(String(64), unique=True)
    generation: Mapped[int] = mapped_column(server_default="1")
    cursor: Mapped[str | None] = mapped_column(String(1600))
    stale_after_hours: Mapped[int] = mapped_column(server_default="24")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    history_complete_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    coverage_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ImportBatch(Base):
    """The durable inbox also stores the original validated page for retries and review."""

    __tablename__ = "import_batches"
    __table_args__ = (
        UniqueConstraint("tenant_id", "source", "id", name="uq_import_batches_trace"),
        ForeignKeyConstraint(
            ["tenant_id", "source"], ["integrations.tenant_id", "integrations.source"]
        ),
        UniqueConstraint(
            "tenant_id", "source", "batch_id", name="uq_import_batches_delivery"
        ),
        CheckConstraint(
            "state IN ('queued','applied','failed','superseded')", name="known_state"
        ),
        Index(
            "ix_import_batches_queue",
            "received_at",
            "id",
            postgresql_where=text("state = 'queued'"),
        ),
        Index("ix_import_batches_source", "tenant_id", "source", "received_at"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID]
    source: Mapped[str] = mapped_column(String(80))
    batch_id: Mapped[str] = mapped_column(String(200))
    fingerprint: Mapped[str] = mapped_column(String(64))
    body: Mapped[dict] = mapped_column(JSONB)
    state: Mapped[str] = mapped_column(String(16), server_default="queued")
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(String(320))
    added: Mapped[int] = mapped_column(server_default="0")
    duplicates: Mapped[int] = mapped_column(server_default="0")


class ProviderScan(Base):
    """The lease covers only read-only network I/O; the inbox owns committed pages."""

    __tablename__ = "provider_scans"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "source"], ["integrations.tenant_id", "integrations.source"]
        ),
        CheckConstraint(
            "state IN ('queued','reading','failed','complete')", name="known_state"
        ),
        Index("ix_provider_scans_work", "state", "lease_until"),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(80), primary_key=True)
    generation: Mapped[int] = mapped_column(primary_key=True)
    state: Mapped[str] = mapped_column(String(16), server_default="queued")
    attests_full_history: Mapped[bool] = mapped_column(server_default=text("false"))
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_id: Mapped[UUID | None]
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(String(260))
