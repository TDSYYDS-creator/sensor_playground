"""Shared JSONL telemetry format for the NF5468M6 receiver and simulator."""

from datetime import datetime, timezone
import json
import math
from pathlib import Path


LOG_PATH = Path(__file__).resolve().with_name("server_metrics.jsonl")
MODEL = "浪潮 NF5468M6"
GPU_MODEL = "NVIDIA L20"


def decode_sample(line):
    sample = json.loads(line)
    if not isinstance(sample, dict):
        raise ValueError("Telemetry must be a JSON object")
    timestamp = datetime.fromisoformat(sample.get("timestamp", ""))
    if timestamp.utcoffset() is None:
        raise ValueError("Telemetry timestamp must include a time zone")
    json.dumps(sample, allow_nan=False)
    return sample, timestamp


def simulated_sample(now, interval):
    timestamp = math.floor(now / interval) * interval
    phase = timestamp / 30
    packages = [
        {"socket_index": index,
         "usage_percent": round(34 + 15 * math.sin(phase + index * 0.8), 1),
         "temperature_c": round(54 + 6 * math.sin(phase - 0.5 + index * 0.8) + index, 1),
         "package_power_w": round(65 + 22 * math.sin(phase + index * 0.8), 1),
        }
        for index in range(2)
    ]
    gpus = []
    for index in range(6):
        load = 56 + 23 * math.sin(phase + index * 0.65)
        gpus.append({
            "gpu_index": index,
            "gpu_name": GPU_MODEL,
            "gpu_utilization_percent": round(load, 1),
            "gpu_temperature_c": round(43 + load * 0.29 + index % 3, 1),
            "gpu_power_w": round(42 + load * 1.65, 1),
            "vram_used_mib": round(9200 + 155 * load),
            "vram_total_mib": 46068,
        })
    used_memory = round(49 + 7 * math.sin(phase / 3), 1)
    return {
        "timestamp": datetime.fromtimestamp(timestamp, timezone.utc).isoformat(),
        "hostname": "SERVER_01",
        "model": MODEL,
        "power_state": "on",
        "hardware_alerts": [],
        "cpu": {"usage_percent": round(sum(cpu["usage_percent"] for cpu in packages) / 2, 1),
                "packages": packages},
        "memory": {"used_gib": used_memory, "total_gib": 125.47,
                   "usage_percent": round(100 * used_memory / 125.47, 1)},
        "system_power_w": round(175 + sum(gpu["gpu_power_w"] for gpu in gpus)),
        "gpus": gpus,
        "fans": [
            {"fan_index": index, "id": f"FAN {index:02}", "status": "ok",
             "rotor_a_rpm": round(5100 + 550 * math.sin(phase - 0.4 + index * 0.22)),
             "rotor_b_rpm": None,
             
            }
            for index in range(1, 13)
        ],
        "storage": [{"id": "/", "used_gib": 184, "total_gib": 960, "health": "ok"}],
        "network": [{"id": "eth0", "rx_mbps": round(26 + 9 * math.sin(phase), 1),
                     "tx_mbps": round(8 + 3 * math.sin(phase + 1), 1)}],
    }
