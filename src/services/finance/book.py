from fastapi import HTTPException
from sqlalchemy import select

from .contracts import Edition, Policy
from .models import PolicyEdition


def edition(row):
    return Edition(
        id=row.id,
        published_at=row.published_at,
        effective_from=row.effective_from,
        policy=Policy.model_validate(row.body),
    )


def published(db, tenant):
    return (
        select(PolicyEdition)
        .where(PolicyEdition.tenant_id == tenant)
        .order_by(PolicyEdition.published_at.desc(), PolicyEdition.id.desc())
    )


def edition_at(db, tenant, as_of, known_at):
    return db.scalar(
        published(db, tenant)
        .where(
            PolicyEdition.effective_from <= as_of,
            PolicyEdition.published_at <= known_at,
        )
        .order_by(None)
        .order_by(
            PolicyEdition.effective_from.desc(),
            PolicyEdition.published_at.desc(),
            PolicyEdition.id.desc(),
        )
        .limit(1)
    )


def publish(db, tenant, body, at):
    current = db.scalar(published(db, tenant).limit(1))
    value = body.policy.model_dump(mode="json")
    previous = db.scalar(
        published(db, tenant).where(PolicyEdition.version == body.policy.version)
    )
    if previous:
        if previous.body != value or (
            body.effective_from is not None
            and previous.effective_from != body.effective_from
        ):
            raise HTTPException(409, "Эта версия уже содержит другие условия.")
        return previous
    if (current.version if current else None) != body.expected_version:
        raise HTTPException(
            409, "Редакция изменилась. Проверьте последнюю опубликованную версию."
        )
    obj = PolicyEdition(
        tenant_id=tenant,
        version=body.policy.version,
        published_at=at,
        effective_from=body.effective_from or at,
        body=value,
    )
    db.add(obj)
    db.flush()
    return obj
