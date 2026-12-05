"""Tenant identity comes exclusively from the credential on the request."""

from dataclasses import dataclass
from hashlib import sha256
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import ForeignKey, String, UniqueConstraint, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .database import Base, session


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(160))
    timezone: Mapped[str] = mapped_column(String(64))


class Operator(Base):
    __tablename__ = "operators"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_operators_tenant_id_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    token_digest: Mapped[str] = mapped_column(String(64), unique=True)


@dataclass(frozen=True)
class Principal:
    operator_id: UUID
    operator_name: str
    tenant_id: UUID
    tenant_name: str
    timezone: str


def lock_tenant(db: Session, tenant_id: UUID):
    db.execute(select(Tenant.id).where(Tenant.id == tenant_id).with_for_update())


def token_digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


Db = Annotated[Session, Depends(session)]
bearer = HTTPBearer(auto_error=False)


def authenticate(
    request: Request,
    db: Db,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(bearer)],
) -> Principal:
    if credentials:
        row = db.execute(
            select(Operator, Tenant)
            .join(Tenant, Tenant.id == Operator.tenant_id)
            .where(Operator.token_digest == token_digest(credentials.credentials))
        ).one_or_none()
        if row:
            operator, tenant = row
            request.state.tenant_id = str(tenant.id)
            return Principal(
                operator.id, operator.name, tenant.id, tenant.name, tenant.timezone
            )
    raise HTTPException(
        401,
        "Требуется действующий ключ сотрудника.",
        headers={"WWW-Authenticate": "Bearer"},
    )


Current = Annotated[Principal, Depends(authenticate)]
