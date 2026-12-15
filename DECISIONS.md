# DECISIONS.md

Living document — updated at each stage. Do not claim "works" before tested.

## What works (implemented AND tested — `python tests/test_scenarios.py`, 7/7 groups)
- PIN login for all 4 accounts, bad PIN → 401, role enforcement server-side (403).
- WO create (BREAKDOWN/PM) with machine/type/priority/assignee; lifecycle
  OPEN→IN_PROGRESS↔WAITING_FOR_PARTS→RESOLVED→CLOSED validated (invalid → 409),
  approver-only close, full timestamped history.
- Inventory invariant (CHECK constraints + re-read inside BEGIN IMMEDIATE);
  receive-stock; negative/zero quantities rejected.
- Emergency preemption: WO-401 takes SP-BRG-6205, M09 preempted (M01 protected),
  on_hand 3→2 / reserved 3→2 / available 0, M09 PM AT_RISK, Priya+Mohan notified,
  second allocation 409 with state unchanged (rollback verified).
- Low-stock PRs: generated at seed (BRG/BELT/COOL) and on consumption
  (FILT test), exactly one OPEN PR per spare via partial unique index.
- Analytics: M01 MTTR 3.0 h (wrench 2.5 h), M05 MTTR 3.25 h / MTBF 87.25 h,
  PM WO-399 excluded, unresolved WO-401 excluded, insufficient data → N/A.
- Dashboard counts, PM list with OVERDUE/AT_RISK derivation, notifications
  visibility per role/user + mark-read, SPA pages for all six views.
- Persistence: new app instance over the same DB file keeps created WOs.

## What partly works
- PM completion: resolving a PM-type WO marks the PM DONE and releases its
  reservation; it does not auto-consume the physical spare from stock.
- Chart.js loads from CDN; offline, the analytics table still renders but
  the chart does not.
- `PLANT_TODAY` demo clock (default 2026-11-10) — documented trade-off,
  see ASSUMPTIONS.md #4.

## What I did not do
- Docker (optional per brief). User-management UI, spare-create endpoint,
  machine CRUD (not required; data is seeded per brief).

## ADR entries

### ADR-001: Flask + SQLite + vanilla JS SPA, no build step
- **Decision:** Python Flask (app factory, modules `db.py`/`services.py`/`analytics.py`), SQLite file, single-page HTML/JS frontend, Chart.js via CDN.
- **Alternatives:** FastAPI+React/Vite; server-rendered Jinja only; Docker required.
- **Why:** Brief mandates Flask/SQLite; one-command startup on :8080 matters more than framework novelty in 90 minutes; no build step removes a whole failure class for the assessor.
- **Revisit if:** auth grows beyond PIN demo, or multi-user concurrency beyond SQLite `BEGIN IMMEDIATE` comfort.

### ADR-002: Reservations as first-class rows; partial unique index for PRs
- **Decision:** `spare_reservations` rows are the source of truth for who reserved what; `spare_parts.reserved` is a maintained cached sum. One active PR per spare enforced by `CREATE UNIQUE INDEX … WHERE status='OPEN'`.
- **Alternatives:** reserved counter only (cannot identify *whose* reservation to preempt); app-level "check then insert" for PRs (race-prone).
- **Why:** Preemption must name the victim PM deterministically; DB-level dedup survives concurrent consumption.
- **Revisit if:** reservations ever need partial fulfilment states beyond ACTIVE/PREEMPTED/RELEASED/CONSUMED.

### ADR-003: Latest-due-first preemption, earliest PM protected
- **Decision:** Emergency allocation preempts reservations in reverse due-date order; the earliest-due PM reservation is never preempted.
- **Alternatives:** criticality-first (tie here — both Tier-1); FIFO preemption (would hit M01, contrary to brief); manager manually picks victim (slow, non-deterministic).
- **Why:** Brief's deterministic policy; auditable; M09 flagged AT_RISK, not cancelled.
- **Revisit if:** plant adopts criticality-weighted policy with more data.

### ADR-004: Demo clock `PLANT_TODAY`
- **Decision:** PM overdue/at-risk evaluated against env `PLANT_TODAY` (default 2026-11-10); new event timestamps use real Asia/Kolkata clock.
- **Alternatives:** real `now` everywhere (breaks the seeded scenario on any later date); freeze all clocks (new WOs would carry fake timestamps).
- **Why:** Reproducible grading without lying about event times.
- **Revisit if:** production deployment — then remove `PLANT_TODAY`.

## Where the AI was wrong and how I caught it
1. **M05 MTTR miscalculated as 3.0 h.** WO-400 reported 11:00 → resolved
   14:15 is 3.25 h (wrench 11:15→14:15 = 3.0 h). The analytics test failed
   against the app's correct 3.25; I fixed the test expectation, not the app.
   Caught by running `tests/test_scenarios.py` (6/7 → 7/7 after fix).
2. **Dashboard available-stock arithmetic.** Initially asserted 6 in a test
   comment while the spares sum to 7 (BRG 0 + BELT 1 + FILT 5 + COOL 1);
   caught on recount before the run and corrected to 7.
3. **Notification visibility leaked across roles.** The clause
   `target_user_id IS NULL OR ...` matched every role-targeted row for every
   user, so Priya's live dashboard showed Mohan's LOW_STOCK alerts. Caught
   by inspecting the real :8080 dashboard response. Fixed to
   `target_user_id=? OR (target_user_id IS NULL AND target_role=?)` and
   pinned with cross-role assertions in the preemption test.
