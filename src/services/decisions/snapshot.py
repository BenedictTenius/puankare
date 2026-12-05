"""Read the account's business/knowledge cut; raw contact addresses stay in CRM."""

from datetime import datetime

from sqlalchemy import select

from ..accounts.queries import find_account
from ..billing.profile import account_billing, account_ledger, visible_billing_events
from ..delivery.timeline import SOURCE as COMMERCIAL_SOURCE
from ..events.models import SourceEvent
from ..events.ownership import directly_owned_events
from ..identity import Tenant
from ..integrations.models import ImportBatch, Integration
from ..knowledge.evidence import account_evidence
from .contracts import Recipient, ReplySignal, Snapshot
from .usage import UsageEvent


def account_snapshot(db, tenant, account_id, as_of, known_at, channel):
    find_account(db, tenant, account_id)
    ledger = account_ledger(
        db, visible_billing_events(tenant, as_of, known_at), account_id
    )
    billing = account_billing(db, tenant, account_id, as_of, known_at, ledger=ledger)
    events = db.scalars(
        directly_owned_events(tenant, account_id, as_of, known_at)
        .where(
            SourceEvent.schema_version == 1,
            SourceEvent.category.in_(["crm", "usage", "commercial"]),
        )
        .order_by(
            SourceEvent.occurred_at.desc(),
            SourceEvent.source.desc(),
            SourceEvent.external_id.desc(),
        )
    )
    ids = {e.id for e in ledger.events}
    usage = []
    contacts = {}
    permissions = {}
    segment = None
    account_seen = False
    recipient = Recipient(channel=channel)
    feedback = []
    pauses = {}
    offer_touches = {}
    for event in events:
        p = event.payload
        if event.category == "commercial" and event.source == COMMERCIAL_SOURCE:
            kind = event.event_type.removeprefix("offer.")
            if kind in ("expensive", "pause", "unsubscribe"):
                feedback.append(
                    ReplySignal(
                        kind=kind, occurred_at=event.occurred_at, event_id=event.id
                    )
                )
                ids.add(event.id)
                if kind == "unsubscribe":
                    recipient.account_unsubscribed = True
                if kind == "pause":
                    key = (p["contact_source"], p["contact_ref"])
                    until = datetime.fromisoformat(p["resume_at"])
                    pauses[key] = max(until, pauses.get(key, until))
            elif kind == "accepted":
                # Provider receipts may report queued, sent and acknowledged for the same message.
                # Within this knowledge cut the earliest one is the contact time.
                offer_touches[p["offer_id"]] = (event.occurred_at,event.id)
            continue
        if event.category == "usage":
            if isinstance(p.get("feature"), str) and p.get("result") in (
                "completed",
                "interrupted",
                "failed",
            ):
                duration = p.get("duration_ms")
                usage.append(
                    UsageEvent(
                        id=event.id,
                        feature=p["feature"],
                        result=p["result"],
                        occurred_at=event.occurred_at,
                        duration_ms=duration
                        if type(duration) is int and duration >= 0
                        else None,
                    )
                )
                ids.add(event.id)
            continue
        if event.import_batch_id is None:
            continue
        if event.event_type == "crm.account" and not account_seen:
            segment = p.get("segment")
            account_seen = True
            ids.add(event.id)
        elif event.event_type == "crm.contact":
            contacts.setdefault((event.source, p["contact_ref"]), event)
        elif event.event_type == "crm.channel" and p["channel"] == channel:
            permissions.setdefault((event.source, p["contact_ref"]), event)
        elif event.event_type == "crm.touch" and recipient.last_contact_at is None:
            recipient.last_contact_at = event.occurred_at
            ids.add(event.id)
    if offer_touches:
        latest,receipt_id=max(offer_touches.values())
        if recipient.last_contact_at is None or latest>recipient.last_contact_at:
            recipient.last_contact_at=latest
            ids.add(receipt_id)
    # Same stable primary-contact precedence as the CRM projection, on this cut.
    primary = next(
        ((key, e) for key, e in contacts.items() if e.payload["is_primary"]), None
    )
    if primary:
        key, contact = primary
        recipient.contact_source, recipient.contact_ref = key
        recipient.available = bool(
            contact.payload.get("email" if channel == "email" else "phone")
        )
        ids.add(contact.id)
        permission = permissions.get(key)
        if permission:
            ids.add(permission.id)
            recipient.consent = permission.payload["consent"]
            pause = permission.payload.get("pause_until")
            recipient.pause_until = datetime.fromisoformat(pause) if pause else None
        if key in pauses:
            recipient.pause_until = max(
                pauses[key], recipient.pause_until or pauses[key]
            )
    cover = (
        select(ImportBatch.id)
        .join(
            Integration,
            (ImportBatch.tenant_id == Integration.tenant_id)
            & (ImportBatch.source == Integration.source),
        )
        .where(
            ImportBatch.tenant_id == tenant,
            Integration.kind.in_(["billing", "combined"]),
            ImportBatch.applied_at <= known_at,
        )
        .order_by(
            ImportBatch.source, ImportBatch.applied_at.desc(), ImportBatch.id.desc()
        )
        .distinct(ImportBatch.source)
    )
    # Both the attestation and latest checkpoint support an absence-of-payment claim.
    covered = set(db.scalars(cover))
    covered.update(
        db.scalars(
            cover.where(ImportBatch.body["attests_full_history"].as_boolean().is_(True))
        )
    )
    return Snapshot(
        account_id=account_id,
        timezone=db.get(Tenant, tenant).timezone,
        as_of=as_of,
        known_at=known_at,
        segment=segment,
        subscription_end_times={
            f"{source}:{ref}": (
                datetime.fromisoformat(e.payload["ended_at"])
                if e.payload.get("ended_at")
                else e.occurred_at
            )
            for (source, ref), e in ledger.subscription_events.items()
            if e.payload["status"] == "expired"
            or (e.payload["status"] == "canceled" and e.payload.get("ended_at"))
        },
        recipient=recipient,
        feedback=feedback,
        orders=ledger.orders,
        subscriptions=billing.subscriptions,
        first_payment_status=billing.first_payment_status,
        history_issues=billing.history_issues,
        pending_payment=ledger.pending_payment,
        usage=usage,
        event_ids=sorted(ids),
        coverage_batch_ids=sorted(covered),
        evidence=list(account_evidence(db, tenant, account_id, as_of, known_at)),
    )
