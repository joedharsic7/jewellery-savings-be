from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from src.api_models.v1.payments.enums import (
    CalendarIndicator,
    ConfirmationSource,
    PaymentStatus,
)


def _quantize_amount(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class PaymentResponse(BaseModel):
    """Serialized monthly installment record."""

    id: str
    scheme_id: str
    installment_number: int
    billing_month: str
    month_label: str
    due_date: date
    expected_amount: float
    paid_amount: Optional[float] = None
    status: PaymentStatus
    payment_date: Optional[date] = None
    paid_at: Optional[datetime] = None
    confirmation_source: Optional[ConfirmationSource] = None
    transaction_reference: Optional[str] = None
    notes: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class PaymentConfirmRequest(BaseModel):
    """Request payload to reliably confirm a monthly payment."""

    payment_id: Optional[str] = None
    scheme_id: Optional[str] = None
    billing_month: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    paid_amount: Optional[Decimal] = Field(default=None, gt=0, le=10_000_000)
    payment_date: Optional[date] = None
    transaction_reference: Optional[str] = Field(default=None, max_length=120)
    confirmation_source: ConfirmationSource = ConfirmationSource.MANUAL
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("paid_amount")
    @classmethod
    def validate_paid_amount(cls, value: Optional[Decimal]) -> Optional[Decimal]:
        return _quantize_amount(value) if value is not None else None

    @field_validator("transaction_reference", "notes")
    @classmethod
    def normalize_optional_str(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def require_target_identifier(self) -> "PaymentConfirmRequest":
        if not self.payment_id and not self.billing_month:
            raise ValueError(
                "Either 'payment_id' or 'billing_month' (YYYY-MM) must be provided."
            )
        return self


class PaymentUpdateRequest(BaseModel):
    """Request payload for updating payment metadata or reverting an unpaid error."""

    expected_amount: Optional[Decimal] = Field(default=None, gt=0, le=10_000_000)
    due_date: Optional[date] = None
    paid_amount: Optional[Decimal] = Field(default=None, gt=0, le=10_000_000)
    payment_date: Optional[date] = None
    transaction_reference: Optional[str] = Field(default=None, max_length=120)
    notes: Optional[str] = Field(default=None, max_length=500)
    reset_to_unpaid: bool = False

    @field_validator("expected_amount", "paid_amount")
    @classmethod
    def validate_amounts(cls, value: Optional[Decimal]) -> Optional[Decimal]:
        return _quantize_amount(value) if value is not None else None

    @field_validator("transaction_reference", "notes")
    @classmethod
    def normalize_optional_str(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class PaymentSummaryResponse(BaseModel):
    """Aggregated metrics powering the mobile Dashboard screen."""

    scheme_id: Optional[str] = None
    scheme_name: Optional[str] = None
    total_scheme_amount: float = 0.0
    monthly_payment_amount: float = 0.0
    total_paid_amount: float = 0.0
    total_pending_amount: float = 0.0
    paid_months: int = 0
    missed_months: int = 0
    upcoming_months: int = 0
    due_today_months: int = 0
    total_months: int = 0
    remaining_duration_months: int = 0
    next_payment_due_date: Optional[date] = None
    next_payment_amount: Optional[float] = None
    next_payment_status: Optional[PaymentStatus] = None
    scheme_end_date: Optional[date] = None
    as_of_date: date


class CalendarDayItem(BaseModel):
    """Calendar entry for a single monthly installment."""

    payment_id: str
    installment_number: int
    billing_month: str
    month_label: str
    due_date: date
    expected_amount: float
    paid_amount: Optional[float] = None
    status: PaymentStatus
    indicator: CalendarIndicator
    transaction_reference: Optional[str] = None
    payment_date: Optional[date] = None


class CalendarResponse(BaseModel):
    """Calendar data returned to React Native Calendars."""

    scheme_id: Optional[str] = None
    month: Optional[str] = None
    items: list[CalendarDayItem]
