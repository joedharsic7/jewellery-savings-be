import logging
from datetime import date
from decimal import Decimal
from typing import Optional

from bson import ObjectId
from fastapi import HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase
from pymongo import UpdateOne
from pymongo.errors import DuplicateKeyError

from src.api_models.v1.payments.enums import CalendarIndicator, PaymentStatus
from src.api_models.v1.payments.schemas import (
    CalendarDayItem,
    CalendarResponse,
    PaymentConfirmRequest,
    PaymentResponse,
    PaymentSummaryResponse,
    PaymentUpdateRequest,
)
from src.core.timezone import format_iso_date, parse_iso_date, to_ist, today_ist, utc_now
from src.db.collections import PAYMENTS_COLLECTION, SCHEMES_COLLECTION
from src.service.payments.schedule_generator import evaluate_installment_status
from src.service.schemes.scheme_service import parse_object_id

logger = logging.getLogger(__name__)


def serialize_payment(doc: dict) -> PaymentResponse:
    """Convert a MongoDB payment document into a PaymentResponse."""
    paid_at = doc.get("paid_at")
    payment_date = doc.get("payment_date")

    return PaymentResponse(
        id=str(doc["_id"]),
        scheme_id=str(doc["scheme_id"]),
        installment_number=int(doc["installment_number"]),
        billing_month=doc["billing_month"],
        month_label=doc["month_label"],
        due_date=parse_iso_date(doc["due_date"]),
        expected_amount=float(doc["expected_amount"]),
        paid_amount=float(doc["paid_amount"]) if doc.get("paid_amount") is not None else None,
        status=PaymentStatus(doc["status"]),
        payment_date=parse_iso_date(payment_date) if payment_date else None,
        paid_at=to_ist(paid_at) if paid_at else None,
        confirmation_source=doc.get("confirmation_source"),
        transaction_reference=doc.get("transaction_reference"),
        notes=doc.get("notes"),
        created_at=to_ist(doc["created_at"]),
        updated_at=to_ist(doc["updated_at"]),
    )


async def get_target_scheme(
    db: AsyncIOMotorDatabase, scheme_id: Optional[str] = None
) -> Optional[dict]:
    """Return the requested scheme or the active scheme if scheme_id is omitted."""
    if scheme_id:
        oid = parse_object_id(scheme_id, "scheme_id")
        doc = await db[SCHEMES_COLLECTION].find_one({"_id": oid})
        if not doc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Scheme '{scheme_id}' not found.",
            )
        return doc

    return await db[SCHEMES_COLLECTION].find_one(
        {"is_active": True}, sort=[("created_at", -1)]
    )


async def sync_payment_statuses(
    db: AsyncIOMotorDatabase,
    scheme_id: Optional[ObjectId] = None,
    reference_date: Optional[date] = None,
) -> int:
    """Re-evaluate all unpaid installments against today's IST date."""
    ref_today = reference_date or today_ist()
    query: dict = {"status": {"$ne": PaymentStatus.PAID.value}}
    if scheme_id is not None:
        query["scheme_id"] = scheme_id

    unpaid_docs = await db[PAYMENTS_COLLECTION].find(query).to_list(length=500)
    if not unpaid_docs:
        return 0

    now = utc_now()
    updates: list[UpdateOne] = []

    for doc in unpaid_docs:
        due_date = parse_iso_date(doc["due_date"])
        current_status = PaymentStatus(doc["status"])
        new_status = evaluate_installment_status(due_date, current_status, ref_today)
        if new_status != current_status:
            updates.append(
                UpdateOne(
                    {"_id": doc["_id"], "status": {"$ne": PaymentStatus.PAID.value}},
                    {"$set": {"status": new_status.value, "updated_at": now}},
                )
            )

    if not updates:
        return 0

    result = await db[PAYMENTS_COLLECTION].bulk_write(updates, ordered=False)
    logger.info("Synchronized %d payment status(es) as of %s", result.modified_count, ref_today)
    return int(result.modified_count)


async def list_payments(
    db: AsyncIOMotorDatabase,
    scheme_id: Optional[str] = None,
    status_filter: Optional[str] = None,
) -> list[PaymentResponse]:
    """List payments for the active/selected scheme with optional status filtering."""
    scheme = await get_target_scheme(db, scheme_id)
    if not scheme:
        return []

    await sync_payment_statuses(db, scheme["_id"])

    query: dict = {"scheme_id": scheme["_id"]}
    if status_filter and status_filter.lower() != "all":
        normalized = status_filter.lower()
        if normalized == "pending":
            query["status"] = {
                "$in": [PaymentStatus.UPCOMING.value, PaymentStatus.DUE_TODAY.value]
            }
        else:
            try:
                valid_status = PaymentStatus(normalized)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Invalid status filter '{status_filter}'. "
                        "Use all, paid, pending, overdue, upcoming, or due_today."
                    ),
                ) from exc
            query["status"] = valid_status.value

    docs = (
        await db[PAYMENTS_COLLECTION]
        .find(query)
        .sort("installment_number", 1)
        .to_list(length=240)
    )
    return [serialize_payment(doc) for doc in docs]


async def get_overdue_payments(
    db: AsyncIOMotorDatabase, scheme_id: Optional[str] = None
) -> list[PaymentResponse]:
    """Return all overdue (missed) payments."""
    return await list_payments(db, scheme_id=scheme_id, status_filter=PaymentStatus.OVERDUE.value)


async def get_upcoming_payments(
    db: AsyncIOMotorDatabase, scheme_id: Optional[str] = None
) -> list[PaymentResponse]:
    """Return upcoming and due-today payments."""
    return await list_payments(db, scheme_id=scheme_id, status_filter="pending")


async def get_payment_summary(
    db: AsyncIOMotorDatabase, scheme_id: Optional[str] = None
) -> PaymentSummaryResponse:
    """Compute Dashboard summary cards for the active/selected scheme."""
    ref_today = today_ist()
    scheme = await get_target_scheme(db, scheme_id)
    if not scheme:
        return PaymentSummaryResponse(as_of_date=ref_today)

    await sync_payment_statuses(db, scheme["_id"], reference_date=ref_today)
    payments = (
        await db[PAYMENTS_COLLECTION]
        .find({"scheme_id": scheme["_id"]})
        .sort("installment_number", 1)
        .to_list(length=240)
    )

    total_scheme_amount = Decimal("0.00")
    total_paid_amount = Decimal("0.00")
    total_pending_amount = Decimal("0.00")
    paid_months = 0
    missed_months = 0
    upcoming_months = 0
    due_today_months = 0
    next_payment: Optional[dict] = None

    for doc in payments:
        expected = Decimal(str(doc["expected_amount"]))
        total_scheme_amount += expected
        p_status = PaymentStatus(doc["status"])

        if p_status == PaymentStatus.PAID:
            paid_months += 1
            paid_val = (
                Decimal(str(doc["paid_amount"]))
                if doc.get("paid_amount") is not None
                else expected
            )
            total_paid_amount += paid_val
        else:
            total_pending_amount += expected
            if p_status == PaymentStatus.OVERDUE:
                missed_months += 1
            elif p_status == PaymentStatus.DUE_TODAY:
                due_today_months += 1
                if next_payment is None:
                    next_payment = doc
            elif p_status == PaymentStatus.UPCOMING:
                upcoming_months += 1
                if next_payment is None:
                    next_payment = doc

    total_months = len(payments)
    remaining_duration = total_months - paid_months

    return PaymentSummaryResponse(
        scheme_id=str(scheme["_id"]),
        scheme_name=scheme["scheme_name"],
        total_scheme_amount=float(total_scheme_amount),
        monthly_payment_amount=float(scheme["monthly_amount"]),
        total_paid_amount=float(total_paid_amount),
        total_pending_amount=float(total_pending_amount),
        paid_months=paid_months,
        missed_months=missed_months,
        upcoming_months=upcoming_months,
        due_today_months=due_today_months,
        total_months=total_months,
        remaining_duration_months=remaining_duration,
        next_payment_due_date=(
            parse_iso_date(next_payment["due_date"]) if next_payment else None
        ),
        next_payment_amount=(
            float(next_payment["expected_amount"]) if next_payment else None
        ),
        next_payment_status=(
            PaymentStatus(next_payment["status"]) if next_payment else None
        ),
        scheme_end_date=parse_iso_date(scheme["end_date"]),
        as_of_date=ref_today,
    )


async def get_calendar_payments(
    db: AsyncIOMotorDatabase,
    scheme_id: Optional[str] = None,
    month: Optional[str] = None,
) -> CalendarResponse:
    """Return calendar items with Green/Red/Orange/Blue/Grey visual indicators."""
    scheme = await get_target_scheme(db, scheme_id)
    if not scheme:
        return CalendarResponse(scheme_id=None, month=month, items=[])

    await sync_payment_statuses(db, scheme["_id"])
    payments = (
        await db[PAYMENTS_COLLECTION]
        .find({"scheme_id": scheme["_id"]})
        .sort("installment_number", 1)
        .to_list(length=240)
    )

    # Identify the immediate next upcoming installment so it gets BLUE while later ones get GREY.
    next_upcoming_id: Optional[ObjectId] = next(
        (doc["_id"] for doc in payments if doc["status"] == PaymentStatus.UPCOMING.value),
        None,
    )

    items: list[CalendarDayItem] = []
    for doc in payments:
        if month and doc["billing_month"] != month:
            continue

        p_status = PaymentStatus(doc["status"])
        if p_status == PaymentStatus.PAID:
            indicator = CalendarIndicator.GREEN
        elif p_status == PaymentStatus.OVERDUE:
            indicator = CalendarIndicator.RED
        elif p_status == PaymentStatus.DUE_TODAY:
            indicator = CalendarIndicator.ORANGE
        elif doc["_id"] == next_upcoming_id:
            indicator = CalendarIndicator.BLUE
        else:
            indicator = CalendarIndicator.GREY

        items.append(
            CalendarDayItem(
                payment_id=str(doc["_id"]),
                installment_number=int(doc["installment_number"]),
                billing_month=doc["billing_month"],
                month_label=doc["month_label"],
                due_date=parse_iso_date(doc["due_date"]),
                expected_amount=float(doc["expected_amount"]),
                paid_amount=(
                    float(doc["paid_amount"]) if doc.get("paid_amount") is not None else None
                ),
                status=p_status,
                indicator=indicator,
                transaction_reference=doc.get("transaction_reference"),
                payment_date=(
                    parse_iso_date(doc["payment_date"]) if doc.get("payment_date") else None
                ),
            )
        )

    return CalendarResponse(
        scheme_id=str(scheme["_id"]),
        month=month,
        items=items,
    )


async def confirm_payment(
    db: AsyncIOMotorDatabase, payload: PaymentConfirmRequest
) -> PaymentResponse:
    """Confirm an installment as paid after reliable manual or verified notification input."""
    target_doc: Optional[dict] = None

    if payload.payment_id:
        p_oid = parse_object_id(payload.payment_id, "payment_id")
        target_doc = await db[PAYMENTS_COLLECTION].find_one({"_id": p_oid})
    else:
        scheme = await get_target_scheme(db, payload.scheme_id)
        if not scheme:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No active scheme found to confirm payment against.",
            )
        target_doc = await db[PAYMENTS_COLLECTION].find_one(
            {"scheme_id": scheme["_id"], "billing_month": payload.billing_month}
        )

    if not target_doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Target payment record not found.",
        )

    if target_doc.get("status") == PaymentStatus.PAID.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Payment for {target_doc['month_label']} is already confirmed.",
        )

    now = utc_now()
    paid_amount = (
        float(payload.paid_amount)
        if payload.paid_amount is not None
        else float(target_doc["expected_amount"])
    )
    payment_date = payload.payment_date or today_ist()

    set_fields = {
        "status": PaymentStatus.PAID.value,
        "paid_amount": paid_amount,
        "payment_date": format_iso_date(payment_date),
        "paid_at": now,
        "confirmation_source": payload.confirmation_source.value,
        "transaction_reference": payload.transaction_reference,
        "updated_at": now,
    }
    if payload.notes is not None:
        set_fields["notes"] = payload.notes

    try:
        updated = await db[PAYMENTS_COLLECTION].find_one_and_update(
            {"_id": target_doc["_id"], "status": {"$ne": PaymentStatus.PAID.value}},
            {"$set": set_fields},
            return_document=True,
        )
    except DuplicateKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Transaction reference '{payload.transaction_reference}' "
                "is already linked to another payment."
            ),
        ) from exc

    if not updated:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Payment for {target_doc['month_label']} was already confirmed.",
        )

    logger.info(
        "Confirmed payment %s (%s) via %s",
        updated["_id"],
        updated["month_label"],
        payload.confirmation_source.value,
    )
    return serialize_payment(updated)


async def update_payment(
    db: AsyncIOMotorDatabase, payment_id: str, payload: PaymentUpdateRequest
) -> PaymentResponse:
    """Update payment metadata or revert an accidental confirmation safely."""
    p_oid = parse_object_id(payment_id, "payment_id")
    existing = await db[PAYMENTS_COLLECTION].find_one({"_id": p_oid})
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Payment '{payment_id}' not found.",
        )

    updates = payload.model_dump(exclude_unset=True)
    now = utc_now()
    set_fields: dict = {"updated_at": now}

    if updates.get("reset_to_unpaid"):
        due_date = payload.due_date or parse_iso_date(existing["due_date"])
        reverted_status = evaluate_installment_status(
            due_date, PaymentStatus.UPCOMING, today_ist()
        )
        set_fields.update(
            {
                "status": reverted_status.value,
                "paid_amount": None,
                "payment_date": None,
                "paid_at": None,
                "confirmation_source": None,
                "transaction_reference": None,
            }
        )
    else:
        if "paid_amount" in updates and payload.paid_amount is not None:
            set_fields["paid_amount"] = float(payload.paid_amount)
        if "payment_date" in updates and payload.payment_date is not None:
            set_fields["payment_date"] = format_iso_date(payload.payment_date)
        if "transaction_reference" in updates:
            set_fields["transaction_reference"] = payload.transaction_reference

    if "expected_amount" in updates and payload.expected_amount is not None:
        set_fields["expected_amount"] = float(payload.expected_amount)
    if "due_date" in updates and payload.due_date is not None:
        set_fields["due_date"] = format_iso_date(payload.due_date)
        set_fields["billing_month"] = payload.due_date.strftime("%Y-%m")
        set_fields["month_label"] = payload.due_date.strftime("%B %Y")
        if existing.get("status") != PaymentStatus.PAID.value and not updates.get(
            "reset_to_unpaid"
        ):
            set_fields["status"] = evaluate_installment_status(
                payload.due_date, PaymentStatus.UPCOMING, today_ist()
            ).value
    if "notes" in updates:
        set_fields["notes"] = payload.notes

    try:
        updated = await db[PAYMENTS_COLLECTION].find_one_and_update(
            {"_id": p_oid},
            {"$set": set_fields},
            return_document=True,
        )
    except DuplicateKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Duplicate billing month or transaction reference conflict.",
        ) from exc

    return serialize_payment(updated)
