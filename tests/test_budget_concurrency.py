"""Race a worker and a competing reservation on the last real PostgreSQL funds."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import delete
from sqlalchemy.orm import Session
from test_knowledge_concurrency import assert_waiting_on_this_transaction

from src.data.demo_finance import install_finance
from src.services.accounts.models import AccountReference
from src.services.database import Base, engine
from src.services.decisions.contracts import RunInput
from src.services.decisions.jobs import enqueue, process_decision
from src.services.finance.budget import create_budget, get_budget, reserve
from src.services.finance.contracts import BudgetInput
from src.services.identity import Tenant


def test_workers_and_direct_reservations_cannot_exceed_final_period_budget():
    tenant, budget = uuid4(), uuid4()
    cut = datetime.now(UTC) - timedelta(seconds=2)
    try:
        with Session(engine()) as db, db.begin():
            install_finance(db, uuid4().hex, tenant=tenant, cut=cut)
            account = db.get(AccountReference, (tenant, "contacts", "form")).account_id
            create_budget(
                db,
                tenant,
                BudgetInput(
                    id=budget,
                    name="Последние 50 рублей",
                    currency="RUB",
                    limit_minor=5000,
                ),
                cut,
            )
            ids = []
            for n in range(2):
                key = uuid4()
                ids.append(key)
                enqueue(
                    db,
                    tenant,
                    RunInput(
                        request_id=key,
                        account_id=account,
                        budget_id=budget,
                        as_of=cut,
                        known_at=cut,
                    ),
                    cut + timedelta(milliseconds=n),
                )

        def competitor():
            with Session(engine()) as db, db.begin():
                assert (
                    process_decision(db) is None
                )  # The first tenant is already being processed.
                try:
                    reserve(db, tenant, budget, ids[1], 5000, "RUB", datetime.now(UTC))
                except HTTPException as error:
                    return error.status_code
                return 200

        with ThreadPoolExecutor(max_workers=1) as pool:
            with Session(engine()) as db, db.begin():
                first = process_decision(db)
                assert first.id == ids[0] and first.result["action"] == "discount"
                competing = pool.submit(competitor)
                assert_waiting_on_this_transaction(db)
            assert competing.result(timeout=5) == 409
        with Session(engine()) as db, db.begin():
            next_offer = process_decision(db)
            assert next_offer.id == ids[1] and next_offer.result["action"] == "regular"
            b = get_budget(db, tenant, budget)
            assert b.reserved_minor == b.limit_minor == 5000 and b.spent_minor == 0
    finally:
        with Session(engine()) as db, db.begin():
            for table in reversed(Base.metadata.sorted_tables):
                if "tenant_id" in table.c:
                    db.execute(delete(table).where(table.c.tenant_id == tenant))
            db.execute(delete(Tenant).where(Tenant.id == tenant))
