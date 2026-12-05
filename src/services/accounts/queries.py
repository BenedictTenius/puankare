from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, distinct, exists, func, or_, select
from sqlalchemy.orm import Session

from ..events.models import SourceEvent
from ..events.ownership import owner_key, with_owner
from .contracts import AccountDetail, AccountPage, AccountRow, DirectorySummary
from .models import Account, AccountReference, Contact


def directory_summary(db: Session, tenant_id: UUID) -> DirectorySummary:
    def count(model, *conditions):
        return (
            select(func.count())
            .select_from(model)
            .where(model.tenant_id == tenant_id, *conditions)
            .scalar_subquery()
        )

    accounts, responsible, events = db.execute(
        select(
            count(Account),
            count(Contact, Contact.is_primary),
            count(SourceEvent),
        )
    ).one()
    segments = db.scalars(
        select(distinct(Account.segment))
        .where(Account.tenant_id == tenant_id, Account.segment.is_not(None))
        .order_by(Account.segment)
    ).all()
    return DirectorySummary(
        accounts=accounts,
        with_primary_contact=responsible,
        events=events,
        segments=list(segments),
    )


def list_accounts(
    db: Session,
    tenant_id: UUID,
    query: str,
    segment: str | None,
    with_primary_contact: bool | None,
    page: int,
    page_size: int,
) -> AccountPage:
    base = (
        select(Account, Contact.name.label("primary_contact_name"))
        .outerjoin(
            Contact,
            and_(
                Contact.tenant_id == Account.tenant_id,
                Contact.account_id == Account.id,
                Contact.is_primary,
            ),
        )
        .where(Account.tenant_id == tenant_id)
    )
    if query:
        matching_reference = exists().where(
            AccountReference.tenant_id == tenant_id,
            AccountReference.account_id == Account.id,
            AccountReference.external_id.icontains(query, autoescape=True),
        )
        base = base.where(
            or_(Account.name.icontains(query, autoescape=True), matching_reference)
        )
    if segment is not None:
        base = base.where(Account.segment == segment)
    if with_primary_contact is not None:
        base = base.where(
            Contact.id.is_not(None) if with_primary_contact else Contact.id.is_(None)
        )
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    last_event = (
        with_owner(select(func.max(SourceEvent.occurred_at)).select_from(SourceEvent))
        .where(SourceEvent.tenant_id == tenant_id, owner_key() == Account.id)
        .correlate(Account)
        .scalar_subquery()
    )
    rows = db.execute(
        base.add_columns(last_event)
        .order_by(Account.name, Account.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = [
        AccountRow(
            id=a.id,
            name=a.name,
            segment=a.segment,
            primary_contact_name=contact,
            last_event_at=last,
        )
        for a, contact, last in rows
    ]
    return AccountPage(items=items, total=total, page=page, page_size=page_size)


def find_account(db: Session, tenant_id: UUID, account_id: UUID) -> Account:
    account = db.scalar(
        select(Account).where(Account.tenant_id == tenant_id, Account.id == account_id)
    )
    if account is None:
        raise HTTPException(404, "Клиент не найден.")
    return account


def account_detail(db: Session, tenant_id: UUID, account_id: UUID) -> AccountDetail:
    account = find_account(db, tenant_id, account_id)
    contacts = db.scalars(
        select(Contact)
        .where(Contact.tenant_id == tenant_id, Contact.account_id == account_id)
        .order_by(Contact.is_primary.desc(), Contact.name, Contact.id)
    ).all()
    references = db.scalars(
        select(AccountReference)
        .where(
            AccountReference.tenant_id == tenant_id,
            AccountReference.account_id == account_id,
        )
        .order_by(AccountReference.source, AccountReference.external_id)
    ).all()
    return AccountDetail(
        id=account.id,
        name=account.name,
        segment=account.segment,
        created_at=account.created_at,
        contacts=contacts,
        references=references,
    )
