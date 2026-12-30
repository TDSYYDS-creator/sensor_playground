"""Continuous SQLite storage for the running control platform.

One database file holds the whole timeline. Process restarts append to the
same tables; only control-mode/policy changes create a new control segment.
"""
from contextlib import contextmanager
import csv
import hashlib
import io
import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from Servers.telemetry import decode_sample
from sensor_platform.action_logger import ACTION_COLUMNS, EVENT_COLUMNS
from sensor_platform.alignment import align_rows
from sensor_platform.data_storage import DETAIL_COLUMNS, MEASUREMENT_FILES
from sensor_platform.platform_config import ROOT, utcnow


SCHEMA = """
CREATE TABLE IF NOT EXISTS control_segments (
    segment_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL,
    policy_id TEXT,
    policy_version TEXT,
    checkpoint TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    operator TEXT,
    parameters_json TEXT,
    config_hash TEXT,
    device_hash TEXT
);

CREATE TABLE IF NOT EXISTS samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    ts_ms INTEGER,
    read_at TEXT,
    sensor_id TEXT NOT NULL,
    sensor_name TEXT,
    location TEXT,
    slave_id INTEGER,
    channel INTEGER,
    measurement TEXT NOT NULL,
    column_name TEXT,
    value REAL,
    unit TEXT,
    quality TEXT,
    simulation_mode TEXT,
    segment_id TEXT
);

CREATE TABLE IF NOT EXISTS actions (
    action_id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    segment_id TEXT,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    segment_id TEXT,
    event TEXT NOT NULL,
    details_json TEXT,
    simulation_mode TEXT
);

CREATE TABLE IF NOT EXISTS server_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    ts_ms INTEGER,
    segment_id TEXT,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS server_ingest_cursor (
    source TEXT PRIMARY KEY,
    file_identity TEXT NOT NULL,
    byte_offset INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS energy_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    ts_ms INTEGER,
    segment_id TEXT,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS trials (
    trial_id TEXT PRIMARY KEY,
    name TEXT,
    segment_id TEXT,
    started_at TEXT,
    ended_at TEXT,
    parameters_json TEXT,
    metrics_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_samples_time ON samples(timestamp);
CREATE INDEX IF NOT EXISTS idx_samples_point_time ON samples(sensor_id, measurement, timestamp);
CREATE INDEX IF NOT EXISTS idx_samples_segment_time ON samples(segment_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_actions_time ON actions(timestamp);
CREATE INDEX IF NOT EXISTS idx_events_time ON events(timestamp);
CREATE INDEX IF NOT EXISTS idx_server_samples_time ON server_samples(timestamp);
CREATE INDEX IF NOT EXISTS idx_energy_samples_time ON energy_samples(timestamp);
CREATE VIEW IF NOT EXISTS hardware_samples AS SELECT * FROM samples WHERE simulation_mode='hardware';
CREATE VIEW IF NOT EXISTS simulated_samples AS SELECT * FROM samples WHERE simulation_mode='simulated';
"""


class PlatformStorage:
    def __init__(self, db_path=None, simulation_mode="simulated"):
        env_path = os.environ.get("PLAYGROUND_DB_PATH")
        self.db_path = Path(db_path or env_path or (ROOT / "data" / "platform.db")).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.snapshot_dir = self.db_path.parent / "snapshots"
        self.snapshot_dir.mkdir(parents=True, exist_ok=True)
        self.simulation_mode = simulation_mode
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.commit()
        self._segment_id = None

    @contextmanager
    def _read_conn(self):
        """Short-lived read-only connection so WAL history queries never hold the writer lock."""
        conn = sqlite3.connect(f"{self.db_path.as_uri()}?mode=ro", uri=True, timeout=5)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only=ON")
            conn.execute("PRAGMA busy_timeout=5000")
            yield conn
        finally:
            conn.close()

    def _migrate(self):
        """Add millisecond timestamps and indexes to pre-existing databases."""
        for table in ("samples", "server_samples", "energy_samples"):
            columns = {row["name"] for row in self.conn.execute(f"PRAGMA table_info({table})")}
            if "ts_ms" not in columns:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN ts_ms INTEGER")
            self.conn.execute(
                f"UPDATE {table} SET ts_ms=CAST(ROUND((julianday(timestamp)-2440587.5)*86400000) AS INTEGER) "
                "WHERE ts_ms IS NULL OR ts_ms > 4102444800000"
            )
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_samples_ts ON samples(ts_ms)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_samples_point_ts ON samples(sensor_id, measurement, column_name, ts_ms)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_server_samples_ts ON server_samples(ts_ms)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_energy_samples_ts ON energy_samples(ts_ms)")

    # ------------------------------------------------------------------ snapshots
    def save_snapshot(self, kind, data):
        canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
        path = self.snapshot_dir / f"{kind}_{digest}.json"
        if not path.exists():
            path.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        return digest

    # ------------------------------------------------------------------ segments
    def _now(self):
        return utcnow().isoformat()

    def segment(self, segment_id):
        with self._read_conn() as conn:
            row = conn.execute(
                "SELECT * FROM control_segments WHERE segment_id=?", (segment_id,)
            ).fetchone()
        return dict(row) if row else None

    def ensure_segment(self, mode, policy_id="Manual", policy_version=None, parameters=None,
                       checkpoint=None, operator="", config_hash=None, device_hash=None):
        """Return the active segment, reusing it when the control identity is unchanged.

        A restart with the same mode/policy/config/device hashes therefore does
        not create a new ID. A policy/mode/config change closes the old segment
        and starts a new one.
        """
        policy_version = policy_version or ""
        parameters_json = json.dumps(parameters or {}, ensure_ascii=False, sort_keys=True)
        now = self._now()
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM control_segments WHERE ended_at IS NULL ORDER BY started_at DESC, rowid DESC LIMIT 1"
            ).fetchone()
            if row:
                same = (
                    row["mode"] == mode
                    and (row["policy_id"] or "") == (policy_id or "")
                    and (row["policy_version"] or "") == policy_version
                    and (config_hash is None or (row["config_hash"] or "") == config_hash)
                    and (device_hash is None or (row["device_hash"] or "") == device_hash)
                )
                if same:
                    self._segment_id = row["segment_id"]
                    return dict(row)
                self.conn.execute(
                    "UPDATE control_segments SET ended_at=? WHERE segment_id=?",
                    (now, row["segment_id"]),
                )
            segment_id = f"seg_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
            self.conn.execute(
                """INSERT INTO control_segments
                   (segment_id, mode, policy_id, policy_version, checkpoint, started_at, ended_at,
                    operator, parameters_json, config_hash, device_hash)
                   VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)""",
                (segment_id, mode, policy_id, policy_version, checkpoint, now, operator,
                 parameters_json, config_hash, device_hash),
            )
            self.conn.commit()
            self._segment_id = segment_id
            return dict(self.conn.execute(
                "SELECT * FROM control_segments WHERE segment_id=?", (segment_id,)
            ).fetchone())

    @property
    def segment_id(self):
        return self._segment_id

    def current_segment(self):
        return self.segment(self._segment_id) if self._segment_id else None

    def segment_ids(self):
        with self._read_conn() as conn:
            rows = conn.execute(
                "SELECT segment_id FROM control_segments ORDER BY started_at DESC, rowid DESC"
            ).fetchall()
        return [row["segment_id"] for row in rows]

    def segments(self):
        with self._read_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM control_segments ORDER BY started_at DESC, rowid DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------ writes
    def append_cycle(self, timestamp, readings, server_sample=None, energy_sample=None):
        ts = timestamp.isoformat() if hasattr(timestamp, "isoformat") else str(timestamp)
        ts_ms = int(timestamp.timestamp() * 1000) if hasattr(timestamp, "timestamp") else None
        with self.lock:
            try:
                self.conn.execute("BEGIN")
                for reading in readings:
                    point = reading.point
                    value = None if reading.value is None else float(reading.value)
                    read_at = reading.read_at.isoformat() if getattr(reading, "read_at", None) else None
                    self.conn.execute(
                        """INSERT INTO samples
                           (timestamp, ts_ms, read_at, sensor_id, sensor_name, location, slave_id, channel,
                            measurement, column_name, value, unit, quality, simulation_mode, segment_id)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (ts, ts_ms, read_at, point.sensor_id, point.sensor_name, point.location,
                         point.slave_id, point.channel, point.measurement, point.column,
                         value, point.unit, reading.quality, self.simulation_mode, self._segment_id),
                    )
                if server_sample is not None:
                    self.conn.execute(
                        "INSERT INTO server_samples (timestamp, ts_ms, segment_id, payload_json) VALUES (?, ?, ?, ?)",
                        (ts, ts_ms, self._segment_id, json.dumps(server_sample, ensure_ascii=False, allow_nan=False)),
                    )
                if energy_sample is not None:
                    self.conn.execute(
                        "INSERT INTO energy_samples (timestamp, ts_ms, segment_id, payload_json) VALUES (?, ?, ?, ?)",
                        (ts, ts_ms, self._segment_id, json.dumps(energy_sample, ensure_ascii=False, allow_nan=False)),
                    )
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    def insert_action(self, row):
        action_id = row.get("action_id") or uuid.uuid4().hex
        payload = dict(row)
        payload["action_id"] = action_id
        timestamp = payload.get("requested_timestamp") or self._now()
        with self.lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO actions (action_id, timestamp, segment_id, payload_json) VALUES (?, ?, ?, ?)",
                (action_id, timestamp, self._segment_id, json.dumps(payload, ensure_ascii=False, allow_nan=False)),
            )
            self.conn.commit()
        return payload

    def insert_event(self, event, details=None, simulation_mode=None):
        row = {
            "timestamp": self._now(),
            "event": event,
            "details": json.dumps(details or {}, ensure_ascii=False, allow_nan=False),
            "simulation_mode": simulation_mode or self.simulation_mode,
        }
        with self.lock:
            self.conn.execute(
                "INSERT INTO events (timestamp, segment_id, event, details_json, simulation_mode) VALUES (?, ?, ?, ?, ?)",
                (row["timestamp"], self._segment_id, event, row["details"], row["simulation_mode"]),
            )
            self.conn.commit()
        return row

    def append_server_sample(self, timestamp, telemetry):
        ts = timestamp.isoformat() if hasattr(timestamp, "isoformat") else str(timestamp)
        ts_ms = int(timestamp.timestamp() * 1000) if hasattr(timestamp, "timestamp") else None
        with self.lock:
            self.conn.execute(
                "INSERT INTO server_samples (timestamp, ts_ms, segment_id, payload_json) VALUES (?, ?, ?, ?)",
                (ts, ts_ms, self._segment_id, json.dumps(telemetry, ensure_ascii=False, allow_nan=False)),
            )
            self.conn.commit()

    def import_server_samples(self, path):
        try:
            stream = path.open("rb")
        except FileNotFoundError:
            return
        with stream, self.lock, self.conn:
            stat = os.fstat(stream.fileno())
            identity = f"{stat.st_dev}:{stat.st_ino}"
            source = str(path.resolve())
            cursor = self.conn.execute(
                "SELECT file_identity, byte_offset FROM server_ingest_cursor WHERE source=?", (source,)
            ).fetchone()
            offset = cursor["byte_offset"] if cursor and cursor["file_identity"] == identity else 0
            if offset > stat.st_size:
                offset = 0
            stream.seek(offset)
            for _ in range(256):
                line = stream.readline()
                if not line.endswith(b"\n"):
                    break
                offset = stream.tell()
                try:
                    sample, timestamp = decode_sample(line)
                    utc = timestamp.astimezone(timezone.utc).isoformat()
                    ts_ms = int(timestamp.timestamp() * 1000)
                except (TypeError, ValueError, OverflowError, RecursionError):
                    continue
                segment = self.conn.execute(
                    "SELECT segment_id FROM control_segments WHERE started_at<=? "
                    "AND (ended_at IS NULL OR ended_at>?) ORDER BY started_at DESC LIMIT 1", (utc, utc)
                ).fetchone()
                payload = {"timestamp": ts_ms, "sample": sample, "quality": "ok"}
                self.conn.execute(
                    "INSERT INTO server_samples (timestamp, ts_ms, segment_id, payload_json) VALUES (?, ?, ?, ?)",
                    (utc, ts_ms, segment["segment_id"] if segment else None,
                     json.dumps(payload, ensure_ascii=False, allow_nan=False)),
                )
            if cursor is None or cursor["file_identity"] != identity or offset != cursor["byte_offset"]:
                self.conn.execute(
                    "INSERT INTO server_ingest_cursor (source, file_identity, byte_offset) VALUES (?, ?, ?) "
                    "ON CONFLICT(source) DO UPDATE SET file_identity=excluded.file_identity, byte_offset=excluded.byte_offset",
                    (source, identity, offset),
                )

    # ------------------------------------------------------------------ reads
    @staticmethod
    def _where_segment(segment_id):
        return (" WHERE segment_id=?", (segment_id,)) if segment_id else ("", ())

    def readings(self, segment_id=None, sensor_id=None, measurement=None, column=None, limit=2000, source=None):
        clauses, params = [], []
        if segment_id:
            clauses.append("segment_id=?")
            params.append(segment_id)
        if sensor_id:
            clauses.append("sensor_id=?")
            params.append(sensor_id)
        if measurement:
            clauses.append("measurement=?")
            params.append(measurement)
        if column:
            clauses.append("column_name=?")
            params.append(column)
        if source:
            clauses.append("simulation_mode=?")
            params.append(source)
        sql = "SELECT * FROM samples"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id DESC"
        if limit:
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._read_conn() as conn:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        rows.reverse()
        result = []
        for r in rows:
            result.append({
                "Timestamp": r["timestamp"],
                "ReadTimestamp": r["read_at"] or "",
                "SensorID": r["sensor_id"],
                "SensorName": r["sensor_name"] or "",
                "Location": r["location"] or "",
                "SlaveID": "" if r["slave_id"] is None else str(r["slave_id"]),
                "Channel": "" if r["channel"] is None else str(r["channel"]),
                "Measurement": r["measurement"],
                "Column": r["column_name"] or "",
                "Value": "" if r["value"] is None else format(r["value"], ".15g"),
                "Unit": r["unit"] or "",
                "Quality": r["quality"] or "",
                "SimulationMode": r["simulation_mode"] or "",
            })
        return result

    def actions(self, segment_id=None, limit=2000):
        sql = "SELECT payload_json FROM actions"
        params = []
        if segment_id:
            sql += " WHERE segment_id=?"
            params.append(segment_id)
        sql += " ORDER BY timestamp DESC"
        if limit:
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._read_conn() as conn:
            rows = conn.execute(sql, params).fetchall()
        result = [json.loads(r["payload_json"]) for r in rows]
        result.reverse()
        return result

    def events(self, segment_id=None, limit=2000):
        sql = "SELECT * FROM events"
        params = []
        if segment_id:
            sql += " WHERE segment_id=?"
            params.append(segment_id)
        sql += " ORDER BY id DESC"
        if limit:
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._read_conn() as conn:
            rows = conn.execute(sql, params).fetchall()
        result = [{
            "timestamp": r["timestamp"],
            "event": r["event"],
            "details": r["details_json"] or "",
            "simulation_mode": r["simulation_mode"] or "",
        } for r in rows]
        result.reverse()
        return result

    def wide(self, measurement, segment_id=None, limit=2000, source=None):
        rows = self.readings(segment_id=segment_id, measurement=measurement, limit=limit, source=source)
        columns = []
        table = {}
        order = []
        for r in rows:
            ts = r["Timestamp"]
            if ts not in table:
                table[ts] = {"Timestamp": ts}
                order.append(ts)
            col = r["Column"]
            if col and col not in columns:
                columns.append(col)
            if col:
                table[ts][col] = r["Value"]
        result = []
        for ts in order:
            row = table[ts]
            for col in columns:
                row.setdefault(col, "")
            result.append(row)
        return result, columns

    def aligned(self, segment_id=None, interval=5, stale_seconds=20, limit=2000, source=None):
        readings = self.readings(segment_id=segment_id, limit=None, source=source)
        actions = self.actions(segment_id=segment_id, limit=None)
        if source:
            actions = [row for row in actions if row.get("simulation_mode",source)==source]
        if not readings:
            return []
        start = min(datetime.fromisoformat(r["ReadTimestamp"]) for r in readings if r["ReadTimestamp"])
        end = max(datetime.fromisoformat(r["ReadTimestamp"]) for r in readings if r["ReadTimestamp"])
        grid = []
        t = start
        while t <= end:
            grid.append(t)
            t += timedelta(seconds=interval)
        rows = list(align_rows(readings, actions, grid, stale_seconds))
        return rows[-limit:] if limit else rows

    def latest_server_sample(self):
        with self._read_conn() as conn:
            row = conn.execute(
                "SELECT payload_json FROM server_samples ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return json.loads(row["payload_json"]) if row else None

    def server_history(self, limit=300, source=None):
        where, params = "", []
        if source:
            where = "WHERE (CASE WHEN json_extract(payload_json,'$.quality')='simulated' THEN 'simulated' ELSE 'hardware' END)=?"
            params.append(source)
        with self._read_conn() as conn:
            rows = conn.execute(
                f"SELECT payload_json FROM server_samples {where} ORDER BY id DESC LIMIT ?",
                (*params,int(limit)),
            ).fetchall()
        result = [json.loads(r["payload_json"]) for r in rows]
        result.reverse()
        return result

    def energy_history(self, limit=300):
        with self._read_conn() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM energy_samples ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        result = [json.loads(r["payload_json"]) for r in rows]
        result.reverse()
        return result

    # ------------------------------------------------------------------ chart series
    def history_source(self, segment_id=None):
        if segment_id:
            with self._read_conn() as conn:
                row = conn.execute(
                    "SELECT simulation_mode FROM samples WHERE segment_id=? LIMIT 1", (segment_id,),
                ).fetchone()
            if row and row["simulation_mode"] in ("hardware","simulated"):
                return row["simulation_mode"]
        return self.simulation_mode

    def sample_interval_ms(self, segment_id=None, source=None, limit=12):
        """Estimate the real acquisition cadence from recent cycle timestamps."""
        clauses = ["ts_ms IS NOT NULL"]
        params = []
        if segment_id:
            clauses.append("segment_id=?")
            params.append(segment_id)
        if source:
            clauses.append("simulation_mode=?")
            params.append(source)
        where = " AND ".join(clauses)
        with self._read_conn() as conn:
            rows = conn.execute(
                f"SELECT ts_ms FROM samples WHERE {where} GROUP BY ts_ms ORDER BY ts_ms DESC LIMIT ?",
                (*params, int(limit)),
            ).fetchall()
        stamps = sorted(row["ts_ms"] for row in rows if row["ts_ms"] is not None)
        deltas = [later - earlier for earlier, later in zip(stamps, stamps[1:]) if later > earlier]
        if not deltas:
            return None
        deltas.sort()
        return deltas[len(deltas) // 2]

    def recorded_sensor_points(self, segment_id):
        with self._read_conn() as conn:
            rows = conn.execute(
                """SELECT DISTINCT sensor_id, sensor_name, slave_id, channel, measurement,
                                   column_name AS column, unit
                   FROM samples WHERE segment_id=? ORDER BY sensor_id, measurement, column""",
                (segment_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def _sensor_query(self, sensor_id, measurement, column, from_ms, to_ms, segment_id=None, binding=None, source=None):
        clauses = ["sensor_id=?", "measurement=?", "column_name=?", "ts_ms>=?", "ts_ms<=?"]
        params = [sensor_id, measurement, column, from_ms, to_ms]
        if segment_id:
            clauses.append("segment_id=?")
            params.append(segment_id)
        if binding is not None:
            clauses.extend(("slave_id=?", "channel=?"))
            params.extend(binding)
        clauses.append("simulation_mode=?")
        params.append(source or self.history_source(segment_id))
        return " AND ".join(clauses), params

    def iter_sensor_points(self, sensor_id, measurement, column, from_ms, to_ms,
                           segment_id=None, binding=None, source=None, batch_size=2000):
        where, params = self._sensor_query(sensor_id, measurement, column, from_ms, to_ms,
                                           segment_id, binding, source)
        with self._read_conn() as conn:
            cursor = conn.execute(
                f"SELECT ts_ms, value, quality FROM samples WHERE {where} ORDER BY ts_ms", params,
            )
            while True:
                rows = cursor.fetchmany(batch_size)
                if not rows:
                    break
                for row in rows:
                    yield {"t": row["ts_ms"], "v": row["value"], "q": row["quality"] or "ok"}

    def sensor_series(self, sensor_id, measurement, column, from_ms, to_ms, bucket_ms=None,
                      segment_id=None, binding=None, source=None):
        where, params = self._sensor_query(sensor_id, measurement, column, from_ms, to_ms,
                                           segment_id, binding, source)
        with self._read_conn() as conn:
            if bucket_ms and bucket_ms > 0:
                bucket = int(bucket_ms)
                rows = conn.execute(
                    f"""SELECT (ts_ms / ?) * ? AS t, AVG(value) AS v,
                               SUM(CASE WHEN quality='ok' THEN 1 ELSE 0 END) AS ok_count,
                               COUNT(*) AS n
                        FROM samples WHERE {where}
                        GROUP BY t ORDER BY t""",
                    [bucket, bucket, *params],
                ).fetchall()
                return [
                    {"t": row["t"], "v": row["v"],
                     "q": "ok" if row["ok_count"] == row["n"] else "partial"}
                    for row in rows
                ]
            rows = conn.execute(
                f"SELECT ts_ms, value, quality FROM samples WHERE {where} ORDER BY ts_ms DESC LIMIT 5000",
                params,
            ).fetchall()
        rows.reverse()
        return [{"t": row["ts_ms"], "v": row["value"], "q": row["quality"] or "ok"} for row in rows]

    @staticmethod
    def _json_path(payload, path):
        values = [payload]
        for part in path.split("."):
            selected = []
            for value in values:
                if part == "*":
                    if isinstance(value, list):
                        selected.extend(value)
                elif isinstance(value, list):
                    try:
                        selected.append(value[int(part)])
                    except (ValueError, IndexError):
                        pass
                elif isinstance(value, dict) and part in value:
                    selected.append(value[part])
            if not selected:
                return None
            values = selected
        return values[0] if len(values) == 1 else values

    @staticmethod
    def _json_path_mode(path):
        mode = "first"
        prefix, separator, rest = path.partition(":")
        if separator and prefix in ("avg", "sum", "max", "min", "first"):
            return prefix, rest
        return mode, path

    def _json_metric(self, payload, table, source, path, mode):
        if not isinstance(payload, dict):
            return None
        if source and ("simulated" if payload.get("quality") == "simulated" else "hardware") != source:
            return None
        query_path = path
        if table == "energy_samples" and source == "hardware" and path == "loads.reserve_power_w":
            query_path = "loads.other_it_power_w"
        raw = self._json_path(payload, query_path)
        if raw is None and table == "energy_samples" and source == "hardware" and query_path == "loads.other_it_power_w":
            raw = self._json_path(payload, "loads.reserve_power_w")
        if raw is None:
            return None
        candidates = raw if isinstance(raw, list) else [raw]
        numbers = [
            float(item) for item in candidates
            if not isinstance(item, bool) and isinstance(item, (int, float))
        ]
        if not numbers:
            return None
        if mode == "avg":
            value = sum(numbers) / len(numbers)
        elif mode == "sum":
            value = sum(numbers)
        elif mode == "max":
            value = max(numbers)
        elif mode == "min":
            value = min(numbers)
        else:
            value = numbers[0]
        return value, payload.get("quality") or "ok"

    def iter_json_points(self, table, path, from_ms, to_ms, segment_id=None, source=None, batch_size=2000):
        mode, path = self._json_path_mode(path)
        clauses = ["ts_ms>=?", "ts_ms<=?"]
        params = [from_ms, to_ms]
        if segment_id:
            clauses.append("segment_id=?")
            params.append(segment_id)
        where = " AND ".join(clauses)
        with self._read_conn() as conn:
            cursor = conn.execute(
                f"SELECT ts_ms, payload_json FROM {table} WHERE {where} ORDER BY ts_ms", params,
            )
            while True:
                rows = cursor.fetchmany(batch_size)
                if not rows:
                    break
                for row in rows:
                    try:
                        payload = json.loads(row["payload_json"])
                    except (TypeError, ValueError):
                        continue
                    extracted = self._json_metric(payload, table, source, path, mode)
                    if extracted is not None:
                        yield {"t": row["ts_ms"], "v": extracted[0], "q": extracted[1]}

    def _json_series(self, table, path, from_ms, to_ms, bucket_ms=None, segment_id=None, source=None):
        points = list(self.iter_json_points(table, path, from_ms, to_ms, segment_id, source))
        if not bucket_ms or bucket_ms <= 0 or not points:
            return points[-5000:]
        bucket = int(bucket_ms)
        grouped = {}
        for point in points:
            key = (point["t"] // bucket) * bucket
            item = grouped.setdefault(key, {"sum": 0.0, "n": 0, "q": point["q"]})
            item["sum"] += point["v"]
            item["n"] += 1
        return [
            {"t": key, "v": item["sum"] / item["n"], "q": item["q"]}
            for key, item in sorted(grouped.items())
        ]

    def setpoint_series(self, from_ms, to_ms, segment_id, source):
        """Read acknowledged temperature changes, retaining the prior value at the range boundary."""
        start = datetime.fromtimestamp(from_ms / 1000, timezone.utc).isoformat()
        end = datetime.fromtimestamp(to_ms / 1000, timezone.utc).isoformat()
        action_filter = """
            json_extract(payload_json, '$.simulation_mode') = ?
            AND json_extract(payload_json, '$.communication_success') = 1
            AND (json_extract(payload_json, '$.ac_on') = 0
                 OR json_type(payload_json, '$.T_set') IN ('integer','real'))
        """
        event_filter = """
            simulation_mode = ? AND event IN ('cx_ir001_manual','cx_ir001_strategy')
            AND EXISTS (
                SELECT 1 FROM json_each(details_json, '$.steps') AS step
                WHERE json_extract(step.value, '$.communication_success') = 1
                AND (json_extract(step.value, '$.command') IN ('temp','fan')
                     OR (json_extract(step.value, '$.command') = 'power'
                         AND json_extract(step.value, '$.value') IN (0,'off')))
            )
        """
        rows = []
        with self._read_conn() as conn:
            for table, payload_column, predicate in (
                ("actions", "payload_json", action_filter), ("events", "details_json", event_filter)
            ):
                base = f"SELECT timestamp, {payload_column} AS payload FROM {table} WHERE {predicate}"
                prior = conn.execute(
                    f"{base} AND timestamp < ? ORDER BY timestamp DESC LIMIT 1", (source, start),
                ).fetchone()
                filters = " AND timestamp >= ? AND timestamp <= ?"
                args = [source, start, end]
                if segment_id:
                    filters += " AND segment_id = ?"
                    args.append(segment_id)
                recent = conn.execute(base + filters + " ORDER BY timestamp", args).fetchall()
                rows.extend((table, row) for row in ([prior] if prior else []) + recent)

        records = []
        for table, row in rows:
            payload = json.loads(row["payload"])
            if table == "actions":
                timestamp = payload.get("acknowledged_timestamp") or row["timestamp"]
                value = None if payload.get("ac_on") is False else payload.get("T_set")
            else:
                timestamp = row["timestamp"]
                value = None
                for step in payload.get("steps", []):
                    if not step.get("communication_success"):
                        continue
                    if step["command"] == "temp":
                        value = step["value"]
                    elif step["command"] == "fan" or (step["command"] == "power" and step["value"] in (False, "off")):
                        value = None
            records.append((round(datetime.fromisoformat(timestamp).timestamp() * 1000), value))

        points = []
        current = None
        for ts, value in sorted(records, key=lambda row: row[0]):
            if ts < from_ms:
                current = value
                continue
            if ts > to_ms:
                break
            if not points and current is not None and ts > from_ms:
                points.append({"t": from_ms, "v": current, "q": "acknowledged"})
            if value != current:
                if value is None and current is not None:
                    points.append({"t": ts, "v": current, "q": "acknowledged"})
                points.append({"t": ts, "v": value, "q": "acknowledged" if value is not None else "unknown"})
                current = value
        if not points and current is not None:
            points.append({"t": from_ms, "v": current, "q": "acknowledged"})
        if current is not None and points[-1]["t"] < to_ms:
            points.append({"t": to_ms, "v": current, "q": "acknowledged"})
        return points

    def series(self, keys, from_ms, to_ms, bucket_ms=None, segment_id=None, bindings=None, source=None):
        source=source or self.history_source(segment_id)
        result = []
        for key in keys:
            parts = key.split(":", 3)
            if key == "control:setpoint":
                points = self.setpoint_series(from_ms, to_ms, segment_id, source)
            elif parts[0] == "sensor" and len(parts) == 4:
                _, sensor_id, measurement, column = parts
                points = self.sensor_series(
                    sensor_id, measurement, column, from_ms, to_ms, bucket_ms, segment_id,
                    binding=(bindings or {}).get(key), source=source,
                )
            elif parts[0] == "energy" and len(parts) >= 2:
                points = self._json_series(
                    "energy_samples", ":".join(parts[1:]), from_ms, to_ms, bucket_ms, segment_id, source
                )
            elif parts[0] == "server" and len(parts) >= 2:
                points = self._json_series(
                    "server_samples", ":".join(parts[1:]), from_ms, to_ms, bucket_ms, segment_id, source
                )
            else:
                points = []
            result.append({"key": key, "points": points})
        return result

    def iter_series(self, key, from_ms, to_ms, segment_id=None, bindings=None, source=None):
        """Yield every stored sampling point for one key (no LIMIT and no downsampling)."""
        source=source or self.history_source(segment_id)
        parts = key.split(":", 3)
        if key == "control:setpoint":
            yield from self.setpoint_series(from_ms, to_ms, segment_id, source)
        elif parts[0] == "sensor" and len(parts) == 4:
            _, sensor_id, measurement, column = parts
            yield from self.iter_sensor_points(
                sensor_id, measurement, column, from_ms, to_ms, segment_id,
                binding=(bindings or {}).get(key), source=source,
            )
        elif parts[0] == "energy" and len(parts) >= 2:
            yield from self.iter_json_points(
                "energy_samples", ":".join(parts[1:]), from_ms, to_ms, segment_id, source
            )
        elif parts[0] == "server" and len(parts) >= 2:
            yield from self.iter_json_points(
                "server_samples", ":".join(parts[1:]), from_ms, to_ms, segment_id, source
            )

    # ------------------------------------------------------------------ exports
    def history_rows(self, name, segment_id=None, query=None, limit=300):
        query = query or {}
        source=(query.get("source") or [self.history_source(segment_id)])[0]
        if source not in ("hardware","simulated"):
            raise ValueError("Unknown history source")
        if name == "readings.csv":
            return self.readings(
                segment_id=segment_id,
                sensor_id=(query.get("sensor_id") or [None])[0],
                measurement=(query.get("measurement") or [None])[0],
                column=(query.get("column") or [None])[0],
                limit=limit,
                source=source,
            )
        if name in MEASUREMENT_FILES.values():
            measurement = next(k for k, v in MEASUREMENT_FILES.items() if v == name)
            rows, _ = self.wide(measurement, segment_id=segment_id, limit=limit, source=source)
            return rows
        if name == "actions.csv":
            return self.actions(segment_id=segment_id, limit=limit)
        if name == "control_events.csv":
            return self.events(segment_id=segment_id, limit=limit)
        if name == "aligned_dataset.csv":
            return self.aligned(
                segment_id=segment_id,
                interval=float(query.get("interval", [5])[0]),
                stale_seconds=float(query.get("stale_seconds", [20])[0]),
                limit=limit,
                source=source,
            )
        if name == "fan_speed_raw.csv":
            return []
        raise ValueError("CSV file not allowed")

    def export_csv(self, name, segment_id=None, query=None, limit=None):
        rows = self.history_rows(name, segment_id=segment_id, query=query, limit=limit)
        if name == "readings.csv":
            columns = DETAIL_COLUMNS
        elif name == "actions.csv":
            columns = ACTION_COLUMNS
        elif name == "control_events.csv":
            columns = EVENT_COLUMNS
        elif name in MEASUREMENT_FILES.values():
            measurement = next(k for k, v in MEASUREMENT_FILES.items() if v == name)
            source=((query or {}).get("source") or [self.history_source(segment_id)])[0]
            _, cols = self.wide(measurement, segment_id=segment_id, limit=limit, source=source)
            columns = ("Timestamp", *cols)
        elif name == "aligned_dataset.csv":
            columns = list(rows[0].keys()) if rows else ("Timestamp",)
        else:
            columns = list(rows[0].keys()) if rows else ("Timestamp",)
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
        return output.getvalue().encode("utf-8")

    def close(self):
        with self.lock:
            self.conn.commit()
            self.conn.close()
