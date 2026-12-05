from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import func, select

from ..finance.routes import Page, Size, Write
from ..identity import Current, Db
from . import service
from .contracts import CampaignInput, CampaignPage, CampaignView, MemberPage
from .models import Campaign

router = APIRouter(tags=["Кампании"])


@router.post("/campaigns", status_code=202)
def create(body: CampaignInput, owner: Current, db: Write) -> CampaignView:
    return service.view(
        db, service.create(db, owner.tenant_id, body, datetime.now(UTC))
    )


@router.get("/campaigns")
def index(owner: Current, db: Db, page: Page = 1, page_size: Size = 20) -> CampaignPage:
    q = select(Campaign).where(Campaign.tenant_id == owner.tenant_id)
    rows = db.scalars(
        q.order_by(Campaign.created_at.desc(), Campaign.id)
        .limit(page_size)
        .offset((page - 1) * page_size)
    )
    return CampaignPage(
        items=[service.view(db, r) for r in rows],
        total=db.scalar(select(func.count()).select_from(q.subquery())),
    )


@router.get("/campaigns/{campaign_id}")
def detail(campaign_id: UUID, owner: Current, db: Db) -> CampaignView:
    return service.view(db, service.require(db, owner.tenant_id, campaign_id))


@router.get("/campaigns/{campaign_id}/members")
def members(
    campaign_id: UUID,
    owner: Current,
    db: Db,
    page: Page = 1,
    page_size: Size = 10,
    stage: str | None = None,
) -> MemberPage:
    return service.members(
        db, service.require(db, owner.tenant_id, campaign_id), page, page_size, stage
    )


@router.post("/campaigns/{campaign_id}/launch")
def launch(campaign_id: UUID, owner: Current, db: Write) -> CampaignView:
    return service.view(
        db, service.launch(db, owner.tenant_id, campaign_id, datetime.now(UTC))
    )
