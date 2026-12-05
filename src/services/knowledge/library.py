"""Immutable documents, literal candidate extraction and explicit editorial transitions."""

from datetime import datetime
from uuid import uuid5

from fastapi import HTTPException
from sqlalchemy import Select, exists, func, select, update
from sqlalchemy.orm import Session

from .contracts import (
    Candidate,
    DocumentInput,
    FeatureInput,
    Publish,
    SourceInput,
    VersionInput,
)
from .extraction import candidates, fragments
from .models import (
    Document,
    DocumentVersion,
    EvidenceUse,
    Fact,
    Feature,
    Fragment,
    KnowledgeSource,
    OfferDraft,
)


def require(db, model, tenant, key):
    obj = db.get(model, (tenant, key))
    if obj is None:
        raise HTTPException(404, "Запись не найдена.")
    return obj


def register_source(db, tenant, body: SourceInput):
    src = db.scalar(
        select(KnowledgeSource).where(
            KnowledgeSource.tenant_id == tenant, KnowledgeSource.key == body.key
        )
    )
    if src is None:
        src = KnowledgeSource(tenant_id=tenant, **body.model_dump())
        db.add(src)
        db.flush()
    elif src.name != body.name:
        raise HTTPException(409, "Такой код уже принадлежит другому источнику.")
    return src


def register_feature(db, tenant, body: FeatureInput):
    feature = db.get(Feature, (tenant, body.key))
    if feature is None:
        feature = Feature(tenant_id=tenant, **body.model_dump())
        db.add(feature)
        db.flush()
    elif (feature.name, feature.terms) != (body.name, body.terms):
        raise HTTPException(409, "Для этой функции уже зарегистрирован другой словарь.")
    return feature


def import_document(db, tenant, body: DocumentInput, at):
    require(db, KnowledgeSource, tenant, body.source_id)
    doc = db.scalar(
        select(Document).where(
            Document.tenant_id == tenant,
            Document.source_id == body.source_id,
            Document.external_id == body.external_id,
        )
    )
    if doc is None:
        doc = Document(
            tenant_id=tenant, source_id=body.source_id, external_id=body.external_id
        )
        db.add(doc)
        db.flush()
    return import_version(db, doc, body.version, at)


def import_version(db: Session, doc: Document, body: VersionInput, at: datetime):
    tenant = doc.tenant_id
    versions = select(DocumentVersion).where(
        DocumentVersion.tenant_id == tenant, DocumentVersion.document_id == doc.id
    )
    data = body.model_dump(exclude={"source_url"})
    data["source_url"] = str(body.source_url) if body.source_url else None
    previous = db.scalar(versions.where(DocumentVersion.key == body.key))
    if previous:
        if any(getattr(previous, k) != v for k, v in data.items()):
            raise HTTPException(
                409,
                "У этой версии уже есть другое содержимое. Укажите новый код версии.",
            )
        return previous
    if doc.withdrawn_at:
        raise HTTPException(409, "Документ отозван.")
    parts = fragments(body.body)
    if len(parts) > 250:
        raise HTTPException(422, "В одной версии допускается до 250 фрагментов.")
    ordinal = (
        db.scalar(
            select(func.max(DocumentVersion.ordinal)).where(
                DocumentVersion.tenant_id == tenant,
                DocumentVersion.document_id == doc.id,
            )
        )
        or 0
    ) + 1
    version = DocumentVersion(
        tenant_id=tenant, document_id=doc.id, ordinal=ordinal, imported_at=at, **data
    )
    db.add(version)
    db.flush()
    db.add_all(
        [
            Fragment(tenant_id=tenant, version_id=version.id, number=n, text=p)
            for n, p in enumerate(parts, 1)
        ]
    )
    db.flush()
    features = db.scalars(
        select(Feature).where(Feature.tenant_id == tenant).order_by(Feature.key)
    ).all()
    for count, (number, key, excerpt) in enumerate(candidates(parts, features), 1):
        if count > 2000:
            raise HTTPException(
                422,
                "Слишком много кандидатов. Разделите документ или уточните словарь.",
            )
        db.add(
            Fact(
                tenant_id=tenant,
                id=uuid5(version.id, f"{number}:{key}"),
                version_id=version.id,
                fragment_no=number,
                feature_ref=key,
                candidate_text=excerpt,
                scope=version.default_scope,
                valid_from=version.source_published_at,
            )
        )
    db.flush()
    return version


def active_version(db, doc):
    return db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.tenant_id == doc.tenant_id,
            DocumentVersion.document_id == doc.id,
            DocumentVersion.activated_at.is_not(None),
            DocumentVersion.ended_at.is_(None),
        )
    )


def invalidate(db, tenant, fact_ids, at, reason):
    """Only dependencies of the current, unsent revision need editorial review."""
    from ..decisions.lifecycle import flag_withdrawal

    fact_ids = list(db.scalars(fact_ids)) if isinstance(fact_ids, Select) else fact_ids
    flag_withdrawal(db, tenant, fact_ids)
    dependencies = exists().where(
        EvidenceUse.tenant_id == OfferDraft.tenant_id,
        EvidenceUse.draft_id == OfferDraft.id,
        EvidenceUse.revision == OfferDraft.revision,
        EvidenceUse.fact_id.in_(fact_ids),
    )
    db.execute(
        update(OfferDraft)
        .where(
            OfferDraft.tenant_id == tenant,
            OfferDraft.sent_at.is_(None),
            OfferDraft.review_required_at.is_(None),
            dependencies,
        )
        .values(review_required_at=at, review_reason=reason),
        execution_options={"synchronize_session": "fetch"},
    )


def close_version(db, version, at, reason):
    tenant = version.tenant_id
    facts = select(Fact.id).where(
        Fact.tenant_id == tenant, Fact.version_id == version.id
    )
    invalidate(db, tenant, facts, at, reason)
    db.execute(
        update(Fact)
        .where(
            Fact.tenant_id == tenant,
            Fact.version_id == version.id,
            Fact.withdrawn_at.is_(None),
        )
        .values(withdrawn_at=at, withdrawal_reason=reason)
    )
    version.ended_at, version.end_reason = at, reason
    db.flush()


def activate_version(db, tenant, version_id, expected_active_id, at):
    version = require(db, DocumentVersion, tenant, version_id)
    doc = require(db, Document, tenant, version.document_id)
    if doc.withdrawn_at or version.ended_at:
        raise HTTPException(409, "Закрытую версию нельзя ввести в действие.")
    if version.activated_at:
        return version
    if version.source_published_at > at:
        raise HTTPException(409, "Время публикации источника ещё не наступило.")
    current = active_version(db, doc)
    if (current.id if current else None) != expected_active_id or (
        current and current.ordinal >= version.ordinal
    ):
        raise HTTPException(
            409, "Действующая редакция изменилась. Откройте актуальную версию."
        )
    if current:
        close_version(db, current, at, "version_replaced")
    version.activated_at = at
    db.flush()
    return version


def withdraw_document(db, tenant, doc_id, expected_active_id, at):
    doc = require(db, Document, tenant, doc_id)
    if doc.withdrawn_at:
        return doc
    current = active_version(db, doc)
    if (current.id if current else None) != expected_active_id:
        raise HTTPException(
            409, "Действующая редакция изменилась. Проверьте документ перед отзывом."
        )
    open_versions = db.scalars(
        select(DocumentVersion).where(
            DocumentVersion.tenant_id == tenant,
            DocumentVersion.document_id == doc.id,
            DocumentVersion.ended_at.is_(None),
        )
    ).all()
    for version in open_versions:
        close_version(db, version, at, "document_withdrawn")
    doc.withdrawn_at = at
    db.flush()
    return doc


def add_candidate(db, tenant, version_id, body: Candidate):
    version = require(db, DocumentVersion, tenant, version_id)
    prev = db.get(Fact, (tenant, body.draft_id))
    if prev:
        if (
            prev.version_id,
            prev.fragment_no,
            prev.feature_ref,
            prev.candidate_text,
        ) != (version_id, body.fragment_no, body.feature_ref, body.text):
            raise HTTPException(409, "Этот ID кандидата уже имеет другое содержание.")
        return prev
    if (
        version.ended_at
        or require(db, Document, tenant, version.document_id).withdrawn_at
    ):
        raise HTTPException(409, "Версия закрыта для редакторских изменений.")
    require(db, Feature, tenant, body.feature_ref)
    fragment = db.get(Fragment, (tenant, version_id, body.fragment_no))
    if fragment is None or body.text not in fragment.text:
        raise HTTPException(422, "Цитата должна дословно входить в указанный фрагмент.")
    fact = Fact(
        tenant_id=tenant,
        id=body.draft_id,
        version_id=version_id,
        fragment_no=body.fragment_no,
        feature_ref=body.feature_ref,
        candidate_text=body.text,
        scope=version.default_scope,
        valid_from=version.source_published_at,
    )
    db.add(fact)
    db.flush()
    return fact


def publish_fact(db, tenant, operator_id, fact_id, body: Publish, at):
    fact = require(db, Fact, tenant, fact_id)
    version = require(db, DocumentVersion, tenant, fact.version_id)
    if not version.activated_at or version.ended_at or fact.withdrawn_at:
        raise HTTPException(
            409,
            "Публикация возможна только для действующей версии и открытого кандидата.",
        )
    since = body.valid_from or version.source_published_at
    if body.valid_until is not None and body.valid_until <= since:
        raise HTTPException(422, "Конец периода должен быть позже начала.")
    fragment = db.get(Fragment, (tenant, version.id, fact.fragment_no))
    if body.text not in fragment.text:
        raise HTTPException(
            422, "Подтверждённый текст должен дословно входить в исходный фрагмент."
        )
    scope = body.scope.model_dump()
    for dimension, allowed in version.default_scope.items():
        if allowed and (
            not scope[dimension] or not set(scope[dimension]).issubset(allowed)
        ):
            raise HTTPException(
                422, "Область факта должна укладываться в ограничения документа."
            )
    values = (body.text, scope, since, body.valid_until)
    if fact.approved_at:
        if (
            fact.approved_text,
            fact.scope,
            fact.valid_from,
            fact.valid_until,
        ) != values:
            raise HTTPException(
                409,
                "Подтверждённый факт неизменяем. Для изменения создайте другой кандидат.",
            )
        return fact
    fact.approved_text, fact.scope, fact.valid_from, fact.valid_until = values
    fact.approved_at, fact.approved_by = at, operator_id
    db.flush()
    return fact


def withdraw_fact(db, tenant, fact_id, at):
    fact = require(db, Fact, tenant, fact_id)
    if not fact.withdrawn_at:
        fact.withdrawn_at, fact.withdrawal_reason = at, "fact_withdrawn"
        invalidate(db, tenant, [fact.id], at, "fact_withdrawn")
        db.flush()
    return fact
