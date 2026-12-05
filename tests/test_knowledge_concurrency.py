"""Both writers use actual PostgreSQL connections and the operator's HTTP credential."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from time import monotonic, sleep
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete, text
from sqlalchemy.orm import Session
from test_knowledge import ROOT, activate_and_approve, release

from src.services.accounts.models import Account, AccountReference
from src.services.api import app
from src.services.database import engine
from src.services.events.models import SourceEvent
from src.services.identity import Operator, Tenant, lock_tenant, token_digest
from src.services.knowledge import drafts, library
from src.services.knowledge.contracts import SaveDraft
from src.services.knowledge.models import (
    Document,
    DocumentVersion,
    EvidenceUse,
    Fact,
    Feature,
    Fragment,
    KnowledgeSource,
    OfferDraft,
)


def assert_waiting_on_this_transaction(db):
    blocker = text(
        """SELECT EXISTS (
            SELECT 1 FROM pg_locks waiter JOIN pg_locks holder USING (transactionid)
            WHERE NOT waiter.granted AND holder.granted AND holder.pid=pg_backend_pid()
        )"""
    )
    until = monotonic() + 4
    while monotonic() < until:
        if db.scalar(blocker):
            return
        sleep(0.02)
    raise AssertionError(
        "The other PostgreSQL connection did not reach the tenant's row lock"
    )


def test_withdrawal_serializes_with_both_orders_of_draft_preparation():
    tenant, account, operator = uuid4(), uuid4(), uuid4()
    token = uuid4().hex
    auth = {"Authorization": "Bearer " + token}
    at = datetime.now(UTC)
    with Session(engine()) as db, db.begin():
        db.add(Tenant(id=tenant, name="Параллельная проверка знаний", timezone="UTC"))
        db.flush()
        db.add_all(
            [
                Operator(
                    id=operator,
                    tenant_id=tenant,
                    name="Редактор",
                    token_digest=token_digest(token),
                ),
                Account(tenant_id=tenant, id=account, name="Аккаунт"),
            ]
        )
        db.flush()
        db.add_all(
            [
                AccountReference(
                    tenant_id=tenant,
                    account_id=account,
                    source="usage",
                    external_id="user",
                    linked_at=at,
                ),
                SourceEvent(
                    tenant_id=tenant,
                    source="usage",
                    account_ref="user",
                    external_id="exp",
                    category="usage",
                    event_type="usage.recorded",
                    schema_version=1,
                    occurred_at=at,
                    received_at=at,
                    available_at=at,
                    title="Экспорт",
                    description="",
                    payload={"feature": "export", "result": "completed"},
                ),
            ]
        )
    try:
        with TestClient(app) as api, ThreadPoolExecutor(max_workers=1) as pool:
            _, v1, f1, _ = release(api, auth, suffix="one")
            activate_and_approve(api, auth, v1, f1)
            _, v2, f2, _ = release(api, auth, suffix="two")
            activate_and_approve(api, auth, v2, f2)

            def request(path, body):
                return api.post(path, headers=auth, json=body)

            draft_id = uuid4()
            with Session(engine()) as db, db.begin():
                lock_tenant(db, tenant)
                drafts.save_draft(
                    db,
                    tenant,
                    account,
                    SaveDraft(draft_id=draft_id, fact_ids=[f1["id"]]),
                    datetime.now(UTC),
                )
                task = pool.submit(request, f"{ROOT}/facts/{f1['id']}/withdraw", {})
                assert_waiting_on_this_transaction(db)
            assert task.result(timeout=5).status_code == 200
            assert (
                api.get(f"{ROOT}/offer-drafts/{draft_id}", headers=auth).json()[
                    "status"
                ]
                == "needs_review"
            )
            rejected = uuid4()
            with Session(engine()) as db, db.begin():
                lock_tenant(db, tenant)
                library.withdraw_fact(db, tenant, UUID(f2["id"]), datetime.now(UTC))
                task = pool.submit(
                    request,
                    f"/api/v1/accounts/{account}/offer-drafts",
                    {"draft_id": str(rejected), "fact_ids": [f2["id"]]},
                )
                assert_waiting_on_this_transaction(db)
            assert task.result(timeout=5).status_code == 409
            assert (
                api.get(f"{ROOT}/offer-drafts/{rejected}", headers=auth).status_code
                == 404
            )
    finally:
        with Session(engine()) as db, db.begin():
            for model in (
                EvidenceUse,
                OfferDraft,
                Fact,
                Fragment,
                DocumentVersion,
                Document,
                Feature,
                KnowledgeSource,
                SourceEvent,
                AccountReference,
                Account,
                Operator,
            ):
                db.execute(delete(model).where(model.tenant_id == tenant))
            db.execute(delete(Tenant).where(Tenant.id == tenant))
