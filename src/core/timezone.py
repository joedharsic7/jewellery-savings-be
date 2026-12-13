from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from src import settings


def get_app_tz() -> ZoneInfo:
    """Return the configured application timezone (defaults to Asia/Kolkata)."""
    return ZoneInfo(settings.TIMEZONE)


def now_ist() -> datetime:
    """Return the current timezone-aware datetime in Asia/Kolkata."""
    return datetime.now(get_app_tz())


def today_ist() -> date:
    """Return today's calendar date in Asia/Kolkata."""
    return now_ist().date()


def utc_now() -> datetime:
    """Return the current UTC-aware datetime for audit timestamps."""
    return datetime.now(timezone.utc)


def to_ist(dt: datetime) -> datetime:
    """Convert a datetime (assuming UTC if naive) to Asia/Kolkata."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(get_app_tz())


def parse_iso_date(value: str | date) -> date:
    """Parse a YYYY-MM-DD string or return a date object directly."""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    return date.fromisoformat(value)


def format_iso_date(value: date) -> str:
    """Format a date object as canonical YYYY-MM-DD."""
    return value.isoformat()
