"""User-designed learned IR code table; not manufacturer temperature registers."""
from dataclasses import asdict, dataclass
import json
import math
from sensor_platform.platform_config import local_path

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

class ActionMapping:
    def __init__(self, cfg):
        self.profile = json.loads(local_path(cfg["ac"]["firmware"]).read_text(encoding="utf-8"))
        self.temperatures = cfg["actions"]["temperatures"]
        self.fans = cfg["actions"]["fans"]
        if not self.temperatures or not self.fans or len(set(self.temperatures)) != len(self.temperatures) or len(set(self.fans)) != len(self.fans):
            raise ValueError("Empty or duplicate action dimensions")
        if any(type(t) not in (int,float) or not math.isfinite(t) or not cfg["actions"]["theoretical_min"] <= t <= cfg["actions"]["theoretical_max"] for t in self.temperatures):
            raise ValueError("Temperature outside theoretical range")
        if any(f not in ("Low", "Medium", "High", "Auto") for f in self.fans):
            raise ValueError("Unknown fan level")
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
        action = Action.parse(action)
        if (action.T_set, action.fan_level) not in self.table:
            raise ValueError("Action outside configured discrete space")
        return self.table[(action.T_set, action.fan_level)] if action.ac_on else (None, self.profile["off"])

    def nearest(self, temperature, fan="Medium", on=True):
        return Action(min(self.temperatures, key=lambda t: abs(t-temperature)), fan if fan in self.fans else self.fans[-1], on)

    def reverse(self, address):
        for (t, f), (_, reg) in self.table.items():
            if reg == address:
                return Action(t, f)
        return None
