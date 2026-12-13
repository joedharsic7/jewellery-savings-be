from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


class NotificationItem(BaseModel):
    """Actionable reminder or alert derived from current payment schedule state."""

    id: str
    type: Literal[
        "upcoming_reminder",
        "due_today",
        "overdue",
        "multi_missed_alert",
        "payment_confirmed",
    ]
    severity: Literal["info", "warning", "critical", "success"]
    title: str
    message: str
    payment_id: Optional[str] = None
    due_date: Optional[date] = None
    amount: Optional[float] = None
    created_at: datetime


class NotificationFeedResponse(BaseModel):
    """Notification alerts and reminders evaluated for the active scheme."""

    as_of: datetime
    unread_alerts_count: int
    notifications: list[NotificationItem]


class NotificationSettingsUpdate(BaseModel):
    """User preferences for local Android reminders and optional payment detection."""

    reminders_enabled: Optional[bool] = None
    reminder_time: Optional[str] = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    upcoming_days_before: Optional[list[int]] = None
    due_today_enabled: Optional[bool] = None
    overdue_enabled: Optional[bool] = None
    overdue_repeat_days: Optional[int] = Field(default=None, ge=1, le=30)
    multi_missed_threshold: Optional[int] = Field(default=None, ge=2, le=12)
    auto_detection_enabled: Optional[bool] = None
    allowed_package_names: Optional[list[str]] = None

    @field_validator("upcoming_days_before")
    @classmethod
    def validate_days_before(cls, value: Optional[list[int]]) -> Optional[list[int]]:
        if value is None:
            return None
        cleaned = sorted({d for d in value if 1 <= d <= 28}, reverse=True)
        return cleaned

    @field_validator("allowed_package_names")
    @classmethod
    def validate_packages(cls, value: Optional[list[str]]) -> Optional[list[str]]:
        if value is None:
            return None
        return sorted({pkg.strip() for pkg in value if pkg and pkg.strip()})


class NotificationSettingsResponse(BaseModel):
    """Stored notification preferences for a scheme."""

    scheme_id: str
    reminders_enabled: bool
    reminder_time: str
    upcoming_days_before: list[int]
    due_today_enabled: bool
    overdue_enabled: bool
    overdue_repeat_days: int
    multi_missed_threshold: int
    auto_detection_enabled: bool
    allowed_package_names: list[str]
    updated_at: datetime
