"""Independent safety layer, checked for every source including manual control."""
import time
from sensor_platform.action_mapping import Action

class SafetyManager:
    def __init__(self, cfg, mapping):
        self.cfg, self.mapping = cfg, mapping
        self.last_sent = None
        self.last_switch = None
        self.last_action = None
        self.fallback = Action.parse(cfg["fallback"])
        self.validate(self.fallback)

    def validate(self, action):
        action = Action.parse(action)
        self.mapping.resolve(action)
        if not self.cfg["min_temperature"] <= action.T_set <= self.cfg["max_temperature"]:
            raise ValueError("Temperature outside safety limits")
        return action

    def protective_action(self, observation):
        if not observation.get("healthy"):
            return self.fallback, "sensor_fault_or_stale"
        if observation["air_temperature"] >= self.cfg["high_temperature"]:
            return self.fallback, "high_temperature"
        return None, None

    def check(self, action, now=None):
        action = self.validate(action)
        now = time.monotonic() if now is None else now
        if self.last_sent is not None and now-self.last_sent < self.cfg["min_action_interval"]:
            raise ValueError("Minimum action interval")
        if self.last_action and action.ac_on != self.last_action.ac_on and self.last_switch is not None and now-self.last_switch < self.cfg["min_on_off_interval"]:
            raise ValueError("Minimum compressor on/off interval")
        return action

    def committed(self, action):
        now = time.monotonic()
        if self.last_action is None or action.ac_on != self.last_action.ac_on:
            self.last_switch = now
        self.last_sent, self.last_action = now, action
