"""Account/feature activity on explicit business time, independent of provider latency."""

import itertools
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from statistics import median
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel


class UsageEvent(BaseModel):
    id: UUID
    feature: str
    result: str
    occurred_at: datetime
    duration_ms: int | None = None


class UsageProfile(BaseModel):
    feature: str
    last_meaningful_at: datetime
    last_successful_usage_at: datetime | None
    active_days: int
    completed: int
    interrupted: int
    failed: int
    typical_interval_seconds: Decimal | None
    median_duration_ms: Decimal | None
    series_count: int
    longest_series: int
    rhythm_ratio: Decimal | None
    event_ids: list[UUID]


def seconds(delta: timedelta) -> Decimal:
    return Decimal(delta // timedelta(microseconds=1)) / 1000000


def usage_profiles(
    events: list[UsageEvent], as_of: datetime, timezone: str, series_window_minutes: int
) -> list[UsageProfile]:
    groups = defaultdict(list)
    for event in events:
        if event.occurred_at <= as_of:
            groups[event.feature].append(event)
    zone = ZoneInfo(timezone)
    profiles = []
    for feature, group in sorted(groups.items()):
        group.sort(key=lambda e: (e.occurred_at, e.id))
        times = [e.occurred_at for e in group]
        gaps = [seconds(b - a) for a, b in itertools.pairwise(times)]
        lengths = [1]
        for gap in gaps:
            if gap <= series_window_minutes * 60:
                lengths[-1] += 1
            else:
                lengths.append(1)
        typical = median(gaps) if gaps else None
        durations = [Decimal(e.duration_ms) for e in group if e.duration_ms is not None]
        active_days = len({t.astimezone(zone).date() for t in times})
        # At least four actions across three days supply a baseline for the ratio.
        rhythm = (
            (seconds(as_of - times[-1]) / typical).quantize(Decimal("0.001"))
            if len(gaps) >= 3 and active_days >= 3 and typical
            else None
        )
        profiles.append(
            UsageProfile(
                feature=feature,
                last_meaningful_at=times[-1],
                last_successful_usage_at=max(
                    (e.occurred_at for e in group if e.result == "completed"),
                    default=None,
                ),
                active_days=active_days,
                completed=sum(e.result == "completed" for e in group),
                interrupted=sum(e.result == "interrupted" for e in group),
                failed=sum(e.result == "failed" for e in group),
                typical_interval_seconds=typical,
                median_duration_ms=median(durations) if durations else None,
                series_count=sum(length > 1 for length in lengths),
                longest_series=max(lengths),
                rhythm_ratio=rhythm,
                event_ids=[e.id for e in group],
            )
        )
    return profiles
