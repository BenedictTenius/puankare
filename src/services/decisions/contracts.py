from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    StrictBool,
    StrictInt,
    model_validator,
)

from ..billing.profile import MinorUnits, OrderState, SubscriptionState
from ..finance.contracts import Channel, Contract, Intent, PriceOption, Track
from ..finance.pricing import Expansion
from ..knowledge.contracts import Evidence
from .usage import UsageEvent, UsageProfile


class Recipient(BaseModel):
    channel: Channel
    contact_ref: str | None = None
    contact_source: str | None = None
    account_unsubscribed: bool = False
    available: bool = False
    consent: bool = False
    pause_until: datetime | None = None
    last_contact_at: datetime | None = None


class ReplySignal(BaseModel):
    kind: Literal["expensive", "pause", "unsubscribe"]
    occurred_at: datetime
    event_id: UUID


class Snapshot(BaseModel):
    account_id: UUID
    as_of: datetime
    known_at: datetime
    timezone: str
    segment: str | None
    orders: list[OrderState]
    subscriptions: list[SubscriptionState]
    first_payment_status: str
    history_issues: list[str]
    pending_payment: bool
    usage: list[UsageEvent]
    recipient: Recipient
    evidence: list[Evidence]
    feedback: list[ReplySignal] = Field(default_factory=list)
    event_ids: list[UUID]
    coverage_batch_ids: list[UUID]
    subscription_end_times: dict[str, datetime]


class Quote(BaseModel):
    product_ref: str
    product_name: str
    intent: Intent
    rule: str
    quantity: int
    currency: str
    public_price_minor: MinorUnits
    variable_cost_minor: MinorUnits
    price_minor: MinorUnits
    margin_minor: MinorUnits
    margin_bps: int
    minimum_margin_bps: int
    discount_bps: int
    budget_cost_minor: MinorUnits
    requires_approval: bool
    interval_months: int
    discount_periods: int
    subsequent_price_minor: MinorUnits | None
    valid_until: datetime
    options: list[PriceOption]
    expansion: Expansion | None = None


class Variant(BaseModel):
    fact_ids: list[UUID]
    rule: str
    product_ref: str
    features: list[str]
    rates: list[PriceOption]


class ModelChoice(Contract):
    basis: Literal[
        "feature_usage",
        "usage_series",
        "prior_purchase",
        "refund_history",
        "approved_update",
        "subscription_status",
    ]
    include: StrictBool
    rule: str | None = None
    discount_bps: StrictInt | None = None
    target_feature: str | None = None

    @model_validator(mode="after")
    def fields_match(self):
        values = (self.rule, self.discount_bps, self.target_feature)
        if (
            self.include
            and any(v is None for v in values)
            or not self.include
            and any(v is not None for v in values)
        ):
            raise ValueError("Некорректный выбор.")
        return self


class Decision(BaseModel):
    account_id: UUID
    as_of: datetime
    known_at: datetime
    algorithm_version: str = "commercial-1"
    policy_id: UUID | None
    policy_version: str | None
    track: Track | None = None
    scenario: (
        Literal[
            "expansion", "second_purchase", "subscription_resumption", "first_payment"
        ]
        | None
    ) = None
    budget_id: UUID | None = None
    budget_available_minor: MinorUnits | None = None
    prior_contract: tuple[str, str] | None = None
    prior_contract_ended_at: datetime | None = None
    selection_source: str = "policy"
    advice_id: UUID | None = None
    model_name: str | None = None
    model_basis: str | None = None
    target_feature: str | None = None
    variants: list[Variant] = Field(default_factory=list)
    action: Literal["regular", "discount", "defer", "skip"] = "skip"
    reason_codes: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    next_contact_at: datetime | None = None
    expected_second_purchase_at: datetime | None = None
    quote: Quote | None = None
    recipient: Recipient
    profiles: list[UsageProfile]
    feedback: list[ReplySignal] = Field(default_factory=list)
    event_ids: list[UUID]
    coverage_batch_ids: list[UUID]
    facts: list[Evidence] = Field(default_factory=list)
    history_issues: list[str]
    orders: list[OrderState]
    subscriptions: list[SubscriptionState]
    rejected_rules: list[str] = Field(default_factory=list)


class PreviewInput(Contract):
    account_id: UUID
    channel: Channel = "email"
    as_of: AwareDatetime | None = None
    known_at: AwareDatetime | None = None
    budget_id: UUID | None = None

    @model_validator(mode="after")
    def valid_cut(self):
        if self.as_of and self.known_at and self.as_of > self.known_at:
            raise ValueError("Время бизнеса выходит за пределы известной истории.")
        return self


class RunInput(PreviewInput):
    request_id: UUID


class RunView(BaseModel):
    id: UUID
    account_id: UUID
    state: Literal["queued", "completed", "failed"]
    as_of: datetime
    known_at: datetime
    created_at: datetime
    completed_at: datetime | None
    sent_at: datetime | None = None
    offer_state: str | None
    reservation_minor: MinorUnits | None = None
    reservation_state: str | None = None
    approved_at: datetime | None
    payment_event_id: UUID | None
    linked_order_ref: str | None
    resumed_at: datetime | None
    settlement_issue: str | None
    result: Decision | None
    error: str | None


class RunRow(BaseModel):
    id: UUID
    account_id: UUID
    account_name: str
    state: str
    track: str | None
    action: str | None
    created_at: datetime


class RunPage(BaseModel):
    items: list[RunRow]
    total: int
