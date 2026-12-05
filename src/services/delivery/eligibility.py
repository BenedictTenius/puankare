"""Recheck the frozen offer against facts available at the sending boundary."""

from sqlalchemy import select

from ..accounts.models import Contact
from ..decisions import jobs
from ..decisions.contracts import Decision


def current_barrier(db, msg, run, campaign, at):
    if at < campaign.starts_at or at >= campaign.ends_at:
        return "Отправка вне окна кампании."
    if run.offer_state != "ready" or at >= run.expires_at:
        return "Предложение оплачено, закрыто, истекло или требует пересмотра."
    original = Decision.model_validate(run.result)
    # Own reservation already protects the promised price. Applying the remaining
    # free balance again would incorrectly disqualify an offer using the last funds.
    snapshot, _edition, fresh, _ = jobs.inputs(
        db, msg.tenant_id, msg.account_id, msg.channel, at, at
    )
    old_orders = {
        o.order_ref: {c.currency: c.paid_minor for c in o.amounts}
        for o in original.orders
    }
    for order in fresh.orders:
        if order.ever_paid and (
            order.order_ref not in old_orders
            or any(
                c.paid_minor > old_orders[order.order_ref].get(c.currency, 0)
                for c in order.amounts
            )
        ):
            return "После фиксации предложения поступила оплата."
    if campaign.config.get("segment") and snapshot.segment!=campaign.config["segment"]:
        return "Аккаунт вышел из выбранного сегмента кампании."
    recipient = fresh.recipient
    if (
        not fresh.quote
        or fresh.track != original.track
        or fresh.scenario != original.scenario
    ):
        return (
            fresh.reasons[-1]
            if not fresh.quote
            else "Изменился коммерческий сценарий клиента."
        )
    if (recipient.contact_source, recipient.contact_ref) != (
        msg.contact_source,
        msg.contact_ref,
    ):
        return "Сменился ответственный контакт."
    contact = db.scalar(
        select(Contact).where(
            Contact.tenant_id == msg.tenant_id,
            Contact.account_id == msg.account_id,
            Contact.source == msg.contact_source,
            Contact.external_id == msg.contact_ref,
            Contact.is_primary,
        )
    )
    if (
        not contact
        or (contact.email if msg.channel == "email" else contact.phone)
        != msg.destination
    ):
        return "Изменились реквизиты получателя."
    if fresh.policy_id != original.policy_id:
        return "До отправки изменилась финансовая политика. Требуется новый расчёт."
    q = original.quote
    variant = next(
        (
            v
            for v in fresh.variants
            if v.rule == q.rule
            and v.product_ref == q.product_ref
            and original.target_feature in v.features
        ),
        None,
    )
    if not variant or not any(
        rate.discount_bps == q.discount_bps and rate.price_minor == q.price_minor
        for rate in variant.rates
    ):
        return "Клиент утратил право на зафиксированную цену."
    if not set(msg.facts) <= {str(key) for key in variant.fact_ids}:
        return "Основание сообщения утратило применимость."
    if original.prior_contract != fresh.prior_contract or (
        q.expansion and original.subscriptions != fresh.subscriptions
    ):
        return "Условия договора изменились после расчёта."
    return None
