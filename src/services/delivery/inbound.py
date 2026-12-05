"""Correlate a verified inbound response with its original message before interpreting text."""
import hashlib
import hmac
import json
import re
from datetime import UTC,datetime
from email.utils import parseaddr
from urllib import request
from uuid import UUID
from fastapi import HTTPException
from ..decisions.advice import NoRedirect
from ..identity import lock_tenant
from . import events
from .models import OutboundMessage
from .replies import classify

RECEIVING_URL="https://api.resend.com/emails/receiving/"
ALIAS=re.compile(r"^r([a-f0-9]{32})\.([a-f0-9]{24})$")


def plain_email(cfg,identifier):
    req=request.Request(RECEIVING_URL+str(identifier),headers={"Authorization":"Bearer "+cfg["api_key"]})
    try:
        with request.build_opener(NoRedirect).open(req,timeout=4) as response:
            data=response.read(524289)
        if len(data)>524288:
            return ""
        payload=json.loads(data)
        if UUID(payload["id"])!=identifier:
            raise ValueError()
        return payload.get("text") or ""
    except (OSError,ValueError,TypeError,KeyError):
        raise HTTPException(503,"Текст ответа пока недоступен у провайдера.") from None


def save_reply(db,tenant,source,key,at,received,offer,text):
    # Interpret the customer's first line, keeping quoted correspondence out of intent recognition.
    line=next((x for x in text.splitlines() if x.strip()),"")
    return events.record(db,tenant,source,key,classify(line),at,received,offer_id=offer,
                         input_digest=hashlib.sha256(text.encode()).hexdigest())


def receive_email(db,tenant,cfg,body,key):
    try:
        data=body["data"]
        identifier=UUID(data["email_id"])
        at=datetime.fromisoformat(body["created_at"])
        if not at.tzinfo:raise ValueError()
        sender=parseaddr(data["from"])[1].casefold()
        recipients=[parseaddr(a)[1].casefold().rpartition("@") for a in data["to"]]
    except (TypeError,KeyError,ValueError,AttributeError):
        raise HTTPException(422,"Некорректный ответ email.") from None
    if len(recipients)!=1:return {"received":True}
    alias,_,domain=recipients[0]
    match=ALIAS.fullmatch(alias)
    if not match:return {"received":True}
    msg=db.get(OutboundMessage,(tenant,UUID(match[1])))
    if not (msg and msg.transport=="resend" and msg.first_attempt_at and msg.sender_profile and
            msg.sender_profile.get("reply_domain")==domain and msg.destination.casefold()==sender and
            hmac.compare_digest(msg.public_token_digest[:24],match[2])):
        return {"received":True}
    content=plain_email(cfg,identifier)
    lock_tenant(db,tenant)
    save_reply(db,tenant,"resend_reply",key,at,datetime.now(UTC),msg.offer_id,content)
    return {"received":True}
