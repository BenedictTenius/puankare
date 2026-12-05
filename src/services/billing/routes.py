from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import AwareDatetime

from ..accounts.queries import find_account
from ..identity import Current, Db
from .profile import BillingProfile, account_billing

router = APIRouter(tags=["Биллинг"])
Page = Annotated[int, Query(ge=1, le=1_000_000)]
Size = Annotated[int, Query(ge=1, le=100)]


@router.get("/accounts/{account_id}/billing")
def billing(
    account_id: UUID,
    owner: Current,
    db: Db,
    as_of: AwareDatetime | None = None,
    known_at: AwareDatetime | None = None,
    page: Page = 1,
    page_size: Size = 20,
) -> BillingProfile:
    find_account(db, owner.tenant_id, account_id)
    now = datetime.now(UTC)
    return account_billing(
        db,
        owner.tenant_id,
        account_id,
        as_of or known_at or now,
        known_at or now,
        page,
        page_size,
    )
