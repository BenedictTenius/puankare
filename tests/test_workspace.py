from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from src.data.demo import demo_id, install
from src.services.accounts.models import Account, AccountReference, Contact
from src.services.events.models import SourceEvent

API = "/api/v1"


def add_event(
    db, tenant, *, external_id, ref, occurred_at, received_at=None, source="crm"
):
    event = SourceEvent(
        tenant_id=tenant,
        source=source,
        external_id=external_id,
        account_ref=ref,
        schema_version=1,
        category="crm",
        event_type="contact.updated",
        title="Контакт обновлён",
        description="Тестовое событие",
        payload={"field": "position"},
        occurred_at=occurred_at,
        received_at=received_at or occurred_at,
    )
    db.add(event)
    db.flush()
    return event


def test_authentication_and_trace_id(api):
    trace = str(uuid4())
    for headers in ({}, {"Authorization": "Bearer invalid"}):
        response = api.get(
            API + "/accounts", headers={**headers, "X-Request-ID": trace}
        )
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"
        assert (
            response.headers["X-Request-ID"]
            == trace
            == response.json()["error"]["request_id"]
        )


def test_a_key_owns_the_directory_detail_journal_and_counts(db, api, owners):
    # Identical CRM references and source event IDs deliberately occur in both tenants.
    other = Account(
        tenant_id=owners.other_id, name="Чужой аккаунт", segment="Другой сегмент"
    )
    db.add(other)
    db.flush()
    db.add(
        AccountReference(
            tenant_id=owners.other_id,
            account_id=other.id,
            source="crm",
            external_id="CRM-1041",
        )
    )
    add_event(
        db,
        owners.other_id,
        external_id="EV-0003",
        ref="CRM-1041",
        occurred_at=datetime.now(UTC),
    )
    forged = {**owners.other, "X-Tenant-ID": str(owners.demo_id)}
    workspace = api.get(API + "/workspace", headers=forged).json()
    assert workspace["tenant_id"] == str(owners.other_id)
    accounts = api.get(
        API + "/accounts",
        params={"q": "CRM-1041", "tenant_id": str(owners.demo_id)},
        headers=forged,
    ).json()
    assert [row["id"] for row in accounts["items"]] == [str(other.id)]
    demo_account = demo_id("account:1041")
    for suffix in ("", "/events"):
        assert (
            api.get(
                f"{API}/accounts/{demo_account}{suffix}", headers=forged
            ).status_code
            == 404
        )
    assert api.get(API + "/accounts/summary", headers=forged).json() == {
        "accounts": 1,
        "with_primary_contact": 0,
        "events": 1,
        "segments": ["Другой сегмент"],
    }
    feed = api.get(API + "/events", headers=forged).json()
    assert [row["account_id"] for row in feed["items"]] == [str(other.id)]
    assert api.get(API + "/events/activity", headers=forged).json()["total"] == 1
    assert api.get(f"{API}/accounts/{other.id}", headers=owners.demo).status_code == 404


def test_directory_search_paging_contact_and_empty_account(api, owners):
    first = api.get(
        API + "/accounts", params={"q": "атлас"}, headers=owners.demo
    ).json()
    assert first["total"] == 1
    assert first["items"][0]["primary_contact_name"] == "Вера Савина"
    assert api.get(API + "/accounts?q=%25", headers=owners.demo).json()["total"] == 0
    detail = api.get(
        f"{API}/accounts/{first['items'][0]['id']}", headers=owners.demo
    ).json()
    assert [c["is_primary"] for c in detail["contacts"]] == [True, False]
    assert {r["source"] for r in detail["references"]} == {
        "analytics",
        "crm",
        "ledger",
    }
    counts = api.get(API + "/accounts/summary", headers=owners.demo).json()
    left = api.get(API + "/accounts?page_size=7", headers=owners.demo).json()
    right = api.get(API + "/accounts?page_size=7&page=2", headers=owners.demo).json()
    ids = {x["id"] for x in left["items"] + right["items"]}
    assert len(ids) == left["total"] == right["total"] == counts["accounts"] == 12
    assigned = api.get(
        API + "/accounts?with_primary_contact=true", headers=owners.demo
    ).json()
    assert assigned["total"] == counts["with_primary_contact"]
    empty = api.get(
        API + "/accounts?q=штрих&segment=Студия&with_primary_contact=false",
        headers=owners.demo,
    ).json()
    assert empty["total"] == 1
    empty_id = empty["items"][0]["id"]
    assert api.get(f"{API}/accounts/{empty_id}/events", headers=owners.demo).json() == {
        "items": [],
        "next_cursor": None,
    }


def test_order_uses_business_time_and_keyset_paging_preserves_ties(db, api, owners):
    occurred = datetime.fromisoformat("2026-03-03T08:30:00+00:00")
    late = datetime.fromisoformat("2026-03-05T11:00:00+00:00")
    old = add_event(
        db,
        owners.other_id,
        external_id="LATE",
        ref="x",
        occurred_at=occurred,
        received_at=late,
    )
    newer = [
        add_event(db, owners.other_id, external_id=c, ref="x", occurred_at=late).id
        for c in ("tie-a", "tie-b")
    ]
    ids, cursor = [], None
    for _ in range(3):
        params = {"limit": 1}
        if cursor:
            params["cursor"] = cursor
        page = api.get(API + "/events", params=params, headers=owners.other).json()
        row = page["items"][0]
        ids.append(UUID(row["id"]))
        cursor = page["next_cursor"]
    assert ids == sorted(newer, reverse=True) + [old.id]
    assert cursor is None
    assert datetime.fromisoformat(row["received_at"]) > datetime.fromisoformat(
        row["occurred_at"]
    )
    for params in ({"limit": 101}, {"cursor": "invalid"}, {"limit": 0}):
        assert (
            api.get(API + "/events", params=params, headers=owners.other).status_code
            == 422
        )


def test_linking_a_source_fact_preserves_the_original_fact(db, api, owners):
    account = Account(tenant_id=owners.other_id, name="Новый аккаунт")
    db.add(account)
    event = add_event(
        db,
        owners.other_id,
        external_id="r-300",
        ref="customer-300",
        occurred_at=datetime.now(UTC),
    )
    timeline_path = f"{API}/accounts/{account.id}/events"
    before = api.get(API + "/events", headers=owners.other).json()["items"][0]
    assert before["account_id"] is None
    assert not api.get(timeline_path, headers=owners.other).json()["items"]
    db.add(
        AccountReference(
            tenant_id=owners.other_id,
            account_id=account.id,
            source="crm",
            external_id="customer-300",
        )
    )
    db.flush()
    after = api.get(timeline_path, headers=owners.other).json()["items"][0]
    assert after["account_id"] == str(account.id)
    assert before["account_ref"] == after["account_ref"] == "customer-300"
    assert before["id"] == after["id"] == str(event.id)
    assert (
        before["occurred_at"] == after["occurred_at"]
        and before["received_at"] == after["received_at"]
    )


def test_activity_drilldown_obeys_tenant_midnight(db, api, owners):
    # 21:00 UTC is midnight in this demo tenant's timezone.
    add_event(
        db,
        owners.demo_id,
        external_id="midnight",
        ref="CRM-1041",
        occurred_at=datetime.fromisoformat("2026-12-05T21:00:00Z"),
    )
    activity = api.get(API + "/events/activity", headers=owners.demo).json()
    assert len(activity["days"]) == 7
    assert activity["days"][-1] == {"day": "2026-12-06", "count": 1}
    for day in activity["days"]:
        rows = api.get(
            API + "/events",
            params={"day": day["day"], "limit": 100},
            headers=owners.demo,
        ).json()
        assert len(rows["items"]) == day["count"]
    assert activity["total"] == sum(d["count"] for d in activity["days"])


@pytest.mark.parametrize("child", ["contact", "reference"])
def test_foreign_keys_forbid_cross_tenant_links(db, owners, child):
    values = {
        "tenant_id": owners.other_id,
        "account_id": demo_id("account:1041"),
        "source": "crm",
        "external_id": "bad",
    }
    row = (
        Contact(**values, name="X", is_primary=False)
        if child == "contact"
        else AccountReference(**values)
    )
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(row)
        db.flush()


def test_single_primary_and_unique_source_fact(db, owners):
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            Contact(
                tenant_id=owners.demo_id,
                account_id=demo_id("account:1041"),
                source="crm",
                external_id="new-contact",
                name="Дубль",
                is_primary=True,
            )
        )
        db.flush()
    with pytest.raises(IntegrityError), db.begin_nested():
        add_event(
            db,
            owners.demo_id,
            source="analytics",
            external_id="EV-0001",
            ref="WS-1041",
            occurred_at=datetime.now(UTC),
        )


def test_reinitializing_an_existing_workspace_keeps_rows(db, owners):
    row = db.get(Account, demo_id("account:1041"))
    row.name = "Имя после редактирования"
    db.flush()
    initial_count = db.scalar(select(func.count()).select_from(SourceEvent))
    token = owners.demo["Authorization"].removeprefix("Bearer ")
    install(db, token)
    db.expire_all()
    assert row.name == "Имя после редактирования"
    assert db.scalar(select(func.count()).select_from(SourceEvent)) == initial_count
