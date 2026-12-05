from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import write_session
from ..identity import Current, Db, lock_tenant
from . import book, budget
from .contracts import BudgetInput, BudgetPage, BudgetView, Edition, PublishPolicy
from .models import CampaignBudget

router = APIRouter(tags=["Финансовая модель"])
Page = Annotated[int, Query(ge=1, le=1_000_000)]
Size = Annotated[int, Query(ge=1, le=100)]
Write = Annotated[Session, Depends(write_session, scope="function")]


@router.get("/finance/policies")
def policies(
    owner: Current, db: Db, page: Page = 1, page_size: Size = 20
) -> list[Edition]:
    return [
        book.edition(row)
        for row in db.scalars(
            book.published(db, owner.tenant_id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ]


@router.post("/finance/policies")
def publish(owner: Current, db: Write, body: PublishPolicy) -> Edition:
    lock_tenant(db, owner.tenant_id)
    return book.edition(book.publish(db, owner.tenant_id, body, datetime.now(UTC)))


@router.get("/finance/budgets")
def budgets(owner: Current, db: Db, page: Page = 1, page_size: Size = 20) -> BudgetPage:
    query = select(CampaignBudget).where(CampaignBudget.tenant_id == owner.tenant_id)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.scalars(
        query.order_by(CampaignBudget.created_at.desc(), CampaignBudget.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return BudgetPage(items=[budget.budget_view(b) for b in items], total=total)


@router.post("/finance/budgets")
def add_budget(owner: Current, db: Write, body: BudgetInput) -> BudgetView:
    lock_tenant(db, owner.tenant_id)
    return budget.budget_view(
        budget.create_budget(db, owner.tenant_id, body, datetime.now(UTC))
    )


@router.get("/finance/budgets/{budget_id}")
def fund(budget_id: UUID, owner: Current, db: Db) -> BudgetView:
    return budget.budget_view(budget.get_budget(db, owner.tenant_id, budget_id))
