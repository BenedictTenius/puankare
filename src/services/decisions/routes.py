from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import AwareDatetime, BaseModel

from ..finance.routes import Page, Size, Write
from ..identity import Current, Db, lock_tenant
from ..delivery.outbox import operator_review
from . import jobs, lifecycle, reporting
from .contracts import Decision, ModelChoice, PreviewInput, RunInput, RunPage, RunView
from .models import ModelAdvice

router = APIRouter(tags=["Коммерческие решения"])


@router.post("/decisions/preview")
def preview(body: PreviewInput, owner: Current, db: Db, writer: Write) -> Decision:
    at, known = jobs.cut(body, datetime.now(UTC))
    return jobs.calculate(
        db,
        owner.tenant_id,
        body.account_id,
        body.channel,
        at,
        known,
        body.budget_id,
        memo_db=writer,
    )


@router.post("/decisions", status_code=202)
def queue(body: RunInput, owner: Current, db: Write, reader: Db) -> RunView:
    return jobs.run_view(
        db, jobs.enqueue(db, owner.tenant_id, body, datetime.now(UTC), reader=reader)
    )


@router.get("/decisions")
def decisions(
    owner: Current,
    db: Db,
    account_id: UUID | None = None,
    version_id: UUID | None = None,
    fact_id: UUID | None = None,
    scenario: Literal[
        "expansion", "second_purchase", "subscription_resumption", "first_payment"
    ]
    | None = None,
    page: Page = 1,
    page_size: Size = 20,
) -> RunPage:
    return jobs.runs(
        db,
        owner.tenant_id,
        account_id,
        page,
        page_size,
        version_id=version_id,
        fact_id=fact_id,
        scenario=scenario,
    )


@router.get("/decisions/metrics")
def metrics(owner: Current, db: Db) -> list[reporting.Metric]:
    return reporting.metrics(db, owner.tenant_id)


@router.get("/decisions/{decision_id}")
def decision(decision_id: UUID, owner: Current, db: Db) -> RunView:
    return jobs.run_view(db, jobs.require_run(db, owner.tenant_id, decision_id))


@router.get("/decisions/{decision_id}/billing-change")
def observed(
    decision_id: UUID,
    owner: Current,
    db: Db,
    as_of: AwareDatetime | None = None,
    known_at: AwareDatetime | None = None,
) -> reporting.ObservedBilling:
    return reporting.observed(
        db, owner.tenant_id, decision_id, as_of, known_at, datetime.now(UTC)
    )


@router.post("/decisions/{decision_id}/actions/{action}")
def act(
    decision_id: UUID,
    action: Literal["approve", "reject", "cancel", "reconcile"],
    owner: Current,
    db: Write,
) -> RunView:
    lock_tenant(db, owner.tenant_id)
    row = jobs.require_run(db, owner.tenant_id, decision_id)
    now = datetime.now(UTC)
    if action == "reconcile":
        lifecycle.reconcile(db, row, now)
    else:
        operator_review(db, row, action, owner.operator_id, now)
    db.flush()
    return jobs.run_view(db, row)


class AdviceView(BaseModel):
    id: UUID
    model: str | None
    status: str
    input_digest: str
    context: dict
    choice: ModelChoice | None


@router.get("/decisions/{decision_id}/advice")
def recorded_advice(decision_id: UUID, owner: Current, db: Db) -> AdviceView:
    run = jobs.require_run(db, owner.tenant_id, decision_id)
    if not run.advice_id:
        raise HTTPException(404, "Для этого решения модель не вызывалась.")
    memo = db.get(ModelAdvice, (owner.tenant_id, run.advice_id))
    return AdviceView.model_validate(memo, from_attributes=True)
