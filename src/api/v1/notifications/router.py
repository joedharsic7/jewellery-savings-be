from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from motor.motor_asyncio import AsyncIOMotorDatabase

from src.api.deps import get_db, verify_api_key
from src.api_models.v1.notifications.schemas import (
    NotificationFeedResponse,
    NotificationSettingsResponse,
    NotificationSettingsUpdate,
)
from src.service.notifications import notification_service

router = APIRouter(
    prefix="/api/notifications",
    tags=["Notifications"],
    dependencies=[Depends(verify_api_key)],
)


@router.get("", response_model=NotificationFeedResponse)
async def get_notifications(
    scheme_id: Optional[str] = Query(default=None),
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> NotificationFeedResponse:
    """Get active payment reminders, overdue alerts, and recent confirmations."""
    return await notification_service.get_notifications_feed(db, scheme_id=scheme_id)


@router.get("/settings", response_model=NotificationSettingsResponse)
async def get_notification_settings(
    scheme_id: Optional[str] = Query(default=None),
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> NotificationSettingsResponse:
    """Get notification preferences for the active or specified scheme."""
    settings = await notification_service.get_notification_settings(
        db, scheme_id=scheme_id
    )
    if not settings:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active scheme found for notification settings.",
        )
    return settings


@router.put("/settings", response_model=NotificationSettingsResponse)
async def update_notification_settings(
    payload: NotificationSettingsUpdate,
    scheme_id: Optional[str] = Query(default=None),
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> NotificationSettingsResponse:
    """Update local reminder times and optional notification detection preferences."""
    return await notification_service.update_notification_settings(
        db, payload=payload, scheme_id=scheme_id
    )
