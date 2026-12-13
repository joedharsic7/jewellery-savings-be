from datetime import timedelta
from typing import Optional

from motor.motor_asyncio import AsyncIOMotorDatabase

from src.api_models.v1.notifications.schemas import (
    NotificationFeedResponse,
    NotificationItem,
    NotificationSettingsResponse,
    NotificationSettingsUpdate,
)
from src.api_models.v1.payments.enums import PaymentStatus
from src.core.timezone import now_ist, parse_iso_date, to_ist, utc_now
from src.db.collections import NOTIFICATION_SETTINGS_COLLECTION, PAYMENTS_COLLECTION
from src.service.payments.payment_service import get_target_scheme, sync_payment_statuses
from src.service.schemes.scheme_service import build_default_notification_settings


def _serialize_settings(doc: dict) -> NotificationSettingsResponse:
    return NotificationSettingsResponse(
        scheme_id=str(doc["scheme_id"]),
        reminders_enabled=bool(doc.get("reminders_enabled", True)),
        reminder_time=doc.get("reminder_time", "09:00"),
        upcoming_days_before=list(doc.get("upcoming_days_before", [5, 2, 1])),
        due_today_enabled=bool(doc.get("due_today_enabled", True)),
        overdue_enabled=bool(doc.get("overdue_enabled", True)),
        overdue_repeat_days=int(doc.get("overdue_repeat_days", 2)),
        multi_missed_threshold=int(doc.get("multi_missed_threshold", 2)),
        auto_detection_enabled=bool(doc.get("auto_detection_enabled", False)),
        allowed_package_names=list(doc.get("allowed_package_names", [])),
        updated_at=to_ist(doc["updated_at"]),
    )


async def get_notification_settings(
    db: AsyncIOMotorDatabase, scheme_id: Optional[str] = None
) -> Optional[NotificationSettingsResponse]:
    """Return notification preferences for the active or specified scheme."""
    scheme = await get_target_scheme(db, scheme_id)
    if not scheme:
        return None

    doc = await db[NOTIFICATION_SETTINGS_COLLECTION].find_one({"scheme_id": scheme["_id"]})
    if not doc:
        default_doc = build_default_notification_settings(scheme["_id"])
        await db[NOTIFICATION_SETTINGS_COLLECTION].insert_one(default_doc)
        doc = default_doc

    return _serialize_settings(doc)


async def update_notification_settings(
    db: AsyncIOMotorDatabase,
    payload: NotificationSettingsUpdate,
    scheme_id: Optional[str] = None,
) -> NotificationSettingsResponse:
    """Update notification preferences for the active or specified scheme."""
    scheme = await get_target_scheme(db, scheme_id)
    if not scheme:
        from fastapi import HTTPException, status

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No scheme found for notification settings.",
        )

    updates = payload.model_dump(exclude_unset=True)
    updates["updated_at"] = utc_now()

    existing = await db[NOTIFICATION_SETTINGS_COLLECTION].find_one(
        {"scheme_id": scheme["_id"]}
    )
    if not existing:
        base_doc = build_default_notification_settings(scheme["_id"])
        base_doc.update(updates)
        await db[NOTIFICATION_SETTINGS_COLLECTION].insert_one(base_doc)
        return _serialize_settings(base_doc)

    updated = await db[NOTIFICATION_SETTINGS_COLLECTION].find_one_and_update(
        {"scheme_id": scheme["_id"]},
        {"$set": updates},
        return_document=True,
    )
    return _serialize_settings(updated)


async def get_notifications_feed(
    db: AsyncIOMotorDatabase, scheme_id: Optional[str] = None
) -> NotificationFeedResponse:
    """Build current reminders, overdue alerts, and recent confirmations in IST."""
    current_ist = now_ist()
    ref_today = current_ist.date()

    scheme = await get_target_scheme(db, scheme_id)
    if not scheme:
        return NotificationFeedResponse(
            as_of=current_ist, unread_alerts_count=0, notifications=[]
        )

    await sync_payment_statuses(db, scheme["_id"], reference_date=ref_today)
    settings = await get_notification_settings(db, str(scheme["_id"]))
    payments = (
        await db[PAYMENTS_COLLECTION]
        .find({"scheme_id": scheme["_id"]})
        .sort("installment_number", 1)
        .to_list(length=240)
    )

    items: list[NotificationItem] = []
    overdue_docs = [p for p in payments if p["status"] == PaymentStatus.OVERDUE.value]
    due_today_docs = [p for p in payments if p["status"] == PaymentStatus.DUE_TODAY.value]
    upcoming_docs = [p for p in payments if p["status"] == PaymentStatus.UPCOMING.value]

    multi_threshold = settings.multi_missed_threshold if settings else 2
    if len(overdue_docs) >= multi_threshold:
        total_overdue = sum(float(p["expected_amount"]) for p in overdue_docs)
        items.append(
            NotificationItem(
                id=f"multi_missed-{scheme['_id']}-{len(overdue_docs)}",
                type="multi_missed_alert",
                severity="critical",
                title=f"{len(overdue_docs)} Missed Payments Detected",
                message=(
                    f"You have {len(overdue_docs)} overdue installments totaling "
                    f"₹{total_overdue:,.2f} for {scheme['scheme_name']}. "
                    "A store visit may be required to regularize missed months."
                ),
                amount=round(total_overdue, 2),
                created_at=current_ist,
            )
        )

    for doc in overdue_docs:
        due_dt = parse_iso_date(doc["due_date"])
        days_late = (ref_today - due_dt).days
        items.append(
            NotificationItem(
                id=f"overdue-{doc['billing_month']}",
                type="overdue",
                severity="critical",
                title=f"Overdue: {doc['month_label']}",
                message=(
                    f"₹{float(doc['expected_amount']):,.2f} due on {due_dt.isoformat()} "
                    f"({days_late} day{'s' if days_late != 1 else ''} overdue)."
                ),
                payment_id=str(doc["_id"]),
                due_date=due_dt,
                amount=float(doc["expected_amount"]),
                created_at=current_ist,
            )
        )

    for doc in due_today_docs:
        due_dt = parse_iso_date(doc["due_date"])
        items.append(
            NotificationItem(
                id=f"due_today-{doc['billing_month']}",
                type="due_today",
                severity="warning",
                title=f"Payment Due Today: {doc['month_label']}",
                message=(
                    f"₹{float(doc['expected_amount']):,.2f} for {scheme['scheme_name']} "
                    "is due today."
                ),
                payment_id=str(doc["_id"]),
                due_date=due_dt,
                amount=float(doc["expected_amount"]),
                created_at=current_ist,
            )
        )

    lead_window = max(settings.upcoming_days_before) if (settings and settings.upcoming_days_before) else 5
    if upcoming_docs:
        next_up = upcoming_docs[0]
        due_dt = parse_iso_date(next_up["due_date"])
        days_until = (due_dt - ref_today).days
        if days_until <= lead_window:
            items.append(
                NotificationItem(
                    id=f"upcoming-{next_up['billing_month']}",
                    type="upcoming_reminder",
                    severity="info",
                    title=f"Upcoming Payment: {next_up['month_label']}",
                    message=(
                        f"₹{float(next_up['expected_amount']):,.2f} is due in {days_until} "
                        f"day{'s' if days_until != 1 else ''} ({due_dt.isoformat()})."
                    ),
                    payment_id=str(next_up["_id"]),
                    due_date=due_dt,
                    amount=float(next_up["expected_amount"]),
                    created_at=current_ist,
                )
            )

    recent_cutoff = ref_today - timedelta(days=30)
    paid_recent = [
        p
        for p in payments
        if p["status"] == PaymentStatus.PAID.value
        and p.get("payment_date")
        and parse_iso_date(p["payment_date"]) >= recent_cutoff
    ]
    for doc in reversed(paid_recent[-5:]):
        paid_amt = (
            float(doc["paid_amount"])
            if doc.get("paid_amount") is not None
            else float(doc["expected_amount"])
        )
        paid_at_ist = to_ist(doc["paid_at"]) if doc.get("paid_at") else current_ist
        items.append(
            NotificationItem(
                id=f"confirmed-{doc['billing_month']}",
                type="payment_confirmed",
                severity="success",
                title=f"Paid: {doc['month_label']}",
                message=f"Payment of ₹{paid_amt:,.2f} confirmed.",
                payment_id=str(doc["_id"]),
                due_date=parse_iso_date(doc["due_date"]),
                amount=paid_amt,
                created_at=paid_at_ist,
            )
        )

    actionable_count = sum(1 for item in items if item.type != "payment_confirmed")
    return NotificationFeedResponse(
        as_of=current_ist,
        unread_alerts_count=actionable_count,
        notifications=items,
    )
