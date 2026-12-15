"""MTTR / MTBF / wrench vs waiting, computed purely from wo_status_history.

Definitions (see ASSUMPTIONS.md #8/#9):
- MTTR: mean(reported -> resolved) over BREAKDOWN WOs that reached RESOLVED.
- Wrench time: sum of IN_PROGRESS intervals in those completed WOs.
- Waiting-for-parts time: sum of WAITING_FOR_PARTS intervals.
- MTBF: mean gap between consecutive BREAKDOWN reported times (calendar
  proxy; no runtime meters supplied). PMs never count in either metric.
"""
from datetime import datetime


def _parse(ts):
    return datetime.fromisoformat(ts)


def _hours(delta):
    return round(delta.total_seconds() / 3600.0, 2)


def machine_metrics(conn):
    results = []
    machines = conn.execute("SELECT * FROM machines ORDER BY code").fetchall()
    for machine in machines:
        wos = conn.execute(
            "SELECT * FROM work_orders WHERE machine_id=? ORDER BY reported_at, id",
            (machine["id"],),
        ).fetchall()
        breakdowns = [w for w in wos if w["type"] == "BREAKDOWN"]
        pms = [w for w in wos if w["type"] == "PM"]

        mttr_values, wrench_values, waiting_values = [], [], []
        completed = 0
        for wo in breakdowns:
            hist = conn.execute(
                "SELECT * FROM wo_status_history WHERE work_order_id=? ORDER BY created_at, id",
                (wo["id"],),
            ).fetchall()
            if not hist:
                continue
            resolved_row = next((h for h in hist if h["to_status"] == "RESOLVED"), None)
            if not resolved_row:
                continue  # OPEN / WAITING_FOR_PARTS / unresolved: excluded
            completed += 1
            reported = _parse(hist[0]["created_at"])
            resolved = _parse(resolved_row["created_at"])
            mttr_values.append(_hours(resolved - reported))
            wrench = waiting = 0.0
            for prev, cur in zip(hist, hist[1:]):
                dur = (_parse(cur["created_at"]) - _parse(prev["created_at"])).total_seconds() / 3600.0
                if cur["to_status"] == "IN_PROGRESS" and prev["to_status"] == "OPEN":
                    pass  # response delay: neither wrench nor waiting
                if prev["to_status"] == "IN_PROGRESS":
                    wrench += dur
                elif prev["to_status"] == "WAITING_FOR_PARTS":
                    waiting += dur
            wrench_values.append(round(wrench, 2))
            waiting_values.append(round(waiting, 2))

        def avg(vals):
            return round(sum(vals) / len(vals), 2) if vals else None

        gaps = []
        reported_times = [_parse(w["reported_at"]) for w in breakdowns]
        for a, b in zip(reported_times, reported_times[1:]):
            gaps.append(_hours(b - a))

        results.append({
            "machine_id": machine["id"],
            "machine_code": machine["code"],
            "machine_name": machine["name"],
            "completed_breakdowns": completed,
            "total_breakdowns": len(breakdowns),
            "pm_work_orders_excluded": len(pms),
            "mttr_hours": avg(mttr_values),
            "wrench_hours": avg(wrench_values),
            "waiting_hours": avg(waiting_values),
            "mtbf_hours": avg(gaps),
        })
    return results
