import unittest

from sensor_platform.thermal_alarms import evaluate_server_alarms


def point(role, sensor_id, value, quality="ok"):
    return {
        "sensor_id": sensor_id,
        "sensor_name": sensor_id,
        "role": role,
        "value": value,
        "quality": quality,
        "column": sensor_id,
        "measurement": "temperature",
    }


def telemetry(cpu=(60, 62), gpu=(55, 60), quality="simulated"):
    return {
        "quality": quality,
        "sample": {
            "cpu": {
                "packages": [
                    {"socket_index": index, "temperature_c": value}
                    for index, value in enumerate(cpu)
                ]
            },
            "gpus": [
                {"gpu_index": index, "gpu_temperature_c": value}
                for index, value in enumerate(gpu)
            ],
        },
    }


CONFIG = {"alarms": {"server": {}}}


class ThermalAlarmTests(unittest.TestCase):
    def evaluate(self, points, telemetry_value=None):
        return evaluate_server_alarms(points, telemetry_value or telemetry(), CONFIG)

    def item(self, result, key):
        return next(item for item in result["items"] if item["key"] == key)

    def test_inlet_warning_and_critical(self):
        for value, expected in [(26, "normal"), (27, "warning"), (32, "critical")]:
            result = self.evaluate([
                point("server_inlet_temperature", "PT_05", value),
                point("server_inlet_temperature", "PT_06", value - 0.5),
            ])
            self.assertEqual(self.item(result, "inlet")["level"], expected)
            self.assertEqual(result["level"], expected)

    def test_outlet_delta_triggers_warning(self):
        result = self.evaluate([
            point("server_inlet_temperature", "PT_05", 25),
            point("server_inlet_temperature", "PT_06", 25),
            point("server_outlet_temperature", "PT_07", 40.5),
            point("server_outlet_temperature", "PT_08", 40.5),
        ])
        outlet = self.item(result, "outlet")
        self.assertEqual(outlet["level"], "warning")
        self.assertIn("ΔT", outlet["detail"])

    def test_cpu_and_gpu_thresholds(self):
        result = self.evaluate([], telemetry(cpu=(86, 90), gpu=(80, 86)))
        levels = {item["key"]: item["level"] for item in result["items"]}
        self.assertEqual(levels["cpu"], "warning")
        self.assertEqual(levels["gpu"], "critical")
        self.assertEqual(result["level"], "critical")

    def test_missing_telemetry_is_fault_not_normal(self):
        result = self.evaluate([], {"quality": "missing"})
        levels = {item["key"]: item["level"] for item in result["items"]}
        self.assertEqual(levels["cpu"], "fault")
        self.assertEqual(levels["gpu"], "fault")
        self.assertEqual(result["level"], "fault")

    def test_faulty_inlet_point_is_not_used(self):
        result = self.evaluate([
            point("server_inlet_temperature", "PT_05", 30, quality="not_installed"),
            point("server_inlet_temperature", "PT_06", 26),
        ])
        inlet = self.item(result, "inlet")
        self.assertEqual(inlet["value"], 26)
        self.assertEqual(inlet["level"], "normal")

    def test_thresholds_are_configurable(self):
        config = {"alarms": {"server": {"inlet": {"warning": 30, "critical": 34}}}}
        result = evaluate_server_alarms(
            [point("server_inlet_temperature", "PT_05", 29)],
            telemetry(),
            config,
        )
        self.assertEqual(self.item(result, "inlet")["level"], "normal")


if __name__ == "__main__":
    unittest.main()
