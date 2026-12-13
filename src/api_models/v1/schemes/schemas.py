from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from pydantic import BaseModel, Field, field_validator


def _quantize_amount(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class SchemeCreate(BaseModel):
    """Request payload for creating a jewellery savings scheme."""

    scheme_name: str = Field(..., min_length=1, max_length=120)
    start_date: date
    monthly_amount: Decimal = Field(..., gt=0, le=10_000_000)
    duration_months: int = Field(..., ge=1, le=120)
    due_day: int = Field(..., ge=1, le=31)
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("scheme_name")
    @classmethod
    def strip_scheme_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Scheme name cannot be empty.")
        return cleaned

    @field_validator("monthly_amount")
    @classmethod
    def validate_amount(cls, value: Decimal) -> Decimal:
        return _quantize_amount(value)

    @field_validator("notes")
    @classmethod
    def normalize_notes(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class SchemeUpdate(BaseModel):
    """Request payload for updating an existing scheme configuration."""

    scheme_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    start_date: Optional[date] = None
    monthly_amount: Optional[Decimal] = Field(default=None, gt=0, le=10_000_000)
    duration_months: Optional[int] = Field(default=None, ge=1, le=120)
    due_day: Optional[int] = Field(default=None, ge=1, le=31)
    notes: Optional[str] = Field(default=None, max_length=500)
    is_active: Optional[bool] = None

    @field_validator("scheme_name")
    @classmethod
    def strip_scheme_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Scheme name cannot be empty.")
        return cleaned

    @field_validator("monthly_amount")
    @classmethod
    def validate_amount(cls, value: Optional[Decimal]) -> Optional[Decimal]:
        if value is None:
            return None
        return _quantize_amount(value)

    @field_validator("notes")
    @classmethod
    def normalize_notes(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class SchemeResponse(BaseModel):
    """Serialized scheme details returned by API endpoints."""

    id: str
    scheme_name: str
    start_date: date
    monthly_amount: float
    duration_months: int
    due_day: int
    end_date: date
    notes: Optional[str] = None
    is_active: bool
    total_scheme_amount: float
    created_at: datetime
    updated_at: datetime


class SchemeDeleteResponse(BaseModel):
    """Response payload returned after deleting a scheme and its related records."""

    deleted: bool = True
    scheme_id: str
    deleted_payments_count: int
    message: str
