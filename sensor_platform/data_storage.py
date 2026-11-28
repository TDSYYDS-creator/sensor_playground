"""将每轮数据追加到按测量量划分的宽表，并保留每个测点的明细。"""

import csv
import json
from datetime import datetime
from tempfile import mkdtemp
from pathlib import Path


MEASUREMENT_FILES = {
    "temperature": "temperature.csv",
    "humidity": "humidity.csv",
    "velocity": "velocity.csv",
    "power": "power.csv",
    "door": "door.csv",
}

DETAIL_COLUMNS = (
    "Timestamp", "ReadTimestamp", "SensorID", "SensorName", "Location", "SlaveID", "Channel",
    "Measurement", "Column", "Value", "Unit", "Quality",
    "SimulationMode",
)


class CsvStorage:
    def __init__(self, output_dir, points, simulation_mode="simulated"):
        self.simulation_mode = simulation_mode
        output_dir.mkdir(parents=True, exist_ok=True)
        prefix = datetime.now().strftime("%Y%m%d_%H%M%S_%f_")
        self.run_dir = Path(mkdtemp(prefix=prefix, dir=output_dir))
        (self.run_dir / "run.json").write_text(json.dumps({"simulation_mode": simulation_mode, "timestamp_standard": "UTC", "wide_tables": "All wide tables in this directory share this simulation_mode"}), encoding="utf-8")
        self.columns = {
            measurement: [point.column for point in points if point.measurement == measurement]
            for measurement in MEASUREMENT_FILES
        }
        for measurement, filename in MEASUREMENT_FILES.items():
            self._create(filename, ("Timestamp", *self.columns[measurement]))
        self._create("readings.csv", DETAIL_COLUMNS)

    def _create(self, filename, header):
        with (self.run_dir / filename).open("x", encoding="utf-8", newline="") as file:
            csv.writer(file).writerow(header)

    def _append_rows(self, tables):
        positions = {}
        try:
            for filename, rows in tables.items():
                path = self.run_dir / filename
                with path.open("a", encoding="utf-8", newline="") as file:
                    positions[path] = file.tell()
                    csv.writer(file).writerows(rows)
        except (OSError, UnicodeError, KeyboardInterrupt):
            # 只撤回本轮写入，避免 Ctrl+C 或写入异常造成六张表的轮次不一致。
            for path, position in positions.items():
                with path.open("r+b") as file:
                    file.truncate(position)
            raise

    def append_cycle(self, timestamp, readings):
        timestamp_text = timestamp.isoformat(sep=" ", timespec="microseconds")
        values = {measurement: {} for measurement in MEASUREMENT_FILES}
        details = []
        for reading in readings:
            point = reading.point
            # 空字段表示缺失，测量值 0 仍然会按 0 写入。
            value = "" if reading.value is None else format(reading.value, ".15g")
            values[point.measurement][point.column] = value
            details.append((
                timestamp_text, reading.read_at.isoformat(sep=" ", timespec="microseconds"),
                point.sensor_id, point.sensor_name, point.location, point.slave_id, point.channel,
                point.measurement, point.column, value, point.unit, reading.quality, self.simulation_mode,
            ))
        tables = {}
        for measurement, filename in MEASUREMENT_FILES.items():
            row = [timestamp_text]
            row.extend(values[measurement].get(column, "") for column in self.columns[measurement])
            tables[filename] = [row]
        tables["readings.csv"] = details
        self._append_rows(tables)
