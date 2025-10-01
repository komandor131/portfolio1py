from __future__ import annotations

from datetime import date, datetime, time, timezone
import logging
from typing import Optional

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TIMEZONE = "UTC"

logger = logging.getLogger(__name__)


def ensure_timezone(name: Optional[str]) -> ZoneInfo:
    tz_name = name or DEFAULT_TIMEZONE
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        logger.warning("Unknown timezone requested: %s", tz_name)
        raise ValueError("Невідомий часовий пояс. Перевірте написання.") from exc


def combine_local_datetime(
    day: date, value_time: time, tz: ZoneInfo
) -> datetime:
    return datetime.combine(day, value_time, tzinfo=tz)


def to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("Datetime must be timezone-aware")
    return dt.astimezone(timezone.utc)


def from_utc(dt: datetime, tz: ZoneInfo) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(tz)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
