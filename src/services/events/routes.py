from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from ..accounts.queries import find_account
from ..identity import Current, Db
from .activity import ActivityWeek, day_bounds, latest_week
from .queries import EventPage, event_page

router = APIRouter(tags=["Хронология"])
Category = Annotated[str | None, Query(max_length=40)]
PageCursor = Annotated[str | None, Query(max_length=512)]
Limit = Annotated[int, Query(ge=1, le=100)]


@router.get("/events/activity")
def activity(db: Db, principal: Current) -> ActivityWeek:
    return latest_week(db, principal.tenant_id, principal.timezone)


@router.get("/events")
def journal(
    db: Db,
    principal: Current,
    category: Category = None,
    cursor: PageCursor = None,
    limit: Limit = 25,
    day: Annotated[date | None, Query(ge=date(2, 1, 1), le=date(9998, 12, 31))] = None,
) -> EventPage:
    interval = day_bounds(day, principal.timezone) if day else None
    return event_page(db, principal.tenant_id, None, category, cursor, limit, interval)


@router.get("/accounts/{account_id}/events")
def timeline(
    account_id: UUID,
    db: Db,
    principal: Current,
    category: Category = None,
    cursor: PageCursor = None,
    limit: Limit = 25,
    event_id: UUID | None = None,
) -> EventPage:
    find_account(db, principal.tenant_id, account_id)
    return event_page(
        db, principal.tenant_id, account_id, category, cursor, limit, event_id=event_id
    )
