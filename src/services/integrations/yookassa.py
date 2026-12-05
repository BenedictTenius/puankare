"""Read-only YooKassa MCP adapter. A generation enumerates payments and then refunds."""

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, BaseModel

from .contracts import BatchInput, Payment, PaymentData, Refund, RefundData

TOOLS = {"payments": "get_payments", "refunds": "get_refunds"}


class Position(BaseModel):
    resource: Literal["payments", "refunds"]
    before: AwareDatetime
    provider_cursor: str | None = None


def verify_tools(items):
    discovered = {t["name"]: t for t in items}
    for resource, name in TOOLS.items():
        tool = discovered.get(name) or {}
        args = tool.get("inputSchema", {}).get("properties", {})
        output = tool.get("outputSchema", {}).get("properties", {})
        fields = output.get("items", {}).get("items", {}).get("properties", {})
        required = {"id", "amount", "status", "created_at"}
        if resource == "refunds":
            required.add("payment_id")
        if (
            not {"limit", "cursor", "created_at_lte"} <= args.keys()
            or not required <= fields.keys()
            or "next_cursor" not in output
        ):
            raise ValueError(
                f"Изменилась схема {name}. Требуется сверить контракт источника."
            )


def result_page(reply):
    if reply.get("isError"):
        raise ValueError("MCP вернул ошибку чтения страницы.")
    result = reply.get("structuredContent")
    if result is None:
        text = next(
            (i["text"] for i in reply.get("content", []) if i.get("type") == "text"),
            None,
        )
        result = json.loads(text) if text else None
    if not isinstance(result, dict) or not isinstance(result.get("items"), list):
        raise TypeError("MCP вернул страницу без списка операций.")
    cursor = result.get("next_cursor")
    if cursor is not None and (not isinstance(cursor, str) or not cursor):
        raise ValueError("Недопустимый курсор MCP.")
    return result["items"], cursor


def observation(resource, item):
    amount = item["amount"]
    # This adapter supports the verified RUB contract (two minor digits).
    if amount["currency"] != "RUB":
        raise ValueError("Для этой валюты требуется задать число минимальных единиц.")
    minor = Decimal(str(amount["value"])) * 100
    if (
        not minor.is_finite()
        or minor != minor.to_integral_value()
        or not 0 < minor < 2**63
    ):
        raise ValueError("Недопустимая сумма MCP.")
    money = {
        "amount_minor": int(minor),
        "currency": amount["currency"],
        "status": item["status"],
        "time_basis": "object_creation",
    }
    key = item["id"]
    common = {
        "external_id": f"{resource}:{key}:{item['status']}",
        "schema_version": 1,
        "occurred_at": item["created_at"],
    }
    if resource == "payments":
        return Payment(
            **common,
            event_type="billing.payment",
            payload=PaymentData(payment_ref=key, **money),
        )
    return Refund(
        **common,
        event_type="billing.refund",
        payload=RefundData(refund_ref=key, payment_ref=item["payment_id"], **money),
    )


def delivery_key(generation, checkpoint):
    digest = hashlib.sha256((checkpoint or "").encode()).hexdigest()[:32]
    return f"mcp-{generation}-{digest}"


def pull_page(
    client, generation: int, checkpoint: str | None, now: datetime, attest: bool
):
    pos = (
        Position.model_validate_json(checkpoint)
        if checkpoint
        else Position(resource="payments", before=now)
    )
    before = (
        pos.before.astimezone(UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )
    args = {"created_at_lte": before, "limit": 100}
    if pos.provider_cursor:
        args["cursor"] = pos.provider_cursor
    result = client.request(
        "tools/call", {"name": TOOLS[pos.resource], "arguments": args}
    )
    items, cursor = result_page(result)
    if cursor is not None:
        next_pos = Position(
            resource=pos.resource, before=pos.before, provider_cursor=cursor
        )
    elif pos.resource == "payments":
        next_pos = Position(resource="refunds", before=pos.before)
    else:
        next_pos = None
    return BatchInput(
        batch_id=delivery_key(generation, checkpoint),
        mode="history",
        generation=generation,
        cursor=checkpoint,
        next_cursor=next_pos.model_dump_json() if next_pos else None,
        final=next_pos is None,
        attests_full_history=attest and next_pos is None,
        events=[observation(pos.resource, item) for item in items],
    )
