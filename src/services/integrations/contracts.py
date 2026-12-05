"""Version 1 of the company-facing import protocol. Times include a zone."""

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_serializer,
    model_validator,
)

ExternalId = Annotated[
    str, StringConstraints(min_length=1, max_length=200, strip_whitespace=True)
]
SourceName = Annotated[
    str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$")
]
Cursor = Annotated[str, StringConstraints(min_length=1, max_length=1600)]
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
]
Kind = Literal["billing", "crm", "usage", "combined"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceCreate(Contract):
    source: SourceName
    label: Name
    kind: Kind
    adapter: Literal["batch", "yookassa_mcp"] = "batch"
    stale_after_hours: int = Field(default=24, ge=1, le=8760)
    integration_key: SecretStr | None = Field(
        default=None, min_length=32, max_length=512
    )

    @model_validator(mode="after")
    def adapter_kind(self):
        if self.adapter == "yookassa_mcp" and self.kind != "billing":
            raise ValueError("MCP is a billing source")
        return self


class Envelope(Contract):
    external_id: ExternalId
    schema_version: Literal[1]
    occurred_at: AwareDatetime
    account_ref: ExternalId | None = None

    @field_validator("occurred_at")
    @classmethod
    def utc(cls, value: datetime):
        return value.astimezone(UTC)


class AccountData(Contract):
    name: Name
    segment: str | None = Field(default=None, max_length=100)


class ContactData(Contract):
    contact_ref: ExternalId
    name: Name
    position: str | None = Field(default=None, max_length=160)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=32)
    is_primary: bool = False


class ChannelData(Contract):
    contact_ref: ExternalId
    channel: Literal["email", "sms"]
    consent: bool = Field(strict=True)
    pause_until: AwareDatetime | None = None


class TouchData(Contract):
    contact_ref: ExternalId
    channel: Literal["email", "sms"]


class HistoryData(Contract):
    complete: bool = Field(strict=True)


class UsageData(Contract):
    feature: ExternalId
    result: Literal["completed", "interrupted", "failed"]
    operation_ref: ExternalId | None = None
    duration_ms: int | None = Field(default=None, ge=0, strict=True)

    environment_ref: ExternalId | None = None

    @model_serializer(mode="wrap")
    def original_shape(self, handler):
        # Older page fingerprints and raw v1 facts omitted this optional field.
        data = handler(self)
        if self.environment_ref is None:
            data.pop("environment_ref", None)
        return data


class EnvironmentData(Contract):
    environment_ref: ExternalId
    product_ref: ExternalId
    plan_ref: ExternalId | None = None
    product_version: ExternalId | None = None
    mode: ExternalId | None = None
    active: bool = Field(strict=True)


class OrderData(Contract):
    order_ref: ExternalId
    status: Literal["open", "fulfilled", "canceled"]
    product_ref: ExternalId | None = None
    expected_second_purchase_at: AwareDatetime | None = None
    offer_id: UUID | None = None
    subscription_ref: ExternalId | None = None

    @model_serializer(mode="wrap")
    def original_shape(self, handler):
        data = handler(self)
        for key in ("offer_id", "subscription_ref"):
            if getattr(self, key) is None:
                data.pop(key, None)
        return data

    @field_validator("expected_second_purchase_at")
    @classmethod
    def normalize_due_date(cls, value):
        return value.astimezone(UTC) if value else None


class SubscriptionData(Contract):
    subscription_ref: ExternalId
    product_ref: ExternalId
    status: Literal["trialing", "active", "paused", "canceled", "expired"]
    quantity: int = Field(ge=1, strict=True)
    recurring_amount_minor: int = Field(ge=0, le=2**63 - 1, strict=True)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    interval_unit: Literal["day", "week", "month", "year"]
    interval_count: int = Field(ge=1, strict=True)

    ended_at: AwareDatetime | None = None

    @model_serializer(mode="wrap")
    def original_shape(self, handler):
        data = handler(self)
        if self.ended_at is None:
            data.pop("ended_at", None)
        return data


class Money(Contract):
    amount_minor: int = Field(gt=0, le=2**63 - 1, strict=True)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    time_basis: Literal["status_change", "object_creation"] = "status_change"


class PaymentData(Money):
    payment_ref: ExternalId
    order_ref: ExternalId | None = None
    status: Literal["pending", "waiting_for_capture", "succeeded", "canceled"]


class RefundData(Money):
    refund_ref: ExternalId
    payment_ref: ExternalId
    status: Literal["pending", "succeeded", "canceled"]


class CrmAccount(Envelope):
    event_type: Literal["crm.account"]
    account_ref: ExternalId
    payload: AccountData


class CrmContact(Envelope):
    event_type: Literal["crm.contact"]
    account_ref: ExternalId
    payload: ContactData


class CrmChannel(Envelope):
    event_type: Literal["crm.channel"]
    account_ref: ExternalId
    payload: ChannelData


class CrmTouch(Envelope):
    event_type: Literal["crm.touch"]
    account_ref: ExternalId
    payload: TouchData


class AccountHistory(Envelope):
    event_type: Literal["billing.account_history"]
    account_ref: ExternalId
    payload: HistoryData


class Usage(Envelope):
    event_type: Literal["usage.recorded"]
    account_ref: ExternalId
    payload: UsageData


class Environment(Envelope):
    event_type: Literal["usage.environment"]
    account_ref: ExternalId
    payload: EnvironmentData


class Order(Envelope):
    event_type: Literal["billing.order"]
    payload: OrderData


class Subscription(Envelope):
    event_type: Literal["billing.subscription"]
    account_ref: ExternalId
    payload: SubscriptionData


class Payment(Envelope):
    event_type: Literal["billing.payment"]
    payload: PaymentData


class Refund(Envelope):
    event_type: Literal["billing.refund"]
    payload: RefundData


Event = Annotated[
    CrmAccount
    | CrmContact
    | CrmChannel
    | CrmTouch
    | AccountHistory
    | Usage
    | Environment
    | Order
    | Subscription
    | Payment
    | Refund,
    Field(discriminator="event_type"),
]


class BatchInput(Contract):
    batch_id: ExternalId
    mode: Literal["history", "update"]
    generation: int | None = Field(default=None, ge=1)
    cursor: Cursor | None = None
    next_cursor: Cursor | None = None
    final: bool = False
    attests_full_history: bool = False
    replaces_batch_id: ExternalId | None = None
    events: list[Event] = Field(max_length=250)

    @model_validator(mode="after")
    def valid_page(self):
        # PostgreSQL JSONB and text reject NUL and unpaired Unicode surrogates.
        # Validate strings themselves so a legitimate literal backslash-u sequence is preserved.
        def valid_strings(obj):
            if isinstance(obj, dict):
                return all(valid_strings(v) for v in obj.values())
            if isinstance(obj, list):
                return all(valid_strings(v) for v in obj)
            if isinstance(obj, str):
                obj.encode("utf-8")
                return chr(0) not in obj
            return True

        if not valid_strings(self.model_dump(mode="json")):
            raise ValueError("invalid character in input")
        if self.mode == "history":
            if self.generation is None or self.final != (self.next_cursor is None):
                raise ValueError(
                    "history requires a generation and either next_cursor or final"
                )
            if self.next_cursor is not None and self.cursor == self.next_cursor:
                raise ValueError("repeated cursor")
        elif (
            self.generation is not None or self.cursor or self.next_cursor or self.final
        ):
            raise ValueError("push updates have no history checkpoint")
        if self.attests_full_history and not self.final:
            raise ValueError("coverage can only be confirmed on the last page")
        if self.replaces_batch_id == self.batch_id:
            raise ValueError("a replacement needs a different ID")
        return self


class ReferenceInput(Contract):
    external_id: ExternalId
    account_id: UUID


class PaymentLinkInput(Contract):
    payment_ref: ExternalId
    order_ref: ExternalId
    account_id: UUID | None = None
