"""Install a second permitted channel and replay a check of the fictional demo ledger."""

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException

from ..services.finance.routes import Write
from ..services.identity import Current, lock_tenant
from ..services.integrations.contracts import BatchInput
from ..services.integrations.ingest import apply_page, batch_by_key, enqueue
from ..services.integrations.models import Integration
from .demo_finance import DEMO_FINANCE_TENANT

router = APIRouter(tags=["Демонстрационная компания"])


def install_sms(db, at):
    tenant = DEMO_FINANCE_TENANT
    source = db.get(Integration, (tenant, "contacts"))
    key = "campaign-demo-sms-v1"
    if batch_by_key(db, tenant, "contacts", key):
        return
    contact = {
        "contact_ref": "lighthouse-owner",
        "name": "Ответственный",
        "email": "lighthouse@example.test",
        "phone": "+12025550144",
        "is_primary": True,
    }
    events = [
        {
            "external_id": "campaign-sms-" + kind,
            "event_type": "crm." + kind,
            "schema_version": 1,
            "account_ref": "lighthouse",
            "occurred_at": at,
            "payload": p,
        }
        for kind, p in (
            ("contact", contact),
            (
                "channel",
                {"contact_ref": "lighthouse-owner", "channel": "sms", "consent": True},
            ),
        )
    ]
    batch = enqueue(db, source, BatchInput(batch_id=key, mode="update", events=events))
    apply_page(db, source, batch, at)


@router.post("/campaigns/demo/refresh-billing")
def refresh(owner: Current, db: Write):
    if owner.tenant_id != DEMO_FINANCE_TENANT:
        raise HTTPException(404, "Демонстрационный биллинг не найден.")
    lock_tenant(db, owner.tenant_id)
    now = datetime.now(UTC)
    source = db.get(Integration, (owner.tenant_id, "contracts"))
    # The fictional data source confirms zero new changes; real companies must sync their billing.
    key = "demo-check-" + now.strftime("%Y%m%d%H")
    if not batch_by_key(db, owner.tenant_id, "contracts", key):
        batch = enqueue(db, source, BatchInput(batch_id=key, mode="update", events=[]))
        apply_page(db, source, batch, now)
    return {"checked": True}
