"""Newest first by business time. The UUID breaks ties between simultaneous facts."""

from base64 import b64decode, urlsafe_b64encode
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import and_, select, tuple_
from sqlalchemy.orm import Session

from ..accounts.models import Account
from .models import SourceEvent
from .ownership import owner_key, with_owner


class EventView(BaseModel):
    id: UUID
    import_batch_id: UUID | None
    available_at: datetime
    account_id: UUID | None
    account_ref: str | None
    account_name: str | None
    source: str
    external_id: str
    event_type: str
    category: str
    schema_version: int
    title: str
    description: str
    occurred_at: datetime
    received_at: datetime
    payload: dict[str, Any]


class EventPage(BaseModel):
    items: list[EventView]
    next_cursor: str | None


class Cursor(BaseModel):
    occurred_at: AwareDatetime
    id: UUID

    def encode(self) -> str:
        return urlsafe_b64encode(self.model_dump_json().encode()).decode().rstrip("=")

    @classmethod
    def decode(cls, encoded: str) -> "Cursor":
        try:
            raw = b64decode(
                encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True
            )
            return cls.model_validate_json(raw)
        except ValueError as exc:
            raise HTTPException(422, "Некорректный курсор журнала.") from exc


def event_page(
    db: Session,
    tenant_id: UUID,
    account_id: UUID | None,
    category: str | None,
    cursor: str | None,
    limit: int,
    interval: tuple[datetime, datetime] | None = None,
    event_id: UUID | None = None,
) -> EventPage:
    query = (
        with_owner(
            select(SourceEvent, Account.id, Account.name).select_from(SourceEvent)
        )
        .outerjoin(
            Account,
            and_(
                Account.tenant_id == SourceEvent.tenant_id,
                Account.id == owner_key(),
            ),
        )
        .where(SourceEvent.tenant_id == tenant_id)
    )
    if account_id is not None:
        query = query.where(Account.id == account_id)
    if event_id is not None:
        query = query.where(SourceEvent.id == event_id)
    if category is not None:
        query = query.where(SourceEvent.category == category)
    if interval:
        query = query.where(
            SourceEvent.occurred_at >= interval[0],
            SourceEvent.occurred_at < interval[1],
        )
    if cursor:
        after = Cursor.decode(cursor)
        query = query.where(
            tuple_(SourceEvent.occurred_at, SourceEvent.id)
            < (after.occurred_at, after.id)
        )
    rows = db.execute(
        query.order_by(SourceEvent.occurred_at.desc(), SourceEvent.id.desc()).limit(
            limit + 1
        )
    ).all()
    items = [
        EventView(
            id=event.id,
            import_batch_id=event.import_batch_id,
            available_at=event.available_at,
            account_id=owner_id,
            account_ref=event.account_ref,
            account_name=name,
            category=event.category,
            event_type=event.event_type,
            schema_version=event.schema_version,
            source=event.source,
            external_id=event.external_id,
            title=event.title,
            description=event.description,
            payload=event.payload,
            occurred_at=event.occurred_at,
            received_at=event.received_at,
        )
        for event, owner_id, name in rows[:limit]
    ]
    next_cursor = None
    if len(rows) > limit:
        next_cursor = Cursor(
            occurred_at=items[-1].occurred_at, id=items[-1].id
        ).encode()
    return EventPage(items=items, next_cursor=next_cursor)
