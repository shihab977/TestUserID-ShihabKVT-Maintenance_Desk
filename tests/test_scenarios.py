"""Scenario tests for the 15 brief checks. Run: python tests/test_scenarios.py
Each test uses a fresh temp DB unless testing persistence explicitly.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app  # noqa: E402


def fresh_client():
    path = os.path.join(tempfile.mkdtemp(), "test.db")
    app = create_app(path)
    app.config["TESTING"] = True
    return app.test_client(), path


def login(client, name, pin):
    return client.post("/api/auth/login", json={"username": name, "pin": pin})


def test_1_all_logins():
    c, _ = fresh_client()
    for name, pin in [("Arun", "1111"), ("Priya", "2222"), ("Mohan", "3333"), ("Plant Manager", "4444")]:
        r = login(c, name, pin)
        assert r.status_code == 200, (name, r.status_code, r.get_json())
    assert login(c, "Arun", "9999").status_code == 401
    assert c.get("/api/auth/me").status_code == 200  # session from last good? re-login below
    login(c, "Arun", "1111")
    assert c.get("/api/auth/me").get_json()["role"] == "technician"


def test_2_3_4_create_and_lifecycle():
    c, _ = fresh_client(); login(c, "Arun", "1111")
    r = c.post("/api/work-orders", json={"machine_id": 1, "type": "BREAKDOWN",
                                         "priority": "HIGH", "description": "Test breakdown"})
    assert r.status_code == 201, r.get_json()
    wo_id = r.get_json()["id"]
    # invalid: OPEN -> RESOLVED
    assert c.post(f"/api/work-orders/{wo_id}/transition", json={"to_status": "RESOLVED"}).status_code == 409
    for nxt in ("IN_PROGRESS", "WAITING_FOR_PARTS", "IN_PROGRESS", "RESOLVED"):
        r = c.post(f"/api/work-orders/{wo_id}/transition", json={"to_status": nxt})
        assert r.status_code == 200, (nxt, r.get_json())
    # technician cannot close; approver can
    assert c.post(f"/api/work-orders/{wo_id}/transition", json={"to_status": "CLOSED"}).status_code == 403
    login(c, "Plant Manager", "4444")
    assert c.post(f"/api/work-orders/{wo_id}/transition", json={"to_status": "CLOSED"}).status_code == 200
    # invalid: CLOSED -> anything
    assert c.post(f"/api/work-orders/{wo_id}/transition", json={"to_status": "IN_PROGRESS"}).status_code == 409
    detail = c.get(f"/api/work-orders/{wo_id}").get_json()
    assert len(detail["history"]) == 6  # create + 5 transitions


def _spare(c, sku="SP-BRG-6205"):
    for s in c.get("/api/inventory").get_json():
        if s["sku"] == sku:
            return s
    raise AssertionError(sku)


def test_5_6_7_8_9_10_emergency_preemption_atomic():
    c, _ = fresh_client(); login(c, "Priya", "2222")
    s = _spare(c); assert (s["on_hand"], s["reserved"], s["available"]) == (3, 3, 0)
    # technician is forbidden (role check)
    login(c, "Arun", "1111")
    assert c.post("/api/inventory/emergency-allocate", json={
        "sku": "SP-BRG-6205", "work_order_id": 401, "qty": 1, "reason": "x"}).status_code == 403
    login(c, "Mohan", "3333")
    # qty > on_hand rejected; zero qty rejected (no negative/zero stock games)
    assert c.post("/api/inventory/emergency-allocate", json={
        "sku": "SP-BRG-6205", "work_order_id": 401, "qty": 99, "reason": "x"}).status_code == 409
    assert c.post("/api/inventory/emergency-allocate", json={
        "sku": "SP-BRG-6205", "work_order_id": 401, "qty": 0, "reason": "x"}).status_code == 400
    assert c.post("/api/inventory/receive", json={"spare_id": 1, "qty": -5}).status_code == 400
    # THE preemption: M05/WO-401 takes 1 bearing; M09 (latest due) is preempted
    r = c.post("/api/inventory/emergency-allocate", json={
        "sku": "SP-BRG-6205", "work_order_id": 401, "qty": 1,
        "reason": "M05 emergency spindle bearing failure"})
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert (body["on_hand"], body["reserved"], body["available"]) == (2, 2, 0), body
    assert [p["machine_code"] for p in body["preempted_from"]] == ["M09"], body
    s = _spare(c); assert (s["on_hand"], s["reserved"], s["available"]) == (2, 2, 0)
    # M09 PM AT_RISK, M01 PM still SCHEDULED (protected earliest)
    pms = {p["machine_code"]: p for p in c.get("/api/pm").get_json()}
    assert pms["M09"]["display_status"] == "AT_RISK", pms["M09"]
    assert pms["M01"]["display_status"] == "SCHEDULED", pms["M01"]
    # second identical preemption must fail: only protected M01 reservation remains
    r2 = c.post("/api/inventory/emergency-allocate", json={
        "sku": "SP-BRG-6205", "work_order_id": 401, "qty": 1, "reason": "again"})
    assert r2.status_code == 409
    s = _spare(c); assert (s["on_hand"], s["reserved"]) == (2, 2)  # unchanged after rollback
    # notifications generated in the same transaction for Priya and Mohan
    login(c, "Priya", "2222")
    kinds = [n["kind"] for n in c.get("/api/notifications").get_json()]
    assert "EMERGENCY_PREEMPTION" in kinds and "PM_AT_RISK" in kinds, kinds
    assert "LOW_STOCK" not in kinds, kinds  # storekeeper-targeted: not Priya's
    login(c, "Mohan", "3333")
    kinds = [n["kind"] for n in c.get("/api/notifications").get_json()]
    assert "EMERGENCY_PREEMPTION" in kinds and "LOW_STOCK" in kinds, kinds
    assert "PM_AT_RISK" not in kinds, kinds  # reliability-targeted: not Mohan's


def test_11_12_low_stock_pr_and_no_duplicates():
    c, _ = fresh_client(); login(c, "Mohan", "3333")
    prs = [p for p in c.get("/api/purchase-requisitions").get_json() if p["status"] == "OPEN"]
    skus = {p["sku"] for p in prs}
    assert {"SP-BRG-6205", "SP-BELT-HTD", "SP-COOL-20L"} <= skus, skus  # seeded at/below reorder
    assert "SP-FILT-10U" not in skus  # available 5 > reorder 3
    # drain FILT available via emergency allocation (from available stock)
    r = c.post("/api/inventory/emergency-allocate", json={
        "sku": "SP-FILT-10U", "work_order_id": 401, "qty": 3, "reason": "test drain"})
    assert r.status_code == 200, r.get_json()
    prs = [p for p in c.get("/api/purchase-requisitions").get_json()
           if p["sku"] == "SP-FILT-10U" and p["status"] == "OPEN"]
    assert len(prs) == 1, prs
    # consume more: still exactly one OPEN PR (DB dedup)
    c.post("/api/inventory/emergency-allocate", json={
        "sku": "SP-FILT-10U", "work_order_id": 401, "qty": 1, "reason": "test drain 2"})
    prs = [p for p in c.get("/api/purchase-requisitions").get_json()
           if p["sku"] == "SP-FILT-10U" and p["status"] == "OPEN"]
    assert len(prs) == 1, prs


def test_13_14_analytics_exclusions():
    c, _ = fresh_client(); login(c, "Priya", "2222")
    rows = {r["machine_code"]: r for r in c.get("/api/analytics").get_json()}
    m01, m05, m07 = rows["M01"], rows["M05"], rows["M07"]
    # WO-398 only: reported 03:10 -> resolved 06:10 = 3.0h; wrench 03:40->06:10 = 2.5h.
    # WO-399 is PM and must be excluded (else MTTR would be (3+1.75)/2=2.38)
    assert m01["completed_breakdowns"] == 1 and m01["mttr_hours"] == 3.0, m01
    assert m01["wrench_hours"] == 2.5 and m01["waiting_hours"] == 0.0, m01
    assert m01["mtbf_hours"] is None, m01  # only ONE breakdown -> N/A
    assert m01["pm_work_orders_excluded"] == 1
    # M05: WO-400 completed reported 11:00 -> resolved 14:15 = 3.25h (wrench 3.0h);
    # WO-401 WAITING_FOR_PARTS excluded. MTBF gap = 87.25h
    assert m05["completed_breakdowns"] == 1 and m05["mttr_hours"] == 3.25, m05
    assert m05["mtbf_hours"] == 87.25, m05
    assert m07["mttr_hours"] is None and m07["mtbf_hours"] is None, m07


def test_15_persistence_across_restart():
    c, path = fresh_client(); login(c, "Arun", "1111")
    r = c.post("/api/work-orders", json={"machine_id": 3, "type": "BREAKDOWN",
                                         "priority": "LOW", "description": "persistence probe"})
    wo_id = r.get_json()["id"]
    # simulate restart: brand-new app instance over the same DB file
    app2 = create_app(path); app2.config["TESTING"] = True
    c2 = app2.test_client(); login(c2, "Arun", "1111")
    assert c2.get(f"/api/work-orders/{wo_id}").status_code == 200
    assert _spare(c2)["on_hand"] == 3  # seed not re-applied/duplicated


def test_dashboard_and_pm_seed():
    c, _ = fresh_client(); login(c, "Priya", "2222")
    d = c.get("/api/dashboard").get_json()
    assert d["total_machines"] == 4 and d["running_machines"] == 3 and d["breakdown_machines"] == 1
    assert d["open_work_orders"] == 1  # WO-401
    assert d["overdue_pms"] == 1       # M07
    assert d["available_spare_stock"] == 7  # BRG 0 + BELT 1 + FILT 5 + COOL 1
    pms = {p["machine_code"]: p["display_status"] for p in c.get("/api/pm").get_json()}
    assert pms["M07"] == "OVERDUE" and pms["M01"] == "SCHEDULED"


def test_wo_search_and_filters():
    c, _ = fresh_client(); login(c, "Arun", "1111")

    def ids(**kw):
        qs = "&".join(f"{k}={v}" for k, v in kw.items())
        return [w["id"] for w in c.get(f"/api/work-orders?{qs}").get_json()]

    assert ids(q="401") == [401]
    assert ids(q="WO-401") == [401]
    assert ids(q="mill") == [401, 400]        # machine name match (5-Axis Mill)
    assert ids(q="M01") == [399, 398]         # machine code match
    assert ids(q="zzz") == []
    assert ids(priority="CRITICAL") == [401]
    assert ids(status="CLOSED", type="PM") == [399]
    assert ids(q="39", type="PM") == [399]
    assert ids(q="39", type="BREAKDOWN") == [398]
    rows = c.get("/api/work-orders?q=401").get_json()
    assert rows[0]["machine_name"] == "5-Axis Mill"


ALL = [test_1_all_logins, test_2_3_4_create_and_lifecycle,
       test_5_6_7_8_9_10_emergency_preemption_atomic,
       test_11_12_low_stock_pr_and_no_duplicates,
       test_13_14_analytics_exclusions, test_15_persistence_across_restart,
       test_dashboard_and_pm_seed, test_wo_search_and_filters]

if __name__ == "__main__":
    failures = 0
    for fn in ALL:
        try:
            fn(); print(f"PASS {fn.__name__}")
        except AssertionError as e:
            failures += 1; print(f"FAIL {fn.__name__}: {e}")
        except Exception as e:  # noqa: BLE001
            failures += 1; print(f"ERROR {fn.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(ALL) - failures}/{len(ALL)} test groups passed")
    sys.exit(1 if failures else 0)
