# Assumptions & stakeholder-conflict resolutions

Each entry: **Assumption → why → who it affects → revisit if.**

1. **Protected earliest PM.** In the M05 emergency, M01's PM (2026-11-11 08:00)
   is protected; M09's (2026-11-12 06:00) is preempted. Rationale: earliest
   due date = least slack to replan; latest-due-first preemption is
   deterministic and auditable. *Stakeholder conflict:* M05 breakdown vs
   M01/M09 PMs — resolved by due-date order, not by who shouted loudest.
   → Revisit if plant policy is criticality-first (both are Tier-1 here, so
   due date is the only tiebreak available in the data).

2. **Preemption never silently cancels a PM.** M09's PM becomes `AT_RISK`
   and stays on the PM list with its shortfall visible; Priya (reliability)
   and Mohan (storekeeper) are notified. The PM owner decides to expedite,
   substitute, or reschedule — the system flags, humans decide.

3. **SP-BELT-HTD "Reserved 1 for M05"** is read as reserved for M05's next
   PM (2026-11-15, needs 1 belt), consistent with the other reservations
   all being PM-linked. WO-401 (the open M05 breakdown) is the likely
   consumer of a belt only if raised separately; it is seeded
   `WAITING_FOR_PARTS` with the consumption recorded at allocation time,
   not at seed.

4. **Demo date vs real date.** The brief fixes "today" as 2026-11-10 IST.
   PM overdue/at-risk and dashboard counts are evaluated against
   `PLANT_TODAY` (env `PLANT_TODAY`, default `2026-11-10`) so grading is
   reproducible on any calendar date. New transition timestamps use the
   real clock (Asia/Kolkata). → Revisit if this were production: drop
   `PLANT_TODAY` and evaluate against `now`.

5. **PIN login is a demo control, not security.** PINs are stored hashed,
   sessions are signed cookies; this proves role-based *authorization*
   logic. It is not a replacement for SSO/MFA in production.
   → Revisit if deployed beyond a training/demo network.

6. **Low stock means `available <= reorder_point`** (per brief: "drops to
   or below"). At seed this immediately raises PRs for SP-BRG-6205
   (available 0 ≤ 4), SP-BELT-HTD (1 ≤ 2) and SP-COOL-20L (1 ≤ 3). One
   active PR per spare, DB-enforced.

7. **PR quantity** = `reorder_point − available` suggested order qty? No —
   see DECISIONS. Chosen: suggested qty = reorder_point (order up to at
   least the reorder level), displayed with on-hand/available/cost so
   Mohan can adjust. Simpler and defensible for a 90-minute build.

8. **MTBF proxy.** No machine runtime counters were supplied, so MTBF =
   mean calendar gap between consecutive breakdown *reported* times.
   Planned work and unresolved breakdowns contribute nothing. Displayed
   as `N/A` with fewer than 2 breakdowns. → Revisit if runtime meters or
   shift calendars become available.

9. **Wrench vs waiting.** "Reported → started" (response delay) is neither
   wrench nor waiting-for-parts; analytics reports wrench time,
   waiting-for-parts time, and total elapsed (MTTR basis) separately so
   nobody misreads MTTR as hands-on time.

10. **Roles are least-privilege but not petty.** A technician who needs an
    emergency part asks the storekeeper/reliability engineer to allocate
    (403 with a clear message otherwise) — mirroring the real desk.
    Approver can do everything except progress wrench work, and closing a
    WO (RESOLVED→CLOSED) is approver-only as a sign-off step.

11. **Currency** is shown as "Rs" exactly as supplied; no tax/FX.

12. **Seed idempotency.** Seed runs only on an empty DB. Deleting
    `data/maintenance.db` and restarting reseeds the exact scenario —
    used by tests for the "restart persistence" check (restart without
    deletion must *keep* data).

13. **WO-401 waiting timestamp is a seed interpolation.** The brief gives
    reported 02:15 and started 02:30 for WO-401 but no WAITING_FOR_PARTS
    transition time; 02:45 is seeded so waiting-time history is complete.
    It affects no metric (WO-401 is excluded from MTTR as unresolved).
