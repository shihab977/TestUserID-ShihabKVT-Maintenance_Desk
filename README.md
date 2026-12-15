# Maintenance Work-Order & Critical Spares Desk

A Flask + SQLite web app that replaces WhatsApp-based breakdown/spare
tracking with one auditable system: work orders with a validated lifecycle,
spare inventory with PM reservations, deterministic emergency preemption,
low-stock purchase requisitions, notifications and MTTR/MTBF analytics.

## Quick start (exact commands)

Prerequisites: Python 3.10+.

```bash
# 1. Install dependencies (use python -m pip; the pip.exe shim may vary by OS)
python -m pip install -r requirements.txt

# 2. Run the app (creates + seeds data/maintenance.db on first run)
python app.py
```

Then open **http://localhost:8080**

The server binds `127.0.0.1:8080`. To use a different port:
`PORT=8090 python app.py` (PowerShell: `$env:PORT=8090; python app.py`).

## Login credentials (demo PINs)

| User | PIN | Role |
|---|---|---|
| Arun | 1111 | technician |
| Priya | 2222 | reliability_eng |
| Mohan | 3333 | storekeeper |
| Plant Manager | 4444 | approver |

## Environment variables (all optional)

| Variable | Default | Purpose |
|---|---|---|
| `PORT` | `8080` | HTTP port |
| `FLASK_SECRET_KEY` | dev fallback (change it) | signs session cookies |
| `DATABASE_PATH` | `data/maintenance.db` | SQLite file (persists across restarts) |
| `PLANT_TODAY` | `2026-11-10` | scenario date for PM overdue evaluation (see ASSUMPTIONS.md #4) |

## Database

- SQLite at `data/maintenance.db` (WAL mode, foreign keys on).
- Schema + the exact brief seed (machines M01/M05/M07/M09, spares, PMs,
  WO-398…WO-401 history) are created automatically on first start.
  Seeding runs **only when the users table is empty**, so restarts keep data.
- **Reset to the pristine scenario:** stop the server, delete
  `data/maintenance.db` (and `-wal`/`-shm` files), restart.

## Tests

```bash
python tests/test_scenarios.py
```

Covers the brief's 15 checks: all four PIN logins + rejection; WO creation;
valid lifecycle walk; invalid-transition rejection (409) and approver-only
close (403); negative/zero stock rejection; emergency preemption of M09
(not M01) for WO-401 with post-state on_hand=2/reserved=2/available=0,
M09 PM `AT_RISK`, Priya+Mohan notifications, and rollback on a second
attempt; low-stock PR generation + one-open-PR-per-spare dedup; analytics
exclusions (PM WO-399 excluded, unresolved WO-401 excluded from MTTR,
M05 MTBF = 87.25 h, single-breakdown MTBF = N/A); persistence across an
app restart over the same DB file.

## Try the headline scenario

1. Log in as **Mohan** (3333) → Inventory → Emergency allocation:
   Spare `SP-BRG-6205`, Work order `WO-401`, Qty `1`, reason e.g.
   "M05 spindle bearing failure" → confirm.
2. Result: on_hand 3→2, reserved 3→2, available 0; M09's PM becomes
   **AT_RISK** (M01's earlier PM is protected); Priya and Mohan receive
   notifications. A second identical allocation is rejected (409).
3. Log in as **Priya** (2222) → Notifications / Analytics to see the
   alerts and MTTR/MTBF (M01 MTTR 3.0 h wrench 2.5 h; M05 MTTR 3.25 h,
   MTBF 87.25 h).

## Project structure

```
app.py             Flask factory, routes, session auth, role enforcement
db.py              Schema, seed, connections, PR/notification helpers
services.py        Business rules: WO lifecycle, stock receive, emergency
                   preemption, PM create/status — all BEGIN IMMEDIATE
analytics.py       MTTR / MTBF / wrench vs waiting from status history
templates/index.html  SPA shell (login + all six views)
static/app.js      SPA logic (fetch API, Chart.js bar chart, tables fallback)
static/style.css   Industrial dashboard styling, responsive sidebar
tests/test_scenarios.py  The 15 brief checks as executable tests
DESIGN.md / ASSUMPTIONS.md / DECISIONS.md / PROMPTS.md / APPROACH.md
```

## API summary

`POST /api/auth/login|logout`, `GET /api/auth/me` · `GET /api/dashboard` ·
`GET|POST /api/work-orders`, `GET /api/work-orders/<id>`,
`POST /api/work-orders/<id>/transition` ·
`GET /api/inventory`, `POST /api/inventory/receive`,
`POST /api/inventory/emergency-allocate` ·
`GET|POST /api/pm`, `POST /api/pm/<id>/status` ·
`GET /api/analytics` · `GET /api/notifications`, `POST /api/notifications/<id>/read` ·
`GET /api/purchase-requisitions`, `POST /api/purchase-requisitions/<id>/status` ·
`GET /api/machines`, `GET /api/users`, `GET /api/health`

## Known limitations (honest list)

- PIN login is a demo control, not production auth (see ASSUMPTIONS.md #5).
- The analytics chart needs CDN internet for Chart.js; the metrics table
  beside it always works.
- Completing a PM work order marks the PM `DONE` and releases its
  reservation — it does **not** auto-consume stock (no consume-on-PM-complete
  flow). Stock consumption happens via emergency allocation / receive.
- MTBF uses calendar gaps between breakdowns (no runtime meters supplied).
- Docker is optional in the brief and was not added.
