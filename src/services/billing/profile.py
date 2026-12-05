"""Order-level cash facts and the payment-history gate. The campaign engine consumes this result."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, PlainSerializer
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session

from ..events.models import SourceEvent
from ..events.ownership import order_key, owner_key, with_owner
from ..integrations.contracts import SubscriptionData
from ..integrations.models import ImportBatch, Integration, ProviderScan

LEGACY_MONEY = ("order.paid", "refund.succeeded")

MinorUnits = Annotated[int, PlainSerializer(str, return_type=str, when_used="json")]


class Cash(BaseModel):
    currency: str
    paid_minor: MinorUnits
    refunded_minor: MinorUnits
    net_minor: MinorUnits


class OrderState(BaseModel):
    order_source: str | None = None
    subscription_ref: str | None = None
    offer_id: UUID | None = None
    order_ref: str
    order_status: str | None
    product_ref: str | None
    expected_second_purchase_at: datetime | None
    ever_paid: bool
    retained_purchase: bool | None
    first_paid_at: datetime | None
    amounts: list[Cash]


class SubscriptionState(SubscriptionData):
    source: str
    recurring_amount_minor: MinorUnits


class BillingProfile(BaseModel):
    as_of: datetime
    known_at: datetime
    ever_paid_orders: int
    retained_orders: int
    first_payment_status: str
    history_issues: list[str]
    orders: list[OrderState]
    subscriptions: list[SubscriptionState]
    total_orders: int
    page: int


def order_state(order_ref, events):
    # Input is sorted by business time with a stable source-key tie breaker.
    attempts, refunds, legacy_paid, legacy_refunds = {}, {}, {}, {}
    order = {}
    order_source = None
    offer_id = None
    subscription_links = set()
    paid_times = []
    unknown_paid_time = False
    known_amounts = True
    saw_legacy_payment = False
    for event in events:
        p = event.payload
        key = (event.source, p.get("payment_ref"))
        if event.event_type == "billing.order":
            order = p
            order_source = event.source
            offer_id = p.get("offer_id") or offer_id
            if p.get("subscription_ref"):
                subscription_links.add((event.source, p["subscription_ref"]))
        elif event.event_type in LEGACY_MONEY:
            if event.event_type == "order.paid":
                saw_legacy_payment = True
                paid_times.append(event.occurred_at)
            amount, currency = p.get("amount_minor"), p.get("currency")
            if (
                type(amount) is not int
                or amount <= 0
                or not isinstance(currency, str)
                or len(currency) != 3
                or not currency.isascii()
                or not currency.isalpha()
            ):
                known_amounts = False
            elif event.event_type == "order.paid":
                legacy_paid[currency] = amount
            else:
                legacy_refunds[(event.source, event.external_id)] = p
        elif event.event_type == "billing.payment" and p["status"] == "succeeded":
            attempts[key] = p
            if p.get("time_basis") == "object_creation":
                unknown_paid_time = True
            else:
                paid_times.append(event.occurred_at)
        elif event.event_type == "billing.refund" and p["status"] == "succeeded":
            refunds[(event.source, p["refund_ref"])] = p
    paid, returned = defaultdict(int), defaultdict(int)
    for p in attempts.values():
        paid[p["currency"]] += p["amount_minor"]
    # A legacy order receipt already summarizes its payments.
    for currency, amount in legacy_paid.items():
        paid[currency] = max(paid[currency], amount)
    for p in (*refunds.values(), *legacy_refunds.values()):
        returned[p["currency"]] += p["amount_minor"]
    totals = [
        Cash(
            currency=c,
            paid_minor=paid[c],
            refunded_minor=returned[c],
            net_minor=paid[c] - returned[c],
        )
        for c in sorted(paid.keys() | returned.keys())
    ]
    binding = (
        next(iter(subscription_links))
        if len(subscription_links) == 1
        else (order_source, None)
    )
    return OrderState(
        order_ref=order_ref,
        order_status=order.get("status"),
        order_source=binding[0],
        offer_id=offer_id,
        subscription_ref=binding[1],
        product_ref=order.get("product_ref"),
        expected_second_purchase_at=order.get("expected_second_purchase_at"),
        ever_paid=bool(attempts) or saw_legacy_payment,
        retained_purchase=(
            order.get("status") != "canceled" and any(v.net_minor > 0 for v in totals)
        )
        if known_amounts
        else None,
        first_paid_at=min(paid_times) if paid_times and not unknown_paid_time else None,
        amounts=totals if known_amounts else [],
    )


def confirmed_money():
    return or_(
        SourceEvent.event_type.in_(["order.paid", "refund.succeeded"]),
        and_(
            SourceEvent.event_type.in_(["billing.payment", "billing.refund"]),
            SourceEvent.payload["status"].astext == "succeeded",
        ),
    )


def visible(as_of, known_at):
    return and_(
        SourceEvent.occurred_at <= as_of,
        SourceEvent.received_at <= known_at,
        SourceEvent.available_at <= known_at,
        or_(
            SourceEvent.payload["time_basis"].astext.is_distinct_from(
                "object_creation"
            ),
            SourceEvent.received_at <= as_of,
        ),
    )


def coverage_issues(db, tenant_id, known_at):
    sources = db.scalars(
        select(Integration)
        .where(
            Integration.tenant_id == tenant_id,
            Integration.kind.in_(["billing", "combined"]),
            Integration.created_at <= known_at,
        )
        .order_by(Integration.source)
    ).all()
    if not sources:
        return ["Нет источника платёжной истории."]
    issues = []
    for source in sources:
        batches = [
            ImportBatch.tenant_id == tenant_id,
            ImportBatch.source == source.source,
        ]
        if (
            source.coverage_confirmed_at is None
            or source.coverage_confirmed_at > known_at
        ):
            issues.append(
                f"{source.source} · полнота платёжной истории не подтверждена."
            )
        else:
            last = db.scalar(
                select(func.max(ImportBatch.applied_at)).where(
                    *batches, ImportBatch.applied_at <= known_at
                )
            )
            if (
                last is None
                or last + timedelta(hours=source.stale_after_hours) < known_at
            ):
                issues.append(f"{source.source} · устарела синхронизация.")
        last_page = db.scalar(
            select(ImportBatch.body["final"].as_boolean())
            .where(
                *batches,
                ImportBatch.body["mode"].astext == "history",
                ImportBatch.applied_at <= known_at,
            )
            .order_by(ImportBatch.applied_at.desc(), ImportBatch.id.desc())
            .limit(1)
        )
        if last_page is False:
            issues.append(
                f"{source.source} · получена только часть страниц текущего обхода."
            )
        unresolved = db.scalar(
            select(
                exists().where(
                    *batches,
                    ImportBatch.received_at <= known_at,
                    or_(
                        ImportBatch.applied_at.is_(None),
                        ImportBatch.applied_at > known_at,
                    ),
                    or_(
                        ImportBatch.superseded_at.is_(None),
                        ImportBatch.superseded_at > known_at,
                    ),
                )
            )
        )
        unfinished_scan = db.scalar(
            select(
                exists().where(
                    ProviderScan.tenant_id == tenant_id,
                    ProviderScan.source == source.source,
                    ProviderScan.started_at <= known_at,
                    or_(
                        ProviderScan.completed_at.is_(None),
                        ProviderScan.completed_at > known_at,
                    ),
                )
            )
        )
        if unfinished_scan:
            issues.append(f"{source.source} · обход провайдера ещё не завершён.")
        if unresolved:
            issues.append(f"{source.source} · есть необработанные пакеты.")
    return issues


def visible_billing_events(tenant_id, as_of, known_at):
    return with_owner(
        select(SourceEvent, order_key().label("order_ref")).select_from(SourceEvent),
        known_at,
    ).where(
        SourceEvent.tenant_id == tenant_id,
        SourceEvent.category == "billing",
        visible(as_of, known_at),
    )


@dataclass
class AccountLedger:
    orders: list[OrderState]
    order_events: dict[str, list[SourceEvent]]
    subscription_events: dict[tuple[str, str], SourceEvent]
    payment_seen: bool
    missing_order: bool
    unsupported: bool
    events: list[SourceEvent]
    incomplete_sources: list[str]
    pending_payment: bool


def account_ledger(db, base, account_id):
    owned = db.execute(
        base.where(owner_key() == account_id).order_by(
            SourceEvent.occurred_at, SourceEvent.source, SourceEvent.external_id
        )
    )
    groups = defaultdict(list)
    subscriptions = {}
    evidence = False
    missing_order = False
    unsupported = False
    events = []
    payment_states = {}
    source_history = {}
    for event, order_ref in owned:
        events.append(event)
        if event.import_batch_id is None and (
            event.schema_version != 1 or event.event_type not in LEGACY_MONEY
        ):
            unsupported = True
            continue
        if event.event_type == "billing.account_history":
            source_history[event.source] = event.payload["complete"]
        if event.event_type == "billing.payment":
            payment_states[(event.source, event.payload["payment_ref"])] = (
                order_ref,
                event.payload["status"],
            )
        if event.event_type == "billing.subscription":
            subscriptions[(event.source, event.payload["subscription_ref"])] = event
        if order_ref:
            groups[order_ref].append(event)
        if event.event_type in ("order.paid", "refund.succeeded") or (
            event.event_type in ("billing.payment", "billing.refund")
            and event.payload["status"] == "succeeded"
        ):
            evidence = True
            missing_order = missing_order or order_ref is None
    orders = [order_state(key, groups[key]) for key in sorted(groups)]
    paid_refs = {order.order_ref for order in orders if order.ever_paid}
    return AccountLedger(
        orders,
        groups,
        subscriptions,
        evidence,
        missing_order,
        unsupported,
        events,
        sorted(source for source, complete in source_history.items() if not complete),
        any(
            status in ("pending", "waiting_for_capture") and ref not in paid_refs
            for ref, status in payment_states.values()
        ),
    )


def account_billing(
    db: Session,
    tenant_id: UUID,
    account_id: UUID,
    as_of: datetime,
    known_at: datetime,
    page=1,
    page_size=20,
    *,
    ledger=None,
):
    base = visible_billing_events(tenant_id, as_of, known_at)
    if ledger is None:
        ledger = account_ledger(db, base, account_id)
    orders = ledger.orders
    issues = coverage_issues(db, tenant_id, known_at)
    issues.extend(
        f"{source} · источник сообщил о неполной истории этого клиента."
        for source in ledger.incomplete_sources
    )
    if ledger.unsupported or any(o.retained_purchase is None for o in orders):
        issues.append(
            "Часть прежних записей биллинга требует уточнения формата или суммы."
        )
    if ledger.missing_order:
        issues.append("Есть успешная операция клиента без связи с заказом.")
    if as_of > known_at:
        issues.append("Время бизнеса выходит за границу известной истории.")
    unrecognized = and_(
        SourceEvent.import_batch_id.is_(None),
        or_(
            SourceEvent.schema_version != 1, SourceEvent.event_type.not_in(LEGACY_MONEY)
        ),
    )
    if db.scalar(
        select(
            base.where(
                owner_key().is_(None), or_(confirmed_money(), unrecognized)
            ).exists()
        )
    ):
        issues.append(
            "Есть несопоставленные успешные операции или нераспознанные записи биллинга."
        )
    if ledger.payment_seen:
        status = "paid_before"
    elif issues:
        status = "unknown"
    else:
        status = "no_prior_payment"
    start = (page - 1) * page_size
    return BillingProfile(
        as_of=as_of,
        known_at=known_at,
        ever_paid_orders=sum(s.ever_paid for s in orders),
        retained_orders=sum(s.retained_purchase is True for s in orders),
        first_payment_status=status,
        history_issues=issues,
        orders=orders[start : start + page_size],
        subscriptions=[
            SubscriptionState(source=source, **event.payload)
            for (source, _), event in sorted(ledger.subscription_events.items())
        ],
        total_orders=len(orders),
        page=page,
    )
