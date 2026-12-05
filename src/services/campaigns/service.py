"""Freeze an audience for preview. Launch is explicit and reuses the same economic decision."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid5

from fastapi import HTTPException
from sqlalchemy import exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..accounts.models import Account, Contact
from ..database import engine
from ..decisions import jobs, lifecycle
from ..decisions.models import DecisionRun, ModelAdvice
from ..delivery import timeline
from ..delivery.messages import compose_plan, render
from ..delivery.models import OutboundMessage
from ..finance.budget import get_budget
from ..identity import Tenant, lock_tenant, token_digest
from ..knowledge.models import Feature
from .contracts import CampaignInput, CampaignView, MemberPage, MemberView
from .models import Campaign, CampaignMember


def require(db, tenant, key):
    campaign = db.get(Campaign, (tenant, key))
    if not campaign:
        raise HTTPException(404, "Кампания не найдена.")
    return campaign


def config(campaign):
    return CampaignInput.model_validate(campaign.config)


def audience(db, tenant, settings):
    query = select(Account.id).where(Account.tenant_id == tenant)
    if settings.segment:
        query = query.where(Account.segment == settings.segment)
    if settings.account_ids:
        query = query.where(Account.id.in_(settings.account_ids))
    return query


def discover(db, campaign, at):
    settings = config(campaign)
    from sqlalchemy import literal

    query = audience(db, campaign.tenant_id, settings).with_only_columns(
        literal(campaign.tenant_id),
        literal(campaign.id),
        Account.id,
        literal("pending"),
    )
    db.execute(
        insert(CampaignMember)
        .from_select(["tenant_id", "campaign_id", "account_id", "stage"], query)
        .on_conflict_do_nothing()
    )
    campaign.cut_at = at
    pending = db.scalar(
        select(
            exists().where(
                CampaignMember.tenant_id == campaign.tenant_id,
                CampaignMember.campaign_id == campaign.id,
                CampaignMember.stage == "pending",
            )
        )
    )
    if not pending and campaign.state == "previewing":
        campaign.state = "ready"


def create(db, tenant, body, now):
    lock_tenant(db, tenant)
    previous = db.get(Campaign, (tenant, body.id))
    request = body.model_dump(mode="json")
    if previous:
        if previous.config != request:
            raise HTTPException(
                409, "Этот ID кампании уже связан с другими настройками."
            )
        return previous
    if body.ends_at <= now:
        raise HTTPException(422, "Окно кампании уже завершилось.")
    get_budget(db, tenant, body.budget_id)
    if body.account_ids:
        found = db.scalar(
            select(func.count())
            .select_from(Account)
            .where(Account.tenant_id == tenant, Account.id.in_(body.account_ids))
        )
        if found != len(body.account_ids):
            raise HTTPException(404, "Аккаунт аудитории не найден.")
    if body.transport != "local":
        from ..delivery.transport import configured, public_api

        if not public_api().startswith("https://"):
            raise HTTPException(
                422, "Для внешней доставки настройте публичный HTTPS-адрес API."
            )
        if not configured(tenant, body.transport):
            raise HTTPException(422, "Подключите провайдера выбранного канала.")
    row = Campaign(
        tenant_id=tenant,
        id=body.id,
        name=body.name,
        budget_id=body.budget_id,
        config=request,
        state="previewing",
        created_at=now,
        cut_at=now,
        starts_at=body.starts_at or now,
        ends_at=body.ends_at,
    )
    db.add(row)
    db.flush()
    discover(db, row, now)
    return row


def launch(db, tenant, key, now):
    lock_tenant(db, tenant)
    row = require(db, tenant, key)
    if row.launched_at:
        return row
    if row.state != "ready" or now >= row.ends_at:
        raise HTTPException(
            409, "Для запуска нужен завершённый предпросмотр и открытое окно кампании."
        )
    row.state = "running"
    row.launched_at = now
    row.next_scan_at = (
        now + timedelta(days=1) if config(row).cadence == "daily" else None
    )
    return row


def view(db, row):
    counts = dict(
        db.execute(
            select(CampaignMember.stage, func.count())
            .where(
                CampaignMember.tenant_id == row.tenant_id,
                CampaignMember.campaign_id == row.id,
            )
            .group_by(CampaignMember.stage)
        ).all()
    )
    return CampaignView(
        id=row.id,
        name=row.name,
        config=config(row),
        state=row.state,
        cut_at=row.cut_at,
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        launched_at=row.launched_at,
        counts=counts,
    )


def members(db, row, page, size, stage=None):
    query = (
        select(CampaignMember, Account.name)
        .join_from(CampaignMember, Account)
        .where(
            CampaignMember.tenant_id == row.tenant_id,
            CampaignMember.campaign_id == row.id,
        )
    )
    if stage:
        query = query.where(CampaignMember.stage == stage)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    data = db.execute(
        query.order_by(Account.name, Account.id).offset((page - 1) * size).limit(size)
    )
    return MemberPage(
        total=total,
        items=[
            MemberView(
                account_id=m.account_id,
                account_name=name,
                stage=m.stage,
                reason=m.reason,
                preview=m.preview,
                example=m.example,
                offer_id=m.offer_id,
            )
            for m, name in data
        ],
    )


def holdout(tenant, campaign, account, bps):
    seed = f"{tenant}/{campaign}/{account}".encode()
    return int.from_bytes(hashlib.sha256(seed).digest()[:8], "big") % 10000 < bps


def feature_label(db, tenant, decision):
    if not decision.target_feature:
        return None
    feature = db.get(Feature, (tenant, decision.target_feature))
    return feature.name if feature else decision.target_feature


def pending_work(db,at):
    eligible = (CampaignMember.stage == "eligible") & (Campaign.state == "running") & (Campaign.starts_at<=at) & (Campaign.ends_at>at)
    pending = (CampaignMember.stage == "pending") & Campaign.state.in_(
        ["running", "previewing"]
    )
    return db.execute(
        select(Campaign, CampaignMember)
        .join_from(CampaignMember, Campaign)
        .where(eligible | pending)
        .order_by(
            Campaign.config["priority"].as_integer().desc(),
            Campaign.launched_at.asc().nulls_last(),
            Campaign.created_at,
            Campaign.id,
            CampaignMember.account_id,
        )
        .limit(1)
    ).first()


def prepare_work(reader, writer, at):
    work = pending_work(reader,at)
    if not work:
        return None
    campaign, member = work
    settings = config(campaign)
    cut = campaign.cut_at if member.stage == "pending" else at
    result = jobs.calculate(
        reader,
        campaign.tenant_id,
        member.account_id,
        settings.channel,
        cut,
        cut,
        campaign.budget_id,
        memo_db=writer,
    )
    label = feature_label(reader, campaign.tenant_id, result)
    plan = (
        compose_plan(result, label, settings.channel, settings.copy_mode)
        if result.quote and result.track == settings.track
        else None
    )
    return (
        (
            campaign.tenant_id,
            campaign.id,
            member.account_id,
            member.stage,
            campaign.cut_at,
        ),
        result,
        label,
        plan,
    )


def apply_work(db, work, now):
    (tenant, key, account, expected, cut), preview, label, plan = work
    lock_tenant(db, tenant)
    campaign = require(db, tenant, key)
    member = db.get(CampaignMember, (tenant, key, account))
    if (
        member.stage != expected
        or campaign.cut_at != cut
        or campaign.state not in ("previewing", "running")
    ):
        return
    settings = config(campaign)
    if expected == "pending":
        member.preview = preview.model_dump(mode="json")
        member.evaluated_at = preview.as_of
        if preview.quote and preview.track == settings.track:
            member.stage = (
                "control"
                if holdout(tenant, key, account, settings.control_bps)
                else "eligible"
            )
            member.reason = (
                "Контрольная группа"
                if member.stage == "control"
                else preview.reasons[-1]
            )
            member.example = render(
                preview,
                label,
                settings.channel,
                plan,
                "[ссылка на предложение]",
                db.get(Tenant, tenant).timezone,
            )[1]
        else:
            member.stage = "skipped"
            member.reason = skip_reason(preview, settings.track)
        db.flush()
        if campaign.state == "previewing" and not db.scalar(
            select(
                exists().where(
                    CampaignMember.tenant_id == tenant,
                    CampaignMember.campaign_id == key,
                    CampaignMember.stage == "pending",
                )
            )
        ):
            campaign.state = "ready"
        return
    if now >= campaign.ends_at:
        member.stage = "skipped"
        member.reason = "Окно кампании завершилось."
        return
    if settings.segment and db.scalar(select(Account.segment).where(Account.tenant_id==tenant,Account.id==account))!=settings.segment:
        member.stage, member.reason = "skipped", "Аккаунт вышел из выбранного сегмента кампании."
        return
    memo = (
        db.get(ModelAdvice, (tenant, preview.advice_id)) if preview.advice_id else None
    )
    result = jobs.calculate(
        db,
        tenant,
        account,
        settings.channel,
        preview.as_of,
        preview.known_at,
        campaign.budget_id,
        memo=memo,
        lock_budget=True,
    )
    contact = db.scalar(
        select(Contact).where(
            Contact.tenant_id == tenant,
            Contact.account_id == account,
            Contact.is_primary,
            Contact.source == result.recipient.contact_source,
            Contact.external_id == result.recipient.contact_ref,
        )
    )
    address = (
        (contact.email if settings.channel == "email" else contact.phone)
        if contact
        else None
    )
    if not result.quote or result.track != settings.track or not address:
        member.stage = "skipped"
        member.reason = (
            skip_reason(result, settings.track)
            if address
            else "Ответственный контакт недоступен."
        )
        return
    offer_id = uuid5(key, str(account))
    run = DecisionRun(
        tenant_id=tenant,
        id=offer_id,
        account_id=account,
        channel=settings.channel,
        budget_id=campaign.budget_id,
        advice_id=result.advice_id,
        policy_id=result.policy_id,
        as_of=result.as_of,
        known_at=result.known_at,
        created_at=now,
        completed_at=now,
        state="completed",
        request={"campaign_id": str(key)},
        result=result.model_dump(mode="json"),
    )
    db.add(run)
    db.flush()
    lifecycle.finalize(db, run, result.quote, now)
    token = secrets.token_urlsafe(32)
    from ..delivery.transport import public_api

    link = f"{public_api()}/o/{token}"
    subject, body, source, facts = render(
        result,
        label,
        settings.channel,
        plan or ([], "template"),
        link,
        db.get(Tenant, tenant).timezone,
    )
    state = (
        "awaiting_confirmation"
        if settings.review_all or run.offer_state == "awaiting_approval"
        else "queued"
    )
    message = OutboundMessage(
        tenant_id=tenant,
        offer_id=offer_id,
        campaign_id=key,
        account_id=account,
        channel=settings.channel,
        transport=settings.transport,
        contact_source=contact.source,
        contact_ref=contact.external_id,
        destination=address,
        public_token_digest=token_digest(token),
        link=link,
        subject=subject,
        body=body,
        copy_source=source,
        facts=facts,
        state=state,
        due_at=max(now, campaign.starts_at),
    )
    db.add(message)
    timeline.publish(db, message, "fixed", "fixed", now, now)
    member.offer_id = offer_id
    member.stage = "fixed"
    member.reason = result.reasons[-1]
    member.evaluated_at = now


def skip_reason(result, track):
    if result.track and result.track != track:
        return f"Решение относится к треку {result.track}. Выбран трек {track}."
    return result.reasons[-1] if result.reasons else "Нет подходящего предложения."


def process_member():
    # The model runs before the write lock. Competing workers compare the member
    # state again and only one transaction can fund a price and insert its outbox.
    read_engine = engine().execution_options(
        isolation_level="REPEATABLE READ", postgresql_readonly=True
    )
    with Session(read_engine) as reader, Session(engine()) as memo, memo.begin():
        work = prepare_work(reader, memo, datetime.now(UTC))
    if not work:
        return False
    with Session(engine()) as writer, writer.begin():
        apply_work(writer, work, datetime.now(UTC))
    return True


def tick(db, at):
    from sqlalchemy import or_, update

    due = or_(Campaign.ends_at <= at, Campaign.next_scan_at <= at)
    tenant = db.scalar(
        select(Tenant.id)
        .where(
            exists().where(
                Campaign.tenant_id == Tenant.id, Campaign.state == "running", due
            )
        )
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if tenant is None:
        return False
    row = db.scalar(
        select(Campaign)
        .where(Campaign.tenant_id == tenant, Campaign.state == "running", due)
        .order_by(Campaign.ends_at, Campaign.id)
        .limit(1)
    )
    if row.ends_at <= at:
        row.state = "finished"
        row.next_scan_at = None
        db.execute(
            update(CampaignMember)
            .where(
                CampaignMember.tenant_id == tenant,
                CampaignMember.campaign_id == row.id,
                CampaignMember.stage.in_(["pending", "eligible"]),
            )
            .values(stage="skipped", reason="Окно кампании завершилось.")
        )
    else:
        settings = config(row)
        db.execute(
            update(CampaignMember)
            .where(
                CampaignMember.tenant_id == tenant,
                CampaignMember.campaign_id == row.id,
                CampaignMember.stage == "skipped",
                CampaignMember.account_id.in_(audience(db, tenant, settings)),
            )
            .values(stage="pending")
        )
        discover(db, row, at)
        row.next_scan_at = at + timedelta(days=1)
    return True
