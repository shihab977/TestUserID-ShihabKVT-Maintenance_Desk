# DECISIONS.md

Living document — updated at each stage. Do not claim "works" before tested.

## What works
- (Phase 2) DESIGN.md + ASSUMPTIONS.md written and committed before code.

## What partly works
- Nothing yet — application code not started at this commit.

## What I did not do
- No application code yet (by design, per brief Phase 2).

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
- (none recorded yet — append-only; entries added only when actually caught)
