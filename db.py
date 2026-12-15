"""Database layer: schema, seeding, connections, low-level helpers.

All timestamps are ISO-8601 strings with +05:30 offset (Asia/Kolkata).
Connections use isolation_level=None (autocommit) so that services.py can
control transactions explicitly with BEGIN IMMEDIATE / COMMIT / ROLLBACK.
"""
import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone

from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "data", "maintenance.db")


def now_iso():
    return datetime.now(IST).replace(microsecond=0).isoformat()


def plant_today():
    """Scenario 'today' for PM overdue evaluation (env-overridable)."""
    raw = os.environ.get("PLANT_TODAY", "2026-11-10")[:10]
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return date(2026, 11, 10)


def get_conn(db_path):
    path = db_path or os.environ.get("DATABASE_PATH") or DEFAULT_DB_PATH
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.isolation_level = None  # explicit transaction control
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


@contextmanager
def immediate_transaction(conn):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except Exception:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    pin_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('technician','reliability_eng','storekeeper','approver'))
);
CREATE TABLE IF NOT EXISTS machines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    cell TEXT NOT NULL DEFAULT '',
    criticality TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'RUNNING' CHECK (status IN ('RUNNING','BREAKDOWN'))
);
CREATE TABLE IF NOT EXISTS spare_parts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sku TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL,
    on_hand INTEGER NOT NULL CHECK (on_hand >= 0),
    reserved INTEGER NOT NULL CHECK (reserved >= 0),
    reorder_point INTEGER NOT NULL CHECK (reorder_point >= 0),
    unit_cost INTEGER NOT NULL CHECK (unit_cost >= 0),
    CHECK (reserved <= on_hand)
);
CREATE TABLE IF NOT EXISTS pm_schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    machine_id INTEGER NOT NULL REFERENCES machines(id),
    spare_id INTEGER REFERENCES spare_parts(id),
    qty_required INTEGER NOT NULL DEFAULT 0 CHECK (qty_required >= 0),
    due_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'SCHEDULED'
        CHECK (status IN ('SCHEDULED','AT_RISK','DONE','CANCELLED')),
    notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS spare_reservations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    spare_id INTEGER NOT NULL REFERENCES spare_parts(id),
    pm_schedule_id INTEGER REFERENCES pm_schedules(id),
    work_order_id INTEGER REFERENCES work_orders(id),
    qty INTEGER NOT NULL CHECK (qty > 0),
    status TEXT NOT NULL DEFAULT 'ACTIVE'
        CHECK (status IN ('ACTIVE','PREEMPTED','RELEASED','CONSUMED')),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS work_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    machine_id INTEGER NOT NULL REFERENCES machines(id),
    pm_schedule_id INTEGER REFERENCES pm_schedules(id),
    type TEXT NOT NULL CHECK (type IN ('BREAKDOWN','PM')),
    description TEXT NOT NULL,
    priority TEXT NOT NULL DEFAULT 'MEDIUM'
        CHECK (priority IN ('LOW','MEDIUM','HIGH','CRITICAL')),
    assignee_id INTEGER REFERENCES users(id),
    status TEXT NOT NULL DEFAULT 'OPEN'
        CHECK (status IN ('OPEN','IN_PROGRESS','WAITING_FOR_PARTS','RESOLVED','CLOSED')),
    reported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wo_status_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    work_order_id INTEGER NOT NULL REFERENCES work_orders(id),
    from_status TEXT,
    to_status TEXT NOT NULL,
    actor_id INTEGER REFERENCES users(id),
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS spare_consumptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    spare_id INTEGER NOT NULL REFERENCES spare_parts(id),
    work_order_id INTEGER REFERENCES work_orders(id),
    pm_schedule_id INTEGER REFERENCES pm_schedules(id),
    reservation_id INTEGER REFERENCES spare_reservations(id),
    qty INTEGER NOT NULL CHECK (qty > 0),
    kind TEXT NOT NULL CHECK (kind IN ('CONSUMED','PREEMPTED','RECEIVED')),
    reason TEXT NOT NULL DEFAULT '',
    actor_id INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS purchase_requisitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    spare_id INTEGER NOT NULL REFERENCES spare_parts(id),
    suggested_qty INTEGER NOT NULL CHECK (suggested_qty > 0),
    available_snapshot INTEGER NOT NULL,
    reorder_point_snapshot INTEGER NOT NULL,
    unit_cost_snapshot INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN'
        CHECK (status IN ('OPEN','ORDERED','RECEIVED','CANCELLED')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_one_open_pr_per_spare
    ON purchase_requisitions(spare_id) WHERE status = 'OPEN';
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    target_role TEXT,
    target_user_id INTEGER REFERENCES users(id),
    work_order_id INTEGER REFERENCES work_orders(id),
    spare_id INTEGER REFERENCES spare_parts(id),
    pm_schedule_id INTEGER REFERENCES pm_schedules(id),
    is_read INTEGER NOT NULL DEFAULT 0 CHECK (is_read IN (0,1)),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_wo_history ON wo_status_history(work_order_id, created_at);
CREATE INDEX IF NOT EXISTS ix_reservations_spare ON spare_reservations(spare_id, status);
CREATE INDEX IF NOT EXISTS ix_pm_due ON pm_schedules(due_at);
CREATE INDEX IF NOT EXISTS ix_notif_read ON notifications(is_read, created_at);
CREATE INDEX IF NOT EXISTS ix_wo_machine ON work_orders(machine_id, status);
"""


def notify(conn, kind, title, body="", target_role=None, target_user_id=None,
           work_order_id=None, spare_id=None, pm_schedule_id=None, created_at=None):
    """Insert a notification. Caller owns the surrounding transaction."""
    conn.execute(
        "INSERT INTO notifications (kind,title,body,target_role,target_user_id,"
        "work_order_id,spare_id,pm_schedule_id,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (kind, title, body, target_role, target_user_id,
         work_order_id, spare_id, pm_schedule_id, created_at or now_iso()),
    )


def ensure_low_stock_pr(conn, spare, ts=None):
    """Create the single OPEN PR for a spare if available <= reorder_point.

    Must be called inside a transaction. The partial unique index is the
    backstop; IntegrityError here simply means an OPEN PR already exists.
    Returns True if a new PR (and notification) was created.
    """
    available = spare["on_hand"] - spare["reserved"]
    if available > spare["reorder_point"]:
        return False
    ts = ts or now_iso()
    try:
        conn.execute(
            "INSERT INTO purchase_requisitions (spare_id,suggested_qty,"
            "available_snapshot,reorder_point_snapshot,unit_cost_snapshot,"
            "status,created_at,updated_at) VALUES (?,?,?,?,?,'OPEN',?,?)",
            (spare["id"], spare["reorder_point"], available,
             spare["reorder_point"], spare["unit_cost"], ts, ts),
        )
    except sqlite3.IntegrityError:
        return False
    notify(
        conn, "LOW_STOCK",
        f"Low stock: {spare['sku']}",
        f"Available {available} is at/below reorder point {spare['reorder_point']}. "
        f"Suggested order qty {spare['reorder_point']} x Rs {spare['unit_cost']}.",
        target_role="storekeeper", spare_id=spare["id"], created_at=ts,
    )
    return True


def _seed(conn):
    """Seed the exact brief scenario. Only called on an empty users table."""
    ts_seed = "2026-11-10T08:00:00+05:30"
    users = [
        (1, "Arun", "1111", "technician"),
        (2, "Priya", "2222", "reliability_eng"),
        (3, "Mohan", "3333", "storekeeper"),
        (4, "Plant Manager", "4444", "approver"),
    ]
    conn.executemany(
        "INSERT INTO users (id,name,pin_hash,role) VALUES (?,?,?,?)",
        [(i, n, generate_password_hash(p), r) for i, n, p, r in users],
    )
    machines = [
        (1, "M01", "VMC-850", "Cell 1", "Tier-1 (Bottleneck)", "RUNNING"),
        (2, "M05", "5-Axis Mill", "Cell 2", "Tier-1 (Bottleneck)", "BREAKDOWN"),
        (3, "M07", "Surface Grinder", "Cell 2", "Tier-2", "RUNNING"),
        (4, "M09", "Boring Mill", "Cell 3", "Tier-1 (Bottleneck)", "RUNNING"),
    ]
    conn.executemany(
        "INSERT INTO machines (id,code,name,cell,criticality,status) VALUES (?,?,?,?,?,?)",
        machines,
    )
    spares = [
        (1, "SP-BRG-6205", "Spindle Angular Bearing", 3, 3, 4, 8500),
        (2, "SP-BELT-HTD", "Timing Drive Belt", 2, 1, 2, 3200),
        (3, "SP-FILT-10U", "Hydraulic Filter 10-Micron", 6, 1, 3, 1450),
        (4, "SP-COOL-20L", "Synthetic Coolant Drum", 1, 0, 3, 4800),
    ]
    conn.executemany(
        "INSERT INTO spare_parts (id,sku,description,on_hand,reserved,reorder_point,unit_cost)"
        " VALUES (?,?,?,?,?,?,?)",
        spares,
    )
    pms = [
        (1, 1, 1, 2, "2026-11-11T08:00:00+05:30", "SCHEDULED", "PM for VMC-850"),
        (2, 2, 2, 1, "2026-11-15T08:00:00+05:30", "SCHEDULED", "PM for 5-Axis Mill"),
        (3, 3, 3, 1, "2026-11-09T08:00:00+05:30", "SCHEDULED", "PM for Surface Grinder"),
        (4, 4, 1, 1, "2026-11-12T06:00:00+05:30", "SCHEDULED", "PM for Boring Mill"),
    ]
    conn.executemany(
        "INSERT INTO pm_schedules (id,machine_id,spare_id,qty_required,due_at,status,notes)"
        " VALUES (?,?,?,?,?,?,?)",
        pms,
    )
    reservations = [
        (1, 1, 1, None, 2),
        (2, 2, 2, None, 1),
        (3, 3, 3, None, 1),
        (4, 1, 4, None, 1),
    ]
    conn.executemany(
        "INSERT INTO spare_reservations (id,spare_id,pm_schedule_id,work_order_id,qty,status,created_at)"
        " VALUES (?,?,?,?,?,'ACTIVE',?)",
        [(r[0], r[1], r[2], r[3], r[4], ts_seed) for r in reservations],
    )
    wos = [
        (398, 1, None, "BREAKDOWN", "Spindle noise on VMC-850 under load", "HIGH", 1, "CLOSED", "2026-11-02T03:10:00+05:30"),
        (399, 1, 1, "PM", "Scheduled PM for VMC-850", "MEDIUM", 1, "CLOSED", "2026-11-05T08:00:00+05:30"),
        (400, 2, None, "BREAKDOWN", "5-Axis Mill axis fault", "HIGH", 1, "CLOSED", "2026-11-06T11:00:00+05:30"),
        (401, 2, None, "BREAKDOWN", "5-Axis Mill breakdown - bearing failure suspected", "CRITICAL", 1, "WAITING_FOR_PARTS", "2026-11-10T02:15:00+05:30"),
    ]
    conn.executemany(
        "INSERT INTO work_orders (id,machine_id,pm_schedule_id,type,description,priority,assignee_id,status,reported_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        wos,
    )
    history = [
        # WO-398 M01 BREAKDOWN: reported 03:10, started 03:40, resolved 06:10
        (398, None, "OPEN", "2026-11-02T03:10:00+05:30"),
        (398, "OPEN", "IN_PROGRESS", "2026-11-02T03:40:00+05:30"),
        (398, "IN_PROGRESS", "RESOLVED", "2026-11-02T06:10:00+05:30"),
        (398, "RESOLVED", "CLOSED", "2026-11-02T06:10:00+05:30"),
        # WO-399 M01 PM (excluded from MTTR/MTBF)
        (399, None, "OPEN", "2026-11-05T08:00:00+05:30"),
        (399, "OPEN", "IN_PROGRESS", "2026-11-05T08:15:00+05:30"),
        (399, "IN_PROGRESS", "RESOLVED", "2026-11-05T09:45:00+05:30"),
        (399, "RESOLVED", "CLOSED", "2026-11-05T09:45:00+05:30"),
        # WO-400 M05 BREAKDOWN: reported 11:00, started 11:15, resolved 14:15
        (400, None, "OPEN", "2026-11-06T11:00:00+05:30"),
        (400, "OPEN", "IN_PROGRESS", "2026-11-06T11:15:00+05:30"),
        (400, "IN_PROGRESS", "RESOLVED", "2026-11-06T14:15:00+05:30"),
        (400, "RESOLVED", "CLOSED", "2026-11-06T14:15:00+05:30"),
        # WO-401 M05 BREAKDOWN open, waiting for parts (excluded from MTTR)
        (401, None, "OPEN", "2026-11-10T02:15:00+05:30"),
        (401, "OPEN", "IN_PROGRESS", "2026-11-10T02:30:00+05:30"),
        (401, "IN_PROGRESS", "WAITING_FOR_PARTS", "2026-11-10T02:45:00+05:30"),
    ]
    conn.executemany(
        "INSERT INTO wo_status_history (work_order_id,from_status,to_status,actor_id,note,created_at)"
        " VALUES (?,?,?,1,'Seeded history',?)",
        history,
    )
    for spare in conn.execute("SELECT * FROM spare_parts ORDER BY id").fetchall():
        ensure_low_stock_pr(conn, spare, ts=ts_seed)
    notify(conn, "OVERDUE_PM", "Overdue PM: M07 Surface Grinder",
           "PM due 2026-11-09 is overdue against plant date 2026-11-10.",
           target_role="reliability_eng", pm_schedule_id=3, created_at=ts_seed)
    notify(conn, "NEW_BREAKDOWN", "New breakdown: WO-401 on M05",
           "5-Axis Mill breakdown reported 2026-11-10T02:15 IST; waiting for parts.",
           target_role="reliability_eng", work_order_id=401, created_at=ts_seed)


def init_db(db_path=None):
    conn = get_conn(db_path)
    try:
        conn.executescript(SCHEMA)
        count = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        if count == 0:
            with immediate_transaction(conn):
                _seed(conn)
        return conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
    finally:
        conn.close()
