"""Atomic monetary ledger. Business triggers choose when to call these transitions."""

from fastapi import HTTPException
from sqlalchemy import select

from .contracts import BudgetView
from .models import BudgetReservation, CampaignBudget


def budget_view(b):
    return BudgetView(
        id=b.id,
        name=b.name,
        currency=b.currency,
        limit_minor=b.limit_minor,
        reserved_minor=b.reserved_minor,
        spent_minor=b.spent_minor,
        available_minor=b.limit_minor - b.reserved_minor - b.spent_minor,
    )


def get_budget(db, tenant, budget_id, *, lock=False):
    query = select(CampaignBudget).where(
        CampaignBudget.tenant_id == tenant, CampaignBudget.id == budget_id
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    budget = db.scalar(query)
    if budget is None:
        raise HTTPException(404, "Бюджет не найден.")
    return budget


def create_budget(db, tenant, body, at):
    current = db.get(CampaignBudget, (tenant, body.id))
    if current:
        if (current.name, current.currency, current.limit_minor) != (
            body.name,
            body.currency,
            body.limit_minor,
        ):
            raise HTTPException(409, "Этот ID бюджета соответствует другим условиям.")
        return current
    current = CampaignBudget(tenant_id=tenant, **body.model_dump(), created_at=at)
    db.add(current)
    db.flush()
    return current


def reserve(db, tenant, budget_id, decision_id, amount_minor, currency, at):
    b = get_budget(db, tenant, budget_id, lock=True)
    if currency != b.currency or amount_minor < 0:
        raise HTTPException(409, "Сумма или валюта расходится с условиями бюджета.")
    entry = db.get(BudgetReservation, (tenant, decision_id))
    if entry:
        if (entry.budget_id, entry.amount_minor) != (budget_id, amount_minor):
            raise HTTPException(
                409, "По этому решению уже зарегистрирован другой резерв."
            )
        return entry
    if amount_minor > b.limit_minor - b.reserved_minor - b.spent_minor:
        raise HTTPException(409, "Свободного остатка бюджета недостаточно.")
    b.reserved_minor += amount_minor
    entry = BudgetReservation(
        tenant_id=tenant,
        budget_id=b.id,
        decision_id=decision_id,
        amount_minor=amount_minor,
        state="reserved",
        created_at=at,
    )
    db.add(entry)
    db.flush()
    return entry


def settle(db, tenant, budget_id, decision_id, state, at):
    b = get_budget(db, tenant, budget_id, lock=True)
    entry = db.get(BudgetReservation, (tenant, decision_id), populate_existing=True)
    if entry is None or entry.budget_id != b.id:
        raise HTTPException(404, "Резерв не найден.")
    if state not in ("spent", "released"):
        raise ValueError("Invalid settlement")
    if entry.state == state:
        return entry
    if entry.state != "reserved":
        raise HTTPException(409, "Резерв уже закрыт другим событием.")
    b.reserved_minor -= entry.amount_minor
    if state == "spent":
        b.spent_minor += entry.amount_minor
    entry.state, entry.ended_at = state, at
    db.flush()
    return entry
