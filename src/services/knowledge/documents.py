from sqlalchemy import exists, func, or_, select, true

from .contracts import (
    DocumentDetail,
    DocumentPage,
    DocumentRow,
    FactView,
    FragmentView,
    VersionDetail,
    VersionView,
)
from .library import require
from .models import Document, DocumentVersion, Fact, Fragment, KnowledgeSource


def version_view(obj):
    return VersionView.model_validate(obj, from_attributes=True)


def fact_view(obj):
    return FactView.model_validate(obj, from_attributes=True)


def document_query(tenant):
    version_filter = (
        DocumentVersion.tenant_id == Document.tenant_id,
        DocumentVersion.document_id == Document.id,
    )
    latest = (
        select(DocumentVersion.id.label("latest_version_id"), DocumentVersion.title)
        .where(*version_filter)
        .order_by(DocumentVersion.ordinal.desc())
        .limit(1)
        .lateral()
    )
    count = (
        select(func.count())
        .select_from(DocumentVersion)
        .where(*version_filter)
        .correlate(Document)
        .scalar_subquery()
    )
    active = (
        select(DocumentVersion.id)
        .where(
            *version_filter,
            DocumentVersion.activated_at.is_not(None),
            DocumentVersion.ended_at.is_(None),
        )
        .correlate(Document)
        .scalar_subquery()
    )
    return (
        select(
            Document.id,
            Document.source_id,
            KnowledgeSource.name.label("source_name"),
            Document.external_id,
            latest.c.title,
            count.label("version_count"),
            latest.c.latest_version_id,
            active.label("active_version_id"),
            Document.withdrawn_at,
        )
        .select_from(Document)
        .join(
            KnowledgeSource,
            (Document.tenant_id == KnowledgeSource.tenant_id)
            & (Document.source_id == KnowledgeSource.id),
        )
        .join(latest, true())
        .where(Document.tenant_id == tenant)
    )


def documents(db, tenant, q, source_id, page, size):
    query = document_query(tenant)
    if source_id:
        query = query.where(Document.source_id == source_id)
    if q:
        contains = exists().where(
            DocumentVersion.tenant_id == tenant,
            DocumentVersion.document_id == Document.id,
            or_(
                DocumentVersion.title.icontains(q, autoescape=True),
                DocumentVersion.body.icontains(q, autoescape=True),
            ),
        )
        query = query.where(
            or_(Document.external_id.icontains(q, autoescape=True), contains)
        )
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(
        query.order_by(Document.external_id, Document.id)
        .offset((page - 1) * size)
        .limit(size)
    ).mappings()
    return DocumentPage(items=[DocumentRow(**r) for r in rows], total=total)


def document_detail(db, tenant, doc_id, page, size):
    require(db, Document, tenant, doc_id)
    row = (
        db.execute(document_query(tenant).where(Document.id == doc_id)).mappings().one()
    )
    versions = db.scalars(
        select(DocumentVersion)
        .where(
            DocumentVersion.tenant_id == tenant, DocumentVersion.document_id == doc_id
        )
        .order_by(DocumentVersion.ordinal.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    return DocumentDetail(**row, versions=[version_view(v) for v in versions])


def version_detail(db, tenant, version_id, page, size):
    v = require(db, DocumentVersion, tenant, version_id)
    parts = db.scalars(
        select(Fragment)
        .where(Fragment.tenant_id == tenant, Fragment.version_id == version_id)
        .order_by(Fragment.number)
    )
    query = select(Fact).where(Fact.tenant_id == tenant, Fact.version_id == version_id)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    facts = db.scalars(
        query.order_by(Fact.fragment_no, Fact.feature_ref, Fact.id)
        .offset((page - 1) * size)
        .limit(size)
    )
    return VersionDetail(
        **version_view(v).model_dump(),
        total_facts=total,
        fragments=[FragmentView.model_validate(p, from_attributes=True) for p in parts],
        facts=[fact_view(f) for f in facts],
    )
