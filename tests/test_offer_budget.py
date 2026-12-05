"""Funded quotes settle only through an owned, linked, successful billing event."""

from datetime import UTC, datetime
from uuid import uuid4, uuid5

from src.data.demo_finance import (
    DEMO_FINANCE_TENANT as TENANT,
)
from src.services.accounts.models import AccountReference
from src.services.decisions.jobs import process_decision
from src.services.decisions.lifecycle import process_settlement
from src.services.integrations.ingest import process_one

BASE = "/api/v1"


def calculation(db, finance, key, *, funded=True):
    _, cut = finance
    account = db.get(AccountReference, (TENANT, "contacts", key))
    return {
        "account_id": str(account.account_id),
        "as_of": cut.isoformat(),
        "known_at": cut.isoformat(),
        "budget_id": str(uuid5(TENANT, "budget")) if funded else None,
    }


def post(api, auth, path, body=None, expected=200):
    response = api.post(BASE + path, headers=auth, json=body or {})
    assert response.status_code == expected, response.text
    return response.json()


def saved(db, api, finance, key):
    auth, _ = finance
    body = calculation(db, finance, key)
    preview = post(api, auth, "/decisions/preview", body)
    body["request_id"] = str(uuid4())
    post(api, auth, "/decisions", body, 202)
    process_decision(db)
    run = api.get(BASE + "/decisions/" + body["request_id"], headers=auth).json()
    assert run["result"] == preview
    assert post(api, auth, "/decisions", body, 202) == run
    return run


def budget(api, auth):
    return api.get(BASE + "/finance/budgets", headers=auth).json()["items"][0]


def event(kind, account, payload, at=None):
    return {
        "external_id": uuid4().hex,
        "event_type": kind,
        "schema_version": 1,
        "account_ref": account,
        "occurred_at": (at or datetime.now(UTC)).isoformat(),
        "payload": payload,
    }


def ingest(api, db, auth, source, events):
    post(
        api,
        auth,
        f"/integrations/{source}/batches",
        {"batch_id": uuid4().hex, "mode": "update", "events": events},
        202,
    )
    job = process_one(db)
    assert job.state == "applied", job.error


def test_reserve_periods_before_manager_and_reject_without_spending(db, api, finance):
    auth, _ = finance
    body = calculation(db, finance, "sphere")
    preview = post(api, auth, "/decisions/preview", body)
    assert budget(api, auth)["reserved_minor"] == "0"
    quote = preview["quote"]
    assert (quote["budget_cost_minor"], quote["requires_approval"]) == ("48000", True)
    assert quote["expansion"] == {
        "baseline_mrr_minor": "100000",
        "displaced_mrr_minor": "100000",
        "initial_contract_mrr_minor": "144000",
        "ongoing_contract_mrr_minor": "160000",
        "initial_increment_mrr_minor": "44000",
        "ongoing_increment_mrr_minor": "60000",
        "ongoing_run_rate_arr_minor": "720000",
        "first_year_increment_minor": "672000",
    }
    run = saved(db, api, finance, "sphere")
    assert (
        run["offer_state"] == "awaiting_approval"
        and run["reservation_state"] == "reserved"
    )
    assert budget(api, auth)["reserved_minor"] == "48000"
    path = "/decisions/" + run["id"] + "/actions/"
    assert post(api, auth, path + "reject")["offer_state"] == "rejected"
    assert post(api, auth, path + "reject")["reservation_state"] == "released"
    assert budget(api, auth)["available_minor"] == "100000"
    regular = saved(db, api, finance, "lighthouse")
    assert regular["offer_state"] == "ready" and regular["reservation_minor"] is None
    assert budget(api, auth)["reserved_minor"] == "0"


def test_reactivation_needs_both_payment_and_active_contract(db, api, finance):
    auth, _cut = finance
    run = saved(db, api, finance, "archive")
    d = run["result"]
    assert d["scenario"] == "subscription_resumption" and d["prior_contract"] == [
        "contracts",
        "archive-desk",
    ]
    assert len(d["orders"]) == 2 and d["quote"]["expansion"] is None
    path = "/decisions/" + run["id"] + "/actions/"
    assert post(api, auth, path + "approve")["reservation_state"] == "reserved"
    assert post(api, auth, path + "approve")["offer_state"] == "ready"
    order = {
        "order_ref": "new-period",
        "product_ref": "desk",
        "status": "fulfilled",
        "subscription_ref": "archive-desk",
        "offer_id": run["id"],
    }
    p = {
        "payment_ref": "new-pay",
        "order_ref": "new-period",
        "status": "succeeded",
        "currency": "RUB",
        "amount_minor": 85000,
    }
    # Payment arrives first. Its order may still have no commercial offer reference.
    ingest(api, db, auth, "contracts", [event("billing.payment", "archive", p)])
    assert post(api, auth, path + "reconcile")["offer_state"] == "ready"
    ingest(api, db, auth, "contracts", [event("billing.order", "archive", order)])
    assert process_settlement(db, datetime.now(UTC)).offer_state == "paid"
    assert budget(api, auth)["spent_minor"] == "30000"
    assert post(api, auth, path + "reconcile")["reservation_state"] == "spent"

    def metric(scenario):
        return next(
            v
            for v in api.get(BASE + "/decisions/metrics", headers=auth).json()
            if v["scenario"] == scenario
        )

    assert metric("second_purchase")["offers"] == 0 and metric("expansion")["paid"] == 0
    assert metric("subscription_resumption")["confirmed_resumptions"] == 0
    active = {
        "subscription_ref": "archive-desk",
        "product_ref": "desk",
        "status": "active",
        "quantity": 1,
        "recurring_amount_minor": 85000,
        "currency": "RUB",
        "interval_unit": "month",
        "interval_count": 1,
    }
    ingest(
        api, db, auth, "contracts", [event("billing.subscription", "archive", active)]
    )
    assert process_settlement(db, datetime.now(UTC)).resumed_at is not None
    assert metric("subscription_resumption") == {
        "scenario": "subscription_resumption",
        "offers": 1,
        "paid": 1,
        "confirmed_resumptions": 1,
    }
    ingest(
        api,
        db,
        auth,
        "contracts",
        [
            event(
                "billing.refund",
                "archive",
                {
                    "payment_ref": "new-pay",
                    "refund_ref": "ref",
                    "status": "succeeded",
                    "currency": "RUB",
                    "amount_minor": 85000,
                },
            )
        ],
    )
    assert post(api, auth, path + "reconcile")["reservation_state"] == "spent"
    assert budget(api, auth)["spent_minor"] == "30000"


def test_expiry_nonmatching_owner_and_late_receipt(db, api, finance):
    auth, _cut = finance
    run = saved(db, api, finance, "form")
    path = "/decisions/" + run["id"] + "/actions/"
    post(api, auth, path + "approve")

    def record(org, ref):
        return [
            event(
                "billing.order",
                org,
                {
                    "offer_id": run["id"],
                    "order_ref": ref,
                    "status": "fulfilled",
                    "product_ref": "table",
                },
            ),
            event(
                "billing.payment",
                org,
                {
                    "order_ref": ref,
                    "payment_ref": ref,
                    "status": "succeeded",
                    "currency": "RUB",
                    "amount_minor": 45000,
                },
            ),
        ]

    ingest(api, db, auth, "contracts", record("grid", "other-customer"))
    assert post(api, auth, path + "reconcile")["offer_state"] == "ready"
    deadline = datetime.fromisoformat(run["result"]["quote"]["valid_until"])
    assert process_settlement(db, deadline).offer_state == "expired"
    ingest(api, db, auth, "contracts", record("form", "delayed"))
    late = post(api, auth, path + "reconcile")
    assert late["settlement_issue"] and late["reservation_state"] == "released"
    assert budget(api, auth)["spent_minor"] == "0"
    wrong = {"Authorization": "Bearer " + uuid4().hex}
    assert api.get(BASE + "/decisions/" + run["id"], headers=wrong).status_code == 401


def test_withdrawn_evidence_blocks_funded_approval_keeps_original_snapshot(
    db, api, finance
):
    auth, _ = finance
    run = saved(db, api, finance, "sphere")
    fact = run["result"]["facts"][0]
    path = "/decisions/" + run["id"] + "/actions/"
    post(api, auth, "/knowledge/facts/" + fact["fact_id"] + "/withdraw")
    revoked = post(api, auth, path + "approve")
    assert revoked["offer_state"] == "needs_review"
    assert revoked["result"]["facts"] == run["result"]["facts"]
    assert revoked["reservation_state"] == "reserved"
    assert post(api, auth, path + "cancel")["reservation_state"] == "released"


def test_contract_change_compares_actual_bill_to_unchanged_baseline(db, api, finance):
    auth, _ = finance
    run = saved(db, api, finance, "sphere")
    path = BASE + "/decisions/" + run["id"] + "/billing-change"
    assert api.get(path, headers=auth).json()["observed_change_mrr_minor"] == "0"
    active = {
        "subscription_ref": "contract-s",
        "product_ref": "desk-plus",
        "status": "active",
        "quantity": 1,
        "recurring_amount_minor": 150000,
        "currency": "RUB",
        "interval_unit": "month",
        "interval_count": 1,
    }
    ingest(
        api, db, auth, "contracts", [event("billing.subscription", "sphere", active)]
    )
    observed = api.get(path, headers=auth).json()
    assert (
        observed["observed_change_mrr_minor"] == "50000"
        and observed["observed_change_arr_minor"] == "600000"
    )
    assert run["result"]["quote"]["expansion"]["initial_increment_mrr_minor"] == "44000"
    items = api.get(
        BASE + "/decisions",
        headers=auth,
        params={"fact_id": run["result"]["facts"][0]["fact_id"]},
    ).json()["items"]
    assert [r["id"] for r in items] == [run["id"]]


def test_amount_mismatch_and_successful_provider_observation_inside_window(
    db, api, finance
):
    auth, _ = finance
    run = saved(db, api, finance, "form")
    path = "/decisions/" + run["id"] + "/actions/reconcile"
    order = {
        "order_ref": "parts",
        "product_ref": "table",
        "status": "fulfilled",
        "offer_id": run["id"],
    }
    p = {
        "order_ref": "parts",
        "payment_ref": "partial",
        "status": "succeeded",
        "currency": "RUB",
        "amount_minor": 40000,
        "time_basis": "object_creation",
    }
    ingest(
        api,
        db,
        auth,
        "contracts",
        [event("billing.order", "form", order), event("billing.payment", "form", p)],
    )
    pending = post(api, auth, path)
    assert pending["offer_state"] == "awaiting_approval" and pending["settlement_issue"]
    ingest(
        api,
        db,
        auth,
        "contracts",
        [
            event(
                "billing.payment",
                "form",
                dict(p, payment_ref="remainder", amount_minor=5000),
            )
        ],
    )
    settled = post(api, auth, path)
    assert settled["offer_state"] == "paid" and settled["reservation_state"] == "spent"
    assert "до подтверждения" in settled["settlement_issue"]


def test_order_link_survives_status_update_and_cannot_charge_two_offers(
    db, api, finance
):
    auth, _ = finance
    first = saved(db, api, finance, "form")
    second = saved(db, api, finance, "form")
    order = {"order_ref": "stable", "product_ref": "table", "status": "open"}
    ingest(
        api,
        db,
        auth,
        "contracts",
        [event("billing.order", "form", dict(order, offer_id=first["id"]))],
    )
    ingest(
        api,
        db,
        auth,
        "contracts",
        [
            event("billing.order", "form", dict(order, status="fulfilled")),
            event(
                "billing.payment",
                "form",
                {
                    "payment_ref": "one",
                    "order_ref": "stable",
                    "status": "succeeded",
                    "amount_minor": 45000,
                    "currency": "RUB",
                },
            ),
        ],
    )
    assert (
        post(api, auth, "/decisions/" + first["id"] + "/actions/reconcile")[
            "reservation_state"
        ]
        == "spent"
    )
    post(
        api,
        auth,
        "/integrations/contracts/batches",
        {
            "batch_id": "conflict",
            "mode": "update",
            "events": [
                event("billing.order", "form", dict(order, offer_id=second["id"]))
            ],
        },
        202,
    )
    rejected = process_one(db)
    assert rejected.state == "failed" and "другим коммерческим" in rejected.error
    assert (
        post(api, auth, "/decisions/" + second["id"] + "/actions/reconcile")[
            "reservation_state"
        ]
        == "reserved"
    )
    assert budget(api, auth)["spent_minor"] == "5000"
