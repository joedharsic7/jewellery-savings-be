import logging
from decimal import Decimal
from typing import Optional

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase
from pymongo import UpdateOne

from src.api_models.v1.payments.enums import PaymentStatus
from src.api_models.v1.schemes.schemas import (
    SchemeCreate,
    SchemeDeleteResponse,
    SchemeResponse,
    SchemeUpdate,
)
from src.core.timezone import format_iso_date, parse_iso_date, to_ist, today_ist, utc_now
from src.db.collections import (
    NOTIFICATION_SETTINGS_COLLECTION,
    PAYMENTS_COLLECTION,
    SCHEMES_COLLECTION,
)
from src.service.payments.schedule_generator import (
    build_schedule_documents,
    compute_installment_due_date,
    evaluate_installment_status,
)

logger = logging.getLogger(__name__)


def parse_object_id(value: str, label: str = "ID") -> ObjectId:
    """Validate and convert a hex string into a MongoDB ObjectId."""
    try:
        return ObjectId(value)
    except (InvalidId, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label} format: '{value}'.",
        ) from exc


def serialize_scheme(doc: dict) -> SchemeResponse:
    """Convert a MongoDB scheme document into a SchemeResponse."""
    monthly_amount = float(doc["monthly_amount"])
    duration_months = int(doc["duration_months"])
    total_amount = round(monthly_amount * duration_months, 2)

    return SchemeResponse(
        id=str(doc["_id"]),
        scheme_name=doc["scheme_name"],
        start_date=parse_iso_date(doc["start_date"]),
        monthly_amount=monthly_amount,
        duration_months=duration_months,
        due_day=int(doc["due_day"]),
        end_date=parse_iso_date(doc["end_date"]),
        notes=doc.get("notes"),
        is_active=bool(doc.get("is_active", True)),
        total_scheme_amount=total_amount,
        created_at=to_ist(doc["created_at"]),
        updated_at=to_ist(doc["updated_at"]),
    )


def build_default_notification_settings(scheme_id: ObjectId) -> dict:
    """Create default local notification preferences for a scheme."""
    return {
        "scheme_id": scheme_id,
        "reminders_enabled": True,
        "reminder_time": "09:00",
        "upcoming_days_before": [5, 2, 1],
        "due_today_enabled": True,
        "overdue_enabled": True,
        "overdue_repeat_days": 2,
        "multi_missed_threshold": 2,
        "auto_detection_enabled": False,
        "allowed_package_names": [],
        "updated_at": utc_now(),
    }


async def create_scheme(db: AsyncIOMotorDatabase, payload: SchemeCreate) -> SchemeResponse:
    """Create a scheme, activate it, generate its full payment schedule, and seed settings."""
    now = utc_now()
    scheme_id = ObjectId()

    schedule_docs, end_date = build_schedule_documents(
        scheme_id=scheme_id,
        start_date=payload.start_date,
        monthly_amount=payload.monthly_amount,
        duration_months=payload.duration_months,
        due_day=payload.due_day,
    )

    scheme_doc = {
        "_id": scheme_id,
        "scheme_name": payload.scheme_name,
        "start_date": format_iso_date(payload.start_date),
        "monthly_amount": float(payload.monthly_amount),
        "duration_months": payload.duration_months,
        "due_day": payload.due_day,
        "end_date": format_iso_date(end_date),
        "notes": payload.notes,
        "is_active": True,
        "created_at": now,
        "updated_at": now,
    }

    # Keep a single active scheme for personal tracking by archiving prior active ones.
    await db[SCHEMES_COLLECTION].update_many(
        {"is_active": True},
        {"$set": {"is_active": False, "updated_at": now}},
    )
    await db[SCHEMES_COLLECTION].insert_one(scheme_doc)

    if schedule_docs:
        await db[PAYMENTS_COLLECTION].insert_many(schedule_docs, ordered=True)

    await db[NOTIFICATION_SETTINGS_COLLECTION].update_one(
        {"scheme_id": scheme_id},
        {"$setOnInsert": build_default_notification_settings(scheme_id)},
        upsert=True,
    )

    logger.info(
        "Created scheme '%s' (%s) with %d installments ending %s",
        payload.scheme_name,
        scheme_id,
        len(schedule_docs),
        end_date.isoformat(),
    )
    return serialize_scheme(scheme_doc)


async def list_schemes(db: AsyncIOMotorDatabase) -> list[SchemeResponse]:
    """Return all schemes ordered with active and most recent first."""
    cursor = db[SCHEMES_COLLECTION].find().sort([("is_active", -1), ("created_at", -1)])
    docs = await cursor.to_list(length=100)
    return [serialize_scheme(doc) for doc in docs]


async def get_scheme(db: AsyncIOMotorDatabase, scheme_id: str) -> SchemeResponse:
    """Fetch a single scheme by ID."""
    oid = parse_object_id(scheme_id, "scheme_id")
    doc = await db[SCHEMES_COLLECTION].find_one({"_id": oid})
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scheme '{scheme_id}' not found.",
        )
    return serialize_scheme(doc)


async def update_scheme(
    db: AsyncIOMotorDatabase, scheme_id: str, payload: SchemeUpdate
) -> SchemeResponse:
    """Update scheme settings and safely recalculate unpaid installments if schedule changed."""
    oid = parse_object_id(scheme_id, "scheme_id")
    existing = await db[SCHEMES_COLLECTION].find_one({"_id": oid})
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scheme '{scheme_id}' not found.",
        )

    now = utc_now()
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return serialize_scheme(existing)

    new_start_date = updates.get("start_date") or parse_iso_date(existing["start_date"])
    new_monthly_amount = (
        Decimal(str(updates["monthly_amount"]))
        if "monthly_amount" in updates and updates["monthly_amount"] is not None
        else Decimal(str(existing["monthly_amount"]))
    )
    new_duration = int(updates.get("duration_months") or existing["duration_months"])
    new_due_day = int(updates.get("due_day") or existing["due_day"])

    schedule_changed = any(
        field in updates
        for field in ("start_date", "monthly_amount", "duration_months", "due_day")
    )

    if schedule_changed:
        await _sync_schedule_on_scheme_update(
            db=db,
            scheme_id=oid,
            start_date=new_start_date,
            monthly_amount=new_monthly_amount,
            duration_months=new_duration,
            due_day=new_due_day,
            now=now,
        )

    end_date = compute_installment_due_date(new_start_date, new_duration - 1, new_due_day)

    set_doc: dict = {
        "updated_at": now,
        "end_date": format_iso_date(end_date),
    }
    if "scheme_name" in updates and updates["scheme_name"] is not None:
        set_doc["scheme_name"] = updates["scheme_name"]
    if "start_date" in updates and updates["start_date"] is not None:
        set_doc["start_date"] = format_iso_date(new_start_date)
    if "monthly_amount" in updates and updates["monthly_amount"] is not None:
        set_doc["monthly_amount"] = float(new_monthly_amount)
    if "duration_months" in updates and updates["duration_months"] is not None:
        set_doc["duration_months"] = new_duration
    if "due_day" in updates and updates["due_day"] is not None:
        set_doc["due_day"] = new_due_day
    if "notes" in updates:
        set_doc["notes"] = updates["notes"]
    if "is_active" in updates and updates["is_active"] is not None:
        if updates["is_active"]:
            await db[SCHEMES_COLLECTION].update_many(
                {"_id": {"$ne": oid}, "is_active": True},
                {"$set": {"is_active": False, "updated_at": now}},
            )
        set_doc["is_active"] = bool(updates["is_active"])

    updated_doc = await db[SCHEMES_COLLECTION].find_one_and_update(
        {"_id": oid},
        {"$set": set_doc},
        return_document=True,
    )
    logger.info("Updated scheme '%s'", scheme_id)
    return serialize_scheme(updated_doc)


async def delete_scheme(
    db: AsyncIOMotorDatabase, scheme_id: str
) -> SchemeDeleteResponse:
    """Delete a scheme and cascade-delete its payments and notification settings."""
    oid = parse_object_id(scheme_id, "scheme_id")
    existing = await db[SCHEMES_COLLECTION].find_one({"_id": oid})
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scheme '{scheme_id}' not found.",
        )

    payments_result = await db[PAYMENTS_COLLECTION].delete_many({"scheme_id": oid})
    await db[NOTIFICATION_SETTINGS_COLLECTION].delete_many({"scheme_id": oid})
    await db[SCHEMES_COLLECTION].delete_one({"_id": oid})

    deleted_payments = int(payments_result.deleted_count)
    logger.info(
        "Deleted scheme '%s' (%s) along with %d payment(s)",
        existing.get("scheme_name", ""),
        scheme_id,
        deleted_payments,
    )
    return SchemeDeleteResponse(
        deleted=True,
        scheme_id=scheme_id,
        deleted_payments_count=deleted_payments,
        message=f"Scheme '{existing['scheme_name']}' and its {deleted_payments} payment(s) were deleted.",
    )


async def _sync_schedule_on_scheme_update(
    db: AsyncIOMotorDatabase,
    scheme_id: ObjectId,
    start_date,
    monthly_amount: Decimal,
    duration_months: int,
    due_day: int,
    now,
) -> None:
    """Update unpaid installments and preserve paid records when a scheme is modified."""
    existing_payments = (
        await db[PAYMENTS_COLLECTION]
        .find({"scheme_id": scheme_id})
        .sort("installment_number", 1)
        .to_list(length=240)
    )
    by_installment = {int(p["installment_number"]): p for p in existing_payments}

    # Prevent truncating past already-paid installments.
    paid_beyond = [
        p["month_label"]
        for p in existing_payments
        if int(p["installment_number"]) > duration_months
        and p.get("status") == PaymentStatus.PAID.value
    ]
    if paid_beyond:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Cannot reduce duration_months because installments are already marked paid: "
                + ", ".join(paid_beyond)
            ),
        )

    # Delete extra unpaid installments if duration decreased.
    await db[PAYMENTS_COLLECTION].delete_many(
        {
            "scheme_id": scheme_id,
            "installment_number": {"$gt": duration_months},
            "status": {"$ne": PaymentStatus.PAID.value},
        }
    )

    ref_today = today_ist()
    ops: list[UpdateOne] = []
    new_docs: list[dict] = []
    amount_float = float(monthly_amount)

    for index in range(duration_months):
        installment_num = index + 1
        due_date = compute_installment_due_date(start_date, index, due_day)
        billing_month = due_date.strftime("%Y-%m")
        month_label = due_date.strftime("%B %Y")
        due_date_str = format_iso_date(due_date)
        existing = by_installment.get(installment_num)

        if existing is None:
            new_status = evaluate_installment_status(
                due_date, PaymentStatus.UPCOMING, ref_today
            )
            new_docs.append(
                {
                    "scheme_id": scheme_id,
                    "installment_number": installment_num,
                    "billing_month": billing_month,
                    "month_label": month_label,
                    "due_date": due_date_str,
                    "expected_amount": amount_float,
                    "paid_amount": None,
                    "status": new_status.value,
                    "payment_date": None,
                    "paid_at": None,
                    "confirmation_source": None,
                    "transaction_reference": None,
                    "detected_transaction_id": None,
                    "notes": None,
                    "created_at": now,
                    "updated_at": now,
                }
            )
        elif existing.get("status") != PaymentStatus.PAID.value:
            new_status = evaluate_installment_status(
                due_date, PaymentStatus.UPCOMING, ref_today
            )
            ops.append(
                UpdateOne(
                    {"_id": existing["_id"]},
                    {
                        "$set": {
                            "billing_month": billing_month,
                            "month_label": month_label,
                            "due_date": due_date_str,
                            "expected_amount": amount_float,
                            "status": new_status.value,
                            "updated_at": now,
                        }
                    },
                )
            )

    if ops:
        await db[PAYMENTS_COLLECTION].bulk_write(ops, ordered=False)
    if new_docs:
        await db[PAYMENTS_COLLECTION].insert_many(new_docs, ordered=True)
