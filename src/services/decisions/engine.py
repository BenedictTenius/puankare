"""One pure calculation for the calculator, model selection and campaign worker."""

from datetime import datetime, timedelta
from fractions import Fraction
from typing import NamedTuple

from ..finance.contracts import Edition, ProductContext
from ..finance.pricing import expansion, monthly_amount, price_options
from ..knowledge.contracts import scope_matches
from .contracts import Decision, ModelChoice, Quote, Snapshot, Variant
from .usage import usage_profiles


def explain(decision, code, text, *, until=None):
    decision.reason_codes.append(code)
    decision.reasons.append(text)
    if until:
        decision.action = "defer"
        decision.next_contact_at = until
    return decision


def contract_mrr(subscriptions, currency):
    return sum(
        (
            monthly_amount(
                sub.recurring_amount_minor, sub.interval_unit, sub.interval_count
            )
            for sub in subscriptions
            if sub.status == "active" and sub.currency == currency
        ),
        Fraction(),
    )


def contact_barrier(snapshot, policy, decision):
    if snapshot.recipient.account_unsubscribed:
        return explain(
            decision,
            "account_unsubscribed",
            "Ответственный отказался от коммерческих сообщений для всего аккаунта.",
        )
    if not snapshot.recipient.available:
        return explain(
            decision,
            "channel_missing",
            "Для канала нет подтверждённых реквизитов ответственного контакта.",
        )
    if not snapshot.recipient.consent:
        return explain(
            decision, "no_consent", "На выбранный канал нет действующего согласия."
        )
    barriers = [
        t
        for t in (
            snapshot.recipient.pause_until,
            snapshot.recipient.last_contact_at + timedelta(days=policy.cooldown_days)
            if snapshot.recipient.last_contact_at
            else None,
        )
        if t and t > snapshot.as_of
    ]
    if barriers:
        return explain(
            decision,
            "contact_paused",
            "Действует пауза или интервал между коммерческими контактами.",
            until=max(barriers),
        )
    if snapshot.history_issues:
        return explain(
            decision,
            "history_incomplete",
            "Платёжная история требует уточнения. " + " ".join(snapshot.history_issues),
        )
    return None


def lapsed_contracts(snapshot, retained):
    lapsed = {}
    active_products = {
        sub.product_ref for sub in snapshot.subscriptions if sub.status == "active"
    }
    for sub in snapshot.subscriptions:
        end = snapshot.subscription_end_times.get(
            f"{sub.source}:{sub.subscription_ref}"
        )
        if end is None or end > snapshot.as_of or sub.product_ref in active_products:
            continue
        related = [
            o
            for o in retained
            if o.product_ref == sub.product_ref
            and o.subscription_ref == sub.subscription_ref
            and o.order_source == sub.source
        ]
        # An invoice for the same plan after expiry may be a renewal waiting for the contract feed.
        if related and all(o.first_paid_at and o.first_paid_at <= end for o in related):
            lapsed.setdefault(sub.product_ref, []).append(
                (end, sub.source, sub.subscription_ref)
            )
    return lapsed


def classify(snapshot, policy, decision, active, retained, lapsed):
    for track in policy.track_order:
        if track == "A" and active:
            decision.track, decision.scenario = "A", "expansion"
            return explain(
                decision,
                "active_contract",
                "Биллинг подтверждает действующий платный договор.",
            )
        if (
            track == "B"
            and lapsed
            and any(
                r.intent == "reactivate" and r.base_product_ref in lapsed
                for r in policy.rules
            )
        ):
            decision.track, decision.scenario = "B", "subscription_resumption"
            return explain(
                decision,
                "subscription_expired",
                "Ранее оплаченная подписка завершилась. Возобновление учитывается отдельно.",
            )
        if track == "B" and len(retained) == 1:
            decision.track, decision.scenario = "B", "second_purchase"
            return explain(
                decision,
                "single_purchase",
                "Есть один оплаченный заказ с положительным остатком после возвратов.",
            )
        if (
            track == "C"
            and snapshot.first_payment_status == "no_prior_payment"
            and not active
            and decision.profiles
        ):
            decision.track, decision.scenario = "C", "first_payment"
            return explain(
                decision,
                "first_payment",
                "Есть использование продукта и полная история без оплат.",
            )
    return explain(
        decision,
        "no_track",
        "Аккаунт не подходит под условия трёх коммерческих треков.",
    )


def repeat_window(due, policy):
    opens = due + timedelta(days=policy.repeat_grace_days)
    closes = (
        opens + timedelta(days=policy.repeat_window_days)
        if policy.repeat_window_days is not None
        else None
    )
    return opens, closes


def expected_repeat_date(order, segment, policy):
    if order.expected_second_purchase_at:
        return order.expected_second_purchase_at
    product = next((p for p in policy.products if p.key == order.product_ref), None)
    days = policy.segment_repeat_days.get(
        segment, product.repeat_after_days if product else None
    )
    if days is not None and order.first_paid_at:
        return order.first_paid_at + timedelta(days=days)
    return None


def window(decision, due, policy, at):
    if due is None:
        return explain(
            decision,
            "repeat_date_unknown",
            "Для заказа нет ожидаемой даты и подходящего правила повторения.",
        )
    opens, closes = repeat_window(due, policy)
    if at < opens:
        return explain(
            decision, "repeat_not_due", "Срок ожидания ещё не прошёл.", until=opens
        )
    if closes is not None and at >= closes:
        return explain(
            decision, "repeat_window_closed", "Окно повторного контакта завершилось."
        )
    return None


def rule_quote(
    rule,
    product,
    subscriptions,
    owned,
    policy,
    at,
    available_minor,
    preferred_rate=None,
):
    quantity = rule.units
    base = None
    if rule.track == "A":
        bases = [
            sub for sub in subscriptions if sub.product_ref == rule.base_product_ref
        ]
        if len(bases) != 1:
            return None, "Не определена единственная базовая строка договора."
        base = bases[0]
        if rule.intent == "replace":
            quantity = base.quantity
    if product.key in owned and rule.intent not in ("seats", "repeat", "reactivate"):
        return None, "Продукт уже оплачен."
    if rule.intent == "repeat" and product.interval_months and product.key in owned:
        return None, "Регулярный продукт уже оплачен."
    if rule.intent == "reactivate" and any(
        sub.product_ref == product.key for sub in subscriptions
    ):
        return None, "Этот договор уже действует."
    regular = product.price_minor * quantity
    options = price_options(product, quantity, rule.discount_bps, policy.min_margin_bps)
    baseline = contract_mrr(subscriptions, policy.currency)
    displaced = (
        monthly_amount(
            base.recurring_amount_minor, base.interval_unit, base.interval_count
        )
        if rule.intent == "replace"
        else Fraction()
    )
    for option in options:
        if option.discount_bps > policy.max_discount_bps:
            option.allowed = False
            option.reason = "discount_cap"
        elif (
            option.allowed
            and rule.track == "A"
            and Fraction(option.price_minor, product.interval_months) <= displaced
        ):
            option.allowed = False
            option.reason = "no_increment"
        elif (
            option.allowed
            and available_minor is not None
            and (regular - option.price_minor) * rule.discount_periods > available_minor
        ):
            option.allowed = False
            option.reason = "budget_exceeded"
    allowed = [o for o in options if o.allowed]
    if not allowed:
        return (
            None,
            "Прайс и ставки правила не проходят ограничения экономики или бюджета.",
        )
    selected = next(
        (o for o in allowed if o.discount_bps == preferred_rate), allowed[0]
    )
    return Quote(
        product_ref=product.key,
        product_name=product.name,
        intent=rule.intent,
        rule=rule.key,
        quantity=quantity,
        currency=policy.currency,
        public_price_minor=regular,
        variable_cost_minor=product.variable_cost_minor * quantity,
        price_minor=selected.price_minor,
        margin_minor=selected.margin_minor,
        margin_bps=selected.margin_bps,
        minimum_margin_bps=policy.min_margin_bps,
        discount_bps=selected.discount_bps,
        discount_periods=rule.discount_periods if selected.discount_bps else 0,
        budget_cost_minor=(regular - selected.price_minor) * rule.discount_periods,
        requires_approval=selected.discount_bps > policy.approval_above_bps
        or rule.intent in policy.approval_intents,
        interval_months=product.interval_months,
        subsequent_price_minor=regular if product.interval_months else None,
        valid_until=at + timedelta(days=policy.offer_ttl_days),
        options=options,
        expansion=expansion(
            baseline,
            displaced,
            selected.price_minor,
            regular,
            product.interval_months,
            rule.discount_periods,
        )
        if base
        else None,
    ), None


class Candidate(NamedTuple):
    quote: Quote
    variant: Variant
    prior_contract: tuple[datetime, str, str] | None


def match_rules(
    snapshot, decision, policy, active, retained, lapsed, available_minor, choice
):
    products = {p.key: p for p in policy.products}
    used = {p.feature for p in decision.profiles}
    owned = {o.product_ref for o in retained} | {
        sub.product_ref for sub in snapshot.subscriptions if sub.status == "active"
    }
    candidates = []
    next_opening = []
    for rule in policy.rules:
        if rule.track != decision.track or (rule.intent == "reactivate") != (
            decision.scenario == "subscription_resumption"
        ):
            continue
        features = sorted(used.intersection(rule.feature_refs))
        if not features:
            decision.rejected_rules.append(
                f"{rule.key} · нет использования целевой функции."
            )
            continue
        if rule.intent == "reactivate":
            contracts = lapsed.get(rule.base_product_ref, [])
            if len(contracts) != 1:
                decision.rejected_rules.append(
                    f"{rule.key} · требуется один завершённый договор."
                )
                continue
            due = contracts[0][0]
            opens, closes = repeat_window(due, policy)
            if snapshot.as_of < opens:
                next_opening.append(opens)
                continue
            if closes is not None and snapshot.as_of >= closes:
                decision.rejected_rules.append(
                    f"{rule.key} · окно возобновления завершилось."
                )
                continue
        if (
            decision.scenario == "second_purchase"
            and rule.base_product_ref
            and rule.base_product_ref != retained[0].product_ref
        ):
            decision.rejected_rules.append(
                f"{rule.key} · первый заказ на другой продукт."
            )
            continue
        rate = (
            choice.discount_bps
            if choice and choice.rule == rule.key and choice.target_feature in features
            else None
        )
        quote, reason = rule_quote(
            rule,
            products[rule.product_ref],
            active,
            owned,
            policy,
            snapshot.as_of,
            available_minor,
            rate,
        )
        if reason:
            decision.rejected_rules.append(f"{rule.key} · {reason}")
            continue
        product = products[rule.product_ref]
        target = product.knowledge_context or ProductContext(product_ref=product.key)
        fact_ids = [
            fact.fact_id
            for fact in snapshot.evidence
            if fact.feature_ref in features and scope_matches(fact.scope, target)
        ]
        variant = Variant(
            fact_ids=fact_ids,
            rule=rule.key,
            product_ref=quote.product_ref,
            features=features,
            rates=[o for o in quote.options if o.allowed],
        )
        expired = (
            lapsed[rule.base_product_ref][0] if rule.intent == "reactivate" else None
        )
        candidates.append(Candidate(quote, variant, expired))
        decision.variants.append(variant)
    return candidates, next_opening


def choose_offer(snapshot, decision, candidates, choice):
    if choice and not choice.include:
        decision.selection_source = "model"
        return explain(
            decision,
            "model_omitted",
            "Модель исключила аккаунт из целевой аудитории этого предложения.",
        )
    selected = next(
        (
            candidate
            for candidate in candidates
            if choice
            and candidate.quote.rule == choice.rule
            and candidate.quote.discount_bps == choice.discount_bps
            and choice.target_feature in candidate.variant.features
        ),
        None,
    )
    quote, variant, expired = selected or candidates[0]
    if selected:
        decision.selection_source = "model"
        decision.target_feature = choice.target_feature
    else:
        decision.target_feature = variant.features[0]
    if expired:
        ended, source, ref = expired
        decision.prior_contract = (source, ref)
        decision.prior_contract_ended_at = ended
    decision.quote = quote
    decision.action = "discount" if quote.discount_bps else "regular"
    decision.facts = [
        e
        for e in snapshot.evidence
        if e.feature_ref == decision.target_feature and e.fact_id in variant.fact_ids
    ]
    decision.event_ids = sorted(
        set(decision.event_ids)
        | {
            id
            for e in decision.facts
            if e.scope_proof
            for id in e.scope_proof.event_ids
        }
    )
    explain(
        decision,
        "feature_match",
        "Предложение связано с использованной функцией "
        + decision.target_feature
        + ".",
    )
    blocked_reasons = {
        "below_margin": "ниже минимальной маржинальности",
        "discount_cap": "выше предельной скидки компании",
        "budget_exceeded": "не хватает бюджета на весь обещанный срок",
        "no_increment": "расширение не увеличивает регулярную выручку",
        "zero_price": "итоговая цена равна нулю",
    }
    for option in quote.options:
        if option.discount_bps == quote.discount_bps:
            break
        if not option.allowed:
            rate = f"{option.discount_bps / 100:g}".replace(".", ",")
            explain(
                decision,
                option.reason,
                f"Ставка {rate} % отклонена. Причина — {blocked_reasons[option.reason]}.",
            )
    if selected:
        return explain(
            decision,
            "model_price",
            f"Модель выбрала ставку правила {quote.rule}. Backend проверил допустимую цену.",
        )
    return explain(
        decision,
        "policy_price",
        f"Правило {quote.rule} выбрало первую допустимую ставку в порядке финансовой политики.",
    )


def decide(
    snapshot: Snapshot,
    edition: Edition | None,
    *,
    available_minor: int | None = None,
    choice: ModelChoice | None = None,
) -> Decision:
    policy = edition.policy if edition else None
    profiles = (
        usage_profiles(
            snapshot.usage,
            snapshot.as_of,
            snapshot.timezone,
            policy.series_window_minutes,
        )
        if policy
        else []
    )
    decision = Decision(
        account_id=snapshot.account_id,
        as_of=snapshot.as_of,
        known_at=snapshot.known_at,
        policy_id=edition.id if edition else None,
        policy_version=policy.version if policy else None,
        recipient=snapshot.recipient,
        feedback=snapshot.feedback,
        profiles=profiles,
        event_ids=snapshot.event_ids,
        coverage_batch_ids=snapshot.coverage_batch_ids,
        history_issues=snapshot.history_issues,
        orders=snapshot.orders,
        subscriptions=snapshot.subscriptions,
    )
    if not policy:
        return explain(
            decision,
            "policy_missing",
            "На этом срезе нет опубликованной финансовой политики.",
        )
    if contact_barrier(snapshot, policy, decision):
        return decision
    active = [
        sub
        for sub in snapshot.subscriptions
        if sub.status == "active" and sub.recurring_amount_minor > 0
    ]
    retained = [o for o in snapshot.orders if o.ever_paid and o.retained_purchase]
    lapsed = lapsed_contracts(snapshot, retained)
    classify(snapshot, policy, decision, active, retained, lapsed)
    if not decision.track:
        return decision
    if decision.track in ("B", "C") and snapshot.pending_payment:
        return explain(
            decision,
            "payment_pending",
            "По неоплаченному заказу есть незавершённая попытка оплаты.",
        )
    if decision.track == "A" and any(sub.currency != policy.currency for sub in active):
        return explain(
            decision,
            "currency_mismatch",
            "Валюта договора расходится с валютой расчёта.",
        )
    if decision.scenario == "second_purchase":
        due = expected_repeat_date(retained[0], snapshot.segment, policy)
        decision.expected_second_purchase_at = due
        if window(decision, due, policy, snapshot.as_of):
            return decision
        explain(
            decision,
            "repeat_due",
            "Ожидаемая дата повторной покупки и период ожидания прошли.",
        )
    candidates, next_opening = match_rules(
        snapshot, decision, policy, active, retained, lapsed, available_minor, choice
    )
    if not candidates:
        if next_opening:
            return explain(
                decision,
                "renewal_not_due",
                "Действует период ожидания после окончания подписки.",
                until=min(next_opening),
            )
        return explain(
            decision,
            "no_product",
            "Подходящего коммерческого продукта на этом срезе нет.",
        )
    return choose_offer(snapshot, decision, candidates, choice)
