"""Rules at the audience, time, money and model boundaries."""

from datetime import UTC, datetime, timedelta
from fractions import Fraction
from uuid import UUID, uuid4

from test_offer_budget import BASE, TENANT, calculation, event, ingest, post, saved

from src.services.decisions import advice, jobs
from src.services.decisions.engine import decide
from src.services.decisions.usage import UsageEvent, usage_profiles
from src.services.finance.contracts import Policy
from src.services.finance.pricing import monthly_amount


def test_returned_order_excluded_from_b_and_c_and_visible_to_model(db, api, finance):
    auth, cut = finance
    query = calculation(db, finance, "lighthouse", funded=False)
    initial = post(api, auth, "/decisions/preview", query)
    assert initial["scenario"] == "second_purchase" and len(initial["orders"]) == 1
    # The refund occurred before the original decision but arrived later.
    refund = event(
        "billing.refund",
        "lighthouse",
        {
            "refund_ref": "return",
            "payment_ref": "attempt-2",
            "status": "succeeded",
            "amount_minor": 200000,
            "currency": "RUB",
        },
        cut - timedelta(days=1),
    )
    ingest(api, db, auth, "contracts", [refund])
    assert post(api, auth, "/decisions/preview", query) == initial
    query["known_at"] = datetime.now(UTC).isoformat()
    corrected = post(api, auth, "/decisions/preview", query)
    assert corrected["track"] is None and "no_track" in corrected["reason_codes"]
    assert (
        corrected["orders"][0]["ever_paid"]
        and not corrected["orders"][0]["retained_purchase"]
    )
    when = cut - timedelta(days=40)
    ingest(
        api,
        db,
        auth,
        "contracts",
        [
            event(
                "billing.order",
                "lighthouse",
                {
                    "order_ref": "another",
                    "product_ref": "edition",
                    "status": "fulfilled",
                },
                when,
            ),
            event(
                "billing.payment",
                "lighthouse",
                {
                    "order_ref": "another",
                    "payment_ref": "another",
                    "status": "succeeded",
                    "amount_minor": 200000,
                    "currency": "RUB",
                },
                when,
            ),
            event(
                "billing.refund",
                "lighthouse",
                {
                    "refund_ref": "small",
                    "payment_ref": "another",
                    "status": "succeeded",
                    "amount_minor": 1000,
                    "currency": "RUB",
                },
                when + timedelta(days=1),
            ),
        ],
    )
    s, edition, d, _ = jobs.inputs(
        db, TENANT, UUID(query["account_id"]), "email", cut, datetime.now(UTC)
    )
    assert d.scenario == "second_purchase"
    assert d.expected_second_purchase_at == when + timedelta(days=30)
    ctx = advice.model_context(s, d, edition.policy)
    assert {o["status"] for o in ctx["orders"]} == {
        "fully_refunded",
        "partially_refunded",
    }
    assert "@example.test" not in str(ctx) and query["account_id"] not in str(ctx)


def test_contact_suppression_channel_and_history_gates(db, api, finance):
    auth, _cut = finance
    query = calculation(db, finance, "form", funded=False)
    account = query["account_id"]
    assert (
        "channel_missing"
        in post(api, auth, "/decisions/preview", dict(query, channel="sms"))[
            "reason_codes"
        ]
    )

    def permissions(consent, until=None):
        data = {
            "contact_ref": "form-owner",
            "channel": "email",
            "consent": consent,
            "pause_until": until,
        }
        ingest(api, db, auth, "contacts", [event("crm.channel", "form", data)])
        return post(api, auth, "/decisions/preview", {"account_id": account})

    assert "no_consent" in permissions(False)["reason_codes"]
    pause = datetime.now(UTC) + timedelta(days=3)
    response = permissions(True, pause.isoformat())
    assert (
        response["action"] == "defer"
        and datetime.fromisoformat(response["next_contact_at"]) == pause
    )
    assert permissions(True)["track"] == "C"
    ingest(
        api,
        db,
        auth,
        "contacts",
        [event("crm.touch", "form", {"contact_ref": "form-owner", "channel": "email"})],
    )
    assert (
        "contact_paused"
        in post(api, auth, "/decisions/preview", {"account_id": account})[
            "reason_codes"
        ]
    )
    assert post(api, auth, "/decisions/preview", query)["track"] == "C"


def test_offer_dates_rates_and_subscription_revenue(db, api, finance):
    _auth, cut = finance
    id = UUID(calculation(db, finance, "sphere")["account_id"])
    snapshot, edition, *_ = jobs.inputs(db, TENANT, id, "email", cut, cut)
    default = edition.policy

    def with_rules(**changes):
        policy = Policy.model_validate(dict(default.model_dump(), **changes))
        return edition.model_copy(update={"policy": policy})

    rule = default.rules[0]
    limited = decide(snapshot, with_rules(max_discount_bps=800), available_minor=100000)
    assert (
        limited.action == "regular"
        and limited.quote.options[0].reason == "discount_cap"
    )
    assert decide(snapshot, edition, available_minor=47999).action == "regular"
    assert decide(snapshot, edition, available_minor=48000).quote.requires_approval
    exact = decide(snapshot, with_rules(approval_above_bps=1000))
    assert not exact.quote.requires_approval
    assert decide(
        snapshot, with_rules(approval_above_bps=1000, approval_intents=["replace"])
    ).quote.requires_approval
    for intent, product, units in [("seats", "desk", 2), ("addon", "desk-plus", 1)]:
        add = dict(rule.model_dump(), intent=intent, product_ref=product, units=units)
        added = decide(snapshot, with_rules(rules=[add]))
        assert (
            added.quote.expansion.displaced_mrr_minor == 0
            and added.quote.quantity == units
        )
        assert (
            added.quote.expansion.initial_increment_mrr_minor == added.quote.price_minor
        )
    assert monthly_amount(1200000, "year", 1) == 100000 and monthly_amount(
        100, "week", 1
    ) == Fraction(1300, 3)
    id = UUID(calculation(db, finance, "lighthouse")["account_id"])
    s, _, d, _ = jobs.inputs(db, TENANT, id, "email", cut, cut)
    assert d.quote.expansion is None
    d = decide(s, with_rules(repeat_grace_days=13))
    assert d.action == "defer" and d.next_contact_at == s.orders[
        0
    ].expected_second_purchase_at + timedelta(days=13)
    assert (
        "repeat_window_closed"
        in decide(s, with_rules(repeat_window_days=2)).reason_codes
    )
    assert (
        "payment_pending"
        in decide(s.model_copy(update={"pending_payment": True}), edition).reason_codes
    )


def test_profile_time_units_series_time_zone_and_insufficient_history():
    now = datetime(2026, 1, 7, 0, tzinfo=UTC)
    times = [
        now - timedelta(days=5),
        now - timedelta(days=2),
        now - timedelta(days=2, minutes=-4),
        now - timedelta(minutes=1),
    ]

    def used(t, result, duration):
        return UsageEvent(
            id=uuid4(),
            feature="feature",
            result=result,
            duration_ms=duration,
            occurred_at=t,
        )

    events = [
        used(t, r, d)
        for t, r, d in zip(
            times,
            ["completed", "failed", "interrupted", "completed"],
            [900, 100, None, 700],
        )
    ]
    profile = usage_profiles(
        [*reversed(events), used(now + timedelta(seconds=1), "failed", 0)],
        now,
        "Europe/Moscow",
        5,
    )[0]
    assert (
        profile.active_days,
        profile.completed,
        profile.failed,
        profile.interrupted,
    ) == (3, 2, 1, 1)
    assert (
        profile.series_count == 1
        and profile.longest_series == 2
        and profile.median_duration_ms == 700
    )
    assert (
        profile.typical_interval_seconds == 2 * 86400 - 300
        and profile.rhythm_ratio is not None
    )
    assert usage_profiles(events[:1], now, "UTC", 5)[0].rhythm_ratio is None
    assert profile == usage_profiles(events, now, "Europe/Moscow", 5)[0]


def test_two_tenants_cannot_read_or_reserve_each_others_decisions(
    db, api, finance, owners
):
    _auth, _ = finance
    run = saved(db, api, finance, "form")
    for path in (
        "/decisions/" + run["id"],
        "/decisions/" + run["id"] + "/billing-change",
    ):
        assert api.get(BASE + path, headers=owners.other).status_code == 404
    assert (
        api.post(
            BASE + "/decisions/" + run["id"] + "/actions/cancel",
            headers=owners.other,
            json={},
        ).status_code
        == 404
    )
    assert (
        api.post(
            BASE + "/decisions/preview",
            headers=owners.other,
            json=calculation(db, finance, "form"),
        ).status_code
        == 404
    )
    assert all(
        v["offers"] == 0
        for v in api.get(BASE + "/decisions/metrics", headers=owners.other).json()
    )


def test_restricted_fact_must_match_both_customer_environment_and_offered_product(
    db, finance
):
    _, cut = finance
    account = UUID(calculation(db, finance, "sphere")["account_id"])
    snapshot, edition, *_ = jobs.inputs(db, TENANT, account, "email", cut, cut)
    from src.services.knowledge.contracts import Scope

    fact = snapshot.evidence[0].model_copy(
        update={"scope": Scope(plan_refs=["pro"], versions=["3"])}
    )
    snapshot = snapshot.model_copy(update={"evidence": [fact]})
    assert not decide(snapshot, edition).facts
    raw = edition.policy.model_dump()
    target = next(p for p in raw["products"] if p["key"] == "desk-plus")
    target["knowledge_context"] = {
        "product_ref": "desk-plus",
        "plan_ref": "pro",
        "product_version": "3",
    }
    result = decide(
        snapshot, edition.model_copy(update={"policy": Policy.model_validate(raw)})
    )
    assert [f.fact_id for f in result.facts] == [fact.fact_id]
