import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, select

from src.data.demo import demo_id
from src.services.accounts.models import Account
from src.services.events.models import SourceEvent
from src.services.integrations.ingest import process_one

BASE = "/api/v1/integrations"
WHEN = "2026-01-08T11:00:00Z"


def fact(key, typ, payload, ref=None, when=WHEN):
    return {
        "external_id": key,
        "event_type": typ,
        "schema_version": 1,
        "occurred_at": when,
        "account_ref": ref,
        "payload": payload,
    }


def payment(key="e1", payment_ref="p1", status="succeeded", order=None, ref=None):
    return fact(
        key,
        "billing.payment",
        {
            "payment_ref": payment_ref,
            "status": status,
            "order_ref": order,
            "amount_minor": 4500,
            "currency": "RUB",
        },
        ref,
    )


def update(key, *events, **kw):
    return dict(batch_id=key, mode="update", events=list(events), **kw)


def history(key, *events, cursor=None, next_cursor=None, certify=False):
    return {
        "batch_id": key,
        "mode": "history",
        "generation": 1,
        "cursor": cursor,
        "next_cursor": next_cursor,
        "final": next_cursor is None,
        "attests_full_history": certify,
        "events": list(events),
    }


def send(api, headers, source, body, code=202):
    reply = api.post(f"{BASE}/{source}/batches", headers=headers, json=body)
    assert reply.status_code == code, reply.text
    return reply.json()


def work(db, state="applied", at=None):
    job = process_one(db, at)
    assert job and job.state == state, job.error if job else "empty"
    return job


def add_account(db, tenant):
    account = Account(tenant_id=tenant, name="Отдельный покупатель")
    db.add(account)
    db.flush()
    return account.id


def profile(api, headers, account, **kwargs):
    reply = api.get(
        f"/api/v1/accounts/{account}/billing", headers=headers, params=kwargs
    )
    assert reply.status_code == 200, reply.text
    return reply.json()


def test_checkpoint_survives_interrupted_worker_and_replayed_pages(db, api, owners):
    account = add_account(db, owners.demo_id)
    src = BASE + "/ledger"

    def source():
        return api.get(src, headers=owners.demo).json()

    assert profile(api, owners.demo, account)["first_payment_status"] == "unknown"
    first = history("page-one", payment(status="pending"), next_cursor="page-2")
    job = send(api, owners.demo, "ledger", first)
    assert job["state"] == "queued"
    transaction = db.begin_nested()
    assert work(db).added == 1
    transaction.rollback()  # worker stopped before COMMIT
    assert source()["cursor"] is None
    assert send(api, owners.demo, "ledger", first)["id"] == job["id"]
    assert work(db).added == 1
    assert source()["cursor"] == "page-2"
    assert send(api, owners.demo, "ledger", first)["state"] == "applied"
    assert profile(api, owners.demo, account)["first_payment_status"] == "unknown"
    send(api, owners.demo, "ledger", history("stale", cursor="wrong"), 409)
    end = history("page-two", payment(status="pending"), cursor="page-2", certify=True)
    send(api, owners.demo, "ledger", end)
    final = work(db)
    assert final.added == 0 and final.duplicates == 1
    assert source()["generation"] == 2 and source()["coverage_confirmed_at"]
    assert send(api, owners.demo, "ledger", end)["id"] == str(final.id)
    assert (
        profile(api, owners.demo, account)["first_payment_status"] == "no_prior_payment"
    )


def test_conflicting_fact_rolls_back_whole_page_and_replacement_repairs_history(
    db, api, owners
):
    send(api, owners.demo, "ledger", update("original", payment()))
    work(db)
    conflict = history(
        "bad",
        payment(key="should-rollback", payment_ref="p-extra"),
        payment(status="canceled"),
        next_cursor="two",
    )
    send(api, owners.demo, "ledger", conflict)
    bad = work(db, "failed")
    assert "e1" in bad.error
    count = db.scalar(
        select(func.count())
        .select_from(SourceEvent)
        .where(
            SourceEvent.tenant_id == owners.demo_id,
            SourceEvent.external_id == "should-rollback",
        )
    )
    assert count == 0
    send(api, owners.demo, "ledger", dict(conflict, events=[]), 409)
    retry = api.post(f"{BASE}/ledger/batches/{bad.id}/retry", headers=owners.demo)
    assert retry.json()["state"] == "queued"
    work(db, "failed")
    send(api, owners.demo, "ledger", history("skip-error", next_cursor="two"), 409)
    corrected = dict(
        history("correct", payment(), next_cursor="two"), replaces_batch_id="bad"
    )
    send(api, owners.demo, "ledger", corrected)
    work(db)
    assert (
        api.get(
            BASE + "/ledger/batches/by-key",
            headers=owners.demo,
            params={"batch_id": "bad"},
        ).json()["state"]
        == "superseded"
    )
    assert api.get(BASE + "/ledger", headers=owners.demo).json()["cursor"] == "two"


def test_late_money_mapping_attempts_refunds_and_bitemporal_history(db, api, owners):
    acct = add_account(db, owners.demo_id)
    before = datetime.now(UTC)
    send(api, owners.demo, "ledger", history("complete", certify=True))
    work(db)
    rf = fact(
        "refund-1",
        "billing.refund",
        {
            "refund_ref": "r1",
            "payment_ref": "paid",
            "status": "succeeded",
            "amount_minor": 1000,
            "currency": "RUB",
        },
    )
    send(
        api,
        owners.demo,
        "ledger",
        update(
            "attempts",
            rf,
            payment("paid-ok", "paid"),
            payment("retry", "other", "canceled"),
        ),
    )
    work(db)
    assert profile(api, owners.demo, acct)["first_payment_status"] == "unknown"
    path = BASE + "/ledger/payment-links"
    for ref in ("other", "paid"):
        linked = api.post(
            path,
            headers=owners.demo,
            json={"payment_ref": ref, "order_ref": "order-A", "account_id": str(acct)},
        )
        assert linked.status_code == 200, linked.text
    current = profile(api, owners.demo, acct)
    assert (
        current["first_payment_status"],
        current["ever_paid_orders"],
        current["retained_orders"],
    ) == ("paid_before", 1, 1)
    assert current["orders"][0]["amounts"][0]["net_minor"] == "3500"
    assert (
        profile(api, owners.demo, acct, known_at=before.isoformat())["ever_paid_orders"]
        == 0
    )
    assert (
        profile(api, owners.demo, acct, as_of="2025-01-01T00:00:00Z")[
            "ever_paid_orders"
        ]
        == 0
    )
    assert (
        len(
            api.get(f"/api/v1/accounts/{acct}/events", headers=owners.demo).json()[
                "items"
            ]
        )
        == 3
    )
    assert (
        api.post(
            path,
            headers=owners.demo,
            json={
                "payment_ref": "paid",
                "order_ref": "changed",
                "account_id": str(acct),
            },
        ).status_code
        == 409
    )
    finalrf = fact(
        "refund-2",
        "billing.refund",
        {
            "refund_ref": "r2",
            "payment_ref": "paid",
            "amount_minor": 3500,
            "currency": "RUB",
            "status": "succeeded",
        },
    )
    send(api, owners.demo, "ledger", update("full", finalrf))
    work(db)
    current = profile(api, owners.demo, acct)
    assert (
        current["first_payment_status"] == "paid_before"
        and current["retained_orders"] == 0
    )
    assert current["orders"][0]["amounts"][0]["net_minor"] == "0"


def test_order_cancellation_and_two_settled_attempts_are_one_order(db, api, owners):
    acct = demo_id("account:1041")
    rows = [
        payment("s1", "first", "succeeded", "O", "ORG-1041"),
        payment("s2", "second", "succeeded", "O", "ORG-1041"),
        fact(
            "cancel",
            "billing.order",
            {"order_ref": "O", "status": "canceled"},
            "ORG-1041",
            when="2026-01-10T00:00:00Z",
        ),
        fact(
            "open",
            "billing.order",
            {"order_ref": "O", "status": "open"},
            "ORG-1041",
            when="2026-01-01T00:00:00Z",
        ),
    ]
    send(api, owners.demo, "ledger", update("order-events", *rows))
    work(db)
    data = profile(api, owners.demo, acct)
    order = next(o for o in data["orders"] if o["order_ref"] == "O")
    assert (
        order["ever_paid"]
        and not order["retained_purchase"]
        and order["order_status"] == "canceled"
    )
    assert order["amounts"][0]["paid_minor"] == "9000"
    assert len([o for o in data["orders"] if o["order_ref"] == "O"]) == 1


def test_crm_usage_late_links_and_source_credentials(db, api, owners):
    integ_key = secrets.token_urlsafe(32)
    config = {
        "source": "external",
        "kind": "combined",
        "label": "Импорт",
        "integration_key": integ_key,
    }
    for auth in (owners.demo, owners.other):
        body = config if auth == owners.demo else dict(config, integration_key=None)
        assert api.post(BASE, headers=auth, json=body).status_code == 200
    key = {"X-Integration-Key": integ_key}
    a = fact("a", "crm.account", {"name": "Новая компания"}, "X")
    c = fact(
        "c",
        "crm.contact",
        {"contact_ref": "K", "name": "Ответственная", "is_primary": True},
        "X",
    )
    usage = fact(
        "u",
        "usage.recorded",
        {"feature": "feature-A", "result": "completed", "duration_ms": 900},
        "analytics-X",
    )
    send(api, key, "external", update("contacts-first", c, usage))
    work(db)
    send(api, key, "external", update("account-later", a))
    work(db)
    old = fact(
        "old",
        "crm.account",
        {"name": "Старое название"},
        "X",
        when="2025-01-01T00:00:00Z",
    )
    send(api, key, "external", update("old", old))
    work(db)
    result = api.get(
        "/api/v1/accounts", params={"q": "Новая компания"}, headers=owners.demo
    ).json()
    account = result["items"][0]["id"]
    assert (
        result["total"] == 1
        and result["items"][0]["primary_contact_name"] == "Ответственная"
    )
    ref = {"external_id": "analytics-X", "account_id": account}
    assert (
        api.post(
            BASE + "/external/account-links", headers=owners.other, json=ref
        ).status_code
        == 404
    )
    assert (
        api.post(
            BASE + "/external/account-links", headers=owners.demo, json=ref
        ).status_code
        == 200
    )
    assert (
        api.post(
            BASE + "/external/account-links", headers=owners.demo, json=ref
        ).status_code
        == 200
    )
    assert (
        len(
            api.get(f"/api/v1/accounts/{account}/events", headers=owners.demo).json()[
                "items"
            ]
        )
        == 4
    )
    assert api.get("/api/v1/accounts", headers=key).status_code == 401
    assert api.get(BASE + "/crm", headers=key).status_code == 404
    send(api, owners.other, "external", update("account-later", a))
    work(db)
    assert (
        api.get(f"/api/v1/accounts/{account}/billing", headers=owners.other).status_code
        == 404
    )


def test_legacy_and_full_coverage_freshness_and_validation(db, api, owners):
    old = profile(api, owners.demo, demo_id("account:1050"))
    assert old["orders"][0]["amounts"][0]["net_minor"] == "200000"
    acct = add_account(db, owners.demo_id)
    send(api, owners.demo, "ledger", history("uncertified"))
    work(db)
    assert profile(api, owners.demo, acct)["first_payment_status"] == "unknown"
    send(
        api,
        owners.demo,
        "ledger",
        dict(history("certified", certify=True), generation=2),
    )
    work(db)
    assert profile(api, owners.demo, acct)["first_payment_status"] == "no_prior_payment"
    tomorrow = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    assert (
        profile(api, owners.demo, acct, known_at=tomorrow)["first_payment_status"]
        == "unknown"
    )
    send(
        api,
        owners.demo,
        "ledger",
        update("bad", payment() | {"schema_version": 2}),
        422,
    )
    send(
        api,
        owners.demo,
        "ledger",
        update("bad", payment() | {"occurred_at": "2020-01-01T01:00:00"}),
        422,
    )
    send(
        api,
        owners.demo,
        "ledger",
        update("bad", payment() | {"received_at": WHEN}),
        422,
    )


def test_subscription_and_out_of_order_crm_phone(db, api, owners):
    account = demo_id("account:1041")
    body = {
        "subscription_ref": "sub",
        "product_ref": "basic",
        "status": "active",
        "quantity": 2,
        "recurring_amount_minor": 5600,
        "currency": "RUB",
        "interval_count": 1,
        "interval_unit": "month",
    }
    new = fact(
        "new-sub",
        "billing.subscription",
        dict(body, status="paused"),
        "ORG-1041",
        when="2026-02-02T00:00:00Z",
    )
    old = fact("old-sub", "billing.subscription", body, "ORG-1041")
    send(api, owners.demo, "ledger", update("sub", new, old))
    work(db)
    state = profile(api, owners.demo, account)["subscriptions"][0]
    assert state["status"] == "paused" and state["recurring_amount_minor"] == "5600"
    contact = fact(
        "with-phone",
        "crm.contact",
        {
            "contact_ref": "P-1041",
            "name": "Рабочий контакт",
            "phone": "+70000000000",
            "is_primary": True,
        },
        "CRM-1041",
    )
    send(api, owners.demo, "crm", update("phone", contact))
    work(db)
    assert (
        api.get(f"/api/v1/accounts/{account}", headers=owners.demo).json()["contacts"][
            0
        ]["phone"]
        == "+70000000000"
    )


def test_repeated_history_cursor_and_raw_event_identity(db, api, owners):
    send(api, owners.demo, "ledger", history("1", next_cursor="A"))
    work(db)
    send(api, owners.demo, "ledger", history("2", cursor="A", next_cursor="B"))
    work(db)
    send(
        api, owners.demo, "ledger", history("3", payment(), cursor="B", next_cursor="A")
    )
    bad = work(db, "failed")
    assert (
        "курсор" in bad.error
        and api.get(BASE + "/ledger", headers=owners.demo).json()["cursor"] == "B"
    )
    assert not db.scalar(
        select(SourceEvent.id).where(
            SourceEvent.tenant_id == owners.demo_id, SourceEvent.external_id == "e1"
        )
    )
    send(
        api,
        owners.demo,
        "ledger",
        update("bad", payment() | {"external_id": "a" + chr(0) + "b"}),
        422,
    )


def test_parallel_workers_on_real_connections_commit_one_page():
    from concurrent.futures import ThreadPoolExecutor

    from sqlalchemy import delete
    from sqlalchemy.orm import Session

    from src.services.database import engine
    from src.services.identity import Tenant
    from src.services.integrations.contracts import BatchInput
    from src.services.integrations.ingest import enqueue
    from src.services.integrations.models import ImportBatch, Integration

    tenant = uuid4()
    with Session(engine()) as db, db.begin():
        db.add(Tenant(id=tenant, name="Тест блокировки", timezone="UTC"))
        db.flush()
        src = Integration(tenant_id=tenant, source="usage", label="test", kind="usage")
        db.add(src)
        db.flush()
        enqueue(
            db,
            src,
            BatchInput.model_validate(
                update(
                    "job",
                    fact(
                        "x",
                        "usage.recorded",
                        {"feature": "A", "result": "completed"},
                        "acct",
                    ),
                )
            ),
        )

    def second_worker():
        with Session(engine()) as db, db.begin():
            return process_one(db) is None

    try:
        with Session(engine()) as db, db.begin():
            assert process_one(db).added == 1
            with ThreadPoolExecutor(max_workers=1) as pool:
                assert pool.submit(second_worker).result(timeout=3)
        with Session(engine()) as db:
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(SourceEvent)
                    .where(SourceEvent.tenant_id == tenant)
                )
                == 1
            )
            assert (
                db.scalar(
                    select(ImportBatch.state).where(ImportBatch.tenant_id == tenant)
                )
                == "applied"
            )
    finally:
        with Session(engine()) as db, db.begin():
            for model in (SourceEvent, ImportBatch, Integration):
                db.execute(delete(model).where(model.tenant_id == tenant))
            db.execute(delete(Tenant).where(Tenant.id == tenant))


def test_visibility_between_receipt_and_apply_and_origin_of_replayed_fact(
    db, api, owners
):
    account = demo_id("account:1041")
    known_order = "known-after-queue"
    new = payment("bank-reference", "P-queued", order=known_order, ref="ORG-1041")
    first = send(api, owners.demo, "ledger", update("incoming", new))
    cutoff = datetime.now(UTC)
    work(db)
    send(api, owners.demo, "ledger", update("replayed", new))
    work(db)
    old = profile(api, owners.demo, account, known_at=cutoff.isoformat())
    assert known_order not in [row["order_ref"] for row in old["orders"]]
    current = profile(api, owners.demo, account)
    assert known_order in [row["order_ref"] for row in current["orders"]]
    event = next(
        e
        for e in api.get(
            f"/api/v1/accounts/{account}/events", headers=owners.demo
        ).json()["items"]
        if e["external_id"] == "bank-reference"
    )
    assert event["import_batch_id"] == first["id"]
    assert (
        api.get(
            BASE + "/ledger/batches/" + first["id"], headers=owners.other
        ).status_code
        == 404
    )


def test_known_customer_payment_without_order_and_replacement_chain(db, api, owners):
    account = demo_id("account:1041")
    send(
        api,
        owners.demo,
        "ledger",
        update("unbound", payment("unbound-money", ref="ORG-1041")),
    )
    work(db)
    snapshot = profile(api, owners.demo, account)
    assert snapshot["first_payment_status"] == "paid_before"
    assert any("без связи с заказом" in reason for reason in snapshot["history_issues"])
    conflict = history(
        "v1", payment("unbound-money", status="canceled", ref="ORG-1041")
    )
    send(api, owners.demo, "ledger", conflict)
    work(db, "failed")
    send(
        api,
        owners.demo,
        "ledger",
        dict(conflict, batch_id="v2", replaces_batch_id="v1"),
    )
    work(db, "failed")
    send(api, owners.demo, "ledger", dict(history("v3"), replaces_batch_id="v2"))
    work(db)
    source = api.get(BASE + "/ledger", headers=owners.demo).json()
    assert source["failed"] == 0 and source["generation"] == 2


def test_untyped_legacy_billing_keeps_unknown_amount_and_history(db, api, owners):
    from src.services.accounts.models import AccountReference

    account = add_account(db, owners.demo_id)
    now = datetime.now(UTC)
    db.add(
        AccountReference(
            tenant_id=owners.demo_id,
            source="ledger",
            external_id="old-ref",
            account_id=account,
            linked_at=now,
        )
    )

    def legacy(key, kind, payload):
        db.add(
            SourceEvent(
                tenant_id=owners.demo_id,
                source="ledger",
                external_id=key,
                account_ref="old-ref",
                occurred_at=now,
                received_at=now,
                available_at=now,
                event_type=kind,
                schema_version=1,
                category="billing",
                title=kind,
                description="",
                payload=payload,
            )
        )
        db.flush()

    send(api, owners.demo, "ledger", history("done", certify=True))
    work(db)
    legacy("legacy-1", "invoice.custom", {})
    assert profile(api, owners.demo, account)["first_payment_status"] == "unknown"
    legacy("legacy-2", "order.paid", {"order_ref": "receipt-without-amount"})
    result = profile(api, owners.demo, account)
    assert (
        result["first_payment_status"] == "paid_before"
        and result["ever_paid_orders"] == 1
    )
    assert (
        result["orders"][0]["retained_purchase"] is None
        and result["orders"][0]["amounts"] == []
    )
