"""Campaign choice, the previewed audience, and durable assignment for each account."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKeyConstraint, Index, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class Campaign(Base):
    __tablename__ = "campaigns"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "budget_id"],
            ["campaign_budgets.tenant_id", "campaign_budgets.id"],
        ),
        CheckConstraint(
            "state IN ('previewing','ready','running','finished')",
            name="campaign_state",
        ),
        Index("ix_campaign_schedule", "state", "next_scan_at"),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    budget_id: Mapped[UUID]
    config: Mapped[dict] = mapped_column(JSONB)
    state: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    cut_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    launched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CampaignMember(Base):
    __tablename__ = "campaign_members"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "campaign_id"], ["campaigns.tenant_id", "campaigns.id"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "account_id"], ["accounts.tenant_id", "accounts.id"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "offer_id"],
            ["commercial_decisions.tenant_id", "commercial_decisions.id"],
        ),
        CheckConstraint(
            "stage IN ('pending','eligible','control','skipped','fixed')",
            name="member_stage",
        ),
        Index("ix_campaign_member_work", "stage", "tenant_id", "campaign_id"),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    campaign_id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID] = mapped_column(primary_key=True)
    stage: Mapped[str] = mapped_column(String(16))
    evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(550))
    preview: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    example: Mapped[str | None]
    offer_id: Mapped[UUID | None]
