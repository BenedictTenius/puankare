from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Security
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..accounts.queries import find_account
from ..database import write_session
from ..decisions.lifecycle import schedule_billing_review
from ..events.models import SourceEvent
from ..events.ownership import order_key, owner_key, with_owner
from ..identity import Current, Db, authenticate, bearer, lock_tenant, token_digest
from .contracts import (
    BatchInput,
    ExternalId,
    PaymentLinkInput,
    ReferenceInput,
    SourceCreate,
    SourceName,
)
from .ingest import batch_by_key, checkpoint, enqueue
from .mappings import (
    ImportConflict,
    link_account,
    link_order,
    link_payment,
    reconcile_orders,
    refresh_crm,
)
from .models import ImportBatch, Integration, ProviderScan
from .provider import credential_path, save_credential, start_scan

router = APIRouter(tags=["Интеграции"])
WriteDb = Annotated[Session, Depends(write_session, scope="function")]
Page = Annotated[int, Query(ge=1, le=1_000_000)]
Size = Annotated[int, Query(ge=1, le=100)]


def lookup(db, tenant_id, source):
    src = db.get(Integration, (tenant_id, source))
    if src is None:
        raise HTTPException(404, "Источник не найден.")
    return src


def source_access(
    source: SourceName,
    db: Db,
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(bearer)],
    integration_key: Annotated[
        str | None, Header(alias="X-Integration-Key", max_length=512)
    ] = None,
) -> UUID:
    if integration_key is not None:
        row = db.scalar(
            select(Integration).where(
                Integration.key_digest == token_digest(integration_key)
            )
        )
        if not row:
            raise HTTPException(401, "Недействительный ключ интеграции.")
        if row.source != source:
            raise HTTPException(404, "Источник не найден.")
        request.state.tenant_id = str(row.tenant_id)
        return row.tenant_id
    return authenticate(request, db, credentials).tenant_id


SourceTenant = Annotated[UUID, Depends(source_access)]


class ScanView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    state: str
    generation: int
    attests_full_history: bool
    error: str | None


class SourceView(BaseModel):
    source: str
    label: str
    kind: str
    adapter: str
    generation: int
    cursor: str | None
    history_complete_at: datetime | None
    coverage_confirmed_at: datetime | None
    last_success_at: datetime | None
    stale: bool
    credential_set: bool
    scan: ScanView | None
    queued: int
    failed: int


def describe(db, src):
    states = dict(
        db.execute(
            select(ImportBatch.state, func.count())
            .where(
                ImportBatch.tenant_id == src.tenant_id,
                ImportBatch.source == src.source,
                ImportBatch.state.in_(["failed", "queued"]),
            )
            .group_by(ImportBatch.state)
        ).all()
    )
    stale = bool(
        src.last_success_at
        and src.last_success_at + timedelta(hours=src.stale_after_hours)
        < datetime.now(UTC)
    )
    latest_scan = (
        db.scalar(
            select(ProviderScan)
            .where(
                ProviderScan.tenant_id == src.tenant_id,
                ProviderScan.source == src.source,
            )
            .order_by(ProviderScan.generation.desc())
            .limit(1)
        )
        if src.adapter == "yookassa_mcp"
        else None
    )
    return SourceView(
        credential_set=src.adapter == "yookassa_mcp"
        and credential_path(src.tenant_id, src.source).is_file(),
        scan=ScanView.model_validate(latest_scan) if latest_scan else None,
        **{
            key: getattr(src, key)
            for key in (
                "source",
                "label",
                "kind",
                "adapter",
                "generation",
                "cursor",
                "history_complete_at",
                "coverage_confirmed_at",
                "last_success_at",
            )
        },
        stale=stale,
        queued=states.get("queued", 0),
        failed=states.get("failed", 0),
    )


class BatchView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    batch_id: str
    state: str
    received_at: datetime
    applied_at: datetime | None
    error: str | None
    added: int
    duplicates: int


@router.get("/integrations")
def list_sources(
    owner: Current, db: Db, page: Page = 1, page_size: Size = 30
) -> list[SourceView]:
    rows = db.scalars(
        select(Integration)
        .where(Integration.tenant_id == owner.tenant_id)
        .order_by(Integration.source)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return [describe(db, src) for src in rows]


@router.post("/integrations")
def register(body: SourceCreate, owner: Current, db: WriteDb) -> SourceView:
    lock_tenant(db, owner.tenant_id)
    values = body.model_dump(exclude={"integration_key"})
    digest = (
        token_digest(body.integration_key.get_secret_value())
        if body.integration_key
        else None
    )
    src = db.get(Integration, (owner.tenant_id, body.source))
    if src:
        if (
            any(getattr(src, k) != v for k, v in values.items())
            or digest != src.key_digest
        ):
            raise ImportConflict(
                "Источник с этим кодом уже зарегистрирован с другими параметрами."
            )
    else:
        if digest and db.scalar(
            select(Integration.source).where(Integration.key_digest == digest)
        ):
            raise ImportConflict("Этот ключ интеграции уже используется.")
        src = Integration(tenant_id=owner.tenant_id, key_digest=digest, **values)
        try:
            with db.begin_nested():
                db.add(src)
                db.flush()
        except IntegrityError:
            raise ImportConflict("Источник или ключ уже зарегистрирован.") from None
    return describe(db, src)


@router.get("/integrations/{source}")
def get_source(source: SourceName, tenant: SourceTenant, db: Db) -> SourceView:
    return describe(db, lookup(db, tenant, source))


@router.post("/integrations/{source}/batches", status_code=202)
def submit(
    source: SourceName, body: BatchInput, tenant: SourceTenant, db: WriteDb
) -> BatchView:
    lock_tenant(db, tenant)
    return BatchView.model_validate(enqueue(db, lookup(db, tenant, source), body))


@router.get("/integrations/{source}/batches")
def list_batches(
    source: SourceName,
    tenant: SourceTenant,
    db: Db,
    page: Page = 1,
    page_size: Size = 20,
) -> list[BatchView]:
    lookup(db, tenant, source)
    return list(
        db.scalars(
            select(ImportBatch)
            .where(ImportBatch.tenant_id == tenant, ImportBatch.source == source)
            .order_by(ImportBatch.received_at.desc(), ImportBatch.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )


@router.get("/integrations/{source}/batches/by-key")
def get_batch(
    source: SourceName, batch_id: str, tenant: SourceTenant, db: Db
) -> BatchView:
    batch = batch_by_key(db, tenant, source, batch_id)
    if batch is None:
        raise HTTPException(404, "Пакет не найден.")
    return BatchView.model_validate(batch)


@router.get("/integrations/{source}/batches/{batch_uuid}")
def read_batch(
    source: SourceName, batch_uuid: UUID, tenant: SourceTenant, db: Db
) -> BatchView:
    batch = db.scalar(
        select(ImportBatch).where(
            ImportBatch.tenant_id == tenant,
            ImportBatch.source == source,
            ImportBatch.id == batch_uuid,
        )
    )
    if batch is None:
        raise HTTPException(404, "Пакет не найден.")
    return BatchView.model_validate(batch)


@router.post("/integrations/{source}/batches/{batch_uuid}/retry")
def retry(
    source: SourceName, batch_uuid: UUID, owner: Current, db: WriteDb
) -> BatchView:
    lock_tenant(db, owner.tenant_id)
    src = lookup(db, owner.tenant_id, source)
    batch = db.scalar(
        select(ImportBatch).where(
            ImportBatch.tenant_id == owner.tenant_id,
            ImportBatch.source == source,
            ImportBatch.id == batch_uuid,
        )
    )
    if not batch:
        raise HTTPException(404, "Пакет не найден.")
    if batch.state == "failed":
        checkpoint(src, BatchInput.model_validate(batch.body))
        batch.state = "queued"
        db.flush()
    return BatchView.model_validate(batch)


@router.post("/integrations/{source}/account-links")
def set_reference(
    source: SourceName, body: ReferenceInput, owner: Current, db: WriteDb
) -> ReferenceInput:
    tenant = owner.tenant_id
    lock_tenant(db, tenant)
    lookup(db, tenant, source)
    find_account(db, tenant, body.account_id)
    at = datetime.now(UTC)
    link_account(db, tenant, source, body.external_id, body.account_id, at)
    refresh_crm(db, tenant, source, body.external_id)
    reconcile_orders(db, tenant, source, at, account_ref=body.external_id)
    schedule_billing_review(db, tenant, at)
    return body


@router.post("/integrations/{source}/payment-links")
def set_payment_order(
    source: SourceName, body: PaymentLinkInput, owner: Current, db: WriteDb
) -> PaymentLinkInput:
    tenant = owner.tenant_id
    lock_tenant(db, tenant)
    src = lookup(db, tenant, source)
    if src.kind not in ("billing", "combined"):
        raise ImportConflict("Для такой связи нужен платёжный источник.")
    at = datetime.now(UTC)
    if body.account_id:
        find_account(db, tenant, body.account_id)
        link_order(db, tenant, body.order_ref, body.account_id, at)
    link_payment(db, tenant, source, body.payment_ref, body.order_ref, at)
    reconcile_orders(db, tenant, source, at, payment_ref=body.payment_ref)
    schedule_billing_review(db, tenant, at)
    return body


class Unmapped(BaseModel):
    external_id: str
    account_ref: str | None
    order_ref: str | None
    payment_ref: str | None


@router.get("/integrations/{source}/unmapped")
def unmapped(
    source: SourceName, owner: Current, db: Db, page: Page = 1, page_size: Size = 25
) -> list[Unmapped]:
    lookup(db, owner.tenant_id, source)
    pay = SourceEvent.payload["payment_ref"].astext
    query = (
        with_owner(
            select(
                SourceEvent.external_id,
                SourceEvent.account_ref,
                order_key().label("order_ref"),
                pay.label("payment_ref"),
            ).select_from(SourceEvent)
        )
        .where(
            SourceEvent.tenant_id == owner.tenant_id,
            SourceEvent.source == source,
            or_(owner_key().is_(None), pay.is_not(None) & order_key().is_(None)),
        )
        .order_by(SourceEvent.occurred_at.desc(), SourceEvent.id)
    )
    return [
        Unmapped(**row)
        for row in db.execute(
            query.offset((page - 1) * page_size).limit(page_size)
        ).mappings()
    ]


class ProviderCredential(BaseModel):
    token: SecretStr = Field(min_length=8, max_length=8192)


@router.post("/integrations/{source}/mcp-credential")
def credential(
    source: SourceName, body: ProviderCredential, owner: Current, db: WriteDb
) -> dict[str, bool]:
    lock_tenant(db, owner.tenant_id)
    src = lookup(db, owner.tenant_id, source)
    if src.adapter != "yookassa_mcp":
        raise ImportConflict("Выберите источник с адаптером ЮKassa MCP.")
    save_credential(owner.tenant_id, source, body.token.get_secret_value())
    return {"configured": True}


class ScanRequest(BaseModel):
    generation: int = Field(ge=1)
    attests_full_history: bool = False


@router.post("/integrations/{source}/scans")
def begin_scan(
    source: SourceName, body: ScanRequest, owner: Current, db: WriteDb
) -> ScanView:
    lock_tenant(db, owner.tenant_id)
    return ScanView.model_validate(
        start_scan(
            db,
            lookup(db, owner.tenant_id, source),
            body.generation,
            body.attests_full_history,
        )
    )


@router.post("/integrations/{source}/scans/{generation}/retry")
def retry_scan(
    source: SourceName, generation: int, owner: Current, db: WriteDb
) -> ScanView:
    lock_tenant(db, owner.tenant_id)
    job = db.get(
        ProviderScan, (owner.tenant_id, source, generation), with_for_update=True
    )
    if not job:
        raise HTTPException(404, "Обход не найден.")
    if job.state == "failed":
        job.state, job.error = "queued", None
    return ScanView.model_validate(job)


class OrderLinkInput(BaseModel):
    order_ref: ExternalId
    account_id: UUID


@router.post("/integrations/{source}/order-links")
def set_order_owner(
    source: SourceName, body: OrderLinkInput, owner: Current, db: WriteDb
) -> OrderLinkInput:
    tenant = owner.tenant_id
    lock_tenant(db, tenant)
    src = lookup(db, tenant, source)
    if src.kind not in ("billing", "combined"):
        raise ImportConflict("Для такой связи нужен платёжный источник.")
    find_account(db, tenant, body.account_id)
    at = datetime.now(UTC)
    link_order(db, tenant, body.order_ref, body.account_id, at)
    reconcile_orders(db, tenant, source, at, order_ref=body.order_ref)
    schedule_billing_review(db, tenant, at)
    return body
