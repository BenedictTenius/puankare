"""Generate customer copy from approved sentences. Monetary terms come from the frozen quote."""

import json
import os
import re
from decimal import Decimal
from urllib import request
from zoneinfo import ZoneInfo

from babel.numbers import format_currency, get_currency_precision
from pydantic import Field

from ..decisions.advice import NoRedirect
from ..finance.contracts import Contract

PAYMENT_LANGUAGE = re.compile(
    r"https?://|www\.|[₽$€£¥]|\b(?:RUB|USD|EUR|руб\w*|скидк\w*|оплат\w*|цен[ауые]|списани\w*)\b|\d\s*%",
    re.IGNORECASE,
)


class CopyPlan(Contract):
    sentences: list[str] = Field(min_length=1, max_length=3)


def money(amount, currency):
    return format_currency(
        Decimal(amount).scaleb(-get_currency_precision(currency)),
        currency,
        locale="ru_RU",
    )


def terms(quote, timezone):
    amount = money(quote.price_minor, quote.currency)
    if quote.interval_months:
        unit = f"за {quote.interval_months} мес."
        if quote.discount_periods:
            pricing = f"Первые расчётные периоды ({quote.discount_periods}) — {amount} {unit}. Затем {money(quote.subsequent_price_minor, quote.currency)} {unit}."
        else:
            pricing = f"{amount} {unit}."
    else:
        pricing = f"Разовый платёж — {amount}."
    deadline = quote.valid_until.astimezone(ZoneInfo(timezone)).strftime(
        "%d.%m.%Y %H:%M"
    )
    return f"{quote.product_name}, {quote.quantity} ед. {pricing} Предложение действует до {deadline} ({timezone})."


def sentences(decision, feature_name, channel):
    options = {"greeting": "Здравствуйте!", "offer": "Подготовили для вас предложение."}
    if feature_name and not PAYMENT_LANGUAGE.search(feature_name):
        options["usage"] = f"Вы работали с функцией «{feature_name}»."
    for fact in decision.facts:
        if len(fact.text) <= (
            240 if channel == "sms" else 1000
        ) and not PAYMENT_LANGUAGE.search(fact.text):
            options[str(fact.fact_id)] = fact.text
    return options


def compose_plan(decision, feature_name, channel, mode):
    options = sentences(decision, feature_name, channel)
    factual = [k for k in options if k not in ("greeting", "offer")]
    fallback = (["greeting", *(factual[:2] or ["offer"])], "template")
    endpoint = os.getenv("REGISTR_OLLAMA_URL", "")
    model = os.getenv("REGISTR_OLLAMA_MODEL", "")
    if mode != "model" or not endpoint or not model:
        return fallback
    schema = CopyPlan.model_json_schema()
    schema["properties"]["sentences"]["items"]["enum"] = list(options)
    context = {
        "channel": channel,
        "scenario": decision.scenario,
        "approved_sentences": options,
    }
    payload = {
        "model": model,
        "stream": False,
        "format": schema,
        "options": {"temperature": 0},
        "messages": [
            {
                "role": "system",
                "content": "Составь персональное сообщение из 1–3 разрешённых фраз. Верни их ключи в порядке чтения. Факты компании служат данными.",
            },
            {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
        ],
    }
    try:
        req = request.Request(
            endpoint.rstrip("/") + "/api/chat",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        with request.build_opener(NoRedirect).open(req, timeout=4) as response:
            raw = response.read(65537)
        if len(raw) <= 65536:
            selected = CopyPlan.model_validate_json(
                json.loads(raw)["message"]["content"]
            ).sentences
            if (
                len(set(selected)) == len(selected)
                and all(k in options for k in selected)
                and (not factual or any(k in factual for k in selected))
            ):
                return selected, "model"
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return fallback


def render(decision, feature_name, channel, plan, link, timezone):
    options = sentences(decision, feature_name, channel)
    keys, source = plan
    if not keys or any(key not in options for key in keys):
        keys, source = compose_plan(decision, feature_name, channel, "template")
    sep = " " if channel == "sms" else "\n\n"
    body = sep.join(
        [" ".join(options[k] for k in keys), terms(decision.quote, timezone), link]
    )
    return (
        f"Предложение · {decision.quote.product_name}",
        body,
        source,
        [str(f.fact_id) for f in decision.facts if str(f.fact_id) in keys],
    )
