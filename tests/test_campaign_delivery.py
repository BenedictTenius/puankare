"""Campaign preview → funded message → independent delivery receipt → frozen checkout."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4, uuid5

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from src.data.demo_finance import DEMO_FINANCE_TENANT as TENANT
from src.data.demo_finance import FIXTURE, install_finance
from src.services.accounts.models import AccountReference
from src.services.campaigns import service
from src.services.campaigns.contracts import CampaignInput
from src.services.database import Base, engine
from src.services.delivery import events, outbox, transport
from src.services.delivery.models import LocalReceipt, OutboundMessage
from src.services.finance.models import CampaignBudget
from src.services.identity import Tenant
from src.services.integrations.ingest import process_one

BASE = "/api/v1"


def now():
    return datetime.now(UTC)


def request(api, auth, method, path, body=None, status=200):
    response = api.request(method, BASE + path, headers=auth, json=body)
    assert response.status_code == status, response.text
    return response.json()


def pump(db):
    for i in range(25):
        db.flush()
        task = service.prepare_work(db, db, now())
        if not task:
            return
        service.apply_work(db, task, now())
    raise AssertionError("Campaign worker did not finish.")


def campaign(db, api, finance, name="sphere", track="A", **settings):
    auth, _ = finance
    account = db.get(AccountReference, (TENANT, "contacts", name)).account_id
    body = dict(
        id=str(uuid4()),
        name="Проверка " + name,
        track=track,
        channel=settings.pop("channel","email"),
        budget_id=str(uuid5(TENANT, "budget")),
        account_ids=[str(account)],
        ends_at=(now() + timedelta(days=2)).isoformat(),
        **settings,
    )
    prefix = "/campaigns/" + body["id"]
    request(api, auth, "POST", "/campaigns", body, 202)
    pump(db)
    preview = request(api, auth, "GET", prefix)["counts"]
    assert preview.get("eligible") or preview.get("control"), preview
    request(api, auth, "POST", prefix + "/launch")
    request(api, auth, "POST", prefix + "/launch")
    pump(db)
    member = request(api, auth, "GET", prefix + "/members")["items"][0]
    return UUID(body["id"]), UUID(member["offer_id"]) if member["offer_id"] else None


def accept(db, key):
    msg = outbox.claim(db, now())
    assert isinstance(msg, transport.Envelope) and msg.offer_id == key
    outbox.finish(db, msg, now(), ref="test-" + str(key))
    return msg


def test_preview_confirmation_separate_outcomes_and_frozen_checkout(db, api, finance):
    auth, _ = finance
    cid, key = campaign(db, api, finance)
    path = "/offers/" + str(key)
    offer = request(api, auth, "GET", path)
    assert (
        offer["state"] == "awaiting_confirmation"
        and offer["run"]["reservation_minor"] == "48000"
    )
    assert offer["body"].count(offer["link"]) == 1 and "1 440" in offer["body"]
    request(api, auth, "GET", "/checkout/offers/" + str(key), status=404)
    assert outbox.claim(db, now()) is None
    request(api, auth, "POST", path + "/actions/approve")
    accept(db, key)
    sent = request(api, auth, "GET", path)
    assert sent["accepted_at"] and not sent["delivered_at"] and not sent["clicked_at"]
    assert not sent["run"]["payment_event_id"]
    assert outbox.claim(db, now()) is None
    price = request(api, auth, "GET", "/checkout/offers/" + str(key))
    assert (
        price["price_minor"] == "144000" and price["subsequent_price_minor"] == "160000"
    )
    policy = dict(
        FIXTURE["policy"],
        version="margin-after-send",
        max_discount_bps=500,
        approval_above_bps=500,
    )
    request(
        api,
        auth,
        "POST",
        "/finance/policies",
        {"expected_version": FIXTURE["policy"]["version"], "policy": policy},
    )
    assert request(api, auth, "GET", "/checkout/offers/" + str(key)) == price
    request(api, auth, "POST", "/decisions/" + str(key) + "/actions/cancel", status=409)
    token = sent["link"].rsplit("/", 1)[1]
    assert api.get("/o/" + token).status_code == 200
    assert request(api, auth, "GET", path)["clicked_at"] is None
    assert api.post("/o/" + token + "/open").status_code == 200
    assert api.post("/o/" + token + "/open").status_code == 200
    opened = request(api, auth, "GET", path)
    assert (
        opened["clicked_at"]
        and not opened["delivered_at"]
        and opened["offer_state"] == "ready"
    )
    assert [r["kind"] for r in opened["events"]].count("clicked") == 1
    assert request(api, auth, "GET", "/offers?campaign_id=" + str(cid))["total"] == 1


def test_holdout_has_no_spend_or_outbound(db, api, finance):
    _cid, offer = campaign(db, api, finance, control_bps=10000)
    assert offer is None and outbox.claim(db, now()) is None
    assert db.get(CampaignBudget, (TENANT, uuid5(TENANT, "budget"))).reserved_minor == 0


def test_paid_before_send_and_pending_crm_import(db, api, finance):
    auth, _ = finance
    _, key = campaign(db, api, finance, "form", "C", review_all=True)
    path = "/offers/" + str(key)
    request(api, auth, "POST", path + "/actions/approve")
    event = {
        "external_id": "first-paid",
        "event_type": "billing.payment",
        "schema_version": 1,
        "account_ref": "form",
        "occurred_at": now().isoformat(),
        "payload": {
            "payment_ref": "first-paid",
            "order_ref": "new-order",
            "status": "succeeded",
            "amount_minor": 10000,
            "currency": "RUB",
        },
    }
    request(
        api,
        auth,
        "POST",
        "/integrations/contracts/batches",
        {"batch_id": "before-send", "mode": "update", "events": [event]},
        202,
    )
    assert outbox.claim(db, now()) is True
    assert request(api, auth, "GET", path)["state"] == "retry"
    assert process_one(db).state == "applied"
    assert outbox.claim(db, now() + timedelta(seconds=15)) is True
    stopped = request(api, auth, "GET", path)
    assert (
        stopped["state"] == "suppressed"
        and not stopped["attempts"]
        and stopped["run"]["reservation_state"] == "released"
    )


def test_replies_priority_and_whole_account_unsubscribe(db, api, finance):
    auth, _ = finance
    _low, one = campaign(db, api, finance, "lighthouse", "B", priority=1)
    _high, two = campaign(db, api, finance, "lighthouse", "B", priority=5)
    send = outbox.claim(db, now())
    assert send.offer_id == two
    outbox.finish(db, send, now(), ref="ref")
    assert outbox.claim(db, now()) is True
    assert events.message_for(db, TENANT, one).state == "suppressed"
    path = "/offers/" + str(two) + "/feedback"
    payload = {"request_id": str(uuid4()), "kind": "expensive"}
    assert request(api, auth, "POST", path, payload) == request(
        api, auth, "POST", path, payload
    )
    request(api, auth, "POST", path, dict(payload, kind="unsubscribe"), 409)
    pause = request(
        api, auth, "POST", path, {"request_id": str(uuid4()), "kind": "pause"}
    )
    assert pause["resume_at"]
    request(
        api, auth, "POST", path, {"request_id": str(uuid4()), "kind": "unsubscribe"}
    )
    account = str(events.message_for(db, TENANT, two).account_id)
    for channel in ("email", "sms"):
        result = request(
            api,
            auth,
            "POST",
            "/decisions/preview",
            {"account_id": account, "channel": channel},
        )
        assert "account_unsubscribed" in result["reason_codes"]
        assert {e["kind"] for e in result["feedback"]} == {
            "pause",
            "expensive",
            "unsubscribe",
        }
    journal = request(
        api, auth, "GET", "/accounts/" + account + "/events?category=commercial"
    )
    assert len({e["event_type"] for e in journal["items"]}) >= 5


def test_unsubscribe_after_queue_before_submit(db, api, finance):
    _, key = campaign(db, api, finance, "form", "C", review_all=True)
    path = "/offers/" + str(key)
    request(api, finance[0], "POST", path + "/actions/approve")
    request(
        api,
        finance[0],
        "POST",
        path + "/feedback",
        {"request_id": str(uuid4()), "kind": "unsubscribe"},
    )
    assert outbox.claim(db, now()) is True
    msg = request(api, finance[0], "GET", path)
    assert (
        msg["state"] == "suppressed"
        and not msg["attempts"]
        and "всего аккаунта" in msg["reason"]
    )


def test_crash_after_local_provider_acceptance_uses_single_receipt():
    tenant, key = uuid4(), uuid4()
    try:
        with Session(engine()) as db, db.begin():
            install_finance(
                db, uuid4().hex, tenant=tenant, cut=now() - timedelta(seconds=3)
            )
            account = db.get(
                AccountReference, (tenant, "contacts", "lighthouse")
            ).account_id
            body = CampaignInput(
                id=key,
                name="Crash recovery",
                track="B",
                channel="email",
                budget_id=uuid5(tenant, "budget"),
                account_ids=[account],
                ends_at=now() + timedelta(days=1),
            )
            service.create(db, tenant, body, now())
            pump(db)
            service.launch(db, tenant, key, now())
            pump(db)
        with Session(engine()) as db, db.begin():
            envelope = outbox.claim(db, now())
        assert isinstance(envelope, transport.Envelope)
        assert transport.submit(envelope) == transport.submit(envelope)
        # Provider committed independently; the worker exits without storing its acknowledgement.
        with Session(engine()) as db, db.begin():
            assert outbox.claim(db, now() + outbox.LEASE + timedelta(seconds=1)) is True
            recovered = db.get(OutboundMessage, (tenant, envelope.offer_id))
            assert (
                recovered.accepted_at
                and recovered.delivered_at is None
                and recovered.attempts == 1
            )
        with Session(engine()) as db, db.begin():
            assert outbox.deliver_local(db, now() + outbox.LEASE + timedelta(seconds=2))
            assert not outbox.deliver_local(
                db, now() + outbox.LEASE + timedelta(seconds=3)
            )
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(LocalReceipt)
                    .where(LocalReceipt.tenant_id == tenant)
                )
                == 1
            )
            assert db.get(OutboundMessage, (tenant, envelope.offer_id)).delivered_at
    finally:
        with Session(engine()) as db, db.begin():
            for table in reversed(Base.metadata.sorted_tables):
                if "tenant_id" in table.c:
                    db.execute(delete(table).where(table.c.tenant_id == tenant))
            db.execute(delete(Tenant).where(Tenant.id == tenant))
