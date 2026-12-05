"""One immutable edition contains the catalogue and the rules that price it."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    StringConstraints,
    field_validator,
    model_validator,
)

from ..billing.profile import MinorUnits

Track = Literal["A", "B", "C"]
Intent = Literal["addon", "seats", "replace", "repeat", "reactivate", "first"]
Channel = Literal["email", "sms"]
Key = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=160, pattern=r"^[^\x00]+$"
    ),
]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Bps = Annotated[int, Field(strict=True, ge=0, le=10000)]
Days = Annotated[int, Field(strict=True, ge=0, le=36500)]


def integer_input(value):
    if (
        isinstance(value, str)
        and value.isascii()
        and value.isdigit()
        and len(value) <= 19
    ):
        return int(value)
    return value


Amount = Annotated[
    int,
    Field(strict=True, ge=0, le=2**63 - 1),
    BeforeValidator(integer_input),
    PlainSerializer(str, return_type=str, when_used="json"),
]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProductContext(Contract):
    product_ref: Key
    plan_ref: Key | None = None
    product_version: Key | None = None
    mode: Key | None = None


class Product(Contract):
    knowledge_context: ProductContext | None = None
    key: Key
    name: Key
    price_minor: Amount
    variable_cost_minor: Amount
    interval_months: int = Field(
        ge=0,
        le=120,
        strict=True,
        description="0 for a one-off, otherwise months per charge",
    )
    repeat_after_days: Days | None = None


class Rule(Contract):
    key: Key
    track: Track
    intent: Intent
    product_ref: Key
    base_product_ref: Key | None = None
    feature_refs: list[Key] = Field(min_length=1, max_length=80)
    units: int = Field(ge=1, le=1000000, strict=True, default=1)
    discount_bps: list[Bps] = Field(min_length=1, max_length=32)
    discount_periods: int = Field(ge=1, le=120, strict=True, default=1)

    @field_validator("discount_bps")
    @classmethod
    def include_list_price(cls, values):
        return list(dict.fromkeys([*values, 0]))


class Policy(Contract):
    version: Key
    currency: Currency
    min_margin_bps: Bps
    max_discount_bps: Bps
    approval_above_bps: Bps
    approval_intents: list[Intent] = Field(default_factory=list, max_length=6)
    selection_mode: Literal["policy", "model"] = "policy"
    offer_ttl_days: int = Field(strict=True, ge=1, le=365)
    cooldown_days: Days
    repeat_grace_days: Days
    repeat_window_days: Days | None = None
    segment_repeat_days: dict[Key, Days] = Field(default_factory=dict, max_length=200)
    series_window_minutes: int = Field(strict=True, ge=1, le=1440)
    track_order: list[Track] = Field(min_length=3, max_length=3)
    products: list[Product] = Field(min_length=1, max_length=200)
    rules: list[Rule] = Field(min_length=1, max_length=400)

    @model_validator(mode="after")
    def references(self):
        if self.approval_above_bps > self.max_discount_bps:
            raise ValueError("Порог подтверждения выше предельной скидки.")
        products = {p.key: p for p in self.products}
        if (
            len(products) != len(self.products)
            or len({r.key for r in self.rules}) != len(self.rules)
            or len(set(self.track_order)) != 3
        ):
            raise ValueError("Коды и треки должны быть уникальны.")
        for r in self.rules:
            if (
                r.product_ref not in products
                or r.base_product_ref
                and r.base_product_ref not in products
            ):
                raise ValueError("Товар в правиле отсутствует в каталоге.")
            p = products[r.product_ref]
            if r.track == "A":
                if (
                    r.intent not in ("addon", "seats", "replace")
                    or not r.base_product_ref
                    or not p.interval_months
                    or not products[r.base_product_ref].interval_months
                ):
                    raise ValueError(
                        "Расширение требует регулярного продукта и базового тарифа."
                    )
                if (r.intent == "seats") != (r.base_product_ref == r.product_ref):
                    raise ValueError("Только добавление мест использует тот же SKU.")
                if r.intent == "replace" and r.units != 1:
                    raise ValueError(
                        "При смене плана сохраняется число оплаченных единиц."
                    )
            elif (r.track, r.intent) not in (
                ("B", "repeat"),
                ("B", "reactivate"),
                ("C", "first"),
            ) or (r.track == "C" and r.base_product_ref):
                raise ValueError("Действие не соответствует треку.")
            if r.intent == "reactivate" and (
                not p.interval_months or not r.base_product_ref
            ):
                raise ValueError(
                    "Для возобновления нужен код завершённой подписки и регулярный продукт."
                )
            if not p.interval_months and r.discount_periods != 1:
                raise ValueError("Для разовой покупки предусмотрен один платёж.")
        return self


class PublishPolicy(Contract):
    expected_version: Key | None
    policy: Policy
    effective_from: AwareDatetime | None = None


class Edition(BaseModel):
    id: UUID
    published_at: datetime
    effective_from: datetime
    policy: Policy


class PriceOption(BaseModel):
    discount_bps: int
    price_minor: MinorUnits
    margin_minor: MinorUnits
    margin_bps: int
    allowed: bool
    reason: str


class BudgetInput(Contract):
    id: UUID
    name: Key
    currency: Currency
    limit_minor: Amount


class BudgetView(BaseModel):
    id: UUID
    name: str
    currency: str
    limit_minor: MinorUnits
    reserved_minor: MinorUnits
    spent_minor: MinorUnits
    available_minor: MinorUnits


class BudgetPage(BaseModel):
    items: list[BudgetView]
    total: int
