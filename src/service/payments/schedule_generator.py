import calendar
from datetime import date
from decimal import Decimal
from typing import Optional

from bson import ObjectId

from src.api_models.v1.payments.enums import PaymentStatus
from src.core.timezone import format_iso_date, today_ist, utc_now


def add_months(year: int, month: int, offset: int) -> tuple[int, int]:
    """Advance (year, month) by `offset` calendar months."""
    total_months = (year * 12 + (month - 1)) + offset
    target_year, zero_based_month = divmod(total_months, 12)
    return target_year, zero_based_month + 1


def clamp_due_date(year: int, month: int, due_day: int) -> date:
    """Return a valid date in (year, month), clamping due_day to the month's length."""
    _, last_day = calendar.monthrange(year, month)
    return date(year, month, min(due_day, last_day))


def compute_installment_due_date(start_date: date, month_index: int, due_day: int) -> date:
    """Calculate expected payment due date for 0-based installment index."""
    target_year, target_month = add_months(start_date.year, start_date.month, month_index)
    return clamp_due_date(target_year, target_month, due_day)


def evaluate_installment_status(
    due_date: date,
    current_status: PaymentStatus,
    reference_date: Optional[date] = None,
) -> PaymentStatus:
    """Evaluate installment status without ever auto-marking an unpaid record as paid."""
    if current_status == PaymentStatus.PAID:
        return PaymentStatus.PAID

    today = reference_date or today_ist()
    if due_date > today:
        return PaymentStatus.UPCOMING
    if due_date == today:
        return PaymentStatus.DUE_TODAY
    return PaymentStatus.OVERDUE


def build_schedule_documents(
    scheme_id: ObjectId,
    start_date: date,
    monthly_amount: Decimal,
    duration_months: int,
    due_day: int,
    reference_date: Optional[date] = None,
) -> tuple[list[dict], date]:
    """Generate complete monthly installment documents and return (docs, end_date)."""
    now = utc_now()
    ref_date = reference_date or today_ist()
    amount_float = float(monthly_amount)
    documents: list[dict] = []
    last_due_date = start_date

    for index in range(duration_months):
        due_date = compute_installment_due_date(start_date, index, due_day)
        last_due_date = due_date
        status = evaluate_installment_status(due_date, PaymentStatus.UPCOMING, ref_date)

        documents.append(
            {
                "scheme_id": scheme_id,
                "installment_number": index + 1,
                "billing_month": due_date.strftime("%Y-%m"),
                "month_label": due_date.strftime("%B %Y"),
                "due_date": format_iso_date(due_date),
                "expected_amount": amount_float,
                "paid_amount": None,
                "status": status.value,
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

    return documents, last_due_date
