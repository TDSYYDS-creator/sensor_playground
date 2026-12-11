from copy import deepcopy
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from sensor_platform.platform_storage import PlatformStorage
from sensor_platform.device_registry import DeviceRegistry
from sensor_platform.platform_config import load_settings
from sensor_platform.platform_service import Runtime
from sensor_platform.room_environment import RoomEnvironment


class PlatformStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = PlatformStorage(Path(self.temp.name) / "platform.db")

    def tearDown(self):
        self.storage.close()
        self.temp.cleanup()

    def point(self, sensor_id="DEV_20"):
        return SimpleNamespace(
            sensor_id=sensor_id,
            sensor_name="room",
            location="room",
            slave_id=20,
            channel=1,
            measurement="temperature",
            column=sensor_id,
            unit="C",
        )

    def reading(self, value=23.7):
        return SimpleNamespace(point=self.point(), value=value, quality="ok", read_at=datetime.now(timezone.utc))

    def test_same_control_segment_is_reused_after_restart(self):
        first = self.storage.ensure_segment(
            "manual", "Manual", "builtin-1", {}, config_hash="cfg", device_hash="dev"
        )
        second = self.storage.ensure_segment(
            "manual", "Manual", "builtin-1", {}, config_hash="cfg", device_hash="dev"
        )
        self.assertEqual(first["segment_id"], second["segment_id"])
        self.assertEqual(len(self.storage.segment_ids()), 1)

        changed = self.storage.ensure_segment(
            "auto", "PID", "v1", {"target": 24}, config_hash="cfg", device_hash="dev"
        )
        self.assertNotEqual(first["segment_id"], changed["segment_id"])
        self.assertEqual(len(self.storage.segment_ids()), 2)

    def test_samples_actions_events_and_csv_export(self):
        self.storage.ensure_segment("manual", "Manual", "builtin-1", {}, config_hash="cfg", device_hash="dev")
        self.storage.append_cycle(
            datetime.now(timezone.utc),
            [self.reading()],
            {"quality": "simulated", "timestamp": 1, "sample": {}},
        )
        self.storage.insert_action({
            "action_id": "a1", "requested_timestamp": "2026-12-02T00:00:00+00:00",
            "control_policy": "Manual", "communication_success": True,
        })
        self.storage.insert_event("test_event", {"value": 1})
        rows = self.storage.history_rows("readings.csv", None, {}, 10)
        self.assertEqual(rows[0]["SensorID"], "DEV_20")
        self.assertEqual(rows[0]["Value"], "23.7")
        self.assertEqual(self.storage.actions()[0]["action_id"], "a1")
        self.assertEqual(self.storage.events()[0]["event"], "test_event")
        exported = self.storage.export_csv("readings.csv")
        self.assertTrue(exported.startswith(b"Timestamp,ReadTimestamp,SensorID"))

    def test_series_queries_sensor_and_nested_server_values(self):
        now = datetime.now(timezone.utc)
        self.storage.ensure_segment("manual", "Manual", "builtin-1", {}, config_hash="cfg", device_hash="dev")
        self.storage.append_cycle(now, [self.reading(23.7)], {"quality": "simulated", "timestamp": 1, "sample": {}})
        self.storage.append_server_sample(now, {
            "quality": "simulated",
            "sample": {
                "gpus": [
                    {"gpu_utilization_percent": 30.0},
                    {"gpu_utilization_percent": 70.0},
                ],
                "fans": [{"rotor_a_rpm": 1000}, {"rotor_a_rpm": 1400}],
            },
        })
        series = {
            item["key"]: item["points"]
            for item in self.storage.series([
                "sensor:DEV_20:temperature:DEV_20",
                "server:avg:sample.gpus.*.gpu_utilization_percent",
                "server:max:sample.fans.*.rotor_a_rpm",
            ], int((now - timedelta(seconds=1)).timestamp() * 1000), int((now + timedelta(seconds=1)).timestamp() * 1000), 1000)
        }
        self.assertEqual(series["sensor:DEV_20:temperature:DEV_20"][0]["v"], 23.7)
        self.assertEqual(series["server:avg:sample.gpus.*.gpu_utilization_percent"][0]["v"], 50.0)
        self.assertEqual(series["server:max:sample.fans.*.rotor_a_rpm"][0]["v"], 1400.0)

    def test_runtime_series_returns_raw_points_until_max_then_uses_interval(self):
        runtime = Runtime.__new__(Runtime)
        runtime.storage = self.storage
        runtime.registry = DeviceRegistry()
        runtime.cfg = {"sampling_interval": 5}
        now = datetime.now(timezone.utc)
        self.storage.append_cycle(now, [self.reading(23.7)])
        key = "sensor:DEV_20:temperature:DEV_20"

        def query(hours):
            return {"series": [key], "from": [(now - timedelta(hours=hours)).isoformat()],
                    "to": [now.isoformat()]}

        short = runtime.series(query(1))
        self.assertEqual(short["bucket_ms"], 0)
        self.assertEqual(short["interval_ms"], 5000)
        self.assertEqual(short["series"][0]["points"][-1]["v"], 23.7)

        long = runtime.series(query(3))
        self.assertGreaterEqual(long["bucket_ms"], 5000)
        self.assertEqual(long["series"][0]["points"][-1]["v"], 23.7)

    def test_site_catalog_matches_current_and_historical_database_bindings(self):
        runtime = Runtime.__new__(Runtime)
        runtime.storage = self.storage
        runtime.registry = DeviceRegistry()
        now = datetime.now(timezone.utc)
        historical_data = deepcopy(runtime.registry.data)
        for index, probe in enumerate(historical_data["probes"]):
            probe.update(module_id="DEV_26" if index < 10 else "DEV_25",
                         channel=index + 1 if index < 10 else index - 9)
        historical_data["probes"][14]["name"] = "玻璃墙壁右1"
        historical = DeviceRegistry(historical_data)
        old_hash = self.storage.save_snapshot("devices", historical.data)
        old_segment = self.storage.ensure_segment("manual", device_hash=old_hash)["segment_id"]
        old_point = next(p for p in historical.measurements("simulation") if p.sensor_id == "PT_15")
        self.storage.append_cycle(now, [SimpleNamespace(point=old_point, value=18.5, quality="ok", read_at=now)])

        current_hash = self.storage.save_snapshot("devices", runtime.registry.data)
        self.storage.ensure_segment("manual", device_hash=current_hash)
        points = runtime.registry.measurements("simulation")
        self.storage.append_cycle(now, [
            SimpleNamespace(point=point, value=float(index), quality="ok", read_at=now)
            for index, point in enumerate(points)
        ])

        def catalog(segment=None):
            return {item["key"]: item for group in runtime.catalog(segment)["groups"]
                    for item in group["series"]}

        def series(keys, segment=None):
            query = {"series": keys, "from": [(now - timedelta(seconds=1)).isoformat()],
                     "to": [(now + timedelta(seconds=1)).isoformat()]}
            if segment:
                query["segment_id"] = [segment]
            return {item["key"]: item for item in runtime.series(query)["series"]}

        current_catalog = catalog()
        self.assertEqual([group["label"] for group in runtime.catalog()["groups"]],
                         ["服务器测点", "服务器硬件", "空调", "机房", "环境", "其他"])
        self.assertEqual(current_catalog["sensor:DEV_09:power:DEV_09"]["group"], "ac")
        self.assertEqual(current_catalog["sensor:DEV_10:power:DEV_10"]["group"], "server_hardware")
        self.assertEqual(current_catalog["sensor:DEV_11:power:DEV_11"]["group"], "other")
        self.assertEqual(current_catalog["sensor:DEV_18:door:DEV_18"]["group"], "other")
        self.assertEqual(current_catalog["control:setpoint"]["group"], "ac")
        keys = [f"sensor:{p.sensor_id}:{p.measurement}:{p.column}" for p in points]
        charts = series(keys)
        for index, (key, point) in enumerate(zip(keys, points)):
            meta = current_catalog[key]
            self.assertEqual((meta["sensor_id"], meta["slave_id"], meta["channel"]),
                             (point.sensor_id, point.slave_id, point.channel))
            self.assertEqual(charts[key]["label"], meta["label"])
            self.assertEqual([sample["v"] for sample in charts[key]["points"]], [float(index)])
        power_keys = [f"sensor:DEV_{address:02}:power:DEV_{address:02}" for address in (9, 10, 11)]
        self.assertEqual([current_catalog[key]["slave_id"] for key in power_keys], [9, 10, 11])
        self.assertTrue(all(not item["points"] for item in series(power_keys).values()))

        old_key = "sensor:PT_15:temperature:PT_15_CH5"
        self.assertNotIn(old_key, current_catalog)
        self.assertEqual(catalog(old_segment)[old_key]["channel"], 5)
        old_chart = series([old_key, "sensor:PT_15:temperature:PT_15"], old_segment)
        self.assertEqual(old_chart[old_key]["label"], "玻璃墙壁右1 · 温度")
        self.assertEqual(old_chart[old_key]["points"][0]["v"], 18.5)
        self.assertEqual(old_chart["sensor:PT_15:temperature:PT_15"]["points"], [])

    def test_setpoint_series_preserves_acknowledged_temperature_and_unknown_gaps(self):
        start = datetime(2026, 12, 6, tzinfo=timezone.utc)
        timestamp = lambda seconds: (start + timedelta(seconds=seconds)).isoformat()
        bound = lambda seconds: int((start + timedelta(seconds=seconds)).timestamp() * 1000)
        self.storage.insert_action({
            "requested_timestamp": timestamp(0), "acknowledged_timestamp": timestamp(1),
            "T_set": 24, "ac_on": True, "communication_success": True, "simulation_mode": "hardware",
        })
        self.storage.insert_action({
            "requested_timestamp": timestamp(15), "T_set": 19, "ac_on": True,
            "communication_success": False, "simulation_mode": "hardware",
        })
        self.storage._now = lambda: timestamp(20)
        self.storage.insert_event("cx_ir001_manual", {"steps": [
            {"command": "fan", "value": "3", "communication_success": True},
            {"command": "temp", "value": 24, "communication_success": False},
        ]}, "hardware")
        self.storage._now = lambda: timestamp(30)
        self.storage.insert_event("cx_ir001_manual", {"steps": [
            {"command": "temp", "value": 22, "communication_success": True},
        ]}, "hardware")
        points = self.storage.series(["control:setpoint"], bound(10), bound(40), source="hardware")[0]["points"]
        self.assertEqual([(point["t"], point["v"]) for point in points],
                         [(bound(10), 24), (bound(20), 24), (bound(20), None), (bound(30), 22), (bound(40), 22)])
        self.assertEqual(self.storage.setpoint_series(bound(10), bound(40), None, "simulated"), [])

    def test_other_it_power_uses_third_meter_and_keeps_historical_samples(self):
        now = datetime.now(timezone.utc)
        runtime = Runtime.__new__(Runtime)
        runtime.cfg = load_settings("configs/settings.json")
        runtime.environment = None
        runtime.fallback_environment = RoomEnvironment(runtime.cfg["simulation"])
        readings = [
            SimpleNamespace(point=SimpleNamespace(sensor_id=sensor_id, measurement="power"),
                            value=value, quality="ok", read_at=now)
            for sensor_id, value in [("DEV_09", 158), ("DEV_10", 556), ("DEV_11", 312)]
        ]
        energy = runtime.energy_telemetry(readings, display_fallback=True)
        self.assertEqual(energy["loads"], {"ac_power_w": 158, "server_power_w": 556, "other_it_power_w": 312})
        self.assertEqual(energy["sources"]["loads.other_it_power_w"], "hardware")
        readings[-1].read_at = now - timedelta(seconds=runtime.cfg["safety"]["stale_seconds"] + 1)
        self.assertIsNone(runtime.energy_telemetry(readings, display_fallback=True)["loads"]["other_it_power_w"])

        self.storage.append_cycle(now, [], energy_sample={"quality": "partial", "loads": {"reserve_power_w": 312}})
        self.storage.append_cycle(now + timedelta(seconds=1), [],
                                  energy_sample={"quality": "partial", "loads": {"other_it_power_w": 320}})
        start = int((now - timedelta(seconds=1)).timestamp() * 1000)
        end = int((now + timedelta(seconds=2)).timestamp() * 1000)
        keys = ["energy:loads.other_it_power_w", "energy:loads.reserve_power_w"]
        for series in self.storage.series(keys, start, end, source="hardware"):
            self.assertEqual([point["v"] for point in series["points"]], [312, 320])

    def test_energy_pv_power_uses_mppt_registers_not_dev_27(self):
        runtime = Runtime.__new__(Runtime)
        runtime.cfg = load_settings("configs/settings.json")
        runtime.environment = None
        runtime.fallback_environment = None
        now = datetime.now(timezone.utc)

        def reading(sensor_id, measurement, value):
            point = SimpleNamespace(sensor_id=sensor_id, measurement=measurement)
            return SimpleNamespace(point=point, value=value, quality="ok", read_at=now)

        readings = [
            reading("DEV_32", "pv_voltage", 100.0),
            reading("DEV_32", "charge_current", 2.0),
            reading("DEV_27", "power", 9999.0),
        ]
        energy = runtime.energy_telemetry(readings)
        self.assertEqual(energy["pv"]["power_w"], 200.0)
        self.assertEqual(energy["pv"]["voltage_v"], 100.0)
        self.assertEqual(energy["pv"]["current_a"], 2.0)

        runtime.fallback_environment = RoomEnvironment(runtime.cfg["simulation"])
        fallback = runtime.energy_telemetry([], display_fallback=True)
        self.assertIsNone(fallback["pv"]["power_w"])
        self.assertNotEqual(fallback["sources"].get("pv.power_w"), "simulated")

    def test_hardware_and_simulation_histories_do_not_share_buckets(self):
        now = datetime.now(timezone.utc)
        self.storage.ensure_segment("manual", config_hash="simulation")
        self.storage.append_cycle(now, [self.reading(31.0)],
                                  energy_sample={"quality":"simulated","loads":{"ac_power_w":900.0}})
        self.storage.simulation_mode = "hardware"
        self.storage.ensure_segment("manual", config_hash="monitor")
        self.storage.append_cycle(now, [self.reading(25.0)],
                                  energy_sample={"quality":"partial","loads":{"ac_power_w":0.0}})
        keys = ["sensor:DEV_20:temperature:DEV_20", "energy:loads.ac_power_w"]
        bounds = (int(now.timestamp()*1000)-1000,int(now.timestamp()*1000)+1000)
        for source, values in (("hardware",[25.0,0.0]),("simulated",[31.0,900.0])):
            result = self.storage.series(keys,*bounds,bucket_ms=10000,source=source)
            self.assertEqual([item["points"][0]["v"] for item in result],values)
            detail = self.storage.history_rows("readings.csv",query={"source":[source]})
            self.assertEqual([row["SimulationMode"] for row in detail],[source])
        self.assertEqual(self.storage.conn.execute("SELECT value FROM hardware_samples").fetchone()[0],25.0)


if __name__ == "__main__":
    unittest.main()
