"""PostgreSQL owns the inbox. Stopping a worker rolls its uncommitted page back."""

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from ..campaigns.service import process_member, tick
from ..delivery.outbox import dispatch_one, deliver_local
from ..database import engine
from ..decisions.jobs import process_decision
from ..decisions.lifecycle import process_settlement
from .ingest import process_one
from .provider import run_provider_step

log = logging.getLogger("registr.import")


def consume_page():
    with Session(engine()) as db, db.begin():
        batch = process_one(db)
        if batch is None:
            return False
        entry = {
            "event": "import_batch",
            "tenant_id": str(batch.tenant_id),
            "job_id": str(batch.id),
            "state": batch.state,
            "added": batch.added,
            "duplicates": batch.duplicates,
        }
    log.info(json.dumps(entry))
    return True


def consume_decision(*, settlement=False):
    with Session(engine()) as db, db.begin():
        row = (
            process_settlement(db, datetime.now(UTC))
            if settlement
            else process_decision(db)
        )
        if row is None:
            return False
        entry = {
            "event": "commercial_settlement" if settlement else "commercial_decision",
            "offer_state": row.offer_state,
            "tenant_id": str(row.tenant_id),
            "decision_id": str(row.id),
            "state": row.state,
        }
    log.info(json.dumps(entry))
    return True


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # A slow provider handshake must not hold up already received pages.
    # Each execution lane creates and closes its own DB sessions.
    tasks = (run_provider_step, process_member, dispatch_one)
    with ThreadPoolExecutor(
        max_workers=len(tasks), thread_name_prefix="worker"
    ) as pool:
        futures = {}
        while True:
            try:
                for task in tasks:
                    previous = futures.get(task)
                    if previous is None or previous.done():
                        if previous is not None and previous.exception():
                            log.error(
                                json.dumps(
                                    {
                                        "event": "worker_retry",
                                        "task": task.__name__,
                                        "type": type(previous.exception()).__name__,
                                    }
                                )
                            )
                        futures[task] = pool.submit(task)
                consume_page()
                consume_decision()
                consume_decision(settlement=True)
                with Session(engine()) as db, db.begin():
                    tick(db, datetime.now(UTC))
                with Session(engine()) as db, db.begin():
                    deliver_local(db, datetime.now(UTC))
                time.sleep(0.35)
            except OperationalError as error:
                log.warning(
                    json.dumps(
                        {"event": "database_retry", "type": type(error).__name__}
                    )
                )
                time.sleep(2)


if __name__ == "__main__":
    main()
