from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, HttpUrl, model_validator

from ..decisions.contracts import Decision
from ..finance.contracts import Channel, Contract, Key, Track

Transport = Literal["local", "resend", "twilio"]


class CampaignInput(Contract):
    id: UUID
    name: Key
    track: Track
    channel: Channel
    budget_id: UUID
    segment: Key | None = None
    account_ids: list[UUID] = Field(default_factory=list, max_length=500)
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime
    checkout_url: HttpUrl | None = None
    priority: int = Field(default=0, ge=0, le=100, strict=True)
    control_bps: int = Field(default=0, ge=0, le=10000, strict=True)
    cadence: Literal["once", "daily"] = "once"
    review_all: bool = False
    copy_mode: Literal["template", "model"] = "template"
    transport: Transport = "local"

    @model_validator(mode="after")
    def valid_settings(self):
        if self.checkout_url and (
            self.checkout_url.scheme != "https"
            or self.checkout_url.username
            or self.checkout_url.password
            or self.checkout_url.fragment
        ):
            raise ValueError(
                "Для checkout нужен HTTPS-адрес компании без учётных данных и фрагмента."
            )
        if self.starts_at and self.starts_at >= self.ends_at:
            raise ValueError("Конец окна должен быть позже начала.")
        if (
            self.transport != "local"
            and self.transport != ({"email": "resend", "sms": "twilio"}[self.channel])
        ):
            raise ValueError("Провайдер не поддерживает выбранный канал.")
        self.account_ids = sorted(set(self.account_ids))
        return self


class CampaignView(BaseModel):
    id: UUID
    name: str
    config: CampaignInput
    state: str
    cut_at: datetime
    starts_at: datetime
    ends_at: datetime
    launched_at: datetime | None
    counts: dict[str, int]


class CampaignPage(BaseModel):
    items: list[CampaignView]
    total: int


class MemberView(BaseModel):
    account_id: UUID
    account_name: str
    stage: str
    reason: str | None
    preview: Decision | None
    example: str | None
    offer_id: UUID | None


class MemberPage(BaseModel):
    items: list[MemberView]
    total: int
