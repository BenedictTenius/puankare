from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class WorkspaceView(BaseModel):
    tenant_id: UUID
    tenant_name: str
    timezone: str
    operator_name: str


class DirectorySummary(BaseModel):
    accounts: int
    with_primary_contact: int
    events: int
    segments: list[str]


class AccountRow(BaseModel):
    id: UUID
    name: str
    segment: str | None
    primary_contact_name: str | None
    last_event_at: datetime | None


class AccountPage(BaseModel):
    items: list[AccountRow]
    total: int
    page: int
    page_size: int


class ContactView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    position: str | None
    phone: str | None
    email: str | None
    is_primary: bool


class ReferenceView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source: str
    external_id: str


class AccountDetail(BaseModel):
    id: UUID
    name: str
    segment: str | None
    created_at: datetime
    contacts: list[ContactView]
    references: list[ReferenceView]
