"""Public API acceptance tests for the path from a release to a cited account fact."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from test_imports import fact as event
from test_imports import payment, send, update, work

from src.data.demo import demo_id, install
from src.services.knowledge.models import EvidenceUse, OfferDraft

ROOT = "/api/v1/knowledge"
EXPORTER = demo_id("account:1041")
EDITOR = demo_id("account:1047")
QUOTE = "Экспорт таблиц теперь включает заголовки колонок."
RELEASED = "2026-01-05T12:00:00Z"


def post(api, headers, path, body=None, code=200):
    response = api.post(path, headers=headers, json={} if body is None else body)
    assert response.status_code == code, response.text
    return response.json()


def get(api, headers, path, **params):
    response = api.get(path, headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def release(api, headers, suffix="test", quote=QUOTE, scope=None):
    source = post(
        api,
        headers,
        ROOT + "/sources",
        {"key": "notes-" + suffix, "name": "Журнал изменений"},
    )
    post(
        api,
        headers,
        ROOT + "/features",
        {"key": "export", "name": "Экспорт", "terms": ["экспорт", "экспорта"]},
    )
    version = {
        "key": "v1",
        "title": "Релиз таблиц",
        "body": "Изменения в продукте\n\n" + quote,
        "source_published_at": RELEASED,
        "source_url": "https://docs.example.test/releases/tables",
        "default_scope": scope or {},
    }
    imported = post(
        api,
        headers,
        ROOT + "/documents",
        {"source_id": source["id"], "external_id": "tables", "version": version},
    )
    doc = imported["document_id"]
    vid = imported["id"]
    detail = get(api, headers, ROOT + "/versions/" + vid)
    fact = next(f for f in detail["facts"] if f["candidate_text"] == quote)
    return doc, vid, fact, version


def evidence(api, headers, account=EXPORTER, **query):
    return get(api, headers, f"/api/v1/accounts/{account}/knowledge", **query)["items"]


def test_release_confirmation_feature_match_withdrawal_and_snapshot(api, owners):

    auth = owners.demo
    doc, vid, fact, _ = release(api, auth)

    def matches(account=EXPORTER, **query):
        return [
            e
            for e in evidence(api, auth, account, **query)
            if e["fact_id"] == fact["id"]
        ]

    assert not matches()
    post(
        api, auth, ROOT + "/versions/" + vid + "/activate", {"expected_active_id": None}
    )
    assert not matches()
    approved = post(
        api,
        auth,
        ROOT + "/facts/" + fact["id"] + "/publish",
        {"text": QUOTE, "scope": {}},
    )
    selected = matches()[0]
    assert selected["text"] == QUOTE and selected["fragment_no"] == 2
    assert selected["usage"]["event_id"] and selected["version_id"] == vid
    assert not matches(EDITOR)
    draft = post(
        api,
        auth,
        f"/api/v1/accounts/{EXPORTER}/offer-drafts",
        {"draft_id": str(uuid4()), "fact_ids": [fact["id"]]},
    )
    assert draft["status"] == "prepared" and draft["items"][0]["text"] == QUOTE
    post(
        api, auth, ROOT + "/documents/" + doc + "/withdraw", {"expected_active_id": vid}
    )
    assert not matches()
    assert matches(known_at=approved["approved_at"])[0]["text"] == QUOTE
    old = get(api, auth, ROOT + "/offer-drafts/" + draft["id"])
    assert old["status"] == "needs_review" and old["items"][0] == draft["items"][0]
    assert old["items"][0]["fragment_text"] == QUOTE


def activate_and_approve(
    api, auth, version_id, fact, *, expected=None, scope=None, **dates
):
    post(
        api,
        auth,
        f"{ROOT}/versions/{version_id}/activate",
        {"expected_active_id": expected},
    )
    return post(
        api,
        auth,
        f"{ROOT}/facts/{fact['id']}/publish",
        {"text": fact["candidate_text"], "scope": scope or {}, **dates},
    )


def test_staging_replacement_review_and_sent_snapshot(db, api, owners):

    auth = owners.demo
    doc, v1, f1, version = release(api, auth)
    activate_and_approve(api, auth, v1, f1)
    drafts = f"/api/v1/accounts/{EXPORTER}/offer-drafts"
    saved = {"draft_id": str(uuid4()), "fact_ids": [f1["id"]]}
    original = post(api, auth, drafts, saved)
    assert post(api, auth, drafts, saved) == original
    sent = post(api, auth, drafts, dict(saved, draft_id=str(uuid4())))
    db.get(OfferDraft, (owners.demo_id, UUID(sent["id"]))).sent_at = datetime.now(UTC)
    db.flush()
    other = f"{ROOT}/documents/{doc}/versions"
    quote2 = "Экспорт таблиц включает поле номера строки."
    body2 = dict(version, key="v2", body=quote2)
    v2 = post(api, auth, other, body2)["id"]
    assert post(api, auth, other, body2)["id"] == v2
    post(api, auth, other, dict(body2, body="Другая запись"), 409)
    assert f1["id"] in {e["fact_id"] for e in evidence(api, auth)}
    post(api, auth, f"{ROOT}/versions/{v2}/activate", {"expected_active_id": None}, 409)
    f2 = get(api, auth, f"{ROOT}/versions/{v2}")["facts"][0]
    activate_and_approve(api, auth, v2, f2, expected=v1)
    post(api, auth, f"{ROOT}/documents/{doc}/withdraw", {"expected_active_id": v1}, 409)
    assert f1["id"] not in {e["fact_id"] for e in evidence(api, auth)}
    path = f"{ROOT}/offer-drafts/{original['id']}"
    old = get(api, auth, path)
    assert (old["status"], old["items"], old["message_facts"]) == (
        "needs_review",
        original["items"],
        [],
    )
    sent_view = get(api, auth, f"{ROOT}/offer-drafts/{sent['id']}")
    assert sent_view["status"] == "sent" and sent_view["items"] == sent["items"]
    review = {"base_revision": 1, "fact_ids": [f2["id"]]}
    post(api, auth, f"{ROOT}/offer-drafts/{sent['id']}/review", review, 409)
    updated = post(api, auth, path + "/review", review)
    assert (
        updated["revision"] == 2
        and updated["status"] == "prepared"
        and updated["message_facts"][0]["statement"] == quote2
    )
    assert post(api, auth, path + "/review", review) == updated
    post(api, auth, path + "/review", dict(review, fact_ids=[f1["id"]]), 409)
    post(api, auth, drafts, dict(saved, fact_ids=[f2["id"]]), 409)
    assert get(api, auth, path, revision=1)["items"] == original["items"]
    assert not get(api, auth, path, revision=1)["message_facts"]
    linked = get(api, auth, f"{ROOT}/versions/{v1}/dependents", page_size=1)
    assert (
        linked["total"] == 2
        and len(linked["items"]) == 1
        and linked["items"][0]["linked_revision"] == 1
    )
    assert (
        get(api, auth, f"{ROOT}/versions/{v2}/dependents")["items"][0][
            "linked_revision"
        ]
        == 2
    )
    post(api, auth, f"{ROOT}/facts/{f2['id']}/withdraw")
    assert get(api, auth, path)["review_reason"] == "fact_withdrawn"
    assert get(api, auth, path, revision=2)["items"] == updated["items"]


def test_scope_matches_one_environment_and_late_import(db, api, owners):

    auth = owners.demo
    scope = {
        "product_refs": ["desk"],
        "plan_refs": ["team"],
        "versions": ["2.0"],
        "modes": ["cloud"],
    }
    _, v, f, _ = release(api, auth, scope=scope)
    approval = activate_and_approve(api, auth, v, f, scope=scope)

    def matches(**params):
        return [e for e in evidence(api, auth, **params) if e["fact_id"] == f["id"]]

    assert not matches()

    def env(key, ref, plan, mode, on="2026-06-02", active=True):
        return event(
            key,
            "usage.environment",
            {
                "environment_ref": ref,
                "product_ref": "desk",
                "plan_ref": plan,
                "product_version": "2.0",
                "mode": mode,
                "active": active,
            },
            "WS-1041",
            on + "T12:00:00Z",
        )

    def usage(key, ref):
        return event(
            key,
            "usage.recorded",
            {"feature": "export", "result": "completed", "environment_ref": ref},
            "WS-1041",
            "2026-06-01T10:00:00Z",
        )

    send(
        api,
        auth,
        "analytics",
        update(
            "environments",
            usage("use-a", "a"),
            usage("use-b", "b"),
            env("conf-a", "a", "team", "offline"),
            env("conf-b", "b", "basic", "cloud"),
        ),
    )
    work(db)
    assert not matches()
    send(
        api,
        auth,
        "analytics",
        update("late-config", env("conf-a-v2", "a", "team", "cloud", on="2026-07-01")),
    )
    work(db)
    assert not matches(known_at=approval["approved_at"])
    proof = matches()[0]
    assert (
        proof["usage"]["external_id"],
        proof["scope_proof"]["reference"],
        proof["scope_proof"]["plan_ref"],
    ) == ("use-a", "a", "team")
    assert len(proof["scope_proof"]["event_ids"]) == 1
    known_then = get(api, auth, f"/api/v1/accounts/{EXPORTER}/knowledge")["known_at"]

    draft = post(
        api,
        auth,
        f"/api/v1/accounts/{EXPORTER}/offer-drafts",
        {"draft_id": str(uuid4()), "fact_ids": [f["id"]]},
    )
    send(
        api,
        auth,
        "analytics",
        update(
            "inactive",
            env("conf-a-off", "a", "team", "cloud", on="2026-08-01", active=False),
            env("older", "a", "team", "cloud", on="2026-05-01"),
        ),
    )
    work(db)
    assert not matches() and matches(known_at=known_then)
    assert (
        get(api, auth, f"{ROOT}/offer-drafts/{draft['id']}")["review_reason"]
        == "applicability_changed"
    )


def test_product_scope_verified_by_retained_payment_and_subscription(db, api, owners):

    auth = owners.demo
    scope = {"product_refs": ["sheets"]}
    _, v, f, _ = release(api, auth, scope=scope)
    activate_and_approve(api, auth, v, f, scope=scope)

    def proof():
        return [
            e["scope_proof"] for e in evidence(api, auth) if e["fact_id"] == f["id"]
        ]

    assert not proof()
    send(
        api,
        auth,
        "ledger",
        update(
            "purchase",
            event(
                "order-s",
                "billing.order",
                {"order_ref": "o-s", "product_ref": "sheets", "status": "fulfilled"},
                "ORG-1041",
            ),
            payment("paid-s", "p-s", order="o-s"),
        ),
    )
    work(db)
    assert (
        proof()[0]["kind"] == "order"
        and proof()[0]["reference"] == "o-s"
        and len(proof()[0]["event_ids"]) == 2
    )
    send(
        api,
        auth,
        "ledger",
        update(
            "refunded",
            event(
                "refund-s",
                "billing.refund",
                {
                    "payment_ref": "p-s",
                    "refund_ref": "r-s",
                    "status": "succeeded",
                    "amount_minor": 4500,
                    "currency": "RUB",
                },
            ),
        ),
    )
    work(db)
    assert not proof()
    sub = {
        "subscription_ref": "sub-s",
        "product_ref": "sheets",
        "status": "active",
        "quantity": 1,
        "recurring_amount_minor": 3000,
        "currency": "RUB",
        "interval_unit": "month",
        "interval_count": 1,
    }
    send(
        api,
        auth,
        "ledger",
        update("subscribe", event("sub-s", "billing.subscription", sub, "ORG-1041")),
    )
    work(db)
    assert proof()[0]["kind"] == "subscription"
    send(
        api,
        auth,
        "ledger",
        update(
            "pause",
            event(
                "sub-paused",
                "billing.subscription",
                dict(sub, status="paused"),
                "ORG-1041",
                "2026-02-01T12:00:00Z",
            ),
        ),
    )
    work(db)
    assert not proof()


def test_manual_quote_validity_exact_boundaries_and_whitelisted_text(api, owners):

    auth = owners.demo
    doc, vid, _, _ = release(
        api, auth, quote=QUOTE + " Внутренняя пометка для редакции."
    )
    post(api, auth, f"{ROOT}/versions/{vid}/activate", {"expected_active_id": None})
    candidate = {
        "draft_id": str(uuid4()),
        "fragment_no": 2,
        "feature_ref": "export",
        "text": QUOTE,
    }
    post(
        api,
        auth,
        f"{ROOT}/versions/{vid}/facts",
        dict(candidate, text="Вы ушли из-за скорости"),
        422,
    )
    created = post(api, auth, f"{ROOT}/versions/{vid}/facts", candidate)
    assert post(api, auth, f"{ROOT}/versions/{vid}/facts", candidate) == created
    post(api, auth, f"{ROOT}/versions/{vid}/facts", dict(candidate, fragment_no=1), 409)
    path = f"{ROOT}/facts/{created['id']}/publish"
    now = datetime.now(UTC)
    start = (now - timedelta(seconds=5)).isoformat()
    end = (now + timedelta(days=2)).isoformat()
    publication = {"text": QUOTE, "scope": {}, "valid_from": start, "valid_until": end}
    post(api, auth, path, dict(publication, text="Лишнее утверждение"), 422)
    post(api, auth, path, dict(publication, valid_until=start), 422)
    approval = post(api, auth, path, publication)
    assert post(api, auth, path, publication) == approval
    post(api, auth, path, dict(publication, valid_until=None), 409)

    def included(**params):
        return created["id"] in {e["fact_id"] for e in evidence(api, auth, **params)}

    assert (
        included(as_of=start)
        and not included(as_of=(now - timedelta(seconds=6)).isoformat())
        and not included(as_of=end)
    )
    draft = post(
        api,
        auth,
        f"/api/v1/accounts/{EXPORTER}/offer-drafts",
        {"draft_id": str(uuid4()), "fact_ids": [created["id"]]},
    )
    dependents = f"{ROOT}/versions/{vid}/dependents"
    assert get(api, auth, dependents, fact_id=created["id"])["total"] == 1
    original = next(
        f
        for f in get(api, auth, f"{ROOT}/versions/{vid}")["facts"]
        if f["id"] != created["id"]
    )
    assert get(api, auth, dependents, fact_id=original["id"])["total"] == 0
    assert draft["items"][0]["fragment_text"].endswith(
        "Внутренняя пометка для редакции."
    )
    assert draft["message_facts"][0]["statement"] == QUOTE and "пометка" not in str(
        draft["message_facts"]
    )
    post(api, auth, f"{ROOT}/facts/{created['id']}/withdraw")
    assert not included() and included(known_at=approval["approved_at"])
    assert (
        get(api, auth, f"{ROOT}/versions/{vid}", page=2, page_size=1)["total_facts"]
        == 2
    )
    assert get(api, auth, f"{ROOT}/documents", q="пометка")["items"][0]["id"] == doc
    assert not get(api, auth, f"{ROOT}/documents", q="%_")["total"]


def test_scope_cannot_widen_and_draft_withdrawal_prevents_activation(api, owners):
    auth = owners.demo
    doc, v, f, version = release(api, auth, scope={"plan_refs": ["team"]})
    post(api, auth, f"{ROOT}/versions/{v}/activate", {"expected_active_id": None})
    post(
        api, auth, f"{ROOT}/facts/{f['id']}/publish", {"text": QUOTE, "scope": {}}, 422
    )
    v2 = post(api, auth, f"{ROOT}/documents/{doc}/versions", dict(version, key="v2"))
    post(api, auth, f"{ROOT}/documents/{doc}/withdraw", {"expected_active_id": v})
    view = get(api, auth, f"{ROOT}/versions/{v2['id']}")
    assert view["ended_at"] and all(f["withdrawn_at"] for f in view["facts"])
    post(
        api,
        auth,
        f"{ROOT}/versions/{v2['id']}/activate",
        {"expected_active_id": None},
        409,
    )


def test_tenant_isolation_at_every_relation_and_search(db, api, owners):

    doc, v, f, _ = release(api, owners.demo)
    activate_and_approve(api, owners.demo, v, f)
    saved = post(
        api,
        owners.demo,
        f"/api/v1/accounts/{EXPORTER}/offer-drafts",
        {"draft_id": str(uuid4()), "fact_ids": [f["id"]]},
    )
    for path in [
        f"{ROOT}/documents/{doc}",
        f"{ROOT}/versions/{v}",
        f"{ROOT}/versions/{v}/dependents",
        f"{ROOT}/offer-drafts/{saved['id']}",
        f"/api/v1/accounts/{EXPORTER}/knowledge",
    ]:
        assert api.get(path, headers=owners.other).status_code == 404
    assert get(api, owners.other, ROOT + "/documents", q="Релиз таблиц")["total"] == 0
    assert (
        api.get(
            ROOT + "/sources", headers={"X-Integration-Key": "independent-source-key"}
        ).status_code
        == 401
    )
    post(api, owners.other, f"{ROOT}/facts/{f['id']}/withdraw", {}, 404)
    post(
        api,
        owners.other,
        f"{ROOT}/offer-drafts/{saved['id']}/review",
        {"base_revision": 1, "fact_ids": [f["id"]]},
        404,
    )
    doc2, v2, _, _ = release(api, owners.other)
    assert (
        doc2 != doc
        and v2 != v
        and get(api, owners.other, ROOT + "/documents", q="Релиз таблиц")["total"] == 1
    )
    with pytest.raises(IntegrityError) as failure, db.begin_nested():
        db.add(
            EvidenceUse(
                tenant_id=owners.other_id,
                draft_id=UUID(saved["id"]),
                revision=1,
                fact_id=UUID(f["id"]),
                captured_at=saved["captured_at"],
                snapshot={},
            )
        )
        db.flush()
    assert failure.value.orig.sqlstate == "23503"


def test_demo_reseed_preserves_editorial_changes(db, api, owners):

    auth = owners.demo
    d = get(api, auth, ROOT + "/documents", q="table-export")["items"][0]
    post(
        api,
        auth,
        f"{ROOT}/documents/{d['id']}/withdraw",
        {"expected_active_id": d["active_version_id"]},
    )
    install(db, "unused-in-additive-install")
    again = get(api, auth, f"{ROOT}/documents/{d['id']}")
    assert (
        again["withdrawn_at"]
        and again["active_version_id"] is None
        and again["version_count"] == 2
    )
    assert not [e for e in evidence(api, auth) if e["document_id"] == d["id"]]


def test_import_fingerprint_for_usage_without_environment_is_unchanged(db, api, owners):

    raw_event = event(
        "old-use",
        "usage.recorded",
        {"feature": "export", "result": "completed"},
        "WS-1041",
    )
    body = update("stable-usage", raw_event)
    sent = send(api, owners.demo, "analytics", body)
    batch = work(db)
    baseline = {
        **body,
        "events": [
            {
                **raw_event,
                "payload": {
                    "feature": "export",
                    "result": "completed",
                    "operation_ref": None,
                    "duration_ms": None,
                },
            }
        ],
        "generation": None,
        "cursor": None,
        "next_cursor": None,
        "final": False,
        "attests_full_history": False,
        "replaces_batch_id": None,
    }
    assert (
        batch.fingerprint
        == hashlib.sha256(
            json.dumps(
                baseline, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode()
        ).hexdigest()
    )
    assert send(api, owners.demo, "analytics", body)["id"] == sent["id"]
