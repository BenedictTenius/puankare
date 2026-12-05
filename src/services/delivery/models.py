"""The outbox and its attempts are independent of billing and provider receipts."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class OutboundMessage(Base):
    __tablename__ = "outbound_messages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "offer_id"],
            ["commercial_decisions.tenant_id", "commercial_decisions.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "campaign_id", "account_id"],
            [
                "campaign_members.tenant_id",
                "campaign_members.campaign_id",
                "campaign_members.account_id",
            ],
        ),
        UniqueConstraint("public_token_digest", name="uq_checkout_token"),
        UniqueConstraint(
            "tenant_id", "transport", "provider_ref", name="uq_message_provider_ref"
        ),
        CheckConstraint(
            "state IN ('awaiting_confirmation','queued','sending','retry','uncertain','accepted','failed','suppressed')",
            name="outbox_state",
        ),
        Index("ix_delivery_due", "state", "due_at", "tenant_id"),
        Index("ix_delivery_account", "tenant_id", "account_id", "accepted_at"),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    offer_id: Mapped[UUID] = mapped_column(primary_key=True)
    campaign_id: Mapped[UUID]
    account_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(8))
    transport: Mapped[str] = mapped_column(String(16))
    contact_source: Mapped[str] = mapped_column(String(80))
    contact_ref: Mapped[str] = mapped_column(String(200))
    destination: Mapped[str] = mapped_column(String(254))
    public_token_digest: Mapped[str] = mapped_column(String(64))
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str]
    link: Mapped[str]
    copy_source: Mapped[str] = mapped_column(String(32))
    facts: Mapped[list] = mapped_column(JSONB)
    state: Mapped[str] = mapped_column(String(24))
    reason: Mapped[str | None] = mapped_column(String(550))
    attempts: Mapped[int] = mapped_column(default=0)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sender_profile: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    first_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_ref: Mapped[str | None] = mapped_column(String(200))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_known_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    clicked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    bounced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DeliveryAttempt(Base):
    __tablename__ = "delivery_attempts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "offer_id"],
            ["outbound_messages.tenant_id", "outbound_messages.offer_id"],
        ),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    offer_id: Mapped[UUID] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)
    state: Mapped[str] = mapped_column(String(24))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    detail: Mapped[str | None] = mapped_column(String(550))


class DeliveryEvent(Base):
    __tablename__ = "delivery_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "offer_id"],
            ["outbound_messages.tenant_id", "outbound_messages.offer_id"],
        ),
        Index("ix_delivery_event_offer", "tenant_id", "offer_id", "occurred_at"),
    )
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    source: Mapped[str] = mapped_column(String(24), primary_key=True)
    external_id: Mapped[str] = mapped_column(String(220), primary_key=True)
    offer_id: Mapped[UUID | None]
    provider_ref: Mapped[str | None] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(24))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fingerprint: Mapped[str] = mapped_column(String(64))
    resume_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    applied: Mapped[bool] = mapped_column(default=False)


class LocalReceipt(Base):
    """The local provider commits independently, exactly as a remote service would."""

    __tablename__ = "local_delivery_receipts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "offer_id"],
            ["outbound_messages.tenant_id", "outbound_messages.offer_id"],
        ),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    offer_id: Mapped[UUID] = mapped_column(primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    notified: Mapped[bool] = mapped_column(default=False)
