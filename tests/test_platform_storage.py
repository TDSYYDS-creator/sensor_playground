import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from sensor_platform.platform_storage import PlatformStorage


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


if __name__ == "__main__":
    unittest.main()
