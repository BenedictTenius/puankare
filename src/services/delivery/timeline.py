"""Publish a trace in the existing account chronology in the same transaction."""

from hashlib import sha256

from sqlalchemy.dialects.postgresql import insert

from ..accounts.models import AccountReference
from ..events.models import SourceEvent

SOURCE = "_campaigns"
TITLES = {
    "not_accepted": "Провайдер подтвердил отсутствие отправки",
    "other_reply":"Клиент ответил на предложение",
    "fixed": "Зафиксировано предложение",
    "accepted": "Провайдер принял сообщение",
    "delivered": "Сообщение доставлено",
    "clicked": "Клиент открыл предложение",
    "bounced": "Провайдер сообщил о недоставке",
    "expensive": "Клиент отметил высокую цену",
    "pause": "Клиент попросил перенести контакт",
    "unsubscribe": "Клиент отказался от предложений",
    "suppressed": "Отправка остановлена",
}


def publish(db, msg, kind, trace_key, occurred, received, resume_at=None, *, available=None):
    account = str(msg.account_id)
    db.execute(
        insert(AccountReference)
        .values(
            tenant_id=msg.tenant_id,
            source=SOURCE,
            external_id=account,
            account_id=msg.account_id,
            linked_at=available or received,
        )
        .on_conflict_do_nothing()
    )
    key = sha256(f"{msg.offer_id}/{trace_key}".encode()).hexdigest()
    data = {
        "offer_id": str(msg.offer_id),
        "campaign_id": str(msg.campaign_id),
        "channel": msg.channel,
    }
    if kind == "pause":
        data.update(contact_source=msg.contact_source, contact_ref=msg.contact_ref)
    if resume_at:
        data["resume_at"] = resume_at.isoformat()
    db.execute(
        insert(SourceEvent)
        .values(
            tenant_id=msg.tenant_id,
            source=SOURCE,
            external_id=key,
            account_ref=account,
            event_type="offer." + kind,
            category="commercial",
            schema_version=1,
            occurred_at=occurred,
            received_at=received,
            available_at=available or received,
            title=TITLES[kind],
            description=msg.reason if kind == "suppressed" else "",
            payload=data,
        )
        .on_conflict_do_nothing(index_elements=["tenant_id", "source", "external_id"])
    )
