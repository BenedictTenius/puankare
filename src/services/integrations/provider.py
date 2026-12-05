"""A worker reads a provider page outside the DB transaction, then submits it to the common inbox."""

import os
import ssl
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import DecimalException
from importlib import import_module
from pathlib import Path
from urllib.error import HTTPError, URLError
from uuid import UUID, uuid4

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from ..database import engine
from ..identity import lock_tenant
from .ingest import batch_by_key, enqueue
from .mappings import ImportConflict
from .models import Integration, ProviderScan
from .yookassa import delivery_key, pull_page, verify_tools


def credential_path(tenant: UUID, source: str) -> Path:
    return (
        Path(os.environ.get("REGISTR_SECRETS_DIR", "/var/lib/registr/secrets"))
        / str(tenant)
        / source
    )


def save_credential(tenant: UUID, source: str, secret: str):
    target = credential_path(tenant, source)
    target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=target.parent, delete=False) as out:
        try:
            out.write(secret)
            out.flush()
            os.fsync(out.fileno())
            os.replace(out.name, target)
        finally:
            Path(out.name).unlink(missing_ok=True)


@dataclass(frozen=True)
class ReadPage:
    tenant_id: UUID
    source: str
    generation: int
    lease_id: UUID
    cursor: str | None
    started_at: datetime
    attest: bool


def start_scan(db, src, generation, attest):
    old = db.get(ProviderScan, (src.tenant_id, src.source, generation))
    if old:
        if old.attests_full_history != attest:
            raise ImportConflict("Для этого обхода уже заданы другие условия полноты.")
        return old
    if src.adapter != "yookassa_mcp" or generation != src.generation:
        raise ImportConflict(
            "Для запуска нужен MCP-источник и его текущий номер обхода."
        )
    if not credential_path(src.tenant_id, src.source).is_file():
        raise ImportConflict("Сначала сохраните MCP-токен этого источника.")
    job = ProviderScan(
        tenant_id=src.tenant_id,
        source=src.source,
        generation=generation,
        attests_full_history=attest,
    )
    db.add(job)
    db.flush()
    return job


def claim(db, at):
    scan = db.scalar(
        select(ProviderScan)
        .where(
            or_(
                ProviderScan.state == "queued",
                and_(ProviderScan.state == "reading", ProviderScan.lease_until <= at),
            )
        )
        .order_by(ProviderScan.started_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if scan is None:
        return None
    src = db.get(Integration, (scan.tenant_id, scan.source))
    if src.generation != scan.generation:
        scan.state, scan.completed_at = "complete", at
        return None
    processed = batch_by_key(
        db, src.tenant_id, src.source, delivery_key(scan.generation, src.cursor)
    )
    if processed:
        if processed.state == "failed":
            scan.state, scan.error = (
                "failed",
                "Ошибка в пакете провайдера. Откройте пакет для исправления.",
            )
        return None
    scan.state, scan.lease_id, scan.lease_until = (
        "reading",
        uuid4(),
        at + timedelta(minutes=3),
    )
    return ReadPage(
        src.tenant_id,
        src.source,
        scan.generation,
        scan.lease_id,
        src.cursor,
        scan.started_at,
        scan.attests_full_history,
    )


# Keep the verified transport and endpoint shared with the repository's MCP skill.
client_module = import_module("skills.yookassa-mcp.scripts.mcp_client")


class ReadClient(client_module.Client):
    """Retry transient transport failures only for the two read operations used by a scan."""

    def request(self, method, params=None, notification=False):
        if method == "tools/call" and (params or {}).get("name") not in {
            "get_payments",
            "get_refunds",
        }:
            raise ValueError(
                "Этот адаптер поддерживает только чтение платежей и возвратов."
            )
        if method not in {
            "initialize",
            "notifications/initialized",
            "tools/list",
            "tools/call",
        }:
            raise ValueError("Метод не поддерживается платёжным адаптером.")
        for attempt in range(5):
            try:
                return super().request(method, params, notification)
            except client_module.MCPError as exc:
                cause = exc.__cause__
                reason = cause.reason if isinstance(cause, URLError) else cause
                if (
                    isinstance(cause, HTTPError)
                    or isinstance(reason, ssl.SSLCertVerificationError)
                    or not isinstance(reason, OSError)
                    or attempt == 4
                ):
                    raise
                time.sleep(0.25 * (attempt + 1))


def fetch_remote(task):
    token = credential_path(task.tenant_id, task.source).read_text().strip()
    client = ReadClient(token, timeout=6)
    client.initialize()
    verify_tools(client.tools())
    return pull_page(client, task.generation, task.cursor, task.started_at, task.attest)


def finish(db, task, page, error):
    lock_tenant(db, task.tenant_id)
    scan = db.get(
        ProviderScan,
        (task.tenant_id, task.source, task.generation),
        with_for_update=True,
    )
    if scan.lease_id != task.lease_id:
        return
    src = db.get(Integration, (task.tenant_id, task.source))
    scan.lease_id, scan.lease_until = None, None
    if src.generation != task.generation or src.cursor != task.cursor:
        scan.state = "queued"
        return
    if error is None:
        try:
            enqueue(db, src, page)
        except ImportConflict as exc:
            error = str(exc)
    if error:
        scan.state, scan.error = "failed", error
    else:
        scan.state, scan.error = "queued", None


def run_provider_step():
    with Session(engine()) as db, db.begin():
        task = claim(db, datetime.now(UTC))
    if task is None:
        return False
    page, error = None, None
    try:
        page = fetch_remote(task)
    except (
        client_module.MCPError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        DecimalException,
    ) as exc:
        # A provider may include credentials, descriptions or addresses in errors.
        cause = exc.__cause__
        if isinstance(cause, HTTPError):
            reason = f"HTTP {cause.code}"
        elif isinstance(cause, URLError):
            reason = type(cause.reason).__name__
        else:
            reason = type(cause or exc).__name__
        error = f"Сбой чтения MCP ({reason}). Проверьте подключение и повторите с сохранённого курсора."
    with Session(engine()) as db, db.begin():
        finish(db, task, page, error)
    return True
