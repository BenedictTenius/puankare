from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, SecretStr, model_validator

from ..billing.profile import MinorUnits
from ..decisions.contracts import RunView
from ..finance.contracts import Contract

DeliveryState = Literal[
    "awaiting_confirmation",
    "queued",
    "sending",
    "retry",
    "uncertain",
    "accepted",
    "failed",
    "suppressed",
]
FeedbackKind = Literal["expensive", "pause", "unsubscribe"]


class FeedbackInput(Contract):
    request_id: UUID
    kind: FeedbackKind
    occurred_at: AwareDatetime | None = None
    resume_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def check_resume(self):
        if self.resume_at and self.kind != "pause":
            raise ValueError("Дата возобновления относится к паузе.")
        return self


class AttemptView(BaseModel):
    number: int
    state: str
    started_at: datetime
    ended_at: datetime | None
    detail: str | None


class EventView(BaseModel):
    source: str
    external_id: str
    kind: str
    occurred_at: datetime
    received_at: datetime
    resume_at: datetime | None


class OfferSummary(BaseModel):
    offer_id: UUID
    account_id: UUID
    account_name: str
    campaign_id: UUID
    campaign_name: str
    channel: str
    transport: str
    state: DeliveryState
    reason: str | None
    due_at: datetime
    accepted_at: datetime | None
    delivered_at: datetime | None
    clicked_at: datetime | None
    bounced_at: datetime | None
    offer_state: str


class OfferPage(BaseModel):
    items: list[OfferSummary]
    total: int


class OfferDetail(OfferSummary):
    subject: str
    body: str
    copy_source: str
    link: str
    provider_ref: str | None
    run: RunView
    attempts: list[AttemptView]
    events: list[EventView]


class CheckoutQuote(BaseModel):
    offer_id: UUID
    product_ref: str
    product_name: str
    quantity: int
    currency: str
    price_minor: MinorUnits
    valid_until: datetime
    interval_months: int
    discount_periods: int
    subsequent_price_minor: MinorUnits | None


class ResendSettings(Contract):
    reply_domain: str | None=Field(default=None,max_length=253,pattern=r"^(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,63}$")
    sender: str = Field(min_length=3, max_length=254, pattern=r"^[^\r\n]+@[^\r\n]+$")
    api_key: SecretStr = Field(min_length=8, max_length=512)
    webhook_secret: SecretStr = Field(min_length=8, max_length=512)


class TwilioSettings(Contract):
    sender: str = Field(pattern=r"^\+[1-9][0-9]{6,14}$")
    account_sid: str = Field(pattern=r"^AC[0-9a-fA-F]{32}$")
    auth_token: SecretStr = Field(min_length=16, max_length=512)


class Reconciliation(Contract):
    request_id: UUID
    provider_ref: str = Field(min_length=1, max_length=200)
    accepted_at: AwareDatetime


class ReplyInput(Contract):
    external_id:str=Field(min_length=1,max_length=160)
    text:str=Field(min_length=1,max_length=2048)
    occurred_at:AwareDatetime


class NonAcceptance(Contract):
    request_id:UUID
    reference:str=Field(min_length=1,max_length=160)
