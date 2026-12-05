"""User-designed learned IR code table; not manufacturer temperature registers."""
from dataclasses import asdict, dataclass
import json
import math
from sensor_platform.platform_config import local_path
from dataclasses import asdict, dataclass, replace
from sensor_platform.ac_control.cx_ir001 import FAN_CHANNELS, fan_key


@dataclass(frozen=True)
class Action:
    T_set: float = 24
    fan_level: str = "Medium"
    ac_on: bool = True
    ac_mode: str = "cool"

    @classmethod
    def parse(cls, value):
        if isinstance(value, cls):
            value = asdict(value)
        if not isinstance(value, dict) or set(value) != {"T_set", "fan_level", "ac_on", "ac_mode"}:
            raise ValueError("Action requires T_set, fan_level, ac_on, ac_mode")
        t = value["T_set"]
        if isinstance(t, bool) or not isinstance(t, (int, float)) or not math.isfinite(t) or type(value["ac_on"]) is not bool:
            raise ValueError("Invalid action types or nonfinite temperature")
        if not isinstance(value["fan_level"], str) or value["ac_mode"] != "cool":
            raise ValueError("Only deployed cooling actions are supported")
        return cls(**value)

class ActionSpace:
    def __init__(self, cfg):
        actions = cfg["actions"]
        self.temperatures = actions["temperatures"]
        self.fans = actions["fans"]
        self.cx_mode = cfg["ac_mode"] == "cx_ir001"
        self.fan_aliases = {}

        if not self.temperatures or not self.fans:
            raise ValueError("温度和风速范围不能为空")
        if (len(set(self.temperatures)) != len(self.temperatures)
                or len(set(self.fans)) != len(self.fans)):
            raise ValueError("温度或风速档位重复")

        if any(
            type(t) not in (int, float)
            or not math.isfinite(t)
            or not actions["theoretical_min"] <= t <= actions["theoretical_max"]
            for t in self.temperatures
        ):
            raise ValueError("温度超出配置范围")

        legacy_fans = {"Low", "Medium", "High", "Auto"}
        supported_fans = legacy_fans
        if self.cx_mode:
            supported_fans = legacy_fans | set(FAN_CHANNELS)
            self.fan_aliases = {
                name: fan_key(channel)
                for name, channel in cfg.get("cx_ir001", {}).get("fan_levels", {}).items()
            }

        if any(fan not in supported_fans for fan in self.fans):
            raise ValueError("不支持的风速档位")

    def normalize_fan(self, fan):
        if fan in self.fans:
            return fan
        return self.fan_aliases.get(fan, fan)

    def validate(self, action):
        action = Action.parse(action)
        fan = self.normalize_fan(action.fan_level)
        if action.T_set not in self.temperatures or fan not in self.fans:
            raise ValueError("策略输出的温度或风速超出允许范围")
        return replace(action, fan_level=fan)

    def nearest(self, temperature, fan="Medium", on=True):
        fan = self.normalize_fan(fan)
        if fan not in self.fans:
            if self.cx_mode:
                raise ValueError(f"未配置策略风速档位：{fan}")
            fan = self.fans[-1]

        nearest_temp = min(self.temperatures, key=lambda t: abs(t - temperature))
        return Action(nearest_temp, fan, on)


class ActionMapping(ActionSpace):
    def __init__(self, cfg):
        super().__init__(cfg)
        self.profile = json.loads(local_path(cfg["ac"]["firmware"]).read_text(encoding="utf-8"))
        registers = self.profile["custom_registers"]
        if len(self.temperatures) * len(self.fans) > len(registers):
            raise ValueError("IR code capacity insufficient for action space")
        all_addresses = registers + self.profile["timer_registers"] + [self.profile[k] for k in ("control_mode","power_restore","rotation_enable","cool_on","heat_on","off")]
        if len(set(all_addresses)) != len(all_addresses) or any(type(a) is not int or not 0 <= a <= 65535 for a in all_addresses):
            raise ValueError("Invalid or colliding firmware registers")
        self.table = {}
        for i, t in enumerate(self.temperatures):
            for j, fan in enumerate(self.fans):
                index = i * len(self.fans) + j
                self.table[(t, fan)] = (index + 1, registers[index])

    def resolve(self, action):
        action = self.validate(action)
        return self.table[(action.T_set, action.fan_level)] if action.ac_on else (None, self.profile["off"])

    def reverse(self, address):
        for (t, f), (_, reg) in self.table.items():
            if reg == address:
                return Action(t, f)
        return None
