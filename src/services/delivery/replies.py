"""Convert a human reply into a contact policy change only for explicit recognized text."""
import hashlib
import re
from ..integrations.contracts import SourceName
from ..integrations.routes import SourceTenant,lookup
from ..identity import lock_tenant
from ..finance.routes import Write
from fastapi import APIRouter, HTTPException
from datetime import UTC,datetime
from uuid import UUID
from . import events
from .contracts import EventView,ReplyInput

router=APIRouter(tags=["Обратная связь"])


def classify(text):
    phrase=" ".join(re.sub(r"[.,!?…;:]"," ",text.casefold()).split())
    return {"дорого":"expensive","слишком дорого":"expensive","напишите через месяц":"pause",
            "не присылайте предложения":"unsubscribe","не присылайте":"unsubscribe","stop":"unsubscribe",
            "стоп":"unsubscribe","отписаться":"unsubscribe"}.get(phrase,"other_reply")


@router.post("/integrations/{source}/offers/{offer_id}/replies")
def crm_reply(source:SourceName,offer_id:UUID,body:ReplyInput,tenant:SourceTenant,db:Write)->EventView:
    if lookup(db,tenant,source).kind not in ("crm","combined"):
        raise HTTPException(403,"Для импорта ответов требуется CRM-интеграция.")
    lock_tenant(db,tenant)
    # A CRM key and an event ID can be reused by an independent integration.
    key=hashlib.sha256(source.encode()).hexdigest()[:32]+"/"+body.external_id
    event=events.record(db,tenant,"crm_reply",key,classify(body.text),body.occurred_at,datetime.now(UTC),
                        offer_id=offer_id, input_digest=hashlib.sha256(body.text.encode()).hexdigest())
    return EventView.model_validate(event,from_attributes=True)
