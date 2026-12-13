from typing import Optional

from fastapi import APIRouter, Depends, Query
from motor.motor_asyncio import AsyncIOMotorDatabase

from src.api.deps import get_db, verify_api_key
from src.api_models.v1.payments.schemas import (
    CalendarResponse,
    PaymentConfirmRequest,
    PaymentResponse,
    PaymentSummaryResponse,
    PaymentUpdateRequest,
)
from src.service.payments import payment_service

router = APIRouter(
    prefix="/api/payments",
    tags=["Payments"],
    dependencies=[Depends(verify_api_key)],
)


@router.get("", response_model=list[PaymentResponse])
async def list_payments(
    scheme_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(
        default="all",
        description="Filter by: all, paid, pending, overdue, upcoming, or due_today",
    ),
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> list[PaymentResponse]:
    """List monthly payment installments with optional status filtering."""
    return await payment_service.list_payments(
        db, scheme_id=scheme_id, status_filter=status
    )


@router.get("/calendar", response_model=CalendarResponse)
async def get_calendar_payments(
    scheme_id: Optional[str] = Query(default=None),
    month: Optional[str] = Query(
        default=None, pattern=r"^\d{4}-\d{2}$", description="Optional YYYY-MM filter"
    ),
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> CalendarResponse:
    """Get calendar entries with Green/Red/Orange/Blue/Grey visual indicators."""
    return await payment_service.get_calendar_payments(
        db, scheme_id=scheme_id, month=month
    )


@router.get("/summary", response_model=PaymentSummaryResponse)
async def get_payment_summary(
    scheme_id: Optional[str] = Query(default=None),
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> PaymentSummaryResponse:
    """Get aggregated financial and schedule metrics for the Dashboard."""
    return await payment_service.get_payment_summary(db, scheme_id=scheme_id)


@router.get("/overdue", response_model=list[PaymentResponse])
async def get_overdue_payments(
    scheme_id: Optional[str] = Query(default=None),
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> list[PaymentResponse]:
    """Get all missed/overdue monthly payments."""
    return await payment_service.get_overdue_payments(db, scheme_id=scheme_id)


@router.get("/upcoming", response_model=list[PaymentResponse])
async def get_upcoming_payments(
    scheme_id: Optional[str] = Query(default=None),
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> list[PaymentResponse]:
    """Get due-today and upcoming monthly payments."""
    return await payment_service.get_upcoming_payments(db, scheme_id=scheme_id)


@router.post("/confirm", response_model=PaymentResponse)
async def confirm_payment(
    payload: PaymentConfirmRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> PaymentResponse:
    """Confirm a monthly payment using explicit confirmation details."""
    return await payment_service.confirm_payment(db, payload)


@router.put("/{payment_id}", response_model=PaymentResponse)
async def update_payment(
    payment_id: str,
    payload: PaymentUpdateRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> PaymentResponse:
    """Update payment metadata or reset an accidental confirmation to unpaid."""
    return await payment_service.update_payment(db, payment_id, payload)
