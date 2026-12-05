from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from ..identity import Current, Db
from .contracts import AccountDetail, AccountPage, DirectorySummary, WorkspaceView
from .queries import account_detail, directory_summary, list_accounts

router = APIRouter(tags=["Кабинет"])


@router.get("/workspace")
def workspace(principal: Current) -> WorkspaceView:
    return WorkspaceView(
        tenant_id=principal.tenant_id,
        tenant_name=principal.tenant_name,
        operator_name=principal.operator_name,
        timezone=principal.timezone,
    )


@router.get("/accounts/summary")
def summary(db: Db, principal: Current) -> DirectorySummary:
    return directory_summary(db, principal.tenant_id)


@router.get("/accounts")
def accounts(
    db: Db,
    principal: Current,
    q: Annotated[str, Query(max_length=160)] = "",
    segment: Annotated[str | None, Query(max_length=100)] = None,
    with_primary_contact: bool | None = None,
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> AccountPage:
    return list_accounts(
        db,
        principal.tenant_id,
        q.strip(),
        segment,
        with_primary_contact,
        page,
        page_size,
    )


@router.get("/accounts/{account_id}")
def detail(account_id: UUID, db: Db, principal: Current) -> AccountDetail:
    return account_detail(db, principal.tenant_id, account_id)
