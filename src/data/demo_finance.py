"""Install a separate fictional ledger with an explicitly certified historical cut."""

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select

from ..services.accounts.models import AccountReference
from ..services.finance.book import publish
from ..services.finance.budget import create_budget
from ..services.finance.contracts import BudgetInput, PublishPolicy
from ..services.identity import Operator, Tenant, token_digest
from ..services.integrations.contracts import BatchInput
from ..services.integrations.ingest import apply_page, enqueue
from ..services.integrations.mappings import link_account
from ..services.integrations.models import Integration
from ..services.knowledge import library
from ..services.knowledge.contracts import (
    DocumentInput,
    FeatureInput,
    Publish,
    Scope,
    SourceInput,
)
from ..services.knowledge.models import Fact

DEMO_FINANCE_TENANT = uuid5(NAMESPACE_URL, "urn:registr:demo:finance")
FIXTURE = json.loads(Path(__file__).with_name("demo_finance.json").read_text())


def finance_token(primary_token):
    return hmac.new(
        primary_token.encode(), b"registr-demo-finance-v1", hashlib.sha256
    ).hexdigest()


def install_finance(db, primary_token, *, tenant=DEMO_FINANCE_TENANT, cut=None):
    if db.get(Tenant, tenant):
        return
    # Pin the initial installation cut; reopening the demo reuses its published edition.
    cut = cut or datetime.now(UTC).replace(microsecond=0) - timedelta(seconds=2)
    db.add(Tenant(id=tenant, name=FIXTURE["company"], timezone="Europe/Moscow"))
    db.flush()
    operator = uuid5(tenant, "operator")
    db.add(
        Operator(
            id=operator,
            tenant_id=tenant,
            name="Редактор демо",
            token_digest=token_digest(finance_token(primary_token)),
        )
    )
    db.flush()

    def event(key, kind, account, days, **payload):
        return {
            "external_id": key,
            "event_type": kind,
            "schema_version": 1,
            "occurred_at": cut - timedelta(days=days),
            "account_ref": account,
            "payload": payload,
        }

    def history(name, kind, events):
        src = Integration(
            tenant_id=tenant,
            source=name,
            label=name,
            kind=kind,
            stale_after_hours=24,
            created_at=cut - timedelta(days=80),
        )
        db.add(src)
        db.flush()
        body = BatchInput(
            batch_id="fixture-history",
            mode="history",
            generation=1,
            final=True,
            attests_full_history=kind == "billing",
            events=events,
        )
        batch = enqueue(db, src, body)
        batch.received_at = cut - timedelta(hours=2)
        apply_page(db, src, batch, cut - timedelta(hours=1))

    crm = []
    usage = []
    for a in FIXTURE["accounts"]:
        key = a["key"]
        crm.extend(
            [
                event(
                    key + "-account",
                    "crm.account",
                    key,
                    70,
                    name=a["name"],
                    segment="Команда",
                ),
                event(
                    key + "-contact",
                    "crm.contact",
                    key,
                    69,
                    contact_ref=key + "-owner",
                    name="Ответственный",
                    email=key + "@example.test",
                    is_primary=True,
                ),
                event(
                    key + "-permission",
                    "crm.channel",
                    key,
                    68,
                    contact_ref=key + "-owner",
                    channel="email",
                    consent=True,
                ),
            ]
        )
        for i, days in enumerate([8, 5, 2, 2]):
            row = event(
                key + str(i),
                "usage.recorded",
                key,
                days,
                feature=a["feature"],
                result="completed" if i != 2 else "interrupted",
                duration_ms=850 + i * 10,
            )
            row["occurred_at"] += timedelta(minutes=i)
            usage.append(row)
    history("contacts", "crm", crm)
    for a in FIXTURE["accounts"]:
        key = a["key"]
        owner = db.get(AccountReference, (tenant, "contacts", key)).account_id
        for source in ("signals", "contracts"):
            link_account(db, tenant, source, key, owner, cut - timedelta(hours=1))
    history("signals", "usage", usage)
    renewed_history = []
    for number, days in enumerate([66, 36], 1):
        order = "archive-period-" + str(number)
        renewed_history.extend(
            [
                event(
                    order,
                    "billing.order",
                    "archive",
                    days,
                    order_ref=order,
                    product_ref="desk",
                    status="fulfilled",
                    subscription_ref="archive-desk",
                ),
                event(
                    order + "-payment",
                    "billing.payment",
                    "archive",
                    days,
                    order_ref=order,
                    payment_ref=order + "-payment",
                    status="succeeded",
                    amount_minor=100000,
                    currency="RUB",
                ),
            ]
        )
    history(
        "contracts",
        "billing",
        [
            *renewed_history,
            event(
                "archive-ended",
                "billing.subscription",
                "archive",
                6,
                subscription_ref="archive-desk",
                product_ref="desk",
                status="expired",
                ended_at=(cut - timedelta(days=6)).isoformat(),
                quantity=1,
                recurring_amount_minor=100000,
                currency="RUB",
                interval_unit="month",
                interval_count=1,
            ),
            event(
                "base-active",
                "billing.subscription",
                "sphere",
                40,
                subscription_ref="contract-s",
                product_ref="desk",
                status="active",
                quantity=1,
                recurring_amount_minor=100000,
                currency="RUB",
                interval_unit="month",
                interval_count=1,
            ),
            event(
                "order",
                "billing.order",
                "lighthouse",
                44,
                order_ref="edition-1",
                product_ref="edition",
                status="fulfilled",
                expected_second_purchase_at=(cut - timedelta(days=12)).isoformat(),
            ),
            event(
                "attempt",
                "billing.payment",
                "lighthouse",
                45,
                order_ref="edition-1",
                payment_ref="attempt-1",
                status="canceled",
                amount_minor=200000,
                currency="RUB",
            ),
            event(
                "payment",
                "billing.payment",
                "lighthouse",
                44,
                order_ref="edition-1",
                payment_ref="attempt-2",
                status="succeeded",
                amount_minor=200000,
                currency="RUB",
            ),
            event("partial", "billing.account_history", "grid", 8, complete=False),
        ],
    )
    source = library.register_source(
        db, tenant, SourceInput(key="releases", name="Релизы Бумажной линии")
    )
    library.register_feature(
        db, tenant, FeatureInput(key="export", name="Экспорт", terms=["экспорт"])
    )
    release = FIXTURE["release"]
    date = cut - timedelta(days=1)
    version = library.import_document(
        db,
        tenant,
        DocumentInput(
            source_id=source.id,
            external_id="columns",
            version={
                "key": "1.0",
                "title": release["title"],
                "body": release["quote"],
                "source_published_at": date,
            },
        ),
        date,
    )
    library.activate_version(db, tenant, version.id, None, date + timedelta(minutes=1))
    fact = db.scalar(
        select(Fact).where(Fact.tenant_id == tenant, Fact.version_id == version.id)
    )
    library.publish_fact(
        db,
        tenant,
        operator,
        fact.id,
        Publish(text=release["quote"], scope=Scope()),
        date + timedelta(minutes=2),
    )
    publish(
        db, tenant, PublishPolicy(expected_version=None, policy=FIXTURE["policy"]), cut
    )
    create_budget(
        db,
        tenant,
        BudgetInput(
            id=uuid5(tenant, "budget"),
            name="Декабрь",
            currency="RUB",
            limit_minor=100000,
        ),
        cut,
    )
