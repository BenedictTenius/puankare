"""Authenticate native provider payloads before allowing any tenant state to change."""

from datetime import UTC, datetime
from urllib.parse import parse_qsl
from starlette.concurrency import run_in_threadpool
from fastapi.responses import Response
from sqlalchemy import select
from .models import OutboundMessage
from . import inbound
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from svix.webhooks import Webhook, WebhookVerificationError
from twilio.request_validator import RequestValidator

from ..finance.routes import Write
from ..identity import lock_tenant
from . import events, transport
from .models import DeliveryEvent

router = APIRouter(tags=["События провайдеров"])


async def raw_body(request):
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 262144:
            raise HTTPException(413, "Событие превышает лимит.")
    return bytes(data)


@router.post("/callbacks/resend/{tenant}")
async def resend(tenant: UUID, request: Request, db: Write):
    data = await raw_body(request)
    cfg = transport.credentials(tenant, "resend")
    try:
        body = Webhook(cfg["webhook_secret"]).verify(data, dict(request.headers))
    except (ValueError, TypeError, KeyError, WebhookVerificationError):
        raise HTTPException(401, "Недействительная подпись события.") from None
    if isinstance(body,dict) and body.get("type")=="email.received":
        return await run_in_threadpool(inbound.receive_email,db,tenant,cfg,body,request.headers["svix-id"])
    kinds = {
        "email.sent": "accepted",
        "email.delivered": "delivered",
        "email.clicked": "clicked",
        "email.bounced": "bounced",
        "email.failed": "bounced",
        "email.complained": "unsubscribe",
    }
    try:
        kind = kinds.get(body["type"])
        if not kind:
            return {"received": True}
        ref = body["data"]["email_id"]
        at = datetime.fromisoformat(body["created_at"])
        if not at.tzinfo or not isinstance(ref, str) or not 1 <= len(ref) <= 200:
            raise ValueError()
        tags = body["data"].get("tags") or {}
        if isinstance(tags, list):
            tags = {t["name"]: t["value"] for t in tags}
        offer = UUID(tags["offer_id"]) if "offer_id" in tags else None
        key = request.headers["svix-id"]
    except (TypeError, ValueError, AttributeError, KeyError):
        raise HTTPException(422, "Некорректное событие email.") from None
    lock_tenant(db, tenant)
    events.record(
        db,
        tenant,
        "resend",
        key,
        kind,
        at,
        datetime.now(UTC),
        offer_id=offer,
        provider_ref=ref,
    )
    return {"received": True}


async def signed_sms(tenant,request):
    raw = await raw_body(request)
    try:
        pairs = parse_qsl(raw.decode(), keep_blank_values=True, strict_parsing=True)
    except ValueError:
        raise HTTPException(422, "Некорректное событие SMS.") from None
    fields = dict(pairs)
    cfg = transport.credentials(tenant, "twilio")
    url = transport.public_api()+request.url.path
    if (
        len(pairs) != len(fields)
        or not cfg
        or cfg["account_sid"] != fields.get("AccountSid")
        or not RequestValidator(cfg["auth_token"]).validate(
            url, fields, request.headers.get("X-Twilio-Signature", "")
        )
    ):
        raise HTTPException(401, "Недействительная подпись события.")
    return fields,cfg


@router.post("/callbacks/twilio/{tenant}/inbound")
async def inbound_sms(tenant:UUID,request:Request,db:Write):
    fields,cfg=await signed_sms(tenant,request)
    lock_tenant(db,tenant)
    candidates=select(OutboundMessage).where(OutboundMessage.tenant_id==tenant,OutboundMessage.transport=="twilio",
        OutboundMessage.destination==fields.get("From"),OutboundMessage.sender_profile["sender"].astext==fields.get("To"),
        OutboundMessage.accepted_at.is_not(None))
    # A shared corporate number cannot identify an account on its own.
    accounts=db.scalars(candidates.with_only_columns(OutboundMessage.account_id).distinct().limit(2)).all()
    if len(accounts)==1:
        msg=db.scalar(candidates.order_by(OutboundMessage.accepted_at.desc(),OutboundMessage.offer_id).limit(1))
        key=fields.get("MessageSid","")
        if not 1<=len(key)<=160:raise HTTPException(422,"Неизвестный идентификатор ответа.")
        event=db.get(DeliveryEvent,(tenant,"twilio_reply",key))
        now=datetime.now(UTC)
        inbound.save_reply(db,tenant,"twilio_reply",key,event.occurred_at if event else now,now,
                           event.offer_id if event else msg.offer_id,fields.get("Body",""))
    return Response("<Response/>",media_type="application/xml")


@router.post("/callbacks/twilio/{tenant}/{offer_id}")
async def twilio(tenant:UUID,offer_id:UUID,request:Request,db:Write):
    fields,_=await signed_sms(tenant,request)
    status = fields.get("MessageStatus")
    kind = {
        "accepted": "accepted",
        "queued": "accepted",
        "sent": "accepted",
        "delivered": "delivered",
        "failed": "bounced",
        "undelivered": "bounced",
    }.get(status)
    if not kind:
        return {"received": True}
    ref = fields.get("MessageSid", "")
    if not 1 <= len(ref) <= 100:
        raise HTTPException(422, "Неизвестный идентификатор SMS.")
    lock_tenant(db, tenant)
    key = ref + "/" + status
    now = datetime.now(UTC)
    old = db.get(DeliveryEvent, (tenant, "twilio", key))
    events.record(
        db,
        tenant,
        "twilio",
        key,
        kind,
        old.occurred_at if old else now,
        now,
        offer_id=offer_id,
        provider_ref=ref,
    )
    return {"received": True}
