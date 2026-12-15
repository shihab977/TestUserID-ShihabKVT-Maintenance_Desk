# Design — Maintenance Work-Order & Critical Spares Desk

## 1. Problem in one paragraph
A plant runs breakdowns and spares over WhatsApp chat. Parts are consumed without
inventory updates, reservations silently disappear, preventive maintenance (PM)
is cancelled for lack of stock, and nobody can compute MTTR/MTBF from chat.
This app replaces the chat with a single source of truth: machines, work
orders (WOs), spares with reservations, PM schedules, audit history,
notifications and purchase requisitions (PRs), all persisted in SQLite.

## 2. Architecture (deliberately boring)
```
Browser (SPA) ──fetch JSON──> Flask app.py (routes, session auth, role checks)
                                  │
                                  ├─ services.py  business rules & transactions
                                  ├─ analytics.py  MTTR / MTBF / wrench vs waiting
                                  └─ db.py        schema, seed, connections
                                         │
                                      SQLite file (data/maintenance.db)
```
- **Backend:** Flask, app-factory in `app.py`, blueprints not needed at this
  size; modules split by concern (`db`, `services`, `analytics`) instead.
- **Frontend:** one `templates/index.html` + `static/app.js` + `static/style.css`.
  A small SPA with sidebar views (Dashboard, Work Orders, Inventory, PM,
  Analytics, Notifications). No build step — the assessor runs one command.
- **Charts:** Chart.js from CDN for the analytics bar chart; the data table
  beside it is the source of truth and works offline.
- **Persistence:** SQLite file, WAL journal, foreign keys on, seeded **only
  when the users table is empty** so restarts never wipe or duplicate data.
- **Auth:** PIN login (username + PIN), Flask signed session cookie.
  `SECRET_KEY` from env `FLASK_SECRET_KEY` (dev fallback documented, never
  committed). PINs stored as Werkzeug password hashes, never plaintext.

## 3. Data model (normalized, constrained)
| Table | Key contents |
|---|---|
| `users` | id, name (UNIQUE), pin_hash, role |
| `machines` | id, code (UNIQUE, e.g. M01), name, cell, criticality, status |
| `spare_parts` | id, sku (UNIQUE), description, on_hand, reserved, reorder_point, unit_cost; CHECKs: `on_hand>=0, reserved>=0, reserved<=on_hand` |
| `pm_schedules` | id, machine_id FK, spare_id FK, qty_required, due_at, status (`SCHEDULED/AT_RISK/OVERDUE/DONE`), is_overdue derived |
| `spare_reservations` | id, spare_id FK, pm_schedule_id FK, work_order_id FK (nullable), qty, status (`ACTIVE/PREEMPTED/RELEASED/CONSUMED`), created_at. **Source of truth for who reserved what.** |
| `work_orders` | id, machine_id FK, type (`BREAKDOWN/PM`), description, priority, assignee_id FK, status, reported_at |
| `wo_status_history` | id, work_order_id FK, from_status, to_status, actor_id FK, note, created_at — every transition, used for analytics |
| `spare_consumptions` | id, spare_id FK, work_order_id FK, qty, kind (`CONSUMED/PREEMPTED`), reason, actor, created_at |
| `purchase_requisitions` | id, spare_id FK, qty_on_hand_snapshot…, status (`OPEN/ORDERED/RECEIVED/CANCELLED`), created_at. **Partial unique index on `spare_id WHERE status='OPEN'`** = one active PR per spare, enforced by the DB, not hope. |
| `notifications` | id, kind, title, body, target_role, target_user_id (nullable), related ids, is_read, created_at |

Indexes: FK columns, `wo_status_history(work_order_id, created_at)`,
`notifications(is_read, created_at)`, PM due dates.

## 4. Core workflows

### 4.1 Work-order lifecycle (validated in `services.py`)
```
OPEN ──► IN_PROGRESS ◄──► WAITING_FOR_PARTS
              │                    │
              └──────► RESOLVED ──► CLOSED
```
Allowed: `OPEN→IN_PROGRESS`, `IN_PROGRESS→WAITING_FOR_PARTS`,
`WAITING_FOR_PARTS→IN_PROGRESS`, `IN_PROGRESS→RESOLVED`,
`WAITING_FOR_PARTS→RESOLVED`, `RESOLVED→CLOSED`. Everything else → HTTP 409.
Each transition appends a history row with actor + timestamp in the **same
transaction** as the status update. Timestamps are ISO-8601 with offset
(Asia/Kolkata) so seeded history and new events share one format.

### 4.2 Inventory invariant
`available = on_hand − reserved`, always `>= 0`, enforced by CHECK
constraints *and* by re-reading the row inside a `BEGIN IMMEDIATE`
transaction before any mutation. `reserved` on `spare_parts` is a cached
sum kept equal to `SUM(qty)` of `ACTIVE` reservations by the same code path
that mutates reservations; services assert equality before commit.

### 4.3 Emergency preemption (the M05/SP-BRG-6205 case)
`POST /api/inventory/emergency-allocate` — one `BEGIN IMMEDIATE` transaction:
1. Lock & re-read the spare row; verify `qty <= on_hand` and qty is covered
   by **preemptable** reservations.
2. Policy: reservations sorted by PM due date. **The earliest upcoming PM
   reservation is protected and never preempted**; preempt from the
   latest-due reservation backward (deterministic). Sample: M01 due
   2026-11-11 (protected) → preempt M09 due 2026-11-12.
3. `on_hand -= qty; reserved -= qty`; mark preempted reservation(s)
   `PREEMPTED`; insert `spare_consumptions(kind=PREEMPTED, reason, WO)`.
4. PM whose reservation was preempted and still needs stock → `AT_RISK`.
5. Notifications for the reliability engineer (Priya) and storekeeper
   (Mohan); re-evaluate low-stock PR.
Any failure → `ROLLBACK`, nothing half-applied. Result for the sample:
on_hand 3→2, reserved 3→2, available 0, M09 PM `AT_RISK`, M01 untouched,
nothing silently cancelled — the PM stays visible as AT_RISK.

### 4.4 Low-stock purchase requisitions
After every stock-changing operation (and at seed), if
`available <= reorder_point`, insert a PR. The partial unique index makes
"one active PR per spare" a database guarantee; `INSERT … ON CONFLICT DO
NOTHING` semantics under `BEGIN IMMEDIATE` make concurrent consumption safe
(no duplicate PR, no lost update).

### 4.5 Analytics (`analytics.py`, from `wo_status_history` only)
- **MTTR** per machine: mean(reported→resolved) over `BREAKDOWN` WOs that
  reached `RESOLVED`. PMs excluded; `OPEN`/`WAITING_FOR_PARTS` excluded.
- **Wrench time:** sum of `IN_PROGRESS` intervals; **waiting time:** sum of
  `WAITING_FOR_PARTS` intervals (from consecutive history rows).
- **MTBF** per machine: mean gap between consecutive `BREAKDOWN` reported
  times (no runtime meters exist, so calendar gap is the documented proxy).
  Fewer than 2 breakdowns → `N/A`. Seed check: M05 = 87.25 h
  (2026-11-06T11:00 → 2026-11-10T02:15 IST).

## 5. Roles (enforced server-side)
| Action | technician (Arun) | reliability_eng (Priya) | storekeeper (Mohan) | approver (Plant Mgr) |
|---|---|---|---|---|
| Create / progress WO | ✅ | ✅ | – | ✅ |
| Close WO | – | – | – | ✅ |
| Emergency allocate | – | ✅ | ✅ | ✅ |
| Receive stock / PR status | – | – | ✅ | ✅ |
| Create PM | – | ✅ | – | ✅ |

## 6. API surface
`POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me` ·
`GET /api/dashboard` · `GET|POST /api/work-orders`,
`GET /api/work-orders/<id>`, `POST /api/work-orders/<id>/transition` ·
`GET /api/inventory`, `POST /api/inventory/receive`,
`POST /api/inventory/emergency-allocate` ·
`GET|POST /api/pm` · `GET /api/analytics` ·
`GET /api/notifications`, `POST /api/notifications/<id>/read` ·
`GET /api/purchase-requisitions`, `POST /api/purchase-requisitions/<id>/status` ·
`GET /api/machines`, `GET /api/users` (for assignee dropdowns).

## 7. Demo clock
Scenario date is 2026-11-10 IST. PM overdue/at-risk evaluation (and the
seed) is anchored to `PLANT_TODAY` (env, default `2026-11-10`) so the
assessor sees M07 overdue and M01 due tomorrow reproducibly; new WO
transition timestamps use real clock time in Asia/Kolkata. See
ASSUMPTIONS.md for the trade-off.
