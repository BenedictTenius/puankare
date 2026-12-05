"""Install the fictional workspace from demo.json in a single transaction."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.data.demo_campaigns import install_sms
from src.data.demo_finance import install_finance
from src.data.demo_knowledge import install_knowledge
from src.services.accounts.models import Account, AccountReference, Contact
from src.services.billing.models import OrderOwner
from src.services.database import engine
from src.services.events.models import SourceEvent
from src.services.identity import Operator, Tenant, token_digest
from src.services.integrations.models import Integration

DEMO_TENANT = uuid5(NAMESPACE_URL, "urn:registr:demo:parus")


def demo_id(key: str) -> UUID:
    return uuid5(DEMO_TENANT, key)


def install(db: Session, operator_token: str) -> None:
    data = json.loads(Path(__file__).with_name("demo.json").read_text())

    # Stable primary keys make re-running the initializer additive. Existing rows,
    # including operator changes, keep their original values.
    def add(model, **values):
        stmt = (
            insert(model)
            .values(**values)
            .on_conflict_do_nothing(
                index_elements=list(model.__table__.primary_key.columns)
            )
        )
        db.execute(stmt)

    add(Tenant, id=DEMO_TENANT, name=data["company"], timezone=data["timezone"])
    add(
        Operator,
        id=demo_id("operator"),
        tenant_id=DEMO_TENANT,
        name=data["operator"],
        token_digest=token_digest(operator_token),
    )

    for source in data["sources"]:
        add(
            Integration,
            tenant_id=DEMO_TENANT,
            **source,
            created_at=min(
                datetime.fromisoformat(e["occurred_at"])
                for e in data["events"]
                if e["source"] == source["source"]
            ),
        )

    for account in data["accounts"]:
        code = account["code"]
        owner_id = demo_id(f"account:{code}")
        created = datetime.fromisoformat(account["created_at"])
        add(
            Account,
            id=owner_id,
            tenant_id=DEMO_TENANT,
            name=account["name"],
            segment=account["segment"],
            created_at=created,
        )
        for source, external_id in account["references"].items():
            add(
                AccountReference,
                tenant_id=DEMO_TENANT,
                account_id=owner_id,
                source=source,
                external_id=external_id,
                linked_at=created,
            )
        for contact in account["contacts"]:
            add(
                Contact,
                id=demo_id(f"contact:{contact['external_id']}"),
                tenant_id=DEMO_TENANT,
                account_id=owner_id,
                source="crm",
                **contact,
            )

    for event in data["events"]:
        raw = dict(event)
        occurred = datetime.fromisoformat(raw.pop("occurred_at"))
        received = occurred + timedelta(seconds=raw.pop("received_after_seconds", 5))
        add(
            SourceEvent,
            id=demo_id(f"event:{raw['source']}:{raw['external_id']}"),
            tenant_id=DEMO_TENANT,
            occurred_at=occurred,
            received_at=received,
            available_at=received,
            schema_version=1,
            **raw,
        )

        if raw["event_type"] == "order.paid":
            ref = db.get(
                AccountReference, (DEMO_TENANT, raw["source"], raw["account_ref"])
            )
            add(
                OrderOwner,
                tenant_id=DEMO_TENANT,
                order_ref=raw["payload"]["order_ref"],
                account_id=ref.account_id,
                linked_at=max(received, ref.linked_at),
            )

    install_knowledge(db, DEMO_TENANT, demo_id("operator"))
    install_finance(db, operator_token)
    install_sms(db, datetime.now(UTC))


if __name__ == "__main__":
    with Session(engine()) as db, db.begin():
        install(db, os.environ["REGISTR_DEMO_TOKEN"])
    print("Демонстрационное пространство готово.")
