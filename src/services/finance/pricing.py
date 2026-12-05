"""Exact minor-unit pricing and normalized recurring revenue. No I/O."""

from fractions import Fraction

from pydantic import BaseModel

from ..billing.profile import MinorUnits
from .contracts import PriceOption, Product


def round_minor(value: Fraction) -> int:
    # Round once on the line total. A tie is rounded away from zero.
    sign = -1 if value < 0 else 1
    n, d = abs(value.numerator), value.denominator
    return sign * ((2 * n + d) // (2 * d))


def price_options(
    product: Product, quantity: int, rates: list[int], min_margin_bps: int
) -> list[PriceOption]:
    public = product.price_minor * quantity
    cost = product.variable_cost_minor * quantity
    options = []
    for rate in rates:
        price = round_minor(Fraction(public * (10000 - rate), 10000))
        margin = price - cost
        allowed = price > 0 and margin * 10000 >= min_margin_bps * price
        options.append(
            PriceOption(
                discount_bps=rate,
                price_minor=price,
                margin_minor=margin,
                margin_bps=10000 * margin // price if price else 0,
                allowed=allowed,
                reason="margin_ok"
                if allowed
                else "below_margin"
                if price
                else "zero_price",
            )
        )
    return options


def monthly_amount(amount_minor: int, unit: str, count: int) -> Fraction:
    periods_per_year = {"month": 12, "year": 1, "week": 52, "day": 365}
    return Fraction(amount_minor * periods_per_year[unit], 12 * count)


class Expansion(BaseModel):
    baseline_mrr_minor: MinorUnits
    displaced_mrr_minor: MinorUnits
    initial_contract_mrr_minor: MinorUnits
    ongoing_contract_mrr_minor: MinorUnits
    initial_increment_mrr_minor: MinorUnits
    ongoing_increment_mrr_minor: MinorUnits
    ongoing_run_rate_arr_minor: MinorUnits
    first_year_increment_minor: MinorUnits


def expansion(
    baseline: Fraction,
    displaced: Fraction,
    price: int,
    regular: int,
    months: int,
    discount_periods: int,
) -> Expansion:
    initial = Fraction(price, months) - displaced
    ongoing = Fraction(regular, months) - displaced
    discounted_months = min(12, months * discount_periods)
    return Expansion(
        baseline_mrr_minor=round_minor(baseline),
        displaced_mrr_minor=round_minor(displaced),
        initial_contract_mrr_minor=round_minor(baseline + initial),
        ongoing_contract_mrr_minor=round_minor(baseline + ongoing),
        initial_increment_mrr_minor=round_minor(initial),
        ongoing_increment_mrr_minor=round_minor(ongoing),
        ongoing_run_rate_arr_minor=round_minor(12 * ongoing),
        first_year_increment_minor=round_minor(
            initial * discounted_months + ongoing * (12 - discounted_months)
        ),
    )
