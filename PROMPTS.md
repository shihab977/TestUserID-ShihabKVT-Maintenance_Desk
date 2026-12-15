# PROMPTS.md — chronological, append-only log

Every entry below is a raw prompt supplied by the user, in order.
Entries are never edited or removed; corrections are appended, not rewritten.

---

## Prompt 1

Hi

---

## Prompt 2

I am building Question 6: The Maintenance Work-Order & Critical Spares Desk for a 90-minute AI-assisted coding assessment.

Act as a senior full-stack engineer. Help me design and implement a complete, functional, reliable maintenance management web application from scratch. Work efficiently, prioritize a working vertical slice, and explain important technical decisions.

IMPORTANT RULES:
1. Build only the application described below.
2. Do not introduce unnecessary features or overcomplicate the architecture.
3. Use clean, maintainable code and a professional, responsive user interface.
4. The application must run locally on port 8080 and be accessible at http://localhost:8080.
5. Database state must persist after application restarts.
6. Do not hardcode secrets or API keys. Use environment variables where necessary.
7. Do not claim a feature works until it has been implemented and tested.
8. First create DESIGN.md (1–2 pages) and ASSUMPTIONS.md, then commit those documents before writing application code. Initialize Git locally. Do not push or create a remote until I have confirmed the repository and submission requirements.
9. Maintain DECISIONS.md with What works / What partly works / What I did not do, ADR entries (Decision / Alternatives / Why / Revisit if), and Where the AI was wrong and how I caught it.
10. Maintain PROMPTS.md as a chronological, append-only log of every raw prompt I send, including failed attempts. Do not invent prompts or claim to have logged prompts that I have not supplied.
11. Do not write my final personal approach document for me. Leave an outline or placeholder for me to complete in my own words.

PROJECT:
The Maintenance Work-Order & Critical Spares Desk.

PROBLEM:
A manufacturing plant currently manages machine breakdowns and spare-parts usage through WhatsApp. Spare parts are consumed without inventory updates, resulting in stockouts and cancelled preventive maintenance.

TECHNOLOGY:
Use Python Flask for the backend, SQLite for persistent storage, HTML, CSS and JavaScript for the frontend, and Chart.js for charts if useful. Use a simple modular architecture. Docker is optional. The application must run on port 8080.

USERS AND LOGIN:
Create PIN-based login with these accounts:
- Arun: PIN 1111, role technician.
- Priya: PIN 2222, role reliability_eng.
- Mohan: PIN 3333, role storekeeper.
- Plant Manager: PIN 4444, role approver.

Implement basic role-based access to relevant actions.

MACHINE DATA:
Today is 2026-11-10 IST.

M01:
Machine: VMC-850 (Cell 1)
Criticality: Tier-1 (Bottleneck)
Next PM: 2026-11-11 08:00
Required PM spare: SP-BRG-6205, quantity 2
Status: RUNNING

M05:
Machine: 5-Axis Mill (Cell 2)
Criticality: Tier-1 (Bottleneck)
Next PM: 2026-11-15 08:00
Required PM spare: SP-BELT-HTD, quantity 1
Status: BREAKDOWN
Open work order: WO-401

M07:
Machine: Surface Grinder (Cell 2)
Criticality: Tier-2
Next PM: 2026-11-09 (OVERDUE)
Required PM spare: SP-FILT-10U, quantity 1
Status: RUNNING

M09:
Machine: Boring Mill (Cell 3)
Criticality: Tier-1 (Bottleneck)
Next PM: 2026-11-12 06:00
Required PM spare: SP-BRG-6205, quantity 1
Status: RUNNING

SPARE INVENTORY:
SP-BRG-6205:
Description: Spindle Angular Bearing
On hand: 3
Reserved: 3 (2 for M01, 1 for M09)
Available: 0
Reorder point: 4
Unit cost: Rs 8500

SP-BELT-HTD:
Description: Timing Drive Belt
On hand: 2
Reserved: 1 for M05
Available: 1
Reorder point: 2
Unit cost: Rs 3200

SP-FILT-10U:
Description: Hydraulic Filter 10-Micron
On hand: 6
Reserved: 1 for M07
Available: 5
Reorder point: 3
Unit cost: Rs 1450

SP-COOL-20L:
Description: Synthetic Coolant Drum
On hand: 1
Reserved: 0
Available: 1
Reorder point: 3
Unit cost: Rs 4800

CORE FEATURES:

1. DASHBOARD
Build a dashboard showing:
- Total machines.
- Running machines.
- Machines under breakdown.
- Open work orders.
- Overdue PMs.
- At-risk PMs.
- Available spare stock.
- Low-stock alerts.
- Recent work orders.
- Critical notifications.

Use a clean industrial dashboard design with sidebar navigation and summary cards.

2. WORK ORDER MANAGEMENT
Implement:
- Create work orders.
- Select machine.
- Work order type: BREAKDOWN or PM.
- Description and priority.
- Assign technician.
- Track status.
- Record timestamps for each status transition.
- View work order details and history.

Work order lifecycle:
OPEN -> IN_PROGRESS <-> WAITING_FOR_PARTS -> RESOLVED -> CLOSED.

Validate allowed transitions. Store transition history with timestamps.

3. INVENTORY MANAGEMENT
Display:
- Spare ID.
- Description.
- On-hand quantity.
- Reserved quantity.
- Available quantity.
- Reorder point.
- Unit cost.

Maintain the invariant at all times:
on_hand >= 0
reserved >= 0
available = on_hand - reserved >= 0

Never permit negative inventory or duplicate allocation of the same physical part.

4. EMERGENCY STOCK PREEMPTION
This is one of the most important business requirements.

Scenario:
M05 experiences an emergency breakdown and needs SP-BRG-6205.
On-hand = 3.
Reserved = 3.
Available = 0.
Two bearings are reserved for M01's PM tomorrow.
One bearing is reserved for M09's PM in two days.

Design an emergency allocation process that permits the emergency to take one reserved bearing without violating inventory invariants.

Use a deterministic policy that protects the earliest upcoming PM reservation. In this sample, preempt M09's reservation rather than M01's.

When preemption occurs:
- Reduce on-hand by one.
- Reduce the appropriate reservation by one.
- Record the emergency consumption.
- Mark M09's PM as AT_RISK.
- Generate a notification for Priya and Mohan.
- Record the reason and affected work order.
- Perform all database changes atomically in a single transaction.
- If any step fails, roll back the complete transaction.

After the transaction:
On-hand = 2.
Reserved = 2.
Available = 0.
M09 PM = AT_RISK.

Do not silently cancel the affected PM.

5. PREVENTIVE MAINTENANCE
Implement:
- PM schedule list.
- Upcoming PMs.
- Overdue PMs.
- AT_RISK PMs.
- Required spare quantities.
- Reservation tracking.
- PM status updates.

If an emergency consumes a reserved PM spare, flag the affected PM AT_RISK immediately.

6. PURCHASE REQUISITION ALERTS
Whenever available stock drops to or below its reorder point, automatically create a purchase requisition alert.

Requirements:
- One active low-stock alert per spare item.
- Do not create duplicate active alerts.
- Allow the storekeeper to view alerts.
- Include spare ID, quantity, reorder point and unit cost.
- Record creation time and status.

Handle concurrent stock consumption safely using database transactions and a unique constraint or equivalent deduplication mechanism.

Use SQLite transaction locking appropriately, such as BEGIN IMMEDIATE, for inventory-changing operations.

7. MAINTENANCE ANALYTICS
Implement MTTR and MTBF calculations per machine.

MTTR:
Average elapsed repair time for completed unplanned breakdown work orders, from reported time to resolved time.

MTBF:
Average operating time between consecutive unplanned breakdowns. Exclude planned maintenance and do not treat an unresolved breakdown as a completed repair.

Important:
- Exclude all PM work orders from both metrics.
- Exclude OPEN and WAITING_FOR_PARTS work orders from completed repair averages.
- Separate wrench time from waiting-for-parts time.
- Display metrics per machine.
- Clearly display N/A when there is insufficient data.

Use timestamp transition history to calculate wrench time and waiting-for-parts time.

SAMPLE WORK ORDER HISTORY:
WO-398:
Asset M01
Type BREAKDOWN
Reported 2026-11-02T03:10:00+05:30
Started 2026-11-02T03:40:00+05:30
Resolved 2026-11-02T06:10:00+05:30
Status CLOSED

WO-399:
Asset M01
Type PM
Reported 2026-11-05T08:00:00+05:30
Started 2026-11-05T08:15:00+05:30
Resolved 2026-11-05T09:45:00+05:30
Status CLOSED

WO-400:
Asset M05
Type BREAKDOWN
Reported 2026-11-06T11:00:00+05:30
Started 2026-11-06T11:15:00+05:30
Resolved 2026-11-06T14:15:00+05:30
Status CLOSED

WO-401:
Asset M05
Type BREAKDOWN
Reported 2026-11-10T02:15:00+05:30
Started 2026-11-10T02:30:00+05:30
Resolved null
Status WAITING_FOR_PARTS

Seed this history into the database.

8. NOTIFICATIONS
Implement notifications for:
- Emergency stock preemption.
- PM becoming AT_RISK.
- Low-stock purchase requisitions.
- Overdue PMs.
- New breakdown work orders.

Show notifications in the dashboard and relevant role views.

9. USER INTERFACE
Create a professional industrial maintenance dashboard.

Include:
- Login page.
- Main dashboard.
- Work orders page.
- Inventory page.
- Preventive maintenance page.
- Analytics page.
- Notifications page.

Use:
- Responsive sidebar.
- Clean typography.
- Consistent spacing.
- Status badges.
- Tables with useful filters.
- Clear action buttons.
- Confirmation before critical inventory operations.
- Success and error messages.

Avoid unnecessary animations and decorative elements. Focus on usability and reliability.

DATABASE:
Design normalized SQLite tables for:
- Users.
- Machines.
- Spare parts.
- Spare reservations.
- Preventive maintenance schedules.
- Work orders.
- Work order status history.
- Spare consumption transactions.
- Purchase requisitions.
- Notifications.

Use foreign keys, appropriate indexes, constraints and transactions.

API:
Create REST endpoints for:
- Authentication.
- Dashboard data.
- Work orders.
- Inventory.
- Emergency allocation.
- Preventive maintenance.
- Analytics.
- Notifications.
- Purchase requisitions.

VALIDATION AND TESTING:
Test the following scenarios:
1. Login with all four provided PINs.
2. Create a breakdown work order.
3. Move a work order through valid lifecycle transitions.
4. Reject invalid status transitions.
5. Prevent negative stock.
6. Prevent duplicate physical spare allocation.
7. Preempt M09's reservation for M05's emergency.
8. Verify M09 becomes AT_RISK.
9. Verify inventory quantities after preemption.
10. Verify notifications are generated atomically.
11. Verify low-stock purchase requisition generation.
12. Verify duplicate requisition prevention.
13. Verify PM work orders are excluded from MTTR and MTBF.
14. Verify unresolved WO-401 is excluded from completed MTTR.
15. Verify persistence after restarting the server.

DOCUMENTATION:
Create these root-level files:
- README.md: project overview, requirements, installation, exact startup instructions, database setup, test instructions and login credentials.
- DESIGN.md: architecture, data model, important workflows and design choices (1–2 pages).
- ASSUMPTIONS.md: assumptions and how stakeholder conflicts were resolved.
- DECISIONS.md: summary of what works, partly works and was not done; ADR records with Decision / Alternatives / Why / Revisit if; Where the AI was wrong and how I caught it.
- PROMPTS.md: chronological record of every actual prompt I send, without fabricating entries.
- APPROACH.md: create a placeholder only. I will personally write the final explanation of my approach, design choices, trade-offs and AI assistance in my own words.

DEVELOPMENT ORDER:
Phase 1: Inspect the project directory and explain the planned architecture.
Phase 2: Create DESIGN.md and ASSUMPTIONS.md and commit them before application code.
Phase 3: Create the database schema and seed data.
Phase 4: Build backend APIs and business logic.
Phase 5: Build the frontend.
Phase 6: Implement analytics, alerts and emergency allocation.
Phase 7: Run tests and fix issues.
Phase 8: Complete documentation and verify startup instructions.

GIT:
Make small, meaningful commits after each major working stage. Do not commit secrets, .env files, databases containing sensitive information, virtual environments or generated files. Create a .gitignore.

FINAL REQUIREMENTS:
- The application must actually run.
- Start it on port 8080.
- Use persistent SQLite storage.
- All essential pages must work.
- Business rules must be enforced in the backend, not only the frontend.
- Report what has been implemented, what has been tested, what remains incomplete and the exact command to run the application.
- Do not hide errors or pretend unimplemented functionality works.

Start by inspecting the directory and preparing the design and assumptions documents. Ask me only when a decision genuinely requires my input.

---

## Prompt 3
Improve the existing dashboard UI. Make the summary cards look better, improve the sidebar, add clear status colours, and make recent work orders and notifications easier to read. Ensure the dashboard is responsive on mobile and desktop. Use actual database data and don't break any existing functionality. Keep the changes simple and clean. After finishing, show me the changes without committing them.

Improve the existing dashboard UI. Make the summary cards look better, improve the sidebar, add clear status colours, and make recent work orders and notifications easier to read. Ensure the dashboard is responsive on mobile and desktop. Use actual database data and don't break any existing functionality. Keep the changes simple and clean. After finishing, show me the changes without committing them.

---

## Prompt 4

Improve the work orders page by adding search and filters. Allow users to search by work order ID and machine name, and filter by status, priority and work order type. Keep the design simple and responsive. Use existing database data and don't break any current functionality. Show me the changes without committing them.

---

## Prompt 5

can u create a simple summary in very simple words of ehat have been done so far in very simple words

---

## Prompt 6

Improve the inventory page by adding clear stock status indicators for available, reserved and low-stock items. Highlight items that need reordering and make the table easier to read. Add a simple search option for spare parts. Use actual database values and preserve all existing inventory logic. Keep the changes simple and don't commit automatically.

---

## Prompt 7

Improve the notifications page by organizing alerts into categories such as emergency stock allocation, low inventory, overdue PMs and breakdown reports. Highlight critical notifications and display their date and status clearly. Add a simple filter to view different notification types. Use existing database data and don't change the current notification logic. Keep the design simple and responsive. Don't commit automatically.

---

## Prompt 8

Improve the analytics page by presenting MTTR and MTBF in a clearer way. Add simple charts for machine-wise maintenance performance and make the metrics easier to understand. Clearly show N/A when there is insufficient data. Keep the existing calculation logic unchanged and use actual database values. Make the page responsive and don't commit automatically.

---

## Prompt 9

in very simple sy=ummary like manner can you say what is done

---

## Prompt 10

noo i want u to explain the iverall project in very simple words in very simple words like what is happening ehat is the problem in bery simoke easy understanidn gwords

---

## Prompt 11

can u explain the tech stack used
