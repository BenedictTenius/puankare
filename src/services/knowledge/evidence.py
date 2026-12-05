"""Retrieve permissible claims and their proof at an explicit two-clock cut."""

from collections import defaultdict
from collections.abc import Callable, Collection, Iterator
from datetime import datetime
from functools import cache
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, defer

from ..billing.profile import account_ledger, visible_billing_events
from ..events.models import SourceEvent
from ..events.ownership import directly_owned_events
from .contracts import Evidence, Scope, ScopeProof, UsageProof
from .contracts import scope_matches as matches
from .models import Document, DocumentVersion, Fact, Fragment, KnowledgeSource


def observations(db, tenant, account, as_of, known_at):
    base = directly_owned_events(tenant, account, as_of, known_at).where(
        SourceEvent.category == "usage", SourceEvent.schema_version == 1
    )
    feature = SourceEvent.payload["feature"].astext
    env = SourceEvent.payload["environment_ref"].astext
    latest = (SourceEvent.occurred_at.desc(), SourceEvent.external_id.desc())
    uses = db.scalars(
        base.where(
            func.jsonb_typeof(SourceEvent.payload["feature"]) == "string",
            or_(
                env.is_(None),
                func.jsonb_typeof(SourceEvent.payload["environment_ref"]) == "string",
            ),
            SourceEvent.payload["result"].astext.in_(
                ["completed", "interrupted", "failed"]
            ),
        )
        .distinct(feature, SourceEvent.source, env)
        .order_by(feature, SourceEvent.source, env, *latest)
    )
    by_feature = defaultdict(list)
    for event in uses:
        by_feature[event.payload["feature"]].append(event)
    for group in by_feature.values():
        group.sort(key=lambda e: (e.occurred_at, e.source, e.external_id), reverse=True)
    environments = db.scalars(
        base.where(
            SourceEvent.event_type == "usage.environment",
            SourceEvent.import_batch_id.is_not(None),
            env.is_not(None),
        )
        .distinct(SourceEvent.source, env)
        .order_by(SourceEvent.source, env, *latest)
    )
    return by_feature, {
        (e.source, e.payload["environment_ref"]): e
        for e in environments
        if e.payload["active"]
    }


def purchased_products(db, tenant, account, as_of, known_at):
    ledger = account_ledger(
        db, visible_billing_events(tenant, as_of, known_at), account
    )
    proofs = []
    for (_, ref), event in sorted(ledger.subscription_events.items()):
        if event.payload["status"] == "active":
            proofs.append(
                ScopeProof(
                    kind="subscription",
                    reference=ref,
                    product_ref=event.payload["product_ref"],
                    event_ids=[event.id],
                )
            )
    for order in ledger.orders:
        if order.retained_purchase and order.product_ref:
            proofs.append(
                ScopeProof(
                    kind="order",
                    reference=order.order_ref,
                    product_ref=order.product_ref,
                    event_ids=[e.id for e in ledger.order_events[order.order_ref]],
                )
            )
    return proofs


def supporting_use(
    scope: Scope,
    uses: list[SourceEvent],
    environments: dict[tuple[str, str], SourceEvent],
    purchases: Callable[[], list[ScopeProof]],
) -> tuple[SourceEvent, ScopeProof | None] | None:
    """Match all dimensions on one installation. Unknown properties cannot grant access."""
    for usage in uses:
        if not any((scope.product_refs, scope.plan_refs, scope.versions, scope.modes)):
            return usage, None
        env_ref = usage.payload.get("environment_ref")
        if env_ref:
            event = environments.get((usage.source, env_ref))
            if event:
                payload = event.payload
                proof = ScopeProof(
                    kind="environment",
                    reference=env_ref,
                    product_ref=payload["product_ref"],
                    plan_ref=payload.get("plan_ref"),
                    product_version=payload.get("product_version"),
                    mode=payload.get("mode"),
                    event_ids=[event.id],
                )
                if matches(scope, proof):
                    return usage, proof
        elif scope.product_refs and not (
            scope.plan_refs or scope.versions or scope.modes
        ):
            for proof in purchases():
                if matches(scope, proof):
                    return usage, proof
    return None


def account_evidence(
    db: Session,
    tenant: UUID,
    account: UUID,
    as_of: datetime,
    known_at: datetime,
    *,
    fact_ids: Collection[UUID] | None = None,
) -> Iterator[Evidence]:
    uses, environments = observations(db, tenant, account, as_of, known_at)
    if not uses:
        return
    query = (
        select(Fact, DocumentVersion, Document, Fragment, KnowledgeSource)
        .select_from(Fact)
        .join_from(Fact, Fragment)
        .join_from(Fragment, DocumentVersion)
        .join_from(DocumentVersion, Document)
        .join_from(Document, KnowledgeSource)
        .options(defer(DocumentVersion.body), defer(Fact.candidate_text))
        .where(
            Fact.tenant_id == tenant,
            Fact.feature_ref.in_(uses),
            Fact.approved_at <= known_at,
            or_(Fact.withdrawn_at.is_(None), Fact.withdrawn_at > known_at),
            Fact.valid_from <= as_of,
            or_(Fact.valid_until.is_(None), Fact.valid_until > as_of),
            DocumentVersion.source_published_at <= as_of,
            DocumentVersion.activated_at <= known_at,
            or_(
                DocumentVersion.ended_at.is_(None), DocumentVersion.ended_at > known_at
            ),
            or_(Document.withdrawn_at.is_(None), Document.withdrawn_at > known_at),
        )
        .order_by(DocumentVersion.source_published_at.desc(), Fact.id)
    )
    if fact_ids is not None:
        query = query.where(Fact.id.in_(fact_ids))

    @cache
    def purchases():
        return purchased_products(db, tenant, account, as_of, known_at)

    for fact, version, doc, fragment, source in db.execute(
        query.execution_options(yield_per=100)
    ):
        scope = Scope.model_validate(fact.scope)
        proof = supporting_use(scope, uses[fact.feature_ref], environments, purchases)
        if proof is None:
            continue
        usage, scope_proof = proof
        yield Evidence(
            fact_id=fact.id,
            text=fact.approved_text,
            feature_ref=fact.feature_ref,
            scope=scope,
            usage=UsageProof(
                event_id=usage.id,
                source=usage.source,
                external_id=usage.external_id,
                occurred_at=usage.occurred_at,
                result=usage.payload["result"],
            ),
            scope_proof=scope_proof,
            valid_from=fact.valid_from,
            valid_until=fact.valid_until,
            approved_at=fact.approved_at,
            document_id=doc.id,
            document_title=version.title,
            version_id=version.id,
            version_key=version.key,
            source_name=source.name,
            source_url=version.source_url,
            source_published_at=version.source_published_at,
            fragment_no=fragment.number,
            fragment_text=fragment.text,
        )
