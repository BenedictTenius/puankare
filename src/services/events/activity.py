from datetime import date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session

from .models import SourceEvent


class ActivityDay(BaseModel):
    day: date
    count: int


class ActivityWeek(BaseModel):
    days: list[ActivityDay]
    total: int


def day_bounds(day: date, zone: str) -> tuple[datetime, datetime]:
    tz = ZoneInfo(zone)
    return datetime.combine(day, time.min, tz), datetime.combine(
        day + timedelta(days=1), time.min, tz
    )


def latest_week(db: Session, tenant_id: UUID, zone: str) -> ActivityWeek:
    """Anchor a historical snapshot to its latest event, in the tenant's calendar."""
    latest = db.scalar(
        select(func.max(SourceEvent.occurred_at)).where(
            SourceEvent.tenant_id == tenant_id
        )
    )
    if latest is None:
        return ActivityWeek(days=[], total=0)
    end = latest.astimezone(ZoneInfo(zone)).date()
    start = end - timedelta(days=6)
    local_day = cast(func.timezone(zone, SourceEvent.occurred_at), Date)
    counts = dict(
        db.execute(
            select(local_day, func.count())
            .where(
                SourceEvent.tenant_id == tenant_id,
                SourceEvent.occurred_at >= day_bounds(start, zone)[0],
                SourceEvent.occurred_at < day_bounds(end, zone)[1],
            )
            .group_by(local_day)
        ).all()
    )
    dates = [start + timedelta(days=n) for n in range(7)]
    return ActivityWeek(
        days=[ActivityDay(day=d, count=counts.get(d, 0)) for d in dates],
        total=sum(counts.values()),
    )
