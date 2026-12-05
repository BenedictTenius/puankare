"""One page commits its raw facts, derived bindings and checkpoint together."""

import hashlib
import json
from datetime import UTC, datetime

from sqlalchemy import exists, select
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from ..accounts.models import Account, AccountReference
from ..decisions.lifecycle import schedule_billing_review
from ..events.models import SourceEvent
from ..identity import Tenant
from .contracts import BatchInput, CrmAccount, Event, Payment
from .mappings import (
    ImportConflict,
    link_account,
    link_payment,
    reconcile_orders,
    refresh_crm,
)
from .models import ImportBatch, Integration

TITLES = {
    "crm.channel": "Согласие и пауза контакта",
    "crm.touch": "Состоявшийся коммерческий контакт",
    "billing.account_history": "Покрытие платёжной истории клиента",
    "crm.account": "Обновлён аккаунт",
    "crm.contact": "Обновлён контакт",
    "billing.order": "Состояние заказа",
    "billing.subscription": "Состояние подписки",
    "billing.payment": "Состояние платежа",
    "billing.refund": "Состояние возврата",
    "usage.environment": "Конфигурация продукта",
    "usage.recorded": "Использование функции",
}


def batch_by_key(db, tenant_id, source, batch_id):
    return db.scalar(
        select(ImportBatch).where(
            ImportBatch.tenant_id == tenant_id,
            ImportBatch.source == source,
            ImportBatch.batch_id == batch_id,
        )
    )


def checkpoint(source: Integration, page: BatchInput):
    if page.mode == "history" and (
        source.generation != page.generation or source.cursor != page.cursor
    ):
        raise ImportConflict(
            "Контрольная точка изменилась. Загрузите текущий курсор источника."
        )


def enqueue(db: Session, source: Integration, page: BatchInput):
    body = page.model_dump(mode="json")
    fingerprint = hashlib.sha256(
        json.dumps(
            body, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
    ).hexdigest()
    existing = batch_by_key(db, source.tenant_id, source.source, page.batch_id)
    if existing is not None:
        if existing.fingerprint != fingerprint:
            raise ImportConflict("Тот же ID пакета получен с другим содержимым.")
        return existing
    checkpoint(source, page)
    if any(
        source.kind not in ("combined", e.event_type.split(".")[0]) for e in page.events
    ):
        raise ImportConflict("Тип события не принадлежит этому источнику.")
    if page.replaces_batch_id:
        old = batch_by_key(db, source.tenant_id, source.source, page.replaces_batch_id)
        if (
            old is None
            or old.state != "failed"
            or any(old.body[k] != body[k] for k in ("mode", "generation", "cursor"))
        ):
            raise ImportConflict(
                "Для замены нужен ошибочный пакет на той же контрольной точке."
            )
    if page.mode == "history":
        failed = db.scalar(
            select(ImportBatch.batch_id)
            .where(
                ImportBatch.tenant_id == source.tenant_id,
                ImportBatch.source == source.source,
                ImportBatch.state == "failed",
                ImportBatch.body["mode"].astext == "history",
                ImportBatch.body["generation"].as_integer() == page.generation,
                ImportBatch.body["cursor"].astext.is_not_distinct_from(page.cursor),
            )
            .order_by(ImportBatch.received_at.desc(), ImportBatch.id.desc())
            .limit(1)
        )
        if failed and page.replaces_batch_id != failed:
            raise ImportConflict(
                "Исправление должно ссылаться на последний ошибочный пакет этой страницы."
            )
        queued = db.scalar(
            select(
                exists().where(
                    ImportBatch.tenant_id == source.tenant_id,
                    ImportBatch.source == source.source,
                    ImportBatch.state == "queued",
                    ImportBatch.body["mode"].astext == "history",
                )
            )
        )
        if queued:
            raise ImportConflict("Предыдущая страница истории ещё обрабатывается.")
    batch = ImportBatch(
        tenant_id=source.tenant_id,
        source=source.source,
        batch_id=page.batch_id,
        body=body,
        fingerprint=fingerprint,
    )
    db.add(batch)
    db.flush()
    return batch


def record(db, source, event: Event, batch, at):
    owner = source.tenant_id
    name = source.source
    payload = event.payload.model_dump(mode="json")
    stored = db.scalar(
        select(SourceEvent).where(
            SourceEvent.tenant_id == owner,
            SourceEvent.source == name,
            SourceEvent.external_id == event.external_id,
        )
    )
    if stored:
        if (
            stored.event_type,
            stored.occurred_at,
            stored.schema_version,
            stored.account_ref,
            stored.payload,
        ) != (
            event.event_type,
            event.occurred_at,
            event.schema_version,
            event.account_ref,
            payload,
        ):
            raise ImportConflict(f"Противоречащие данные события {event.external_id}.")
        return False

    if event.event_type == "billing.order" and payload.get("offer_id"):
        # The internal order is tenant-wide. A later source snapshot cannot
        # reassign a captured payment to a second commercial offer.
        previous_offer = SourceEvent.payload["offer_id"].astext
        conflict = db.scalar(
            select(
                exists().where(
                    SourceEvent.tenant_id == owner,
                    SourceEvent.event_type == "billing.order",
                    SourceEvent.payload["order_ref"].astext == payload["order_ref"],
                    previous_offer.is_not(None),
                    previous_offer != payload["offer_id"],
                )
            )
        )
        if conflict:
            raise ImportConflict("Заказ уже связан с другим коммерческим предложением.")
    kind = event.event_type.split(".")[0]
    db.add(
        SourceEvent(
            tenant_id=owner,
            source=name,
            external_id=event.external_id,
            account_ref=event.account_ref,
            event_type=event.event_type,
            category=kind,
            schema_version=event.schema_version,
            occurred_at=event.occurred_at,
            received_at=batch.received_at,
            import_batch_id=batch.id,
            available_at=at,
            title=TITLES[event.event_type],
            description=payload.get("feature") or "",
            payload=payload,
        )
    )
    db.flush()
    if isinstance(event, CrmAccount) and not db.get(
        AccountReference, (owner, name, event.account_ref)
    ):
        account = Account(
            tenant_id=owner,
            name=event.payload.name,
            segment=event.payload.segment,
            created_at=event.occurred_at,
        )
        db.add(account)
        db.flush()
        link_account(db, owner, name, event.account_ref, account.id, at)
    if isinstance(event, Payment) and event.payload.order_ref:
        link_payment(
            db, owner, name, event.payload.payment_ref, event.payload.order_ref, at
        )
    return True


def apply_page(db, source, batch, at):
    page = BatchInput.model_validate(batch.body)
    checkpoint(source, page)
    subjects = set()
    added_ids = []
    changed_payments = []
    for event in page.events:
        if record(db, source, event, batch, at):
            added_ids.append(event.external_id)
            if isinstance(event, Payment) and event.payload.order_ref:
                changed_payments.append(event.payload.payment_ref)
            if event.account_ref and event.event_type.startswith("crm."):
                subjects.add(event.account_ref)
    for ref in sorted(subjects):
        refresh_crm(db, source.tenant_id, source.source, ref)
    added = len(added_ids)
    if added and source.kind in ("billing", "combined"):
        reconcile_orders(
            db,
            source.tenant_id,
            source.source,
            at,
            changed_ids=added_ids,
            changed_payments=changed_payments,
            changed_accounts=subjects,
        )
        schedule_billing_review(db, source.tenant_id, at)
    if page.mode == "history":
        if page.next_cursor is not None:
            # Checking every previous outgoing cursor prevents longer cursor cycles as well.
            repeated = db.scalar(
                select(
                    exists().where(
                        ImportBatch.tenant_id == source.tenant_id,
                        ImportBatch.source == source.source,
                        ImportBatch.state == "applied",
                        ImportBatch.body["generation"].as_integer() == page.generation,
                        ImportBatch.body["next_cursor"].astext == page.next_cursor,
                    )
                )
            )
            if repeated:
                raise ImportConflict("Источник повторил ранее пройденный курсор.")
        source.cursor = page.next_cursor
        if page.final:
            source.generation += 1
            source.history_complete_at = source.history_complete_at or at
            if page.attests_full_history:
                source.coverage_confirmed_at = source.coverage_confirmed_at or at
    if page.replaces_batch_id:
        old = batch_by_key(db, source.tenant_id, source.source, page.replaces_batch_id)
        if old is None or old.state != "failed":
            raise ImportConflict("Исходный пакет уже обработан или заменён.")
        while old is not None and old.state == "failed":
            old.state, old.superseded_at = "superseded", at
            previous = old.body.get("replaces_batch_id")
            old = (
                batch_by_key(db, source.tenant_id, source.source, previous)
                if previous
                else None
            )
    source.last_success_at = at
    batch.state, batch.applied_at, batch.added, batch.duplicates = (
        "applied",
        at,
        added,
        len(page.events) - added,
    )
    batch.error = None


def process_one(db: Session, at: datetime | None = None):
    # At most one writer per tenant. Other tenants can make progress in parallel.
    pending = exists().where(
        ImportBatch.tenant_id == Tenant.id, ImportBatch.state == "queued"
    )
    oldest = (
        select(ImportBatch.received_at)
        .where(ImportBatch.tenant_id == Tenant.id, ImportBatch.state == "queued")
        .order_by(ImportBatch.received_at)
        .limit(1)
        .scalar_subquery()
    )
    owner = db.scalar(
        select(Tenant.id)
        .where(pending)
        .order_by(oldest, Tenant.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if owner is None:
        return None
    batch = db.scalars(
        select(ImportBatch)
        .where(ImportBatch.tenant_id == owner, ImportBatch.state == "queued")
        .order_by(ImportBatch.received_at, ImportBatch.id)
        .limit(1)
    ).one()
    source = db.get(Integration, (owner, batch.source))
    try:
        with db.begin_nested():
            apply_page(db, source, batch, at or datetime.now(UTC))
    except (DataError, IntegrityError):
        batch.state, batch.error = (
            "failed",
            "Данные пакета нарушают ограничения базы. Проверьте поля и связи.",
        )
    except ImportConflict as error:
        batch.state, batch.error = "failed", str(error)
    db.flush()
    return batch
