"""Backward-only ZOH: observation read times and successfully effective actions."""
import csv
from datetime import datetime, timedelta

def parse_time(value):
    return datetime.fromisoformat(value)

def read_csv(path):
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f))

def align_rows(readings, actions, grid, stale_seconds):
    mode = readings[0].get("SimulationMode", "unknown") if readings else "unknown"
    observations = {}
    for r in readings:
        observations.setdefault((r["Measurement"],r["Column"]),[]).append(r)
    points = sorted(observations)
    for key in points:
        observations[key].sort(key=lambda r:parse_time(r["ReadTimestamp"]))
    actions = sorted((a for a in actions if a.get("effective_timestamp") and str(a.get("communication_success")).lower()=="true"), key=lambda a:parse_time(a["effective_timestamp"]))
    indexes = {key:0 for key in points}
    latest, ai, current = {},0,None
    for ts in sorted(grid):
        while ai < len(actions) and parse_time(actions[ai]["effective_timestamp"]) <= ts:
            current = actions[ai]
            ai += 1
        row = {"Timestamp":ts.isoformat(),"simulation_mode":mode}
        for key in points:
            records = observations[key]
            while indexes[key] < len(records) and parse_time(records[indexes[key]]["ReadTimestamp"]) <= ts:
                latest[key] = records[indexes[key]]
                indexes[key] += 1
            r = latest.get(key)
            name = "__".join(key)
            good = r and r["Quality"]=="ok" and r["Value"]!="" and (ts-parse_time(r["ReadTimestamp"])).total_seconds() <= stale_seconds
            row[name] = r["Value"] if good else ""
            row[name+"__quality"] = "ok" if good else ("missing" if not r else r["Quality"] if r["Quality"]!="ok" else "stale")
            row[name+"__read_at"] = r["ReadTimestamp"] if r else ""
        for k in ("action_id","T_set","fan_level","ac_on","ac_mode","control_policy","policy_version","effective_timestamp"):
            row[k] = current.get(k,"") if current else ""
        yield row

def build_dataset(directory, interval=5, stale_seconds=20, readings=None, actions=None):
    readings = read_csv(directory/"readings.csv") if readings is None else readings
    actions = read_csv(directory/"actions.csv") if actions is None else actions
    if not readings:
        return 0
    start = min(parse_time(r["ReadTimestamp"]) for r in readings)
    end = max(parse_time(r["ReadTimestamp"]) for r in readings)
    grid, t = [], start
    while t <= end:
        grid.append(t)
        t += timedelta(seconds=interval)
    rows = list(align_rows(readings,actions,grid,stale_seconds))
    target = directory/"aligned_dataset.csv"
    temporary = directory/"aligned_dataset.tmp"
    with temporary.open("w",encoding="utf-8",newline="") as f:
        writer = csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(target)
    return len(rows)
