from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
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


class PolicyEdition(Base):
    __tablename__ = "financial_policy_editions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "version", name="uq_finance_version"),
        Index("ix_finance_edition_cut", "tenant_id", "effective_from", "published_at"),
    )
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    version: Mapped[str] = mapped_column(String(160))
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    body: Mapped[dict] = mapped_column(JSONB)


class CampaignBudget(Base):
    __tablename__ = "campaign_budgets"
    __table_args__ = (
        CheckConstraint(
            "limit_minor >= 0 AND reserved_minor >= 0 AND spent_minor >= 0 AND reserved_minor <= limit_minor - spent_minor",
            name="budget_capacity",
        ),
    )
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    currency: Mapped[str] = mapped_column(String(3))
    limit_minor: Mapped[int] = mapped_column(BigInteger)
    reserved_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    spent_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BudgetReservation(Base):
    __tablename__ = "budget_reservations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "decision_id", "budget_id"],
            [
                "commercial_decisions.tenant_id",
                "commercial_decisions.id",
                "commercial_decisions.budget_id",
            ],
        ),
        CheckConstraint(
            "amount_minor >= 0 AND state IN ('reserved','spent','released')",
            name="valid_reservation",
        ),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    decision_id: Mapped[UUID] = mapped_column(primary_key=True)
    budget_id: Mapped[UUID]
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    state: Mapped[str] = mapped_column(String(12))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
