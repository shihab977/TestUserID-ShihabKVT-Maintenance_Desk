"""Flask application: routes, session auth, role enforcement, JSON API."""
import os
from functools import wraps

from flask import Flask, g, jsonify, render_template, request, session
from werkzeug.security import check_password_hash

import analytics
import services
from db import get_conn, init_db
from services import BusinessError


def create_app(db_path=None):
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY", "dev-only-change-me")
    app.config["DB_PATH"] = db_path
    init_db(db_path)

    @app.before_request
    def open_db():
        g.db = get_conn(app.config["DB_PATH"])

    @app.teardown_appcontext
    def close_db(exc=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    # ---------- helpers ----------
    def user_by_id(uid):
        return g.db.execute("SELECT id,name,role FROM users WHERE id=?", (uid,)).fetchone()

    def current_user():
        uid = session.get("user_id")
        return user_by_id(uid) if uid else None

    def login_required(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user():
                return jsonify(error="Login required"), 401
            return fn(*args, **kwargs)
        return wrapper

    def roles_required(*roles):
        def decorator(fn):
            @wraps(fn)
            def wrapper(*args, **kwargs):
                user = current_user()
                if not user:
                    return jsonify(error="Login required"), 401
                if user["role"] not in roles:
                    return jsonify(error=f"This action requires role: {', '.join(roles)}"), 403
                return fn(*args, **kwargs)
            return wrapper
        return decorator

    def err(message, status=400):
        return jsonify(error=message), status

    def spare_dict(r):
        d = dict(r)
        d["available"] = r["on_hand"] - r["reserved"]
        return d

    def pm_dict(r):
        d = dict(r)
        machine = g.db.execute("SELECT code,name FROM machines WHERE id=?", (r["machine_id"],)).fetchone()
        spare = (g.db.execute("SELECT sku FROM spare_parts WHERE id=?", (r["spare_id"],)).fetchone()
                 if r["spare_id"] else None)
        d["machine_code"] = machine["code"] if machine else None
        d["machine_name"] = machine["name"] if machine else None
        d["spare_sku"] = spare["sku"] if spare else None
        d["display_status"] = services.pm_display_status(g.db, r)
        d["reserved_qty"] = (services.active_reserved_for_pm(g.db, r["id"], r["spare_id"])
                             if r["spare_id"] else 0)
        return d

    def visible_notif_clause(user):
        # user-targeted rows, plus role-targeted rows only for that role
        return ("(target_user_id=? OR (target_user_id IS NULL AND target_role=?))",
                (user["id"], user["role"]))

    # ---------- pages / health ----------
    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/health")
    def health():
        return jsonify(status="ok")

    # ---------- auth ----------
    @app.post("/api/auth/login")
    def login():
        data = request.get_json(silent=True) or {}
        pin = str(data.get("pin", ""))
        username = str(data.get("username", "")).strip()
        if username:
            user = g.db.execute(
                "SELECT * FROM users WHERE lower(name)=lower(?)", (username,)).fetchone()
        else:
            user = None
            for cand in g.db.execute("SELECT * FROM users").fetchall():
                if check_password_hash(cand["pin_hash"], pin):
                    user = cand
                    break
        if not user:
            return err("Invalid username/PIN", 401)
        if username and not check_password_hash(user["pin_hash"], pin):
            return err("Invalid username/PIN", 401)
        session.clear()
        session["user_id"] = user["id"]
        return jsonify(id=user["id"], name=user["name"], role=user["role"])

    @app.post("/api/auth/logout")
    def logout():
        session.clear()
        return jsonify(ok=True)

    @app.get("/api/auth/me")
    def me():
        user = current_user()
        if not user:
            return err("Not logged in", 401)
        return jsonify(id=user["id"], name=user["name"], role=user["role"])

    @app.get("/api/machines")
    @login_required
    def machines():
        rows = g.db.execute("SELECT * FROM machines ORDER BY code").fetchall()
        return jsonify([dict(r) for r in rows])

    @app.get("/api/users")
    @login_required
    def users():
        rows = g.db.execute("SELECT id,name,role FROM users ORDER BY id").fetchall()
        return jsonify([dict(r) for r in rows])

    # ---------- dashboard ----------
    @app.get("/api/dashboard")
    @login_required
    def dashboard():
        db = g.db
        total_machines = db.execute("SELECT COUNT(*) c FROM machines").fetchone()["c"]
        running = db.execute("SELECT COUNT(*) c FROM machines WHERE status='RUNNING'").fetchone()["c"]
        breakdown = db.execute("SELECT COUNT(*) c FROM machines WHERE status='BREAKDOWN'").fetchone()["c"]
        open_wos = db.execute(
            "SELECT COUNT(*) c FROM work_orders WHERE status IN ('OPEN','IN_PROGRESS','WAITING_FOR_PARTS')"
        ).fetchone()["c"]
        pms = db.execute("SELECT * FROM pm_schedules WHERE status!='DONE' AND status!='CANCELLED'").fetchall()
        overdue = sum(1 for p in pms if services.pm_display_status(db, p) == "OVERDUE")
        at_risk = sum(1 for p in pms if services.pm_display_status(db, p) == "AT_RISK")
        spares = db.execute("SELECT * FROM spare_parts ORDER BY sku").fetchall()
        low_stock = [spare_dict(s) for s in spares if s["on_hand"] - s["reserved"] <= s["reorder_point"]]
        recent = db.execute(
            "SELECT w.*, m.code AS machine_code FROM work_orders w JOIN machines m ON m.id=w.machine_id "
            "ORDER BY w.reported_at DESC, w.id DESC LIMIT 5").fetchall()
        user = current_user()
        clause, params = visible_notif_clause(user)
        notifs = db.execute(
            f"SELECT * FROM notifications WHERE is_read=0 AND {clause} ORDER BY created_at DESC, id DESC LIMIT 5",
            params).fetchall()
        return jsonify(
            total_machines=total_machines, running_machines=running,
            breakdown_machines=breakdown, open_work_orders=open_wos,
            overdue_pms=overdue, at_risk_pms=at_risk,
            available_spare_stock=sum(s["on_hand"] - s["reserved"] for s in spares),
            low_stock_alerts=low_stock,
            recent_work_orders=[dict(r) for r in recent],
            critical_notifications=[dict(r) for r in notifs],
        )

    # ---------- work orders ----------
    @app.get("/api/work-orders")
    @login_required
    def list_wos():
        q = ("SELECT w.*, m.code AS machine_code, m.name AS machine_name, u.name AS assignee_name "
             "FROM work_orders w JOIN machines m ON m.id=w.machine_id "
             "LEFT JOIN users u ON u.id=w.assignee_id WHERE 1=1")
        params = []
        for key, col in (("status", "w.status"), ("type", "w.type"),
                         ("priority", "w.priority"), ("machine_id", "w.machine_id")):
            if request.args.get(key):
                q += f" AND {col}=?"; params.append(request.args[key])
        search = (request.args.get("q") or "").strip()
        if search.upper().startswith("WO-"):
            search = search[3:].strip()
        if search:
            like = f"%{search}%"
            q += (" AND (CAST(w.id AS TEXT) LIKE ? OR m.code LIKE ? OR m.name LIKE ?)")
            params += [like, like, like]
        q += " ORDER BY w.id DESC"
        return jsonify([dict(r) for r in g.db.execute(q, params).fetchall()])

    @app.get("/api/work-orders/<int:wo_id>")
    @login_required
    def get_wo(wo_id):
        wo = g.db.execute(
            "SELECT w.*, m.code AS machine_code FROM work_orders w JOIN machines m ON m.id=w.machine_id WHERE w.id=?",
            (wo_id,)).fetchone()
        if not wo:
            return err("Work order not found", 404)
        hist = g.db.execute(
            "SELECT h.*, u.name AS actor_name FROM wo_status_history h LEFT JOIN users u ON u.id=h.actor_id "
            "WHERE h.work_order_id=? ORDER BY h.created_at, h.id", (wo_id,)).fetchall()
        cons = g.db.execute(
            "SELECT c.*, s.sku FROM spare_consumptions c JOIN spare_parts s ON s.id=c.spare_id "
            "WHERE c.work_order_id=? ORDER BY c.id", (wo_id,)).fetchall()
        d = dict(wo); d["history"] = [dict(h) for h in hist]; d["consumptions"] = [dict(c) for c in cons]
        return jsonify(d)

    @app.post("/api/work-orders")
    @roles_required("technician", "reliability_eng", "approver")
    def create_wo():
        data = request.get_json(silent=True) or {}
        try:
            wo = services.create_work_order(g.db, data, current_user())
        except BusinessError as e:
            return err(e.message, e.status)
        return jsonify(dict(wo)), 201

    @app.post("/api/work-orders/<int:wo_id>/transition")
    @roles_required("technician", "reliability_eng", "approver")
    def transition_wo(wo_id):
        data = request.get_json(silent=True) or {}
        try:
            wo = services.transition_work_order(
                g.db, wo_id, data.get("to_status"), current_user(), data.get("note", ""))
        except BusinessError as e:
            return err(e.message, e.status)
        return jsonify(dict(wo))

    # ---------- inventory ----------
    @app.get("/api/inventory")
    @login_required
    def inventory():
        spares = g.db.execute("SELECT * FROM spare_parts ORDER BY sku").fetchall()
        out = []
        for s in spares:
            d = spare_dict(s)
            res = g.db.execute(
                "SELECT r.*, p.due_at, m.code AS machine_code FROM spare_reservations r "
                "LEFT JOIN pm_schedules p ON p.id=r.pm_schedule_id "
                "LEFT JOIN machines m ON m.id=p.machine_id WHERE r.spare_id=? ORDER BY r.id",
                (s["id"],)).fetchall()
            d["reservations"] = [dict(r) for r in res]
            out.append(d)
        return jsonify(out)

    @app.post("/api/inventory/receive")
    @roles_required("storekeeper", "approver")
    def receive():
        data = request.get_json(silent=True) or {}
        try:
            spare = services.receive_stock(g.db, data.get("spare_id"), data.get("qty"), current_user())
        except BusinessError as e:
            return err(e.message, e.status)
        return jsonify(spare_dict(spare))

    @app.post("/api/inventory/emergency-allocate")
    @roles_required("reliability_eng", "storekeeper", "approver")
    def emergency():
        data = request.get_json(silent=True) or {}
        try:
            result = services.emergency_allocate(g.db, data, current_user())
        except BusinessError as e:
            return err(e.message, e.status)
        return jsonify(result)

    # ---------- preventive maintenance ----------
    @app.get("/api/pm")
    @login_required
    def list_pm():
        rows = g.db.execute("SELECT * FROM pm_schedules ORDER BY due_at").fetchall()
        return jsonify([pm_dict(r) for r in rows])

    @app.post("/api/pm")
    @roles_required("reliability_eng", "approver")
    def create_pm():
        data = request.get_json(silent=True) or {}
        try:
            pm = services.create_pm(g.db, data, current_user())
        except BusinessError as e:
            return err(e.message, e.status)
        return jsonify(pm_dict(pm)), 201

    @app.post("/api/pm/<int:pm_id>/status")
    @roles_required("reliability_eng", "approver")
    def set_pm_status(pm_id):
        data = request.get_json(silent=True) or {}
        try:
            pm = services.update_pm_status(g.db, pm_id, data.get("status"), current_user())
        except BusinessError as e:
            return err(e.message, e.status)
        return jsonify(pm_dict(pm))

    # ---------- analytics ----------
    @app.get("/api/analytics")
    @login_required
    def analytics_ep():
        return jsonify(analytics.machine_metrics(g.db))

    # ---------- notifications ----------
    @app.get("/api/notifications")
    @login_required
    def list_notifs():
        user = current_user()
        clause, params = visible_notif_clause(user)
        q = f"SELECT * FROM notifications WHERE {clause}"
        params = list(params)
        if request.args.get("unread") == "1":
            q += " AND is_read=0"
        q += " ORDER BY created_at DESC, id DESC LIMIT 100"
        return jsonify([dict(r) for r in g.db.execute(q, params).fetchall()])

    @app.post("/api/notifications/<int:nid>/read")
    @login_required
    def read_notif(nid):
        user = current_user()
        clause, params = visible_notif_clause(user)
        row = g.db.execute(f"SELECT * FROM notifications WHERE id=? AND {clause}",
                           (nid, *params)).fetchone()
        if not row:
            return err("Notification not found", 404)
        g.db.execute("UPDATE notifications SET is_read=1 WHERE id=?", (nid,))
        return jsonify(ok=True)

    # ---------- purchase requisitions ----------
    @app.get("/api/purchase-requisitions")
    @login_required
    def list_prs():
        rows = g.db.execute(
            "SELECT pr.*, s.sku, s.description FROM purchase_requisitions pr "
            "JOIN spare_parts s ON s.id=pr.spare_id ORDER BY pr.id DESC").fetchall()
        return jsonify([dict(r) for r in rows])

    @app.post("/api/purchase-requisitions/<int:pr_id>/status")
    @roles_required("storekeeper", "approver")
    def set_pr_status(pr_id):
        data = request.get_json(silent=True) or {}
        status = str(data.get("status", "")).upper()
        if status not in ("OPEN", "ORDERED", "RECEIVED", "CANCELLED"):
            return err("invalid PR status")
        row = g.db.execute("SELECT * FROM purchase_requisitions WHERE id=?", (pr_id,)).fetchone()
        if not row:
            return err("Purchase requisition not found", 404)
        from db import now_iso
        g.db.execute("UPDATE purchase_requisitions SET status=?, updated_at=? WHERE id=?",
                     (status, now_iso(), pr_id))
        return jsonify(ok=True, id=pr_id, status=status)

    @app.errorhandler(404)
    def handle_404(e):
        if request.path.startswith("/api/"):
            return err("Not found", 404)
        return e

    @app.errorhandler(405)
    def handle_405(e):
        if request.path.startswith("/api/"):
            return err("Method not allowed", 405)
        return e

    return app


app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    app.run(host="127.0.0.1", port=port)
