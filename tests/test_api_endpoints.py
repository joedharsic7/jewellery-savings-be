from datetime import date, timedelta

import httpx
import pytest
import pytest_asyncio

from src import settings
from src.core.timezone import today_ist
from src.main import create_app
from tests.in_memory_db import InMemoryDatabase


@pytest_asyncio.fixture
async def client():
    db = InMemoryDatabase()
    app = create_app(db_override=db, start_scheduler=False)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as async_client:
            yield async_client


@pytest.mark.asyncio
async def test_health_endpoint(client: httpx.AsyncClient):
    res = await client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["timezone"] == "Asia/Kolkata"
    assert body["mongodb_connected"] is True


@pytest.mark.asyncio
async def test_full_scheme_schedule_summary_calendar_and_confirm_flow(
    client: httpx.AsyncClient,
):
    today = today_ist()
    # Anchor start_date 2 months ago, with due_day set to today's day so:
    # month 1 & 2 are overdue, month 3 is due_today, month 4 is next upcoming (blue),
    # and months 5..6 are future (grey).
    two_months_ago_year = today.year
    two_months_ago_month = today.month - 2
    if two_months_ago_month <= 0:
        two_months_ago_month += 12
        two_months_ago_year -= 1
    start_date = date(two_months_ago_year, two_months_ago_month, 1)

    create_payload = {
        "scheme_name": "Anand Jewellers",
        "start_date": start_date.isoformat(),
        "monthly_amount": 5000,
        "duration_months": 6,
        "due_day": today.day,
        "notes": "Gold saving plan",
    }
    create_res = await client.post("/api/schemes", json=create_payload)
    assert create_res.status_code == 201
    scheme = create_res.json()
    scheme_id = scheme["id"]
    assert scheme["scheme_name"] == "Anand Jewellers"
    assert scheme["total_scheme_amount"] == 30000.0
    assert scheme["duration_months"] == 6

    # List & get scheme
    list_res = await client.get("/api/schemes")
    assert list_res.status_code == 200
    assert len(list_res.json()) == 1

    get_res = await client.get(f"/api/schemes/{scheme_id}")
    assert get_res.status_code == 200
    assert get_res.json()["id"] == scheme_id

    # Check auto-generated schedule & missed payment detection
    payments_res = await client.get("/api/payments")
    assert payments_res.status_code == 200
    payments = payments_res.json()
    assert len(payments) == 6
    assert payments[0]["status"] == "overdue"
    assert payments[1]["status"] == "overdue"
    assert payments[2]["status"] == "due_today"
    assert payments[3]["status"] == "upcoming"
    assert payments[4]["status"] == "upcoming"

    # Confirm month 1 as paid
    first_payment_id = payments[0]["id"]
    confirm_res = await client.post(
        "/api/payments/confirm",
        json={
            "payment_id": first_payment_id,
            "paid_amount": 5000,
            "payment_date": today.isoformat(),
            "transaction_reference": "UTR9988776655",
        },
    )
    assert confirm_res.status_code == 200
    confirmed = confirm_res.json()
    assert confirmed["status"] == "paid"
    assert confirmed["transaction_reference"] == "UTR9988776655"

    # Duplicate confirmation on same installment must fail with 409
    dup_confirm_res = await client.post(
        "/api/payments/confirm",
        json={"payment_id": first_payment_id},
    )
    assert dup_confirm_res.status_code == 409

    # Duplicate transaction_reference across another installment must fail with 409
    dup_ref_res = await client.post(
        "/api/payments/confirm",
        json={
            "payment_id": payments[1]["id"],
            "transaction_reference": "UTR9988776655",
        },
    )
    assert dup_ref_res.status_code == 409

    # Filter endpoints
    paid_list = (await client.get("/api/payments", params={"status": "paid"})).json()
    assert len(paid_list) == 1

    overdue_list = (await client.get("/api/payments/overdue")).json()
    assert len(overdue_list) == 1
    assert overdue_list[0]["id"] == payments[1]["id"]

    upcoming_list = (await client.get("/api/payments/upcoming")).json()
    assert len(upcoming_list) == 4  # 1 due_today + 3 upcoming

    # Dashboard summary
    summary = (await client.get("/api/payments/summary")).json()
    assert summary["total_scheme_amount"] == 30000.0
    assert summary["monthly_payment_amount"] == 5000.0
    assert summary["total_paid_amount"] == 5000.0
    assert summary["total_pending_amount"] == 25000.0
    assert summary["paid_months"] == 1
    assert summary["missed_months"] == 1
    assert summary["due_today_months"] == 1
    assert summary["remaining_duration_months"] == 5
    assert summary["next_payment_due_date"] == today.isoformat()

    # Calendar indicators
    cal = (await client.get("/api/payments/calendar")).json()
    indicators = [item["indicator"] for item in cal["items"]]
    assert indicators == ["green", "red", "orange", "blue", "grey", "grey"]

    # Notifications feed
    notif_res = await client.get("/api/notifications")
    assert notif_res.status_code == 200
    notif_types = [n["type"] for n in notif_res.json()["notifications"]]
    assert "overdue" in notif_types
    assert "due_today" in notif_types
    assert "payment_confirmed" in notif_types

    # Update scheme duration and verify paid installment is preserved
    upd_res = await client.put(
        f"/api/schemes/{scheme_id}",
        json={"duration_months": 8, "monthly_amount": 6000},
    )
    assert upd_res.status_code == 200
    assert upd_res.json()["total_scheme_amount"] == 48000.0

    updated_payments = (await client.get("/api/payments")).json()
    assert len(updated_payments) == 8
    assert updated_payments[0]["status"] == "paid"
    assert updated_payments[0]["expected_amount"] == 5000.0  # Paid record untouched
    assert updated_payments[1]["expected_amount"] == 6000.0  # Unpaid updated

    # Revert accidental confirmation via PUT /api/payments/{id}
    revert_res = await client.put(
        f"/api/payments/{first_payment_id}",
        json={"reset_to_unpaid": True},
    )
    assert revert_res.status_code == 200
    assert revert_res.json()["status"] == "overdue"
    assert revert_res.json()["paid_amount"] is None


@pytest.mark.asyncio
async def test_notification_settings_and_multi_missed_alert(client: httpx.AsyncClient):
    today = today_ist()
    start_year = today.year - 1
    await client.post(
        "/api/schemes",
        json={
            "scheme_name": "Kalyan Chit",
            "start_date": date(start_year, today.month, 1).isoformat(),
            "monthly_amount": 2500,
            "duration_months": 12,
            "due_day": max(1, (today - timedelta(days=1)).day),
        },
    )

    settings_res = await client.get("/api/notifications/settings")
    assert settings_res.status_code == 200
    assert settings_res.json()["reminder_time"] == "09:00"

    put_settings = await client.put(
        "/api/notifications/settings",
        json={
            "reminder_time": "08:30",
            "multi_missed_threshold": 2,
            "auto_detection_enabled": True,
            "allowed_package_names": ["com.example.store"],
        },
    )
    assert put_settings.status_code == 200
    assert put_settings.json()["reminder_time"] == "08:30"
    assert put_settings.json()["allowed_package_names"] == ["com.example.store"]

    notif_feed = (await client.get("/api/notifications")).json()
    assert any(n["type"] == "multi_missed_alert" for n in notif_feed["notifications"])


@pytest.mark.asyncio
async def test_optional_api_key_protection(monkeypatch):
    monkeypatch.setattr(settings, "API_KEY", "local-secret-123")
    db = InMemoryDatabase()
    app = create_app(db_override=db, start_scheduler=False)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as c:
            unauth = await c.get("/api/schemes")
            assert unauth.status_code == 401

            auth = await c.get(
                "/api/schemes", headers={"X-API-Key": "local-secret-123"}
            )
            assert auth.status_code == 200


@pytest.mark.asyncio
async def test_delete_scheme_cascades_payments_and_settings(client: httpx.AsyncClient):
    create_res = await client.post(
        "/api/schemes",
        json={
            "scheme_name": "Delete Me Jewellers",
            "start_date": "2026-08-01",
            "monthly_amount": 3000,
            "duration_months": 4,
            "due_day": 10,
        },
    )
    assert create_res.status_code == 201
    scheme_id = create_res.json()["id"]

    del_res = await client.delete(f"/api/schemes/{scheme_id}")
    assert del_res.status_code == 200
    body = del_res.json()
    assert body["deleted"] is True
    assert body["scheme_id"] == scheme_id
    assert body["deleted_payments_count"] == 4

    get_res = await client.get(f"/api/schemes/{scheme_id}")
    assert get_res.status_code == 404

    payments_res = await client.get("/api/payments")
    assert payments_res.status_code == 200
    assert payments_res.json() == []

    settings_res = await client.get("/api/notifications/settings")
    assert settings_res.status_code == 404

    missing_del = await client.delete(f"/api/schemes/{scheme_id}")
    assert missing_del.status_code == 404

    invalid_del = await client.delete("/api/schemes/not-an-object-id")
    assert invalid_del.status_code == 400
