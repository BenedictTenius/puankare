"""Immutable provider and operator events. Delivery, click, reply and payment have separate evidence."""

import calendar
import hashlib
import json
from datetime import UTC, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select

from ..decisions.models import DecisionRun
from ..identity import Tenant
from . import timeline
from .models import DeliveryAttempt, DeliveryEvent, OutboundMessage

FEEDBACK = {"expensive", "pause", "unsubscribe"}
EVENTS = {"accepted", "delivered", "clicked", "bounced", "other_reply", "not_accepted", *FEEDBACK}


def next_month(at, timezone):
    local = at.astimezone(ZoneInfo(timezone))
    year = local.year + (local.month == 12)
    month = local.month % 12 + 1
    return local.replace(
        year=year, month=month, day=min(local.day, calendar.monthrange(year, month)[1])
    ).astimezone(UTC)


def message_for(db, tenant, key):
    msg = db.get(OutboundMessage, (tenant, key))
    if not msg:
        raise HTTPException(404, "Предложение не найдено.")
    return msg


def record(
    db,
    tenant,
    source,
    key,
    kind,
    occurred,
    received,
    *,
    offer_id=None,
    provider_ref=None,
    resume_at=None,
    input_digest=None,
):
    if (
        kind not in EVENTS
        or not key
        or len(key) > 220
        or occurred > received + timedelta(minutes=5)
    ):
        raise HTTPException(422, "Недопустимое событие доставки.")
    if kind == "pause" and resume_at is not None and resume_at <= occurred:
        raise HTTPException(422, "Конец паузы должен быть позже ответа.")
    content = [
        kind,
        occurred.astimezone(UTC).isoformat(),
        str(offer_id) if offer_id else None,
        provider_ref,
        resume_at.astimezone(UTC).isoformat() if resume_at else None,
    ]
    if input_digest is not None:
        content.append(input_digest)
    digest = hashlib.sha256(json.dumps(content).encode()).hexdigest()
    old = db.get(DeliveryEvent, (tenant, source, key))
    if old:
        if old.fingerprint != digest:
            raise HTTPException(409, "Под этим ID уже сохранено другое событие.")
        return old
    if kind == "pause" and resume_at is None:
        resume_at = next_month(occurred, db.get(Tenant, tenant).timezone)
    msg = message_for(db, tenant, offer_id) if offer_id else None
    if not msg and provider_ref:
        msg = db.scalar(
            select(OutboundMessage).where(
                OutboundMessage.tenant_id == tenant,
                OutboundMessage.transport == source,
                OutboundMessage.provider_ref == provider_ref,
            )
        )
    if msg and source in ("resend", "twilio", "local") and source != msg.transport:
        raise HTTPException(404, "Сообщение этого провайдера не найдено.")
    if msg and provider_ref and msg.provider_ref and msg.provider_ref != provider_ref:
        raise HTTPException(409, "Идентификаторы сообщения и провайдера расходятся.")
    ev = DeliveryEvent(
        tenant_id=tenant,
        source=source,
        external_id=key,
        offer_id=msg.offer_id if msg else None,
        provider_ref=provider_ref,
        kind=kind,
        occurred_at=occurred,
        received_at=received,
        resume_at=resume_at,
        fingerprint=digest,
        applied=False,
    )
    db.add(ev)
    db.flush()
    if msg:
        apply(db, msg, ev, received)
        if msg.provider_ref:
            attach_receipts(db,msg,received)
    return ev


def earliest(old, new):
    return min(old, new) if old else new


def accept(db, msg, ref, at, known):
    if ref and msg.provider_ref and msg.provider_ref != ref:
        raise HTTPException(
            409, "Для отправки уже известен другой идентификатор провайдера."
        )
    msg.provider_ref = ref or msg.provider_ref
    msg.state = "accepted"
    msg.reason = None
    msg.lease_until = None
    msg.accepted_at = earliest(msg.accepted_at, at)
    msg.accepted_known_at = earliest(msg.accepted_known_at, known)
    run = db.get(DecisionRun, (msg.tenant_id, msg.offer_id))
    run.sent_at = earliest(run.sent_at, at)
    if run.offer_state == "needs_review":
        run.offer_state,run.next_check_at="ready",run.expires_at
    elif run.offer_state in ("rejected","canceled"):
        run.settlement_issue="Квитанция провайдера получена после закрытия резерва. Требуется сверка."

    attempt = db.get(DeliveryAttempt, (msg.tenant_id, msg.offer_id, msg.attempts))
    if attempt and attempt.state in ("sending", "uncertain", "retry"):
        attempt.state = "accepted"
        attempt.ended_at = known


def apply(db, msg, event, known_at):
    if event.applied:
        return
    if event.kind in ("accepted", "delivered", "clicked", "bounced"):
        if not msg.first_attempt_at:
            raise HTTPException(
                409, "Для этого предложения ещё не начиналась отправка."
            )
        if event.occurred_at < msg.first_attempt_at-timedelta(minutes=5):
            raise HTTPException(422,"Квитанция предшествует первой попытке отправки.")
        earlier = msg.accepted_at is None or event.occurred_at < msg.accepted_at
        accept(db, msg, event.provider_ref, event.occurred_at, known_at)
        if earlier and event.kind != "accepted":
            timeline.publish(
                db,
                msg,
                "accepted",
                "observed/"+event.source+"/"+event.external_id,
                event.occurred_at,
                event.received_at,available=known_at,
            )
        if event.kind != "accepted":
            field = {
                "delivered": "delivered_at",
                "clicked": "clicked_at",
                "bounced": "bounced_at",
            }[event.kind]
            setattr(msg, field, earliest(getattr(msg, field), event.occurred_at))
    event.offer_id = msg.offer_id
    event.applied = True
    timeline.publish(
        db,
        msg,
        event.kind,
        event.source + "/" + event.external_id,
        event.occurred_at,
        event.received_at,
        event.resume_at,available=known_at,
    )


def attach_receipts(db, msg, known_at):
    if not msg.provider_ref:
        return
    unmatched = db.scalars(
        select(DeliveryEvent)
        .where(
            DeliveryEvent.tenant_id == msg.tenant_id,
            DeliveryEvent.source == msg.transport,
            DeliveryEvent.provider_ref == msg.provider_ref,
            DeliveryEvent.applied.is_(False),
        )
        .order_by(DeliveryEvent.occurred_at)
    )
    for event in unmatched:
        apply(db, msg, event, max(known_at,event.received_at))
