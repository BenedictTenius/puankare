"""Resolve direct identity and, for billing, the explicit payment → order → account chain."""

from sqlalchemy import and_, func, select

from ..accounts.models import AccountReference
from ..billing.models import OrderOwner, PaymentOrder
from .models import SourceEvent


def subject_match():
    return and_(
        SourceEvent.tenant_id == AccountReference.tenant_id,
        SourceEvent.source == AccountReference.source,
        SourceEvent.account_ref == AccountReference.external_id,
    )


def order_key():
    return func.coalesce(
        SourceEvent.payload["order_ref"].astext, PaymentOrder.order_ref
    )


def owner_key():
    return func.coalesce(AccountReference.account_id, OrderOwner.account_id)


def with_owner(query, known_at=None):
    direct = subject_match()
    payment = and_(
        SourceEvent.category == "billing",
        PaymentOrder.tenant_id == SourceEvent.tenant_id,
        PaymentOrder.source == SourceEvent.source,
        PaymentOrder.payment_ref == SourceEvent.payload["payment_ref"].astext,
    )
    order = and_(
        SourceEvent.category == "billing",
        OrderOwner.tenant_id == SourceEvent.tenant_id,
        OrderOwner.order_ref == order_key(),
    )
    if known_at is not None:
        direct = and_(direct, AccountReference.linked_at <= known_at)
        payment = and_(payment, PaymentOrder.linked_at <= known_at)
        order = and_(order, OrderOwner.linked_at <= known_at)
    return (
        query.outerjoin(AccountReference, direct)
        .outerjoin(PaymentOrder, payment)
        .outerjoin(OrderOwner, order)
    )


def directly_owned_events(tenant, account, as_of, known_at):
    return (
        select(SourceEvent)
        .join(AccountReference, subject_match())
        .where(
            SourceEvent.tenant_id == tenant,
            AccountReference.account_id == account,
            AccountReference.linked_at <= known_at,
            SourceEvent.occurred_at <= as_of,
            SourceEvent.received_at <= known_at,
            SourceEvent.available_at <= known_at,
        )
    )
