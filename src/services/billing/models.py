from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKeyConstraint, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class PaymentOrder(Base):
    """A provider payment ID is local to the source. order_ref is the company's order ID."""

    __tablename__ = "payment_orders"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "source"], ["integrations.tenant_id", "integrations.source"]
        ),
        Index("ix_payment_orders_order", "tenant_id", "order_ref"),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(80), primary_key=True)
    payment_ref: Mapped[str] = mapped_column(String(200), primary_key=True)
    order_ref: Mapped[str] = mapped_column(String(200))
    linked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class OrderOwner(Base):
    __tablename__ = "order_owners"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "account_id"], ["accounts.tenant_id", "accounts.id"]
        ),
        Index("ix_order_owners_account", "tenant_id", "account_id"),
    )
    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    order_ref: Mapped[str] = mapped_column(String(200), primary_key=True)
    account_id: Mapped[UUID]
    linked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
