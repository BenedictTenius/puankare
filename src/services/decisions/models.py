from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class ModelAdvice(Base):
    __tablename__ = "commercial_model_advice"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "account_id",
            "policy_id",
            "input_digest",
            name="uq_advice_input",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "account_id"], ["accounts.tenant_id", "accounts.id"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "policy_id"],
            ["financial_policy_editions.tenant_id", "financial_policy_editions.id"],
        ),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    account_id: Mapped[UUID]
    policy_id: Mapped[UUID]
    context: Mapped[dict] = mapped_column(JSONB)
    input_digest: Mapped[str] = mapped_column(String(64))
    model: Mapped[str | None] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(32))
    choice: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DecisionRun(Base):
    __tablename__ = "commercial_decisions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", "budget_id", name="uq_decision_budget"),
        ForeignKeyConstraint(
            ["tenant_id", "account_id"], ["accounts.tenant_id", "accounts.id"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "policy_id"],
            ["financial_policy_editions.tenant_id", "financial_policy_editions.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "budget_id"],
            ["campaign_budgets.tenant_id", "campaign_budgets.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "advice_id"],
            ["commercial_model_advice.tenant_id", "commercial_model_advice.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "approved_by"], ["operators.tenant_id", "operators.id"]
        ),
        CheckConstraint(
            "offer_state IN ('awaiting_approval','needs_review','ready','paid','rejected','canceled','expired')",
            name="offer_state",
        ),
        Index("ix_decision_settlement", "next_check_at", "tenant_id"),
        CheckConstraint(
            "state IN ('queued','completed','failed')", name="decision_state"
        ),
        Index("ix_decision_work", "state", "created_at", "tenant_id"),
        Index("ix_decision_account", "tenant_id", "account_id", "created_at"),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID]
    policy_id: Mapped[UUID | None]
    budget_id: Mapped[UUID | None]
    state: Mapped[str] = mapped_column(String(16))
    channel: Mapped[str] = mapped_column(String(8))
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    known_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    offer_state: Mapped[str | None] = mapped_column(String(20))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[UUID | None]
    advice_id: Mapped[UUID | None]
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payment_event_id: Mapped[UUID | None]
    linked_order_ref: Mapped[str | None] = mapped_column(String(240))
    settlement_issue: Mapped[str | None] = mapped_column(String(300))
    resumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resumed_contract: Mapped[list | None] = mapped_column(JSONB(none_as_null=True))
    request: Mapped[dict] = mapped_column(JSONB)
    result: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    error: Mapped[str | None] = mapped_column(String(200))
