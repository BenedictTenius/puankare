from datetime import datetime
from typing import Any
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
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class SourceEvent(Base):
    """Preserve the source's account reference even when its owner is still unknown."""

    __tablename__ = "source_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "source", "import_batch_id"],
            ["import_batches.tenant_id", "import_batches.source", "import_batches.id"],
            name="fk_source_events_import_batch",
        ),
        UniqueConstraint(
            "tenant_id",
            "source",
            "external_id",
            name="uq_source_events_source_identity",
        ),
        CheckConstraint("schema_version > 0", name="positive_version"),
        Index("ix_source_events_feed", "tenant_id", "occurred_at", "id"),
        Index("ix_source_events_kind", "tenant_id", "event_type", "source"),
        Index(
            "ix_source_events_subject",
            "tenant_id",
            "source",
            "account_ref",
            "occurred_at",
            "id",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    source: Mapped[str] = mapped_column(String(80))
    external_id: Mapped[str] = mapped_column(String(200))
    import_batch_id: Mapped[UUID | None]
    account_ref: Mapped[str | None] = mapped_column(String(200))
    event_type: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(40))
    schema_version: Mapped[int]
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    title: Mapped[str] = mapped_column(String(240))
    description: Mapped[str] = mapped_column(String(600))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
