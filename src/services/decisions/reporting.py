"""Observed billing and counts by commercial scenario, independent of delivery attribution."""

from datetime import datetime

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import distinct, func, select

from ..billing.profile import MinorUnits, account_billing
from ..finance.pricing import round_minor
from . import jobs
from .engine import contract_mrr
from .models import DecisionRun


class Metric(BaseModel):
    scenario: str
    offers: int
    paid: int
    confirmed_resumptions: int


def metrics(db, tenant) -> list[Metric]:
    scenario = DecisionRun.result["scenario"].astext
    rows = db.execute(
        select(
            scenario,
            func.count(),
            func.count().filter(DecisionRun.offer_state == "paid"),
            func.count(distinct(DecisionRun.resumed_contract)).filter(
                DecisionRun.resumed_at.is_not(None)
            ),
        )
        .where(
            DecisionRun.tenant_id == tenant,
            DecisionRun.offer_state.is_not(None),
            DecisionRun.finalized_at < DecisionRun.expires_at,
        )
        .group_by(scenario)
    )
    totals = {
        key: Metric(
            scenario=key, offers=count, paid=paid, confirmed_resumptions=resumed
        )
        for key, count, paid, resumed in rows
    }
    return [
        totals.get(key, Metric(scenario=key, offers=0, paid=0, confirmed_resumptions=0))
        for key in (
            "expansion",
            "second_purchase",
            "subscription_resumption",
            "first_payment",
        )
    ]


class ObservedBilling(BaseModel):
    as_of: datetime
    currency: str | None = None
    current_mrr_minor: MinorUnits | None = None
    observed_change_mrr_minor: MinorUnits | None = None
    observed_change_arr_minor: MinorUnits | None = None
    reason: str


def observed(db, tenant, decision_id, as_of, known_at, now) -> ObservedBilling:
    run = jobs.require_run(db, tenant, decision_id)
    known = known_at or now
    at = as_of or known
    if at < run.as_of or at > known or known > now or known < run.known_at:
        raise HTTPException(422, "Для сравнения нужен доступный срез после решения.")
    result = jobs.run_view(db, run).result
    if not result or not result.quote or not result.quote.expansion:
        return ObservedBilling(
            as_of=at, reason="Решение не содержит предложения расширить договор."
        )
    currency = result.quote.currency
    billing = account_billing(db, tenant, run.account_id, at, known)
    if billing.history_issues or any(
        s.status == "active" and s.currency != currency for s in billing.subscriptions
    ):
        return ObservedBilling(
            as_of=at,
            currency=currency,
            reason="Для измерения изменения договора требуется полная сопоставимая история биллинга.",
        )
    current = contract_mrr(billing.subscriptions, currency)
    baseline = contract_mrr(result.subscriptions, currency)
    return ObservedBilling(
        as_of=at,
        currency=currency,
        current_mrr_minor=round_minor(current),
        observed_change_mrr_minor=round_minor(current - baseline),
        observed_change_arr_minor=round_minor(12 * (current - baseline)),
        reason="Изменение всего договора по записям биллинга относительно сохранённого среза.",
    )
