"""One calculation for interactive preview and durable PostgreSQL worker jobs."""

from datetime import UTC, datetime

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import exists, func, select

from ..accounts.models import Account
from ..accounts.queries import find_account
from ..finance import book
from ..finance.budget import get_budget
from ..finance.models import BudgetReservation
from ..identity import Tenant, lock_tenant
from . import advice, lifecycle
from .contracts import RunPage, RunRow, RunView
from .engine import decide, explain
from .models import DecisionRun, ModelAdvice
from .snapshot import account_snapshot


def cut(body, now):
    known = body.known_at or now
    at = body.as_of or known
    if at > known or known > now:
        raise HTTPException(
            422, "Срез должен находиться в пределах уже известной истории."
        )
    return at.astimezone(UTC), known.astimezone(UTC)


def inputs(
    db, tenant, account, channel, at, known, budget_id=None, *, lock_budget=False
):
    row = book.edition_at(db, tenant, at, known)
    edition = book.edition(row) if row else None
    snapshot = account_snapshot(db, tenant, account, at, known, channel)
    budget = get_budget(db, tenant, budget_id, lock=lock_budget) if budget_id else None
    available = (
        budget.limit_minor - budget.reserved_minor - budget.spent_minor
        if budget
        else None
    )
    result = decide(snapshot, edition, available_minor=available)
    if budget and edition and budget.currency != edition.policy.currency:
        result.quote = None
        result.variants = []
        result.action = "skip"
        result.facts = []
        explain(
            result, "budget_currency", "Валюта бюджета отличается от валюты политики."
        )
    return snapshot, edition, result, available


def calculate(
    db,
    tenant,
    account,
    channel,
    at,
    known,
    budget_id=None,
    *,
    memo_db=None,
    memo=None,
    lock_budget=False,
):
    snapshot, edition, result, available = inputs(
        db, tenant, account, channel, at, known, budget_id, lock_budget=lock_budget
    )
    if memo_db is not None:
        memo = advice.prepare(memo_db, tenant, snapshot, result, edition)
    result = advice.apply(snapshot, edition, result, memo, available)
    result.budget_id = budget_id
    result.budget_available_minor = available
    return result


def same_request(row, key):
    if row.request != key:
        raise HTTPException(409, "ID запроса уже связан с другими параметрами.")
    return row


def enqueue(db, tenant, body, now, *, reader=None):
    key = body.model_dump(mode="json", exclude={"request_id"})
    prev = db.get(DecisionRun, (tenant, body.request_id))
    if prev:
        return same_request(prev, key)
    at, known = cut(body, now)
    # Obtain the suggestion before locking budget or tenant rows. The worker rechecks
    # every monetary bound using the memo and the balance at actual price fixation.
    preview = calculate(
        reader or db,
        tenant,
        body.account_id,
        body.channel,
        at,
        known,
        body.budget_id,
        memo_db=db,
    )
    lock_tenant(db, tenant)
    prev = db.get(DecisionRun, (tenant, body.request_id))
    if prev:
        return same_request(prev, key)
    row = DecisionRun(
        tenant_id=tenant,
        id=body.request_id,
        account_id=body.account_id,
        channel=body.channel,
        budget_id=body.budget_id,
        advice_id=preview.advice_id,
        as_of=at,
        known_at=known,
        created_at=now,
        state="queued",
        request=key,
    )
    db.add(row)
    db.flush()
    return row


def process_decision(db, *, at=None):
    oldest = (
        select(func.min(DecisionRun.created_at))
        .where(DecisionRun.tenant_id == Tenant.id, DecisionRun.state == "queued")
        .scalar_subquery()
    )
    tenant = db.scalar(
        select(Tenant.id)
        .where(
            exists().where(
                DecisionRun.tenant_id == Tenant.id, DecisionRun.state == "queued"
            )
        )
        .order_by(oldest, Tenant.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if tenant is None:
        return None
    row = db.scalar(
        select(DecisionRun)
        .where(DecisionRun.tenant_id == tenant, DecisionRun.state == "queued")
        .order_by(DecisionRun.created_at, DecisionRun.id)
        .limit(1)
    )
    now = at or datetime.now(UTC)
    try:
        with db.begin_nested():
            memo = (
                db.get(ModelAdvice, (tenant, row.advice_id)) if row.advice_id else None
            )
            result = calculate(
                db,
                tenant,
                row.account_id,
                row.channel,
                row.as_of,
                row.known_at,
                row.budget_id,
                memo=memo,
                lock_budget=True,
            )
            row.result = result.model_dump(mode="json")
            row.policy_id = result.policy_id
            row.state = "completed"
            if row.budget_id:
                lifecycle.finalize(db, row, result.quote, now)
    except (ValidationError, HTTPException):
        row.state = "failed"
        row.error = "Входные данные расчёта требуют проверки."
    row.completed_at = now
    db.flush()
    return row


def require_run(db, tenant, key):
    row = db.get(DecisionRun, (tenant, key))
    if row is None:
        raise HTTPException(404, "Решение не найдено.")
    return row


def run_view(db, row):
    view = RunView.model_validate(row, from_attributes=True)
    entry = (
        db.get(BudgetReservation, (row.tenant_id, row.id)) if row.budget_id else None
    )
    if entry:
        view.reservation_minor = entry.amount_minor
        view.reservation_state = entry.state
    return view


def runs(
    db, tenant, account, page, size, *, version_id=None, fact_id=None, scenario=None
):
    query = (
        select(
            DecisionRun.id,
            DecisionRun.account_id,
            Account.name.label("account_name"),
            DecisionRun.state,
            DecisionRun.result["track"].astext.label("track"),
            DecisionRun.result["action"].astext.label("action"),
            DecisionRun.created_at,
        )
        .join_from(DecisionRun, Account)
        .where(DecisionRun.tenant_id == tenant)
    )
    if account:
        find_account(db, tenant, account)
        query = query.where(DecisionRun.account_id == account)
    evidence = {
        key: str(value)
        for key, value in (("version_id", version_id), ("fact_id", fact_id))
        if value
    }
    if evidence:
        query = query.where(DecisionRun.result["facts"].contains([evidence]))
    if scenario:
        query = query.where(
            DecisionRun.result["scenario"].astext == scenario,
            DecisionRun.finalized_at < DecisionRun.expires_at,
        )
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    data = db.execute(
        query.order_by(DecisionRun.created_at.desc(), DecisionRun.id)
        .offset((page - 1) * size)
        .limit(size)
    ).mappings()
    return RunPage(items=[RunRow(**r) for r in data], total=total)
