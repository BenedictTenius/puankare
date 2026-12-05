"""Fund a saved quote, record operator action and settle against canonical billing."""

from datetime import datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import String, cast, exists, or_, select, update

from ..billing.profile import account_ledger, visible_billing_events
from ..events.models import SourceEvent
from ..finance.budget import reserve, settle
from ..identity import Tenant
from ..knowledge.models import Fact
from .models import DecisionRun

OPEN = ("awaiting_approval", "needs_review", "ready")


def review_evidence(db, row, at):
    if row.offer_state not in OPEN:
        return
    if row.sent_at:
        row.next_check_at = row.expires_at
        return
    facts = row.result.get("facts", [])
    ids = [UUID(f["fact_id"]) for f in facts]
    invalid = (
        db.scalar(
            select(
                exists().where(
                    Fact.tenant_id == row.tenant_id,
                    Fact.id.in_(ids),
                    or_(Fact.withdrawn_at <= at, Fact.valid_until <= at),
                )
            )
        )
        if ids
        else False
    )
    if invalid:
        row.offer_state = "needs_review"
    deadlines = [
        datetime.fromisoformat(f["valid_until"]) for f in facts if f.get("valid_until")
    ]
    row.next_check_at = min([row.expires_at, *[t for t in deadlines if t > at]])


def flag_withdrawal(db, tenant, fact_ids):
    # The commercial snapshot is immutable. Only the operational state changes.
    if not fact_ids:
        return
    related = or_(
        *(
            DecisionRun.result["facts"].contains([{"fact_id": str(key)}])
            for key in fact_ids
        )
    )
    db.execute(
        update(DecisionRun)
        .where(
            DecisionRun.tenant_id == tenant,
            DecisionRun.offer_state.in_(OPEN),
            DecisionRun.sent_at.is_(None),
            related,
        )
        .values(offer_state="needs_review")
        .execution_options(synchronize_session="fetch")
    )


def finalize(db, row, quote, at):
    if not quote:
        return
    row.finalized_at, row.expires_at = at, quote.valid_until
    if at >= quote.valid_until:
        row.offer_state = "expired"
        return
    if row.budget_id and quote.budget_cost_minor:
        reserve(
            db,
            row.tenant_id,
            row.budget_id,
            row.id,
            quote.budget_cost_minor,
            quote.currency,
            at,
        )
    row.offer_state = "awaiting_approval" if quote.requires_approval else "ready"
    review_evidence(db, row, at)


def close(db, row, state, at):
    if row.budget_id and int(row.result["quote"]["budget_cost_minor"]):
        settle(
            db,
            row.tenant_id,
            row.budget_id,
            row.id,
            "spent" if state == "paid" else "released",
            at,
        )
    row.offer_state = state
    row.next_check_at = None


def review(db, row, verb, operator, at):
    if row.offer_state in OPEN:
        reconcile(db, row, at)
    target = {"approve": "ready", "reject": "rejected", "cancel": "canceled"}[verb]
    if row.offer_state == target or row.offer_state in ("expired", "paid"):
        return
    if row.offer_state == "needs_review" and verb == "approve":
        return
    if row.offer_state not in OPEN or (
        verb in ("approve", "reject") and row.offer_state != "awaiting_approval"
    ):
        raise HTTPException(
            409, "Это действие недоступно в текущем состоянии предложения."
        )
    if verb == "approve":
        row.offer_state = target
        row.approved_at = at
        row.approved_by = operator
    else:
        close(db, row, target, at)


def schedule_billing_review(db, tenant, at):
    # A payment may be imported before its order or identity mapping. Every successful
    # billing checkpoint/mapping wakes the linked offers without scanning account ledgers here.
    has_link = exists().where(
        SourceEvent.tenant_id == tenant,
        SourceEvent.event_type == "billing.order",
        SourceEvent.payload["offer_id"].astext == cast(DecisionRun.id, String),
    )
    db.execute(
        update(DecisionRun)
        .where(
            DecisionRun.tenant_id == tenant,
            DecisionRun.offer_state.is_not(None),
            (DecisionRun.offer_state != "paid")
            | (
                (DecisionRun.result["scenario"].astext == "subscription_resumption")
                & DecisionRun.resumed_at.is_(None)
            ),
            has_link,
        )
        .values(next_check_at=at)
        .execution_options(synchronize_session=False)
    )


def linked_receipt(row, ledger):
    quote = row.result["quote"]
    links = [o for o in ledger.orders if o.offer_id == row.id]
    if not links:
        return None, None, None
    if len(links) != 1:
        return (
            None,
            None,
            "Несколько заказов ссылаются на одно предложение. Требуется сверка.",
        )
    order = links[0]
    if order.order_status == "canceled" or order.product_ref != quote["product_ref"]:
        return None, None, "Проверьте статус и продукт связанного заказа."
    attempts = {}
    for e in ledger.order_events[order.order_ref]:
        p = e.payload
        if e.event_type == "billing.payment" and p["status"] == "succeeded":
            attempts.setdefault((e.source, p["payment_ref"]), e)
    if not attempts:
        return None, None, None
    total = 0
    for payment in attempts.values():
        p = payment.payload
        if p["currency"] != quote["currency"]:
            return (
                None,
                None,
                "Валюта связанной оплаты отличается от валюты предложения.",
            )
        # For a provider exposing only creation time, actual capture happened between
        # creation and the first observation of success. Both bounds must fit the promise.
        latest = (
            payment.received_at
            if p.get("time_basis") == "object_creation"
            else payment.occurred_at
        )
        if not row.finalized_at <= payment.occurred_at <= latest < row.expires_at:
            return (
                None,
                None,
                "Время успешной оплаты не подтверждено в пределах срока предложения.",
            )
        total += p["amount_minor"]
    if total != int(quote["price_minor"]):
        return (
            None,
            None,
            "Сумма связанных платежей отличается от зафиксированной цены.",
        )
    return order, payment, None


def record_resumption(row, ledger, order):
    if (
        row.result["scenario"] != "subscription_resumption"
        or not order.subscription_ref
        or row.resumed_at
    ):
        return
    # Activation may arrive later or be followed by another expiry before processing.
    for event in ledger.events:
        p = event.payload
        if (
            event.event_type == "billing.subscription"
            and event.source == order.order_source
            and p["subscription_ref"] == order.subscription_ref
            and p["status"] == "active"
            and p["product_ref"] == row.result["quote"]["product_ref"]
            and p["recurring_amount_minor"] > 0
            and event.occurred_at >= row.finalized_at
        ):
            row.resumed_at = event.occurred_at
            row.resumed_contract = [
                order.order_source,
                order.subscription_ref,
                event.id.hex,
            ]
            return


def reconcile(db, row, at):
    if not row.offer_state:
        return
    ledger = account_ledger(
        db, visible_billing_events(row.tenant_id, at, at), row.account_id
    )
    if row.offer_state == "paid":
        order = next(
            (o for o in ledger.orders if o.order_ref == row.linked_order_ref), None
        )
        if order:
            record_resumption(row, ledger, order)
        row.next_check_at = None
        return
    order, payment, issue = linked_receipt(row, ledger)
    if payment:
        row.payment_event_id = payment.id
        row.linked_order_ref = order.order_ref
        if row.offer_state in OPEN:
            if row.result["quote"]["requires_approval"] and (
                not row.approved_at or payment.occurred_at < row.approved_at
            ):
                issue = "Связанная оплата поступила до подтверждения менеджера."
            close(db, row, "paid", at)
            record_resumption(row, ledger, order)
        else:
            issue = "Резерв уже закрыт к получению связанной оплаты. Требуется сверка."
    row.settlement_issue = issue
    if row.offer_state in OPEN and row.expires_at <= at:
        close(db, row, "expired", at)
    row.next_check_at = None
    review_evidence(db, row, at)


def process_settlement(db, at):
    due = DecisionRun.next_check_at <= at
    tenant = db.scalar(
        select(Tenant.id)
        .where(exists().where(DecisionRun.tenant_id == Tenant.id, due))
        .order_by(Tenant.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if tenant is None:
        return None
    row = db.scalar(
        select(DecisionRun)
        .where(DecisionRun.tenant_id == tenant, due)
        .order_by(DecisionRun.next_check_at, DecisionRun.id)
        .limit(1)
    )
    reconcile(db, row, at)
    db.flush()
    return row
