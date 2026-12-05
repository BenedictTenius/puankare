"""One PostgreSQL claim, one provider submission, one independently durable acknowledgement."""

import json
import logging
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import and_, exists, or_, select
from sqlalchemy.orm import Session

from ..campaigns.models import Campaign, CampaignMember
from ..database import engine
from ..decisions import lifecycle
from ..decisions.models import DecisionRun
from ..identity import Tenant, lock_tenant
from ..integrations.models import ImportBatch, Integration
from . import events, timeline, transport
from .eligibility import current_barrier
from .models import DeliveryAttempt, LocalReceipt, OutboundMessage

log = logging.getLogger("registr.delivery")
LEASE = timedelta(seconds=45)
QUEUED = ("queued", "retry")


def suppress(db, msg, run, at, reason, *, failed=False):
    if run.offer_state in lifecycle.OPEN:
        lifecycle.close(db, run, "expired" if run.expires_at <= at else "canceled", at)
    msg.state = "failed" if failed else "suppressed"
    msg.lease_until, msg.reason = None, reason
    timeline.publish(db, msg, "suppressed", "suppressed", at, at)


def operator_review(db, run, verb, operator, at):
    msg = db.get(OutboundMessage, (run.tenant_id, run.id))
    if not msg:
        lifecycle.review(db, run, verb, operator, at)
        return
    if msg.state in ("sending", "uncertain", "accepted") or ambiguous(db, msg):
        if verb == "approve":
            return
        raise HTTPException(
            409, "Отправка уже началась. Обещанные условия сохраняются до срока."
        )
    if msg.state in ("suppressed", "failed"):
        return
    if (
        verb == "reject"
        and run.offer_state == "ready"
        and msg.state == "awaiting_confirmation"
    ):
        lifecycle.review(db, run, "cancel", operator, at)
        if run.offer_state == "canceled":
            run.offer_state = "rejected"
    else:
        lifecycle.review(db, run, verb, operator, at)
    if (
        verb == "approve"
        and run.offer_state == "ready"
        and msg.state == "awaiting_confirmation"
    ):
        run.approved_at, run.approved_by = at, operator
        msg.state, msg.reason = "queued", None
    if run.offer_state not in lifecycle.OPEN or run.offer_state == "needs_review":
        suppress(db, msg, run, at, "Отправка остановлена по состоянию предложения.")


def ambiguous(db, msg):
    return bool(
        msg.first_attempt_at
        and db.scalar(
            select(
                exists().where(
                    DeliveryAttempt.tenant_id == msg.tenant_id,
                    DeliveryAttempt.offer_id == msg.offer_id,
                    DeliveryAttempt.state == "uncertain",
                )
            )
        )
    )


def receipt(db, msg, ref, at, known):
    key = "ack/" + str(msg.offer_id)
    previous = db.get(events.DeliveryEvent, (msg.tenant_id, msg.transport, key))
    events.record(
        db,
        msg.tenant_id,
        msg.transport,
        key,
        "accepted",
        previous.occurred_at if previous else at,
        known,
        offer_id=msg.offer_id,
        provider_ref=ref,
    )


def inbox_pending(db, tenant):
    return db.scalar(
        select(
            exists(
                select(ImportBatch.id)
                .join_from(ImportBatch, Integration)
                .where(
                    ImportBatch.tenant_id == tenant,
                    Integration.kind.in_(("billing", "crm", "combined")),
                    ImportBatch.state.in_(("queued", "failed")),
                    or_(
                        ImportBatch.body["mode"].astext == "update",
                        ImportBatch.body["generation"].as_integer()
                        == Integration.generation,
                    ),
                )
            )
        )
    )


def dispatchable(at):
    return or_(
        and_(OutboundMessage.state.in_(QUEUED), OutboundMessage.due_at <= at),
        and_(OutboundMessage.state == "sending", OutboundMessage.lease_until <= at),
        and_(
            OutboundMessage.state == "awaiting_confirmation",
            or_(
                Campaign.ends_at <= at,
                DecisionRun.expires_at <= at,
                DecisionRun.offer_state.not_in(("awaiting_approval", "ready")),
            ),
        ),
    )


def higher_member(db, msg, campaign, at):
    # A worker may still be fixing a higher-priority offer from an already launched campaign.
    priority = campaign.config["priority"]
    other = Campaign.config["priority"].as_integer()
    earlier = or_(
        Campaign.launched_at < campaign.launched_at,
        and_(Campaign.launched_at == campaign.launched_at, Campaign.id < campaign.id),
    )
    return db.scalar(
        select(
            exists(
                select(CampaignMember.account_id)
                .join_from(CampaignMember, Campaign)
                .where(
                    Campaign.tenant_id == msg.tenant_id,
                    Campaign.id != campaign.id,
                    Campaign.state == "running",
                    Campaign.starts_at <= at,
                    Campaign.ends_at > at,
                    CampaignMember.account_id == msg.account_id,
                    CampaignMember.stage.in_(("pending", "eligible")),
                    or_(other > priority, and_(other == priority, earlier)),
                )
            )
        )
    )


def claim(db, at):
    due = (
        select(OutboundMessage)
        .join(
            Campaign,
            (Campaign.tenant_id == OutboundMessage.tenant_id)
            & (Campaign.id == OutboundMessage.campaign_id),
        )
        .join(
            DecisionRun,
            (DecisionRun.tenant_id == OutboundMessage.tenant_id)
            & (DecisionRun.id == OutboundMessage.offer_id),
        )
        .where(dispatchable(at))
    )
    tenants = due.with_only_columns(OutboundMessage.tenant_id)
    tenant = db.scalar(
        select(Tenant.id)
        .where(Tenant.id.in_(tenants))
        .order_by(Tenant.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if tenant is None:
        return None
    msg = db.scalar(
        due.where(OutboundMessage.tenant_id == tenant)
        .order_by(
            (OutboundMessage.state == "sending").desc(),
            Campaign.config["priority"].as_integer().desc(),
            Campaign.launched_at,
            Campaign.id,
            OutboundMessage.due_at,
            OutboundMessage.offer_id,
        )
        .limit(1)
    )
    if not msg:
        return None
    run = db.get(DecisionRun, (tenant, msg.offer_id))
    campaign = db.get(Campaign, (tenant, msg.campaign_id))
    if msg.transport == "local" and msg.first_attempt_at:
        local = db.get(LocalReceipt, (tenant, msg.offer_id))
        if local:
            receipt(db, msg, "local-" + str(msg.offer_id), local.accepted_at, at)
            return True
    if msg.state == "sending":
        attempt = db.get(DeliveryAttempt, (tenant, msg.offer_id, msg.attempts))
        attempt.state, attempt.ended_at, attempt.detail = (
            "uncertain",
            at,
            "Истекла аренда воркера.",
        )
        db.flush()
    uncertain = ambiguous(db, msg)
    if uncertain and (
        msg.transport == "twilio"
        or (
            msg.transport == "resend"
            and at >= msg.first_attempt_at + timedelta(hours=24) - LEASE
        )
    ):
        msg.state, msg.reason, msg.lease_until = (
            "uncertain",
            "Требуется сверка у провайдера перед любым повтором.",
            None,
        )
        return True
    lifecycle.reconcile(db, run, at)
    if (
        run.offer_state in lifecycle.OPEN
        and campaign.ends_at > at
        and inbox_pending(db, tenant)
    ):
        msg.state = "retry" if msg.state != "awaiting_confirmation" else msg.state
        msg.due_at = at + timedelta(seconds=10)
        msg.lease_until = None
        msg.reason = "Ожидает применения пакета CRM или биллинга."
        return True
    barrier = current_barrier(db, msg, run, campaign, at)
    if barrier:
        if uncertain and msg.transport != "local":
            msg.state, msg.lease_until, msg.reason = (
                "uncertain",
                None,
                barrier + " Требуется сверка результата.",
            )
        else:
            suppress(db, msg, run, at, barrier)
        return True
    sibling = db.scalar(
        select(
            exists().where(
                OutboundMessage.tenant_id == tenant,
                OutboundMessage.account_id == msg.account_id,
                OutboundMessage.offer_id != msg.offer_id,
                or_(OutboundMessage.state.in_(("sending", "uncertain")),
                    and_(OutboundMessage.state=="retry",exists().where(
                        DeliveryAttempt.tenant_id==OutboundMessage.tenant_id,DeliveryAttempt.offer_id==OutboundMessage.offer_id,
                        DeliveryAttempt.state=="uncertain"))),
            )
        )
    )
    if sibling or higher_member(db, msg, campaign, at):
        msg.state, msg.lease_until, msg.due_at = (
            "retry",
            None,
            at + timedelta(seconds=2),
        )
        msg.reason = "Ожидает результата пересекающейся кампании."
        return True
    msg.sender_profile = (
        msg.sender_profile
        if msg.sender_profile is not None
        else transport.routing_profile(tenant, msg.transport)
    )
    msg.state, msg.reason, msg.lease_until = "sending", None, at + LEASE
    msg.first_attempt_at = msg.first_attempt_at or at
    msg.attempts += 1
    db.add(
        DeliveryAttempt(
            tenant_id=tenant,
            offer_id=msg.offer_id,
            number=msg.attempts,
            state="sending",
            started_at=at,
        )
    )
    return transport.Envelope(
        tenant,
        msg.offer_id,
        msg.transport,
        msg.destination,
        msg.subject,
        msg.body,
        msg.attempts,
        msg.sender_profile,
        f"r{msg.offer_id.hex}.{msg.public_token_digest[:24]}",
    )


def finish(db, envelope, at, ref=None, failure=None):
    lock_tenant(db, envelope.tenant_id)
    msg = events.message_for(db, envelope.tenant_id, envelope.offer_id)
    if ref:
        receipt(db, msg, ref, at, at)
    elif msg.state == "sending" and msg.attempts == envelope.number:
        attempt = db.get(
            DeliveryAttempt, (msg.tenant_id, msg.offer_id, envelope.number)
        )
        uncertain = failure.status == "ambiguous" or ambiguous(db, msg)
        attempt.ended_at, attempt.detail = at, failure.reason
        attempt.state = "uncertain" if uncertain else failure.status
        msg.reason, msg.lease_until = failure.reason, None
        if uncertain and (
            msg.transport == "twilio"
            or failure.status == "failed"
            or envelope.number >= 6
        ):
            msg.state = "uncertain"
        elif not uncertain and (failure.status == "failed" or envelope.number >= 6):
            run = db.get(DecisionRun, (msg.tenant_id, msg.offer_id))
            suppress(db, msg, run, at, failure.reason, failed=True)
        else:
            msg.state = "retry"
            msg.due_at = at + timedelta(seconds=min(300, 2**envelope.number))
    log.info(
        json.dumps(
            {
                "event": "outbox_attempt",
                "tenant_id": str(msg.tenant_id),
                "offer_id": str(msg.offer_id),
                "attempt": envelope.number,
                "state": msg.state,
            }
        )
    )


def deliver_local(db, at):
    keys = db.execute(
        select(LocalReceipt.tenant_id, LocalReceipt.offer_id)
        .join_from(LocalReceipt, OutboundMessage)
        .where(LocalReceipt.notified.is_(False), OutboundMessage.state == "accepted")
        .order_by(LocalReceipt.accepted_at)
        .limit(1)
    ).first()
    if not keys:
        return False
    tenant, offer = keys
    lock_tenant(db, tenant)
    local = db.get(LocalReceipt, (tenant, offer))
    if local.notified:
        return False
    events.record(
        db,
        tenant,
        "local",
        "delivered/" + str(offer),
        "delivered",
        at,
        at,
        offer_id=offer,
        provider_ref="local-" + str(offer),
    )
    local.notified = True
    return True


def dispatch_one():
    with Session(engine()) as db, db.begin():
        work = claim(db, datetime.now(UTC))
    if not isinstance(work, transport.Envelope):
        return bool(work)
    failure = ref = None
    try:
        ref = transport.submit(work)
    except transport.ProviderError as exc:
        failure = exc
    with Session(engine()) as db, db.begin():
        finish(db, work, datetime.now(UTC), ref, failure)
    return True
