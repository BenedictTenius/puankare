"""Call under the tenant write lock. Existing commercial identities cannot move implicitly."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ..accounts.models import Account, AccountReference, Contact
from ..billing.models import OrderOwner, PaymentOrder
from ..events.models import SourceEvent


class ImportConflict(ValueError):
    """Short operator-facing explanation, safe to retain on the incoming page."""


def link_account(
    db: Session,
    tenant_id: UUID,
    source: str,
    external_id: str,
    account_id: UUID,
    at: datetime,
):
    binding = db.get(AccountReference, (tenant_id, source, external_id))
    if binding and binding.account_id != account_id:
        raise ImportConflict("Внешний аккаунт уже связан с другим клиентом.")
    if not binding:
        db.add(
            AccountReference(
                tenant_id=tenant_id,
                source=source,
                external_id=external_id,
                account_id=account_id,
                linked_at=at,
            )
        )
        db.flush()


def link_order(db, tenant_id, order_ref, account_id, at):
    binding = db.get(OrderOwner, (tenant_id, order_ref))
    if binding and binding.account_id != account_id:
        raise ImportConflict("Заказ уже связан с другим клиентом.")
    if not binding:
        db.add(
            OrderOwner(
                tenant_id=tenant_id,
                order_ref=order_ref,
                account_id=account_id,
                linked_at=at,
            )
        )
        db.flush()


def link_payment(db, tenant_id, source, payment_ref, order_ref, at):
    binding = db.get(PaymentOrder, (tenant_id, source, payment_ref))
    if binding and binding.order_ref != order_ref:
        raise ImportConflict("Попытка оплаты уже связана с другим заказом.")
    if not binding:
        db.add(
            PaymentOrder(
                tenant_id=tenant_id,
                source=source,
                payment_ref=payment_ref,
                order_ref=order_ref,
                linked_at=at,
            )
        )
        db.flush()


def reconcile_orders(
    db,
    tenant_id,
    source,
    at,
    *,
    account_ref=None,
    payment_ref=None,
    order_ref=None,
    changed_ids=None,
    changed_payments=(),
    changed_accounts=(),
):
    """Either the fact or a binding may arrive first. Both entry points call this join."""
    event = SourceEvent
    order = func.coalesce(event.payload["order_ref"].astext, PaymentOrder.order_ref)
    query = (
        select(order, AccountReference.account_id)
        .select_from(event)
        .join(
            AccountReference,
            and_(
                AccountReference.tenant_id == event.tenant_id,
                AccountReference.source == event.source,
                AccountReference.external_id == event.account_ref,
            ),
        )
        .outerjoin(
            PaymentOrder,
            and_(
                PaymentOrder.tenant_id == event.tenant_id,
                PaymentOrder.source == event.source,
                PaymentOrder.payment_ref == event.payload["payment_ref"].astext,
            ),
        )
        .where(
            event.tenant_id == tenant_id,
            event.source == source,
            event.category == "billing",
            order.is_not(None),
        )
    )
    if account_ref is not None:
        query = query.where(event.account_ref == account_ref)
    if payment_ref is not None:
        query = query.where(event.payload["payment_ref"].astext == payment_ref)
    if order_ref is not None:
        query = query.where(order == order_ref)
    if changed_ids is not None:
        query = query.where(
            or_(
                event.external_id.in_(changed_ids),
                event.payload["payment_ref"].astext.in_(changed_payments),
                event.account_ref.in_(changed_accounts),
            )
        )
    query = query.outerjoin(
        OrderOwner,
        and_(OrderOwner.tenant_id == event.tenant_id, OrderOwner.order_ref == order),
    ).where(OrderOwner.account_id.is_distinct_from(AccountReference.account_id))
    for observed_order, account_id in db.execute(query.distinct()):
        link_order(db, tenant_id, observed_order, account_id, at)


def refresh_crm(db: Session, tenant_id: UUID, source: str, account_ref: str):
    binding = db.get(AccountReference, (tenant_id, source, account_ref))
    if not binding:
        return
    account = db.get(Account, binding.account_id)
    # A late contact snapshot or a newly linked CRM alias must yield the same profile.
    snapshots = db.scalars(
        select(SourceEvent)
        .join(
            AccountReference,
            and_(
                SourceEvent.tenant_id == AccountReference.tenant_id,
                SourceEvent.source == AccountReference.source,
                SourceEvent.account_ref == AccountReference.external_id,
            ),
        )
        .where(
            SourceEvent.tenant_id == tenant_id,
            AccountReference.account_id == binding.account_id,
            SourceEvent.event_type.in_(["crm.account", "crm.contact"]),
        )
        .order_by(
            SourceEvent.occurred_at.desc(),
            SourceEvent.source.desc(),
            SourceEvent.external_id.desc(),
        )
    )
    latest_contacts = {}
    account_applied = False
    for event in snapshots:
        data = event.payload
        if event.event_type == "crm.account" and not account_applied:
            account.name, account.segment = data["name"], data.get("segment")
            account_applied = True
        if event.event_type == "crm.contact":
            latest_contacts.setdefault((event.source, data["contact_ref"]), data)

    if not latest_contacts:
        return
    contacts = db.scalars(
        select(Contact).where(
            Contact.tenant_id == tenant_id, Contact.account_id == binding.account_id
        )
    ).all()
    by_ref = {(c.source, c.external_id): c for c in contacts}
    chosen = next(
        (key for key, data in latest_contacts.items() if data["is_primary"]), None
    )
    for key, contact in by_ref.items():
        if contact.is_primary and (chosen is not None or key in latest_contacts):
            contact.is_primary = False
    db.flush()  # PostgreSQL checks the partial unique index on each UPDATE.
    for key, data in latest_contacts.items():
        contact = by_ref.get(key)
        if contact is None:
            existing = db.scalar(
                select(Contact.id).where(
                    Contact.tenant_id == tenant_id,
                    Contact.source == key[0],
                    Contact.external_id == key[1],
                )
            )
            if existing:
                raise ImportConflict("Контакт уже связан с другим клиентом.")
            contact = Contact(
                tenant_id=tenant_id,
                account_id=binding.account_id,
                source=key[0],
                external_id=key[1],
            )
            db.add(contact)
        contact.name, contact.position, contact.email = (
            data["name"],
            data.get("position"),
            data.get("email"),
        )
        contact.phone = data.get("phone")
        contact.is_primary = key == chosen
