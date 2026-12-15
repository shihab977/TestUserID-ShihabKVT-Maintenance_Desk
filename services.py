"""Business logic. Every mutating operation runs in ONE BEGIN IMMEDIATE
transaction; any error rolls the whole thing back.
"""
from db import ensure_low_stock_pr, immediate_transaction, notify, now_iso, plant_today


class BusinessError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status
        self.message = message


ALLOWED_TRANSITIONS = {
    "OPEN": {"IN_PROGRESS"},
    "IN_PROGRESS": {"WAITING_FOR_PARTS", "RESOLVED"},
    "WAITING_FOR_PARTS": {"IN_PROGRESS", "RESOLVED"},
    "RESOLVED": {"CLOSED"},
    "CLOSED": set(),
}
PRIORITIES = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}


def _require_int(value, field, minimum=1):
    try:
        ivalue = int(value)
    except (TypeError, ValueError):
        raise BusinessError(f"{field} must be an integer")
    if ivalue < minimum:
        raise BusinessError(f"{field} must be >= {minimum}")
    return ivalue


def refresh_machine_status(conn, machine_id):
    open_bd = conn.execute(
        "SELECT COUNT(*) AS c FROM work_orders WHERE machine_id=? AND type='BREAKDOWN' "
        "AND status IN ('OPEN','IN_PROGRESS','WAITING_FOR_PARTS')",
        (machine_id,),
    ).fetchone()["c"]
    conn.execute(
        "UPDATE machines SET status=? WHERE id=?",
        ("BREAKDOWN" if open_bd else "RUNNING", machine_id),
    )


def active_reserved_for_pm(conn, pm_id, spare_id):
    row = conn.execute(
        "SELECT COALESCE(SUM(qty),0) AS q FROM spare_reservations "
        "WHERE pm_schedule_id=? AND spare_id=? AND status='ACTIVE'",
        (pm_id, spare_id),
    ).fetchone()
    return row["q"]


def pm_display_status(conn, pm):
    if pm["status"] in ("DONE", "CANCELLED", "AT_RISK"):
        return pm["status"]
    due_date = pm["due_at"][:10]
    try:
        from datetime import date
        if date.fromisoformat(due_date) < plant_today():
            return "OVERDUE"
    except ValueError:
        pass
    return "SCHEDULED"


def create_work_order(conn, data, actor):
    machine_id = data.get("machine_id")
    machine = conn.execute("SELECT * FROM machines WHERE id=?", (machine_id,)).fetchone()
    if not machine:
        raise BusinessError("machine_id not found", 404)
    wo_type = str(data.get("type", "")).upper()
    if wo_type not in ("BREAKDOWN", "PM"):
        raise BusinessError("type must be BREAKDOWN or PM")
    priority = str(data.get("priority", "MEDIUM")).upper()
    if priority not in PRIORITIES:
        raise BusinessError("invalid priority")
    description = str(data.get("description", "")).strip()
    if not description:
        raise BusinessError("description is required")
    assignee_id = data.get("assignee_id") or actor["id"]
    assignee = conn.execute("SELECT * FROM users WHERE id=?", (assignee_id,)).fetchone()
    if not assignee:
        raise BusinessError("assignee_id not found", 404)
    pm_schedule_id = data.get("pm_schedule_id") or None
    ts = now_iso()
    with immediate_transaction(conn):
        cur = conn.execute(
            "INSERT INTO work_orders (machine_id,pm_schedule_id,type,description,priority,"
            "assignee_id,status,reported_at) VALUES (?,?,?,?,?,?,'OPEN',?)",
            (machine_id, pm_schedule_id, wo_type, description, priority, assignee_id, ts),
        )
        wo_id = cur.lastrowid
        conn.execute(
            "INSERT INTO wo_status_history (work_order_id,from_status,to_status,actor_id,note,created_at)"
            " VALUES (?,NULL,'OPEN',?, 'Created',?)",
            (wo_id, actor["id"], ts),
        )
        refresh_machine_status(conn, machine_id)
        if wo_type == "BREAKDOWN":
            notify(conn, "NEW_BREAKDOWN", f"New breakdown: WO-{wo_id} on {machine['code']}",
                   description, target_role="reliability_eng", work_order_id=wo_id)
    return conn.execute("SELECT * FROM work_orders WHERE id=?", (wo_id,)).fetchone()


def transition_work_order(conn, wo_id, to_status, actor, note=""):
    to_status = str(to_status or "").upper()
    with immediate_transaction(conn):
        wo = conn.execute("SELECT * FROM work_orders WHERE id=?", (wo_id,)).fetchone()
        if not wo:
            raise BusinessError("work order not found", 404)
        allowed = ALLOWED_TRANSITIONS.get(wo["status"], set())
        if to_status not in allowed:
            raise BusinessError(
                f"Invalid transition {wo['status']} -> {to_status}. Allowed: {sorted(allowed) or 'none'}",
                409,
            )
        if to_status == "CLOSED" and actor["role"] != "approver":
            raise BusinessError("Only the approver (Plant Manager) can close a work order", 403)
        if actor["role"] == "storekeeper":
            raise BusinessError("Storekeeper cannot progress work orders", 403)
        ts = now_iso()
        conn.execute("UPDATE work_orders SET status=? WHERE id=?", (to_status, wo_id))
        conn.execute(
            "INSERT INTO wo_status_history (work_order_id,from_status,to_status,actor_id,note,created_at)"
            " VALUES (?,?,?,?,?,?)",
            (wo_id, wo["status"], to_status, actor["id"], note or "", ts),
        )
        if to_status == "RESOLVED" and wo["type"] == "PM" and wo["pm_schedule_id"]:
            conn.execute(
                "UPDATE pm_schedules SET status='DONE', notes=notes || ' [WO resolved]' WHERE id=? AND status!='DONE'",
                (wo["pm_schedule_id"],),
            )
        refresh_machine_status(conn, wo["machine_id"])
    return conn.execute("SELECT * FROM work_orders WHERE id=?", (wo_id,)).fetchone()


def receive_stock(conn, spare_id, qty, actor):
    qty = _require_int(qty, "qty")
    with immediate_transaction(conn):
        spare = conn.execute("SELECT * FROM spare_parts WHERE id=?", (spare_id,)).fetchone()
        if not spare:
            raise BusinessError("spare not found", 404)
        conn.execute("UPDATE spare_parts SET on_hand = on_hand + ? WHERE id=?", (qty, spare_id))
        conn.execute(
            "INSERT INTO spare_consumptions (spare_id,work_order_id,qty,kind,reason,actor_id,created_at)"
            " VALUES (?,?,?,'RECEIVED',?,?,?)",
            (spare_id, None, qty, "Stock received into store", actor["id"], now_iso()),
        )
        fresh = conn.execute("SELECT * FROM spare_parts WHERE id=?", (spare_id,)).fetchone()
        ensure_low_stock_pr(conn, fresh)
    return conn.execute("SELECT * FROM spare_parts WHERE id=?", (spare_id,)).fetchone()


def emergency_allocate(conn, data, actor):
    """Atomically allocate a spare to a WO, preempting latest-due PM
    reservations first. The earliest-due PM reservation is protected.
    Available stock (if any) is used before preempting.
    """
    qty = _require_int(data.get("qty", 1), "qty")
    reason = str(data.get("reason", "")).strip()
    if not reason:
        raise BusinessError("reason is required for emergency allocation")
    wo_id = data.get("work_order_id")
    spare_id = data.get("spare_id")
    sku = data.get("sku")
    with immediate_transaction(conn):
        if sku:
            spare = conn.execute("SELECT * FROM spare_parts WHERE sku=?", (sku,)).fetchone()
        else:
            spare = conn.execute("SELECT * FROM spare_parts WHERE id=?", (spare_id,)).fetchone()
        if not spare:
            raise BusinessError("spare not found", 404)
        wo = conn.execute("SELECT * FROM work_orders WHERE id=?", (wo_id,)).fetchone()
        if not wo:
            raise BusinessError("work_order_id not found", 404)
        spare = conn.execute("SELECT * FROM spare_parts WHERE id=?", (spare["id"],)).fetchone()
        on_hand, reserved = spare["on_hand"], spare["reserved"]
        available = on_hand - reserved
        if qty > on_hand:
            raise BusinessError(
                f"Insufficient stock: requested {qty}, on hand {on_hand}", 409)

        reservations = conn.execute(
            "SELECT r.*, p.due_at AS pm_due_at, p.machine_id AS pm_machine_id "
            "FROM spare_reservations r LEFT JOIN pm_schedules p ON p.id = r.pm_schedule_id "
            "WHERE r.spare_id=? AND r.status='ACTIVE' "
            "ORDER BY (p.due_at IS NULL) ASC, p.due_at ASC, r.id ASC",
            (spare["id"],),
        ).fetchall()
        total_active = sum(r["qty"] for r in reservations)
        if total_active != reserved:
            raise BusinessError("Reservation total does not match reserved counter; aborting", 409)

        from_available = min(available, qty)
        remainder = qty - from_available

        # Protected group: earliest PM due date (earliest row(s)). Everything
        # later-due is preemptable, latest first.
        protected_ids = set()
        preemptable = []
        if reservations:
            first_due = reservations[0]["pm_due_at"]
            for r in reservations:
                if r["pm_due_at"] == first_due and r["pm_schedule_id"] is not None:
                    protected_ids.add(r["id"])
                elif r["pm_schedule_id"] is None and first_due is None:
                    protected_ids.add(r["id"])
                else:
                    preemptable.append(r)
        preemptable_total = sum(r["qty"] for r in preemptable)
        if remainder > preemptable_total:
            raise BusinessError(
                "Insufficient preemptable reservations: the earliest upcoming PM "
                "reservation is protected and cannot be preempted", 409)

        preempted_from = []
        preempted_total = 0
        affected_pm_ids = []
        # latest due first
        for r in sorted(preemptable, key=lambda x: (x["pm_due_at"] or "", x["id"]), reverse=True):
            if remainder <= 0:
                break
            take = min(remainder, r["qty"])
            new_qty = r["qty"] - take
            new_status = "PREEMPTED" if new_qty == 0 else "ACTIVE"
            conn.execute(
                "UPDATE spare_reservations SET qty=?, status=? WHERE id=?",
                (new_qty if new_qty > 0 else r["qty"], new_status, r["id"]),
            )
            # NOTE: fully preempted rows keep qty for audit but status!=ACTIVE
            # excludes them from totals; partial rows keep reduced qty ACTIVE.
            conn.execute(
                "INSERT INTO spare_consumptions (spare_id,work_order_id,pm_schedule_id,"
                "reservation_id,qty,kind,reason,actor_id,created_at) VALUES (?,?,?,?,?,'PREEMPTED',?,?,?)",
                (spare["id"], wo_id, r["pm_schedule_id"], r["id"], take, reason, actor["id"], now_iso()),
            )
            preempted_total += take
            remainder -= take
            if r["pm_schedule_id"]:
                affected_pm_ids.append(r["pm_schedule_id"])
                machine = conn.execute("SELECT code FROM machines WHERE id=?",
                                       (r["pm_machine_id"],)).fetchone()
                preempted_from.append({
                    "pm_schedule_id": r["pm_schedule_id"],
                    "machine_code": machine["code"] if machine else None,
                    "pm_due_at": r["pm_due_at"], "qty": take,
                })

        if from_available:
            conn.execute(
                "INSERT INTO spare_consumptions (spare_id,work_order_id,qty,kind,reason,actor_id,created_at)"
                " VALUES (?,?,?,'CONSUMED',?,?,?)",
                (spare["id"], wo_id, from_available, reason, actor["id"], now_iso()),
            )

        new_on_hand = on_hand - qty
        new_reserved = reserved - preempted_total
        if new_on_hand < 0 or new_reserved < 0 or new_reserved > new_on_hand:
            raise BusinessError("Inventory invariant would be violated; aborting", 409)
        conn.execute(
            "UPDATE spare_parts SET on_hand=?, reserved=? WHERE id=?",
            (new_on_hand, new_reserved, spare["id"]),
        )

        # Flag affected PMs AT_RISK where remaining reservation no longer
        # covers the PM requirement. Never cancel silently.
        for pm_id in dict.fromkeys(affected_pm_ids):
            pm = conn.execute("SELECT * FROM pm_schedules WHERE id=?", (pm_id,)).fetchone()
            remaining = active_reserved_for_pm(conn, pm_id, spare["id"])
            if pm["status"] != "DONE" and remaining < pm["qty_required"]:
                conn.execute("UPDATE pm_schedules SET status='AT_RISK' WHERE id=?", (pm_id,))
                machine = conn.execute("SELECT code FROM machines WHERE id=?",
                                       (pm["machine_id"],)).fetchone()
                notify(conn, "PM_AT_RISK",
                       f"PM at risk: {machine['code'] if machine else ''} (PM-{pm_id})",
                       f"Emergency allocation for WO-{wo_id} preempted {spare['sku']} "
                       f"reserved for this PM. Remaining reserved {remaining} of "
                       f"{pm['qty_required']} required. Reason: {reason}",
                       target_role="reliability_eng", work_order_id=wo_id,
                       spare_id=spare["id"], pm_schedule_id=pm_id)

        if preempted_total:
            priya = conn.execute(
                "SELECT id FROM users WHERE role='reliability_eng' ORDER BY id LIMIT 1").fetchone()
            mohan = conn.execute(
                "SELECT id FROM users WHERE role='storekeeper' ORDER BY id LIMIT 1").fetchone()
            body = (f"{qty} x {spare['sku']} allocated to WO-{wo_id} by {actor['name']}. "
                    f"Preempted {preempted_total} from PM(s) "
                    f"{[p['machine_code'] for p in preempted_from]}. Reason: {reason}")
            if priya:
                notify(conn, "EMERGENCY_PREEMPTION", f"Emergency preemption: {spare['sku']}",
                       body, target_user_id=priya["id"], work_order_id=wo_id, spare_id=spare["id"])
            if mohan:
                notify(conn, "EMERGENCY_PREEMPTION", f"Emergency preemption: {spare['sku']}",
                       body, target_user_id=mohan["id"], work_order_id=wo_id, spare_id=spare["id"])

        fresh = conn.execute("SELECT * FROM spare_parts WHERE id=?", (spare["id"],)).fetchone()
        ensure_low_stock_pr(conn, fresh)
        return {
            "spare_id": spare["id"], "sku": spare["sku"], "qty": qty,
            "on_hand": fresh["on_hand"], "reserved": fresh["reserved"],
            "available": fresh["on_hand"] - fresh["reserved"],
            "from_available": from_available, "preempted_total": preempted_total,
            "preempted_from": preempted_from, "work_order_id": wo_id,
        }


def create_pm(conn, data, actor):
    machine_id = data.get("machine_id")
    spare_id = data.get("spare_id") or None
    qty_required = _require_int(data.get("qty_required", 0), "qty_required", minimum=0)
    due_at = str(data.get("due_at", "")).strip()
    if not due_at:
        raise BusinessError("due_at is required")
    machine = conn.execute("SELECT * FROM machines WHERE id=?", (machine_id,)).fetchone()
    if not machine:
        raise BusinessError("machine_id not found", 404)
    with immediate_transaction(conn):
        status = "SCHEDULED"
        if spare_id:
            spare = conn.execute("SELECT * FROM spare_parts WHERE id=?", (spare_id,)).fetchone()
            if not spare:
                raise BusinessError("spare_id not found", 404)
            available = spare["on_hand"] - spare["reserved"]
            if qty_required > 0 and available >= qty_required:
                conn.execute("UPDATE spare_parts SET reserved = reserved + ? WHERE id=?",
                             (qty_required, spare_id))
                status = "SCHEDULED"
            elif qty_required > 0:
                status = "AT_RISK"
        cur = conn.execute(
            "INSERT INTO pm_schedules (machine_id,spare_id,qty_required,due_at,status,notes)"
            " VALUES (?,?,?,?,?,?)",
            (machine_id, spare_id, qty_required, due_at, status, str(data.get("notes", ""))),
        )
        pm_id = cur.lastrowid
        if spare_id and qty_required > 0 and status == "SCHEDULED":
            conn.execute(
                "INSERT INTO spare_reservations (spare_id,pm_schedule_id,qty,status,created_at)"
                " VALUES (?,?,?,'ACTIVE',?)",
                (spare_id, pm_id, qty_required, now_iso()),
            )
        if status == "AT_RISK":
            notify(conn, "PM_AT_RISK", f"PM at risk: {machine['code']} (PM-{pm_id})",
                   "Required spare is not available to reserve.", target_role="reliability_eng",
                   spare_id=spare_id, pm_schedule_id=pm_id)
    return conn.execute("SELECT * FROM pm_schedules WHERE id=?", (pm_id,)).fetchone()


def update_pm_status(conn, pm_id, status, actor):
    status = str(status or "").upper()
    if status not in ("SCHEDULED", "AT_RISK", "DONE", "CANCELLED"):
        raise BusinessError("invalid PM status")
    with immediate_transaction(conn):
        pm = conn.execute("SELECT * FROM pm_schedules WHERE id=?", (pm_id,)).fetchone()
        if not pm:
            raise BusinessError("PM not found", 404)
        conn.execute("UPDATE pm_schedules SET status=? WHERE id=?", (status, pm_id))
        if status in ("DONE", "CANCELLED"):
            rows = conn.execute(
                "SELECT * FROM spare_reservations WHERE pm_schedule_id=? AND status='ACTIVE'",
                (pm_id,),
            ).fetchall()
            for r in rows:
                conn.execute("UPDATE spare_reservations SET status='RELEASED' WHERE id=?", (r["id"],))
                conn.execute(
                    "UPDATE spare_parts SET reserved = reserved - ? WHERE id=?",
                    (r["qty"], r["spare_id"]),
                )
    return conn.execute("SELECT * FROM pm_schedules WHERE id=?", (pm_id,)).fetchone()
