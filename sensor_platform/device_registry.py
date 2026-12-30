"""现场地址、协议、接线与三维位置的唯一数据源；不猜测缺失协议或通道。"""
import json
import math
from pathlib import Path

from sensor_platform.config import Measurement, active_measurements, register_formats

REGISTRY_PATH = Path(__file__).resolve().parents[1] / "configs" / "devices.json"
# 寄存器地址  测量名，寄存器地址，数据类型，单位
PROTOCOLS = {
    "rs_ws_v3": [("humidity", 0, "UInt16", "%RH"), ("temperature", 1, "Int16", "°C")],  # 温湿度(建大仁科)
    "rs_fs_v3_6": [("velocity", 0, "UInt16", "m/s")],  # 风速(建大仁科)
    "zs_pt100": [("temperature", None, "SignMagnitude16", "°C")],  # 所有PT100
    "tastek_co2_v1_6": [("co2", 0x0005, "UInt16", "ppm")],   # CO2浓度
    "door_open_close": [("door", 0x0000, "UInt16", "0关/1开")],    # 门磁开关
    "xda_4": [("illuminance", 0x0002, "UInt32", "lx", 1.0)],   # 200000 lx 量程，FC03，高字在前
    "site_power_meter": [                   # 功率计
        ("voltage", 0x00, "Float32", "V"),
        ("current", 0x02, "Float32", "A"),
        ("power", 0x04, "Float32", "W"),
        ("power_factor", 0x06, "Float32", ""),
        ("frequency", 0x0E, "Float32", "Hz"),
    ],
    "mppt": [                               # MPPT 充放电控制器，FC04，连续寄存器 0x0000-0x0013
        ("battery_voltage", 0x0000, "UInt16", "V", 0.1),
        ("pv_voltage", 0x0001, "UInt16", "V", 0.1),
        ("charge_current", 0x0002, "UInt16", "A", 0.1),
        ("discharge_current", 0x0003, "UInt16", "A", 0.1),
        ("pv_energy_total", 0x0004, "UInt16", "kWh", 0.1),
        ("discharge_energy_total", 0x0005, "UInt16", "kWh", 0.1),
        ("machine_temperature", 0x0006, "UInt16", "°C", 1.0),
        ("fault_code", 0x0007, "UInt16", "", 1.0),
        ("battery_temperature", 0x0008, "UInt16", "°C", 1.0),
        ("battery_soc", 0x0009, "UInt16", "%", 1.0),
        ("battery_strings", 0x000A, "UInt16", "", 1.0),
        ("charge_stage", 0x000B, "UInt16", "", 1.0),
        ("discharge_stage", 0x000C, "UInt16", "", 1.0),
        ("device_type", 0x000D, "UInt16", "", 1.0),
        ("software_version", 0x000E, "UInt16", "", 1.0),
        ("max_discharge_current", 0x000F, "UInt16", "A", 1.0),
        ("fan_voltage", 0x0010, "UInt16", "V", 0.1),       # 对应动感单车电压
        ("fan_charge_current", 0x0011, "UInt16", "A", 0.1), # 对应动感单车电流
        ("fan_charge_status", 0x0012, "UInt16", "", 1.0),
        ("load_duty", 0x0013, "UInt16", "%", 1.0),
    ],
    "coulomb_meter": [                      # 库仑计，FC04
        ("battery_soc", 0x0000, "UInt16", "%", 1.0),
        ("battery_voltage", 0x0001, "UInt16", "V", 0.01),
        ("battery_alarm", 0x0002, "UInt16", "", 1.0),
    ],
}


class DeviceRegistry:
    def __init__(self, data=None):
        self.data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8")) if data is None else data
        self.devices = {d["id"]: d for d in self.data["devices"]}
        if len(self.devices) != len(self.data["devices"]):
            raise ValueError("设备 ID 重复")
        addresses = set()
        for d in self.devices.values():
            address = d["address"]
            if type(address) is not int or not 1 <= address <= 247 or address in addresses:
                raise ValueError(f"{d['id']} 的从站地址无效或重复")
            addresses.add(address)
            if type(d["installed"]) is not bool or type(d["enabled"]) is not bool:
                raise ValueError("installed/enabled 必须为布尔值")
            if d.get("protocol") not in (None, *PROTOCOLS):
                raise ValueError(f"未知协议 {d['protocol']}")
        ids, channels = set(self.devices), set()
        for p in self.data["probes"]:
            if p["id"] in ids:
                raise ValueError("探头 ID 重复")
            ids.add(p["id"])
            module = self.devices.get(p["module_id"])
            if not module or module.get("protocol") != "zs_pt100":
                raise ValueError(f"{p['id']} 必须关联 PT100 模块")
            channel = p.get("channel")
            if channel is not None:
                if type(channel) is not int or not 1 <= channel <= module["channels"]:
                    raise ValueError(f"{p['id']} 通道超出模块范围")
                key = module["id"], channel
                if key in channels:
                    raise ValueError("多个探头占用同一个 PT100 通道")
                channels.add(key)
        for entry in [*self.devices.values(), *self.data["probes"]]:
            twin = entry.get("twin")
            if twin:
                pos = twin.get("position")
                if not twin.get("objectName") or not isinstance(pos, list) or len(pos) != 3 or any(type(v) not in (int, float) or not math.isfinite(v) for v in pos):
                    raise ValueError(f"{entry['id']} 三维位置无效")
                if type(twin.get("confirmed")) is not bool:
                    raise ValueError("三维位置必须标记 confirmed")

    def entries(self):
        for d in self.devices.values():
            if d.get("channels") or d.get("kind") == "control":
                continue
            yield d, d
        for p in self.data["probes"]:
            yield p, self.devices[p["module_id"]]

    def describe(self):
        rows = []
        for entry, device in self.entries():
            protocol = device.get("protocol")
            definitions = PROTOCOLS.get(protocol, [(entry.get("measurement", "unknown"), None, None, entry.get("unit", ""))])
            power_meter = protocol == "site_power_meter"
            for definition in definitions:
                measurement, register, data_type, unit, *extra = definition
                channel = entry.get("channel") if protocol == "zs_pt100" else 1
                if protocol == "zs_pt100" and channel is not None:
                    register = channel - 1
                reason = ("protocol_pending" if not protocol else "channel_pending" if channel is None else "disabled" if not device["enabled"] else "ready")
                default_scale = -1.0 if protocol == "door_open_close" else 1.0 if power_meter or protocol == "tastek_co2_v1_6" else 0.1
                rows.append({"id": f"{entry['id']}:{measurement}", "sensor_id": entry["id"],
                             "sensor_name": entry["name"], "location": entry["name"],
                             "measurement": measurement, "unit": unit, "slave_id": device["address"],
                             "channel": channel, "column": entry["id"] if channel in (None, 1) else f"{entry['id']}_CH{channel}",
                             "register_address": register,
                             "function_code": 4 if power_meter or protocol in ("zs_pt100", "door_open_close", "mppt", "coulomb_meter") else 3 if protocol else None,
                             "register_count": register_formats[data_type][1] if data_type else 1,
                             "scale_factor": extra[0] if extra else default_scale,
                             "offset": 1.0 if protocol == "door_open_close" else 0.0,
                             "bus": device.get("bus", "sensors"),
                             "data_type": data_type, "protocol": protocol, "binding_status": reason,
                             "installed": entry.get("installed", device["installed"]),
                             "role": entry.get("role", ""), "twin": entry.get("twin"),
                             "source_row": entry["source_row"]})
        return rows

    def measurements(self, mode):
        points = []
        for row in self.describe():
            if row["binding_status"] != "ready" or (mode == "hardware" and not row["installed"]):
                continue
            if mode == "simulation" and (row["bus"] == "power_meters" or row["protocol"] in ("tastek_co2_v1_6", "mppt", "coulomb_meter", "xda_4")):
                continue
            points.append(Measurement(
                sensor_id=row["sensor_id"], sensor_name=row["sensor_name"],
                sensor_type="pt100" if row["protocol"] == "zs_pt100" else row["protocol"],
                location=row["location"], slave_id=row["slave_id"], channel=row["channel"],
                measurement=row["measurement"], register_address=row["register_address"], unit=row["unit"],
                function_code=row["function_code"], register_count=row["register_count"],
                offset=row["offset"],
                data_type=row["data_type"], scale_factor=row["scale_factor"], bus=row["bus"],
                role=row["role"], invalid_raw_values=(0xFFFF,) if row["protocol"] == "zs_pt100" else (),
            ))
        return active_measurements(points)

    def status(self, readings, mode, stale_seconds, now):
        latest = {(r.point.sensor_id, r.point.measurement): r for r in readings}
        rows = self.describe()
        for row in rows:
            r = latest.get((row["sensor_id"], row["measurement"]))
            quality = row["binding_status"]
            if quality == "ready":
                quality = "not_installed" if mode == "hardware" and not row["installed"] else "waiting"
                if r:
                    quality = r.quality if (now - r.read_at).total_seconds() <= stale_seconds else "stale"
            row.update(value=r.value if r and quality == "ok" else None, quality=quality,
                       read_at=r.read_at.isoformat() if r else None,
                       source="simulated" if mode == "simulation" else "hardware")
        return rows
