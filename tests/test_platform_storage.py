from copy import deepcopy
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from sensor_platform.platform_storage import PlatformStorage
from sensor_platform.device_registry import DeviceRegistry
from sensor_platform.platform_service import Runtime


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
