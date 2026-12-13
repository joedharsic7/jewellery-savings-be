# Personal Jewellery Savings Scheme Tracker — Backend

Local-only FastAPI + MongoDB REST API powering the Personal Jewellery Savings Scheme Tracker mobile application over your home Wi-Fi network.

## Features
- **Single-Configuration Scheme Setup**: Create a scheme once (`POST /api/schemes`) and auto-generate every monthly installment with `Asia/Kolkata` date handling and safe month-end clamping.
- **Automatic Missed Payment Detection**: Compares `due_date` against the current IST date to classify installments as `upcoming`, `due_today`, `overdue`, or `paid`. Never auto-marks an installment as `paid` without explicit confirmation.
- **Dashboard & Calendar APIs**: Aggregates scheme totals, paid/pending amounts, paid/missed month counts, remaining duration, and 5-state calendar indicators (`green`, `red`, `orange`, `blue`, `grey`).
- **Duplicate Protection**: Enforces MongoDB unique indexes on `(scheme_id, installment_number)`, `(scheme_id, billing_month)`, and `transaction_reference`.
- **Daily Background Sync**: Lightweight `APScheduler` job at `00:05 Asia/Kolkata` plus idempotent lazy evaluation on API reads if your PC was turned off overnight.

---

## Prerequisites (Windows Local Setup)
1. **Python 3.11+**
2. **MongoDB Community Edition** running locally on `127.0.0.1:27017`
   - Download & install MongoDB Community Server for Windows (with "Install MongoDB as a Service" checked).
   - Verify the service is running in PowerShell:
     ```powershell
     Get-Service MongoDB
     ```

---

## Installation & Running Locally

```powershell
cd "C:\Users\Joe Dharsic\Documents\hr-hub-be\jewellery-savings-be"

# Activate virtual environment (or create one if missing)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt

# Configure environment variables
Copy-Item .env.example .env -ErrorAction SilentlyContinue

# Start FastAPI server on your LAN IP
python -m uvicorn src.main:app --host 0.0.0.0 --port 8000 --reload
```

Interactive OpenAPI documentation is available locally at:
- Swagger UI: `http://127.0.0.1:8000/docs`
- Health Check: `http://127.0.0.1:8000/api/health`

---

## Connecting Your Android Phone Over Local Wi-Fi
1. Find your Windows PC's local IPv4 address (`ipconfig`, e.g., `192.168.1.50`). Optionally set a DHCP reservation in your router so this IP does not change.
2. Allow inbound TCP port `8000` on your **Private** Windows Firewall profile:
   ```powershell
   New-NetFirewallRule -DisplayName "Jewellery Savings FastAPI" -Direction Inbound -LocalPort 8000 -Protocol TCP -Action Allow -Profile Private
   ```
3. From your phone's browser on the same Wi-Fi, open `http://<PC_LAN_IP>:8000/api/health` to verify connectivity.

---

## API Endpoints

### Health
- `GET /api/health` — Service status, IST time, and MongoDB connection check.

### Schemes
- `POST /api/schemes` — Create scheme & auto-generate complete monthly payment schedule.
- `GET /api/schemes` — List schemes.
- `GET /api/schemes/{scheme_id}` — Get scheme details.
- `PUT /api/schemes/{scheme_id}` — Update scheme & safely recalculate unpaid installments.
- `DELETE /api/schemes/{scheme_id}` — Delete scheme and cascade-delete its payments and notification settings.

### Payments
- `GET /api/payments?status=all|paid|pending|overdue|upcoming|due_today` — List filtered payment history.
- `GET /api/payments/calendar?month=YYYY-MM` — Calendar entries with `green`/`red`/`orange`/`blue`/`grey` indicators.
- `GET /api/payments/summary` — Dashboard metrics (totals, paid/missed months, next due date, remaining duration).
- `GET /api/payments/overdue` — Overdue installments.
- `GET /api/payments/upcoming` — Due-today & upcoming installments.
- `POST /api/payments/confirm` — Confirm a payment (`payment_id` or `billing_month`, optional `paid_amount`, `payment_date`, `transaction_reference`).
- `PUT /api/payments/{payment_id}` — Update metadata or revert an accidental confirmation (`reset_to_unpaid: true`).

### Notifications
- `GET /api/notifications` — Live reminders, overdue alerts, multi-missed alerts, and recent confirmations.
- `GET /api/notifications/settings` — Retrieve reminder & auto-detection preferences.
- `PUT /api/notifications/settings` — Update reminder time, thresholds, and allowed packages.

### Gold Rates (Dharun Bullion API)
- `GET /api/gold-rates` — Latest IBJA gold rates (`24K`/`999`, `23.9K`/`995`, `22K`/`916`, `18K`/`750`, `14K`/`585`) with optional `purity`, `karat`, and `refresh` query parameters.
- `GET /api/gold-rates/history` — Historical gold rates with `purity` (`999`, `995`, `916`, `750`, `585`), `days` (`1-3650`), and `refresh` query parameters.

---

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
