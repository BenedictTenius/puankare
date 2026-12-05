import json
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from src.data.demo import demo_id
from src.services.integrations.ingest import process_one
from src.services.integrations.provider import claim, credential_path, finish
from src.services.integrations.yookassa import pull_page, verify_tools


def provider_reply(items, cursor=None):
    data = {"items": items}
    if cursor:
        data["next_cursor"] = cursor
    return {"structuredContent": data}


def test_provider_contract_uses_actual_fields_and_bounded_scan():
    # Minimal provider schemas with the same keys as the live discovery result.
    tools = []
    for name in ("get_payments", "get_refunds"):
        fields = ["amount", "id", "created_at", "status"] + (
            ["payment_id"] if name == "get_refunds" else []
        )
        tools.append(
            {
                "name": name,
                "inputSchema": {
                    "properties": {
                        key: {} for key in ["created_at_lte", "cursor", "limit"]
                    }
                },
                "outputSchema": {
                    "properties": {
                        "items": {"items": {"properties": {key: {} for key in fields}}},
                        "next_cursor": {},
                    }
                },
            }
        )
    verify_tools(tools)
    with pytest.raises(ValueError):
        verify_tools(tools[:1])
    at = datetime.now(UTC)
    pay = {
        "amount": {"currency": "RUB", "value": "1.09"},
        "id": "P",
        "status": "succeeded",
        "created_at": "2020-12-01T10:00:00Z",
    }
    refund = dict(pay, payment_id="P", id="R")
    client = Mock()
    client.request.side_effect = [
        provider_reply([pay], "second"),
        provider_reply([]),
        {"content": [{"type": "text", "text": json.dumps({"items": [refund]})}]},
    ]
    first = pull_page(client, 2, None, at, True)
    second = pull_page(client, 2, first.next_cursor, at + timedelta(days=1), True)
    final = pull_page(client, 2, second.next_cursor, at + timedelta(days=2), True)
    assert first.events[0].payload.amount_minor == 109
    assert first.events[0].payload.time_basis == "object_creation"
    assert first.events[0].payload.order_ref is None and not first.attests_full_history
    assert (
        final.final
        and final.attests_full_history
        and final.events[0].payload.payment_ref == "P"
    )
    args = [call.args[1] for call in client.request.call_args_list]
    assert [a["name"] for a in args] == ["get_payments", "get_payments", "get_refunds"]
    assert args[1]["arguments"]["cursor"] == "second"
    assert len({a["arguments"]["created_at_lte"] for a in args}) == 1
    assert args[0]["arguments"]["created_at_lte"].endswith("Z")
    client.request.side_effect = None
    client.request.return_value = provider_reply(
        [dict(pay, amount={"currency": "RUB", "value": "1.001"})]
    )
    with pytest.raises(ValueError):
        pull_page(client, 1, None, at, False)
    client.request.return_value = {"isError": True}
    with pytest.raises(ValueError):
        pull_page(client, 1, None, at, False)


def test_scan_retry_expired_lease_and_store_separation(
    db, api, owners, monkeypatch, tmp_path
):
    monkeypatch.setenv("REGISTR_SECRETS_DIR", str(tmp_path))
    path = "/api/v1/integrations/store"
    body = {
        "source": "store",
        "kind": "billing",
        "label": "Касса",
        "adapter": "yookassa_mcp",
    }
    for auth in (owners.demo, owners.other):
        assert (
            api.post("/api/v1/integrations", headers=auth, json=body).status_code == 200
        )
    scan = {"generation": 1}

    def start():
        return api.post(path + "/scans", headers=owners.demo, json=scan)

    assert start().status_code == 409
    test_credential = "synthetic-" + tmp_path.name
    assert api.post(
        path + "/mcp-credential", headers=owners.demo, json={"token": test_credential}
    ).json() == {"configured": True}
    disk = credential_path(owners.demo_id, "store")
    assert disk.stat().st_mode & 0o777 == 0o600
    assert test_credential not in api.get(path, headers=owners.demo).text
    assert not api.get(path, headers=owners.other).json()["credential_set"]
    assert start().json()["state"] == "queued"
    now = datetime.now(UTC)
    old = claim(db, now)
    assert old and claim(db, now + timedelta(seconds=30)) is None
    newer = claim(db, now + timedelta(minutes=4))
    assert newer.lease_id != old.lease_id
    finish(db, old, None, "stale worker")
    finish(db, newer, None, "Временный сбой поставщика.")
    assert api.get(path, headers=owners.demo).json()["scan"]["state"] == "failed"
    assert (
        api.post(path + "/scans/1/retry", headers=owners.demo).json()["state"]
        == "queued"
    )
    task = claim(db, now)
    c = Mock()
    c.request.return_value = provider_reply([])
    page = pull_page(c, task.generation, task.cursor, task.started_at, task.attest)
    finish(db, task, page, None)
    assert process_one(db).state == "applied"
    after = claim(db, now)
    assert after.cursor == page.next_cursor
    last = pull_page(c, after.generation, after.cursor, after.started_at, after.attest)
    finish(db, after, last, None)
    process_one(db)
    claim(db, now)
    assert start().json()["state"] == "complete"
    state = api.get(path, headers=owners.demo).json()
    assert state["generation"] == 2 and state["coverage_confirmed_at"] is None
    assert state["last_success_at"]
    assert (
        api.get(
            "/api/v1/accounts/" + str(demo_id("account:1041")) + "/billing",
            headers=owners.demo,
        ).json()["first_payment_status"]
        == "paid_before"
    )


def test_provider_transient_reads_retry_and_write_methods_never_execute(monkeypatch):
    from urllib.error import URLError

    from src.services.integrations import provider

    calls = []

    def transient(self, method, params, notification):
        calls.append(method)
        if len(calls) == 1:
            raise provider.client_module.MCPError("read transport") from URLError(
                TimeoutError()
            )
        return {"structuredContent": {"items": []}}

    monkeypatch.setattr(provider.client_module.Client, "request", transient)
    monkeypatch.setattr(provider.time, "sleep", lambda _delay: None)
    client = provider.ReadClient("fixture")
    assert (
        client.request("tools/call", {"name": "get_payments", "arguments": {}})[
            "structuredContent"
        ]["items"]
        == []
    )
    with pytest.raises(ValueError):
        client.request("tools/call", {"name": "create_payment", "arguments": {}})
    assert calls == ["tools/call", "tools/call"]
