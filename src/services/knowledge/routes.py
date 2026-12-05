from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..accounts.queries import find_account
from ..database import write_session
from ..identity import Current, Db, lock_tenant
from . import documents as catalog
from . import drafts, library
from .contracts import (
    Activate,
    Candidate,
    DocumentDetail,
    DocumentInput,
    DocumentPage,
    DraftPage,
    DraftView,
    EvidencePage,
    FactView,
    FeatureInput,
    FeaturePage,
    Publish,
    ReviewDraft,
    SaveDraft,
    SourceInput,
    SourcePage,
    SourceView,
    VersionDetail,
    VersionInput,
    VersionView,
)
from .evidence import account_evidence
from .models import Document, Feature, KnowledgeSource

router = APIRouter(tags=["База знаний"])
Page = Annotated[int, Query(ge=1, le=1_000_000)]
Size = Annotated[int, Query(ge=1, le=100)]
Search = Annotated[str, Query(max_length=200, pattern=r"^[^\x00]*$")]


def editorial_session(
    owner: Current, db: Annotated[Session, Depends(write_session, scope="function")]
):
    # Serialize selection with editorial changes and the integration worker.
    lock_tenant(db, owner.tenant_id)
    return db


Write = Annotated[Session, Depends(editorial_session, scope="function")]


def directory(db, model, tenant, page, size):
    query = select(model).where(model.tenant_id == tenant)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    return {
        "items": db.scalars(
            query.order_by(model.key).offset((page - 1) * size).limit(size)
        ).all(),
        "total": total,
    }


@router.get("/knowledge/sources")
def sources(owner: Current, db: Db, page: Page = 1, page_size: Size = 50) -> SourcePage:
    return directory(db, KnowledgeSource, owner.tenant_id, page, page_size)


@router.post("/knowledge/sources")
def create_source(owner: Current, db: Write, body: SourceInput) -> SourceView:
    return library.register_source(db, owner.tenant_id, body)


@router.get("/knowledge/features")
def features(
    owner: Current, db: Db, page: Page = 1, page_size: Size = 50
) -> FeaturePage:
    return directory(db, Feature, owner.tenant_id, page, page_size)


@router.post("/knowledge/features")
def create_feature(owner: Current, db: Write, body: FeatureInput) -> FeatureInput:
    return library.register_feature(db, owner.tenant_id, body)


@router.get("/knowledge/documents")
def documents(
    owner: Current,
    db: Db,
    q: Search = "",
    source_id: UUID | None = None,
    page: Page = 1,
    page_size: Size = 20,
) -> DocumentPage:
    return catalog.documents(db, owner.tenant_id, q, source_id, page, page_size)


@router.post("/knowledge/documents")
def import_document(owner: Current, db: Write, body: DocumentInput) -> VersionView:
    return catalog.version_view(
        library.import_document(db, owner.tenant_id, body, datetime.now(UTC))
    )


@router.get("/knowledge/documents/{doc_id}")
def document(
    doc_id: UUID, owner: Current, db: Db, page: Page = 1, page_size: Size = 20
) -> DocumentDetail:
    return catalog.document_detail(db, owner.tenant_id, doc_id, page, page_size)


@router.post("/knowledge/documents/{doc_id}/versions")
def import_version(
    doc_id: UUID, owner: Current, db: Write, body: VersionInput
) -> VersionView:
    doc = library.require(db, Document, owner.tenant_id, doc_id)
    return catalog.version_view(
        library.import_version(db, doc, body, datetime.now(UTC))
    )


@router.post("/knowledge/documents/{doc_id}/withdraw")
def withdraw_document(
    doc_id: UUID, owner: Current, db: Write, body: Activate
) -> DocumentDetail:
    library.withdraw_document(
        db, owner.tenant_id, doc_id, body.expected_active_id, datetime.now(UTC)
    )
    return catalog.document_detail(db, owner.tenant_id, doc_id, 1, 20)


@router.get("/knowledge/versions/{version_id}")
def version(
    version_id: UUID, owner: Current, db: Db, page: Page = 1, page_size: Size = 20
) -> VersionDetail:
    return catalog.version_detail(db, owner.tenant_id, version_id, page, page_size)


@router.post("/knowledge/versions/{version_id}/activate")
def activate(
    version_id: UUID, owner: Current, db: Write, body: Activate
) -> VersionView:
    return catalog.version_view(
        library.activate_version(
            db, owner.tenant_id, version_id, body.expected_active_id, datetime.now(UTC)
        )
    )


@router.post("/knowledge/versions/{version_id}/facts")
def candidate(version_id: UUID, owner: Current, db: Write, body: Candidate) -> FactView:
    return catalog.fact_view(
        library.add_candidate(db, owner.tenant_id, version_id, body)
    )


@router.post("/knowledge/facts/{fact_id}/publish")
def publish(fact_id: UUID, owner: Current, db: Write, body: Publish) -> FactView:
    return catalog.fact_view(
        library.publish_fact(
            db, owner.tenant_id, owner.operator_id, fact_id, body, datetime.now(UTC)
        )
    )


@router.post("/knowledge/facts/{fact_id}/withdraw")
def withdraw_fact(fact_id: UUID, owner: Current, db: Write) -> FactView:
    return catalog.fact_view(
        library.withdraw_fact(db, owner.tenant_id, fact_id, datetime.now(UTC))
    )


@router.get("/accounts/{account_id}/knowledge")
def evidence(
    account_id: UUID,
    owner: Current,
    db: Db,
    as_of: AwareDatetime | None = None,
    known_at: AwareDatetime | None = None,
    page: Page = 1,
    page_size: Size = 20,
) -> EvidencePage:
    find_account(db, owner.tenant_id, account_id)
    known_at = known_at or datetime.now(UTC)
    as_of = as_of or known_at
    start = (page - 1) * page_size
    items = []
    total = 0
    for item in account_evidence(db, owner.tenant_id, account_id, as_of, known_at):
        if start <= total < start + page_size:
            items.append(item)
        total += 1
    return EvidencePage(as_of=as_of, known_at=known_at, items=items, total=total)


@router.post("/accounts/{account_id}/offer-drafts")
def save_draft(
    account_id: UUID, owner: Current, db: Write, body: SaveDraft
) -> DraftView:
    at = datetime.now(UTC)
    saved = drafts.save_draft(db, owner.tenant_id, account_id, body, at)
    return drafts.draft_detail(db, owner.tenant_id, saved.id, 1, at)


@router.get("/accounts/{account_id}/offer-drafts")
def account_drafts(
    account_id: UUID, owner: Current, db: Db, page: Page = 1, page_size: Size = 20
) -> DraftPage:
    return drafts.list_drafts(
        db, owner.tenant_id, datetime.now(UTC), page, page_size, account_id=account_id
    )


@router.get("/knowledge/versions/{version_id}/dependents")
def dependents(
    version_id: UUID,
    owner: Current,
    db: Db,
    page: Page = 1,
    page_size: Size = 20,
    fact_id: UUID | None = None,
) -> DraftPage:
    return drafts.list_drafts(
        db,
        owner.tenant_id,
        datetime.now(UTC),
        page,
        page_size,
        version_id=version_id,
        fact_id=fact_id,
    )


@router.get("/knowledge/offer-drafts/{draft_id}")
def draft(
    draft_id: UUID,
    owner: Current,
    db: Db,
    revision: Annotated[int | None, Query(ge=1)] = None,
) -> DraftView:
    return drafts.draft_detail(
        db, owner.tenant_id, draft_id, revision, datetime.now(UTC)
    )


@router.post("/knowledge/offer-drafts/{draft_id}/review")
def review(draft_id: UUID, owner: Current, db: Write, body: ReviewDraft) -> DraftView:
    at = datetime.now(UTC)
    saved = drafts.review_draft(db, owner.tenant_id, draft_id, body, at)
    return drafts.draft_detail(db, owner.tenant_id, saved.id, saved.revision, at)
