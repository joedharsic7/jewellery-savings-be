from datetime import date
from decimal import Decimal

from bson import ObjectId

from src.api_models.v1.payments.enums import PaymentStatus
from src.service.payments.schedule_generator import (
    add_months,
    build_schedule_documents,
    clamp_due_date,
    evaluate_installment_status,
)


def test_add_months_across_year_boundary():
    assert add_months(2026, 8, 0) == (2026, 8)
    assert add_months(2026, 8, 5) == (2027, 1)
    assert add_months(2026, 8, 11) == (2027, 7)


def test_clamp_due_date_for_short_and_leap_months():
    assert clamp_due_date(2027, 2, 31) == date(2027, 2, 28)
    assert clamp_due_date(2028, 2, 31) == date(2028, 2, 29)
    assert clamp_due_date(2027, 4, 31) == date(2027, 4, 30)


def test_build_schedule_documents_matches_user_example():
    scheme_id = ObjectId()
    docs, end_date = build_schedule_documents(
        scheme_id=scheme_id,
        start_date=date(2026, 8, 1),
        monthly_amount=Decimal("5000.00"),
        duration_months=12,
        due_day=10,
        reference_date=date(2026, 8, 5),
    )

    assert len(docs) == 12
    assert docs[0]["month_label"] == "August 2026"
    assert docs[0]["due_date"] == "2026-08-10"
    assert docs[0]["expected_amount"] == 5000.0
    assert docs[-1]["month_label"] == "July 2027"
    assert docs[-1]["due_date"] == "2027-07-10"
    assert end_date == date(2027, 7, 10)
    assert all(d["status"] == PaymentStatus.UPCOMING.value for d in docs)


def test_evaluate_installment_status_never_auto_marks_paid():
    past_due = date(2026, 9, 10)
    today = date(2026, 12, 12)

    assert (
        evaluate_installment_status(past_due, PaymentStatus.UPCOMING, today)
        == PaymentStatus.OVERDUE
    )
    assert (
        evaluate_installment_status(today, PaymentStatus.UPCOMING, today)
        == PaymentStatus.DUE_TODAY
    )
    assert (
        evaluate_installment_status(date(2027, 1, 10), PaymentStatus.UPCOMING, today)
        == PaymentStatus.UPCOMING
    )
    assert (
        evaluate_installment_status(past_due, PaymentStatus.PAID, today)
        == PaymentStatus.PAID
    )
