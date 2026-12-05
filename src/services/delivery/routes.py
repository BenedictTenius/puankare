from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select

from ..accounts.models import Account
from ..campaigns.models import Campaign
from ..decisions import jobs
from ..decisions.models import DecisionRun
from ..finance.routes import Page, Size, Write
from ..identity import Current, Db, lock_tenant
from . import events, outbox, transport
from .contracts import (
    AttemptView,
    DeliveryState,
    EventView,
    FeedbackInput,
    NonAcceptance,
    OfferDetail,
    OfferPage,
    OfferSummary,
    Reconciliation,
    ResendSettings,
    TwilioSettings,
)
from .models import DeliveryAttempt, DeliveryEvent, OutboundMessage

router = APIRouter(tags=["Предложения и доставка"])


def offer_query(tenant):
    return (
        select(OutboundMessage, Account.name, Campaign.name, DecisionRun)
        .join_from(OutboundMessage, DecisionRun)
        .join_from(DecisionRun, Account)
        .join(
            Campaign,
            (Campaign.tenant_id == OutboundMessage.tenant_id)
            & (Campaign.id == OutboundMessage.campaign_id),
        )
        .where(OutboundMessage.tenant_id == tenant)
    )


def summary(row):
    msg, account, campaign, run = row
    return OfferSummary(
        **{
            k: getattr(msg, k)
            for k in OfferSummary.model_fields
            if k not in ("account_name", "campaign_name", "offer_state")
        },
        account_name=account,
        campaign_name=campaign,
        offer_state=run.offer_state,
    )


def details(db, tenant, key):
    row = db.execute(offer_query(tenant).where(OutboundMessage.offer_id == key)).first()
    if not row:
        raise HTTPException(404, "Предложение не найдено.")
    msg, _, _, run = row
    attempts = db.scalars(
        select(DeliveryAttempt)
        .where(DeliveryAttempt.tenant_id == tenant, DeliveryAttempt.offer_id == key)
        .order_by(DeliveryAttempt.number.desc())
        .limit(50)
    )
    history = db.scalars(
        select(DeliveryEvent)
        .where(DeliveryEvent.tenant_id == tenant, DeliveryEvent.offer_id == key)
        .order_by(DeliveryEvent.received_at.desc(), DeliveryEvent.external_id)
        .limit(50)
    )
    return OfferDetail(
        **summary(row).model_dump(),
        subject=msg.subject,
        body=msg.body,
        copy_source=msg.copy_source,
        link=msg.link,
        provider_ref=msg.provider_ref,
        run=jobs.run_view(db, run),
        attempts=[
            AttemptView.model_validate(a, from_attributes=True) for a in attempts
        ],
        events=[EventView.model_validate(e, from_attributes=True) for e in history],
    )


@router.get("/offers")
def index(
    owner: Current,
    db: Db,
    page: Page = 1,
    page_size: Size = 20,
    state: DeliveryState | None = None,
    campaign_id: UUID | None = None,
    account_id: UUID | None = None,
) -> OfferPage:
    q = offer_query(owner.tenant_id)
    for field, v in (
        (OutboundMessage.state, state),
        (OutboundMessage.campaign_id, campaign_id),
        (OutboundMessage.account_id, account_id),
    ):
        if v:
            q = q.where(field == v)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    data = db.execute(
        q.order_by(DecisionRun.created_at.desc(), OutboundMessage.offer_id)
        .limit(page_size)
        .offset((page - 1) * page_size)
    )
    return OfferPage(total=total, items=[summary(row) for row in data])


@router.get("/offers/{offer_id}")
def get_offer(offer_id: UUID, owner: Current, db: Db) -> OfferDetail:
    return details(db, owner.tenant_id, offer_id)


@router.post("/offers/{offer_id}/actions/{action}")
def review(
    offer_id: UUID,
    action: Literal["approve", "reject", "cancel"],
    owner: Current,
    db: Write,
) -> OfferDetail:
    lock_tenant(db, owner.tenant_id)
    events.message_for(db, owner.tenant_id, offer_id)
    outbox.operator_review(
        db,
        jobs.require_run(db, owner.tenant_id, offer_id),
        action,
        owner.operator_id,
        datetime.now(UTC),
    )
    db.flush()
    return details(db, owner.tenant_id, offer_id)


@router.post("/offers/{offer_id}/feedback")
def feedback(
    offer_id: UUID, body: FeedbackInput, owner: Current, db: Write
) -> EventView:
    lock_tenant(db, owner.tenant_id)
    now = datetime.now(UTC)
    key = str(body.request_id)
    previous = db.get(DeliveryEvent, (owner.tenant_id, "operator", key))
    at = body.occurred_at or (previous.occurred_at if previous else now)
    event = events.record(
        db,
        owner.tenant_id,
        "operator",
        key,
        body.kind,
        at,
        now,
        offer_id=offer_id,
        resume_at=body.resume_at,
    )
    return EventView.model_validate(event, from_attributes=True)


@router.post("/offers/{offer_id}/provider-confirmation")
def confirm_receipt(
    offer_id: UUID, body: Reconciliation, owner: Current, db: Write
) -> EventView:
    lock_tenant(db, owner.tenant_id)
    msg = events.message_for(db, owner.tenant_id, offer_id)
    key = str(body.request_id)
    if (
        not db.get(DeliveryEvent, (owner.tenant_id, "reconciliation", key))
        and msg.state != "uncertain"
    ):
        raise HTTPException(409, "Эта отправка не ожидает ручной сверки.")
    if not msg.first_attempt_at or body.accepted_at < msg.first_attempt_at:
        raise HTTPException(422, "Укажите время приёма после начала отправки.")
    event = events.record(
        db,
        owner.tenant_id,
        "reconciliation",
        key,
        "accepted",
        body.accepted_at,
        datetime.now(UTC),
        offer_id=offer_id,
        provider_ref=body.provider_ref,
    )
    return EventView.model_validate(event, from_attributes=True)


@router.post("/offers/{offer_id}/provider-nonacceptance")
def close_unknown(offer_id:UUID,body:NonAcceptance,owner:Current,db:Write)->EventView:
    lock_tenant(db, owner.tenant_id)
    msg=events.message_for(db,owner.tenant_id,offer_id)
    key=str(body.request_id)
    old=db.get(DeliveryEvent,(owner.tenant_id,"reconciliation",key))
    if not old and msg.state!="uncertain":
        raise HTTPException(409,"Эта отправка не ожидает ручной сверки.")
    now=datetime.now(UTC)
    event=events.record(db,owner.tenant_id,"reconciliation",key,"not_accepted",old.occurred_at if old else now,now,
                        offer_id=offer_id, input_digest=body.reference)
    if not old:
        attempt=db.get(DeliveryAttempt,(owner.tenant_id,offer_id,msg.attempts))
        attempt.state,attempt.ended_at,attempt.detail="failed",now,"Непринятие подтверждено при сверке: "+body.reference
        outbox.suppress(db,msg,jobs.require_run(db,owner.tenant_id,offer_id),now,"Провайдер подтвердил отсутствие отправки.",failed=True)
    return EventView.model_validate(event,from_attributes=True)


@router.get("/delivery/providers")
def providers(owner: Current):
    return {
        p: transport.configured(owner.tenant_id, p)
        for p in ("local", "resend", "twilio")
    }


@router.post("/delivery/providers/resend")
def configure_email(body: ResendSettings, owner: Current):
    transport.configure(
        owner.tenant_id,
        "resend",
        {
            "sender": body.sender,
            "api_key": body.api_key.get_secret_value(),
            "reply_domain":body.reply_domain.lower() if body.reply_domain else None,
            "webhook_secret": body.webhook_secret.get_secret_value(),
        },
    )
    return {"configured": True}


@router.post("/delivery/providers/twilio")
def configure_sms(body: TwilioSettings, owner: Current):
    transport.configure(
        owner.tenant_id,
        "twilio",
        {
            "sender": body.sender,
            "account_sid": body.account_sid,
            "auth_token": body.auth_token.get_secret_value(),
        },
    )
    return {"configured": True}
