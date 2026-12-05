"""Local provider, Resend email and Twilio SMS. No credentials enter diagnostic logs."""

import hashlib
import json
import os
from base64 import b64encode
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib import error, parse, request
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..database import engine
from ..decisions.advice import NoRedirect
from ..integrations.provider import credential_path, save_credential
from .models import LocalReceipt

RESEND_URL = "https://api.resend.com/emails"
TWILIO_URL = "https://api.twilio.com/2010-04-01/Accounts"


def public_api():
    return os.environ.get("REGISTR_PUBLIC_API_URL", "http://localhost:8410").rstrip("/")


def credentials(tenant, provider):
    try:
        return json.loads(credential_path(tenant, ".outbound-" + provider).read_text())
    except (OSError, ValueError):
        return {}


def configured(tenant, provider):
    return provider == "local" or bool(credentials(tenant, provider))


def configure(tenant, provider, values):
    save_credential(tenant, ".outbound-" + provider, json.dumps(values))


def routing_profile(tenant, provider, cfg=None):
    if provider == "local":
        return {}
    cfg = credentials(tenant, provider) if cfg is None else cfg
    # Pin the credential identity (digest only) and sender so rotation never silently
    # resubmits an uncertain request in a different provider account.
    key = cfg.get("api_key" if provider == "resend" else "account_sid", "")
    return {
        "sender": cfg.get("sender", ""),
        "account": hashlib.sha256(key.encode()).hexdigest(),
        "origin": public_api(),
        "reply_domain":cfg.get("reply_domain"),
    }


@dataclass(frozen=True)
class Envelope:
    tenant_id: UUID
    offer_id: UUID
    transport: str
    destination: str
    subject: str
    body: str
    number: int
    sender_profile: dict
    reply_tag:str=""

    @property
    def key(self):
        return f"offer/{self.tenant_id}/{self.offer_id}"


class ProviderError(Exception):
    def __init__(self, status, reason):
        self.status = status
        self.reason = reason
        super().__init__(reason)


def local_submit(message):
    digest = hashlib.sha256(
        json.dumps(
            [message.destination, message.subject, message.body], ensure_ascii=False
        ).encode()
    ).hexdigest()
    with Session(engine()) as db, db.begin():
        db.execute(
            insert(LocalReceipt)
            .values(
                tenant_id=message.tenant_id,
                offer_id=message.offer_id,
                accepted_at=datetime.now(UTC),
                fingerprint=digest,
                notified=False,
            )
            .on_conflict_do_nothing()
        )
        receipt = db.get(LocalReceipt, (message.tenant_id, message.offer_id))
        if receipt.fingerprint != digest:
            raise ProviderError(
                "failed", "Тело повтора отличается от принятого сообщения."
            )
    return "local-" + str(message.offer_id)


def submit(message):
    if message.transport == "local":
        return local_submit(message)
    cfg = credentials(message.tenant_id, message.transport)
    if not cfg:
        raise ProviderError("failed", "Провайдер канала не настроен.")
    profile = message.sender_profile
    if profile != routing_profile(message.tenant_id, message.transport, cfg):
        raise ProviderError(
            "ambiguous", "Подключение провайдера изменилось. Нужна сверка."
        )
    if message.transport == "resend":
        url = RESEND_URL
        fields = {
            "from": cfg["sender"],
            "to": [message.destination],
            "subject": message.subject,
            "text": message.body,
            "tags": [{"name": "offer_id", "value": str(message.offer_id)}],
        }
        if profile.get("reply_domain"):
            fields["reply_to"]=message.reply_tag+"@"+profile["reply_domain"]
        payload = json.dumps(fields).encode()
        headers = {
            "Authorization": "Bearer " + cfg["api_key"],
            "Content-Type": "application/json",
            "Idempotency-Key": message.key,
        }
        ref_field = "id"
    else:
        account = cfg["account_sid"]
        url = f"{TWILIO_URL}/{account}/Messages.json"
        payload = parse.urlencode(
            {
                "From": cfg["sender"],
                "To": message.destination,
                "Body": message.body,
                "StatusCallback": f"{public_api()}/api/v1/callbacks/twilio/{message.tenant_id}/{message.offer_id}",
            }
        ).encode()
        auth = b64encode((account + ":" + cfg["auth_token"]).encode()).decode()
        headers = {
            "Authorization": "Basic " + auth,
            "Content-Type": "application/x-www-form-urlencoded",
        }
        ref_field = "sid"
    try:
        req = request.Request(url, data=payload, headers=headers)
        with request.build_opener(NoRedirect).open(req, timeout=5) as response:
            data = response.read(65537)
        ref = json.loads(data)[ref_field]
        if len(data) > 65536 or not isinstance(ref, str) or not 1 <= len(ref) <= 200:
            raise ValueError()
        return ref
    except error.HTTPError as exc:
        if exc.code == 429:
            raise ProviderError(
                "retry", "Провайдер временно ограничил запросы."
            ) from None
        if exc.code >= 500 or exc.code in (408, 409):
            raise ProviderError(
                "ambiguous", "Провайдер не подтвердил результат запроса."
            ) from None
        raise ProviderError(
            "failed", f"Провайдер отклонил запрос (HTTP {exc.code})."
        ) from None
    except (OSError, ValueError, TypeError, KeyError):
        raise ProviderError(
            "ambiguous", "Результат запроса к провайдеру неизвестен."
        ) from None
