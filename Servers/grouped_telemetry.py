"""Convert the Linux sender's grouped telemetry to dashboard snapshots."""

from datetime import datetime, timezone
import math
import re


GROUPS = {"cpu", "temperature", "rapl", "memory", "gpu", "dcmi", "fans", "disk", "storage", "network"}
FAN_FIELD = re.compile(r"FAN(\d+)_(F_Speed|R_Speed|Status)")
# The BMC sends fan readings once per minute, in several messages.
FAN_MAX_AGE = 75


def _number(value, divisor=1):
    if isinstance(value, dict):
        value = value.get("data")
    if type(value) in (int, float) and math.isfinite(value):
        return value / divisor
    return None


def _mapping(value):
    return value if isinstance(value, dict) else {}


class GroupedTelemetry:
    def __init__(self):
        self.observations = {}
        self.hostname = None

    def update(self, message):
        group = message.get("group")
        if not isinstance(group, str) or group not in GROUPS:
            return False
        data = message.get("data")
        if not isinstance(data, dict):
            return False
        timestamp = datetime.fromisoformat(message.get("representative_utc_estimate", ""))
        if timestamp.utcoffset() is None:
            raise ValueError("Group timestamp must include a time zone")
        timestamp = timestamp.astimezone(timezone.utc)
        hostname = message.get("hostname")
        if isinstance(hostname, str) and hostname:
            if self.hostname and self.hostname != hostname:
                self.observations.clear()
            self.hostname = hostname
        values = {group: data}
        if group == "fans":
            values = {key: value for key, value in data.items() if FAN_FIELD.fullmatch(key)}
        updated = False
        for key, value in values.items():
            previous = self.observations.get(key)
            if previous is None or timestamp >= previous[0]:
                self.observations[key] = (timestamp, value)
                updated = True
        return updated

    def snapshot(self, max_age):
        latest = max(timestamp for timestamp, _ in self.observations.values())
        current = {key: value for key, (timestamp, value) in self.observations.items()
                   if (latest - timestamp).total_seconds() <= (
                       max(max_age, FAN_MAX_AGE) if FAN_FIELD.fullmatch(key) else max_age
                   )}
        sample = {"timestamp": latest.isoformat()}
        if self.hostname:
            sample["hostname"] = self.hostname

        cpu = _mapping(current.get("cpu"))
        usage = _mapping(cpu.get("packages"))
        temperatures = _mapping(_mapping(current.get("temperature")).get("packages"))
        powers = _mapping(_mapping(current.get("rapl")).get("packages"))
        package_powers = {}
        for entry in powers.values():
            entry = _mapping(entry)
            name = _mapping(_mapping(entry.get("read")).get("data")).get("name")
            if isinstance(name, str) and name.startswith("package-"):
                package_powers[name.removeprefix("package-")] = _number(entry.get("power_w"))
        if cpu or temperatures or package_powers:
            sample["cpu"] = {"usage_percent": _number(cpu.get("system_percent")), "packages": [
                {"socket_index": int(index), "usage_percent": _number(usage.get(index)),
                 "temperature_c": _number(temperatures.get(index)), "package_power_w": package_powers.get(index)}
                for index in sorted(usage.keys() | temperatures.keys() | package_powers.keys())
                if index.isascii() and index.isdecimal()
            ]}

        memory = _mapping(current.get("memory"))
        if memory:
            sample["memory"] = {"used_gib": _number(memory.get("used_bytes"), 2**30),
                                "total_gib": _number(memory.get("total_bytes"), 2**30),
                                "usage_percent": _number(memory.get("percent"))}
        gpu = _mapping(current.get("gpu")).get("devices")
        if isinstance(gpu, list):
            sample["gpus"] = []
            for card in gpu:
                card = _mapping(card)
                if type(card.get("index")) is not int:
                    continue
                model = _mapping(card.get("model")).get("data")
                memory = _mapping(_mapping(card.get("memory")).get("data"))
                sample["gpus"].append({
                    "gpu_index": card["index"], "gpu_name": model if isinstance(model, str) else None,
                    "gpu_temperature_c": _number(card.get("temperature_c")),
                    "gpu_power_w": _number(card.get("power_w")),
                    "gpu_utilization_percent": _number(card.get("utilization_percent")),
                    "vram_used_mib": _number(memory.get("used_bytes"), 2**20),
                    "vram_total_mib": _number(memory.get("total_bytes"), 2**20),
                })
        if "dcmi" in current:
            sample["system_power_w"] = _number(current["dcmi"].get("system_power_w"))

        fans = {}
        for key, value in current.items():
            match = FAN_FIELD.fullmatch(key)
            if match:
                index, field = match.groups()
                fan_index = int(index) + 1
                fan = fans.setdefault(fan_index, {"fan_index": fan_index, "id": f"FAN {fan_index:02d}"})
                if field == "Status":
                    status = _mapping(value).get("health")
                    if isinstance(status, str):
                        fan["status"] = {"ok": "ok", "normal": "ok", "warning": "warning",
                                         "fault": "fault", "critical": "fault"}.get(status.lower())
                else:
                    fan["rotor_a_rpm" if field == "F_Speed" else "rotor_b_rpm"] = _number(_mapping(value).get("rpm"))
        if fans:
            sample["fans"] = list(fans.values())

        filesystems = _mapping(current.get("disk")) or _mapping(_mapping(current.get("storage")).get("filesystems"))
        if filesystems:
            sample["storage"] = [
                {"id": name, "used_gib": _number(value.get("used"), 2**30),
                 "total_gib": _number(value.get("total"), 2**30)}
                for name, row in filesystems.items()
                if (value := _mapping(_mapping(row).get("data")) or _mapping(row))
            ]
        network = _mapping(_mapping(current.get("network")).get("interfaces"))
        if network:
            sample["network"] = [{"id": name, "rx_mbps": _number(value.get("rx_mbps")),
                                  "tx_mbps": _number(value.get("tx_mbps"))}
                                 for name, value in network.items() if isinstance(value, dict)]
        return sample
