"""Each test owns one rollback-only transaction on migrated PostgreSQL."""

import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.data.demo import DEMO_TENANT, install
from src.data.demo_finance import DEMO_FINANCE_TENANT, finance_token, install_finance
from src.services.api import app
from src.services.database import engine, session, write_session
from src.services.finance.models import PolicyEdition
from src.services.identity import Operator, Tenant, token_digest


@pytest.fixture
def db() -> Iterator[Session]:
    with engine().connect() as conn:
        transaction = conn.begin()
        with Session(bind=conn, join_transaction_mode="create_savepoint") as unit:
            yield unit
        transaction.rollback()


@dataclass
class Workspaces:
    demo_id: UUID
    other_id: UUID
    demo: dict[str, str]
    other: dict[str, str]


@pytest.fixture
def owners(db: Session) -> Workspaces:
    demo_token, other_token = secrets.token_hex(24), secrets.token_hex(24)
    install(db, demo_token)
    other_id = uuid4()
    db.add(Tenant(id=other_id, name="Фиктивная вторая компания", timezone="UTC"))
    db.flush()
    db.add(
        Operator(
            tenant_id=other_id, name="Оператор", token_digest=token_digest(other_token)
        )
    )
    db.flush()
    return Workspaces(
        DEMO_TENANT,
        other_id,
        {"Authorization": f"Bearer {demo_token}"},
        {"Authorization": f"Bearer {other_token}"},
    )


@pytest.fixture
def api(db: Session):
    app.dependency_overrides[session] = lambda: db

    def write():
        with db.begin_nested():
            yield db

    app.dependency_overrides[write_session] = write
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.pop(session, None)
        app.dependency_overrides.pop(write_session, None)


@pytest.fixture
def finance(db):
    token = uuid4().hex
    install_finance(db, token)
    cut = db.scalar(
        select(PolicyEdition.published_at).where(
            PolicyEdition.tenant_id == DEMO_FINANCE_TENANT
        )
    )
    return {"Authorization": "Bearer " + finance_token(token)}, cut
