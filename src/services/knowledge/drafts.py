"""Transactional selection of knowledge for an offer and immutable revision history."""

from collections import defaultdict

from fastapi import HTTPException
from sqlalchemy import and_, func, null, select

from ..accounts.models import Account
from ..accounts.queries import find_account
from .contracts import DraftPage, DraftRow, DraftView, Evidence, MessageFact
from .evidence import account_evidence
from .library import require
from .models import DocumentVersion, EvidenceUse, Fact, OfferDraft


def selections(db, draft, revision):
    return db.scalars(
        select(EvidenceUse)
        .where(
            EvidenceUse.tenant_id == draft.tenant_id,
            EvidenceUse.draft_id == draft.id,
            EvidenceUse.revision == revision,
        )
        .order_by(EvidenceUse.fact_id)
    ).all()


def capture(db, draft, fact_ids, at):
    evidence = list(
        account_evidence(
            db, draft.tenant_id, draft.account_id, at, at, fact_ids=fact_ids
        )
    )
    if {e.fact_id for e in evidence} != set(fact_ids):
        raise HTTPException(
            409, "Набор оснований изменился. Откройте актуальные факты этого клиента."
        )
    db.add_all(
        [
            EvidenceUse(
                tenant_id=draft.tenant_id,
                draft_id=draft.id,
                revision=draft.revision,
                fact_id=e.fact_id,
                captured_at=at,
                snapshot=e.model_dump(mode="json"),
            )
            for e in evidence
        ]
    )
    db.flush()


def save_draft(db, tenant, account_id, body, at):
    find_account(db, tenant, account_id)
    draft = db.get(OfferDraft, (tenant, body.draft_id))
    if draft:
        if (
            draft.account_id != account_id
            or [s.fact_id for s in selections(db, draft, 1)] != body.fact_ids
        ):
            raise HTTPException(409, "Под этим ID уже сохранён другой выбор.")
        return draft
    draft = OfferDraft(
        tenant_id=tenant,
        id=body.draft_id,
        account_id=account_id,
        revision=1,
        created_at=at,
    )
    db.add(draft)
    db.flush()
    capture(db, draft, body.fact_ids, at)
    return draft


def review_draft(db, tenant, draft_id, body, at):
    draft = require(db, OfferDraft, tenant, draft_id)
    if (
        draft.revision == body.base_revision + 1
        and [s.fact_id for s in selections(db, draft, draft.revision)] == body.fact_ids
    ):
        return draft
    if draft.sent_at or draft.revision != body.base_revision:
        raise HTTPException(
            409, "Редакция изменилась или предложение отправлено. Обновите карточку."
        )
    draft.revision += 1
    draft.review_required_at, draft.review_reason = None, None
    capture(db, draft, body.fact_ids, at)
    return draft


def draft_rows(db, tenant, rows, at):
    # Revalidate the page in groups per account. Expiry and product changes may
    # require review even when no editor has explicitly withdrawn the document.
    candidates = [d for d, _, _ in rows if not d.sent_at and not d.review_required_at]
    by_draft = defaultdict(set)
    if candidates:
        selected = db.execute(
            select(EvidenceUse.draft_id, EvidenceUse.fact_id)
            .join(
                OfferDraft,
                and_(
                    OfferDraft.tenant_id == EvidenceUse.tenant_id,
                    OfferDraft.id == EvidenceUse.draft_id,
                    OfferDraft.revision == EvidenceUse.revision,
                ),
            )
            .where(
                OfferDraft.tenant_id == tenant,
                OfferDraft.id.in_([d.id for d in candidates]),
            )
        )
        for draft_id, fact_id in selected:
            by_draft[draft_id].add(fact_id)
    by_account = defaultdict(set)
    for d in candidates:
        by_account[d.account_id].update(by_draft[d.id])
    current = {
        account: {
            e.fact_id
            for e in account_evidence(db, tenant, account, at, at, fact_ids=ids)
        }
        for account, ids in by_account.items()
    }
    result = []
    for draft, name, linked_revision in rows:
        reason = draft.review_reason
        if draft.sent_at:
            status = "sent"
        elif draft.review_required_at:
            status = "needs_review"
        elif not by_draft[draft.id].issubset(current[draft.account_id]):
            status, reason = "needs_review", "applicability_changed"
        else:
            status = "prepared"
        result.append(
            DraftRow(
                id=draft.id,
                account_id=draft.account_id,
                account_name=name,
                revision=draft.revision,
                status=status,
                review_reason=reason,
                linked_revision=linked_revision,
            )
        )
    return result


def draft_detail(db, tenant, draft_id, revision, at):
    draft = require(db, OfferDraft, tenant, draft_id)
    account = find_account(db, tenant, draft.account_id)
    revision = revision or draft.revision
    snapshots = selections(db, draft, revision)
    if not snapshots:
        raise HTTPException(404, "Редакция черновика не найдена.")
    row = draft_rows(db, tenant, [(draft, account.name, None)], at)[0]
    items = [Evidence.model_validate(s.snapshot) for s in snapshots]
    message_facts = []
    if row.status == "prepared" and revision == draft.revision:
        message_facts = [
            MessageFact(
                fact_id=e.fact_id,
                statement=e.text,
                feature_ref=e.feature_ref,
                usage_result=e.usage.result,
                used_at=e.usage.occurred_at,
                scope=e.scope,
                valid_until=e.valid_until,
            )
            for e in items
        ]
    return DraftView(
        **row.model_dump(),
        viewed_revision=revision,
        captured_at=snapshots[0].captured_at,
        message_facts=message_facts,
        items=items,
    )


def list_drafts(
    db, tenant, at, page, size, *, account_id=None, version_id=None, fact_id=None
):
    if account_id:
        find_account(db, tenant, account_id)
    if version_id:
        require(db, DocumentVersion, tenant, version_id)
        if fact_id and require(db, Fact, tenant, fact_id).version_id != version_id:
            raise HTTPException(404, "Факт этой версии не найден.")
    base = (
        select(OfferDraft, Account.name)
        .join(
            Account,
            and_(
                Account.tenant_id == OfferDraft.tenant_id,
                Account.id == OfferDraft.account_id,
            ),
        )
        .where(OfferDraft.tenant_id == tenant)
    )
    if version_id:
        links = (
            select(
                EvidenceUse.draft_id,
                func.max(EvidenceUse.revision).label("linked_revision"),
            )
            .join(
                Fact,
                and_(
                    Fact.tenant_id == EvidenceUse.tenant_id,
                    Fact.id == EvidenceUse.fact_id,
                ),
            )
            .where(EvidenceUse.tenant_id == tenant, Fact.version_id == version_id)
        )
        if fact_id:
            links = links.where(Fact.id == fact_id)
        linked = links.group_by(EvidenceUse.draft_id).subquery()
        base = base.join(linked, linked.c.draft_id == OfferDraft.id).add_columns(
            linked.c.linked_revision
        )
    else:
        base = base.where(OfferDraft.account_id == account_id).add_columns(null())
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    rows = db.execute(
        base.order_by(OfferDraft.created_at.desc(), OfferDraft.id)
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return DraftPage(items=draft_rows(db, tenant, rows, at), total=total)
