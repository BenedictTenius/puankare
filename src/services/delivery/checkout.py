"""Resolve a sent offer by tenant credential or its opaque customer link."""

from datetime import UTC, datetime
from html import escape
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from ..campaigns.models import Campaign
from ..decisions.contracts import Quote
from ..decisions.models import DecisionRun
from ..finance.routes import Write
from ..identity import Current, Db, Tenant, lock_tenant, token_digest
from ..integrations.contracts import SourceName
from ..integrations.routes import SourceTenant, lookup
from . import events
from .contracts import CheckoutQuote
from .messages import terms
from .models import DeliveryEvent, OutboundMessage

router = APIRouter(tags=["Checkout"])
public = APIRouter(tags=["Ссылка клиента"])


def frozen(db, msg, now):
    if not msg.accepted_at:
        raise HTTPException(404, "Отправленное предложение не найдено.")
    run = db.get(DecisionRun, (msg.tenant_id, msg.offer_id))
    if now >= run.expires_at:
        raise HTTPException(410, "Срок предложения истёк.")
    if run.offer_state == "paid":
        raise HTTPException(409, "Заказ по этому предложению уже оплачен.")
    return Quote.model_validate(run.result["quote"])


def quote_view(db, tenant, key):
    q = frozen(db, events.message_for(db, tenant, key), datetime.now(UTC))
    return CheckoutQuote(
        offer_id=key,
        **{k: getattr(q, k) for k in CheckoutQuote.model_fields if k != "offer_id"},
    )


@router.get("/checkout/offers/{offer_id}")
def price(offer_id: UUID, owner: Current, db: Db) -> CheckoutQuote:
    return quote_view(db, owner.tenant_id, offer_id)


@router.get("/integrations/{source}/checkout/offers/{offer_id}")
def company_price(
    source: SourceName, offer_id: UUID, tenant: SourceTenant, db: Db
) -> CheckoutQuote:
    if lookup(db, tenant, source).kind not in ("billing", "combined"):
        raise HTTPException(403, "Цена доступна биллинговой интеграции.")
    return quote_view(db, tenant, offer_id)


def by_link(db, token, *, write=False):
    if len(token) != 43:
        raise HTTPException(404, "Ссылка не найдена.")
    q = select(OutboundMessage).where(
        OutboundMessage.public_token_digest == token_digest(token),
        OutboundMessage.accepted_at.is_not(None),
    )
    msg = db.scalar(q)
    if not msg:
        raise HTTPException(404, "Ссылка не найдена.")
    if write:
        lock_tenant(db, msg.tenant_id)
        db.refresh(msg)
    return msg


def page(title, body, checkout_url=None):
    origin = ""
    if checkout_url:
        merchant = urlsplit(checkout_url)
        origin = " "+merchant.scheme+"://"+merchant.netloc
    return HTMLResponse(
        '<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>"
        + escape(title)
        + "</title><style>body{font:18px/1.6 system-ui;color:#172e29;background:#f4f6f2;margin:8vh auto;padding:24px;max-width:640px}h1{line-height:1.2}button{font:inherit;margin:5px 0;padding:6px 12px;cursor:pointer}form{display:inline-block;margin-right:8px}</style>"
        "<main><h1>" + escape(title) + "</h1>" + body + "</main></html>",
        headers={
            "Referrer-Policy": "no-referrer",
            "X-Robots-Tag": "noindex, nofollow",
            "Content-Security-Policy": f"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'{origin}; base-uri 'none'; frame-ancestors 'none'",
        },
    )


def button(path, text):
    return (
        '<form method="post" action="'
        + escape(path, quote=True)
        + '"><button>'
        + escape(text)
        + "</button></form>"
    )


@public.get("/o/{token}", response_class=HTMLResponse)
def open_link(token: str, db: Db):
    msg = by_link(db, token)
    brand = db.get(Tenant, msg.tenant_id)
    try:
        q = frozen(db, msg, datetime.now(UTC))
        body = (
            "<p>"
            + escape(terms(q, brand.timezone))
            + "</p>"
            + button("/o/" + token + "/open", "Перейти к предложению")
        )
    except HTTPException as error:
        body = "<p>" + escape(error.detail) + "</p>"
    body += "<hr><p>Ответить компании</p>" + "".join(
        button("/o/" + token + "/feedback/" + k, label)
        for k, label in (
            ("expensive", "Дорого"),
            ("pause", "Напишите через месяц"),
            ("unsubscribe", "Не присылайте предложения"),
        )
    )
    return page(brand.name, body,db.get(Campaign,(msg.tenant_id,msg.campaign_id)).config.get("checkout_url"))


def customer_event(db, msg, kind, now):
    key = f"{msg.offer_id}/{kind}"
    old = db.get(DeliveryEvent, (msg.tenant_id, "customer", key))
    return events.record(
        db,
        msg.tenant_id,
        "customer",
        key,
        kind,
        old.occurred_at if old else now,
        now,
        offer_id=msg.offer_id,
    )


@public.post("/o/{token}/open")
def click(token: str, db: Write):
    msg = by_link(db, token, write=True)
    now = datetime.now(UTC)
    q = frozen(db, msg, now)
    customer_event(db, msg, "clicked", now)
    destination = db.get(Campaign, (msg.tenant_id, msg.campaign_id)).config.get(
        "checkout_url"
    )
    if destination:
        parts = urlsplit(destination)
        params = [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if k != "offer_id"
        ]
        url = urlunsplit(
            parts._replace(query=urlencode([*params, ("offer_id", str(msg.offer_id))]))
        )
        return RedirectResponse(url, 303, headers={"Referrer-Policy": "no-referrer"})
    return page(
        "Условия предложения",
        "<p>"
        + escape(terms(q, db.get(Tenant, msg.tenant_id).timezone))
        + "</p><p>Компания получила ваш переход.</p>",
    )


@public.post("/o/{token}/feedback/{kind}", response_class=HTMLResponse)
def reply(token: str, kind: Literal["expensive", "pause", "unsubscribe"], db: Write):
    msg = by_link(db, token, write=True)
    response = customer_event(db, msg, kind, datetime.now(UTC))
    description = {
        "expensive": "Компания получила ваш отзыв о цене.",
        "pause": "Компания получила дату следующего контакта.",
        "unsubscribe": "Коммерческие сообщения остановлены для вашего аккаунта.",
    }
    return page("Ответ получен", "<p>" + escape(description[response.kind]) + "</p>")
