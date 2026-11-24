"""Explicit manual CX-IR001 commands; one lazy serial owner, no startup writes."""
import threading
import time
from ac_control.cx_ir001 import Controller, fan_key, mode_key, light_value


class WebACControl:
    def __init__(self, cfg, safety, logger, factory=Controller):
        self.cfg, self.safety, self.logger, self.factory = cfg, safety, logger, factory
        self.lock = threading.RLock()
        self.device = None
        self.last = None
        self.last_sent = None
        self.last_power = None
        self.last_switch = None

    def status(self):
        with self.lock:
            return {"enabled": self.cfg.get("enabled") is True, "port": self.cfg.get("port", "COM7"),
                    "baudrate": self.cfg.get("baudrate", 9600), "address": self.cfg.get("address", 2),
                    "temperatures": list(range(max(16, int(self.safety["min_temperature"])), min(30, int(self.safety["max_temperature"])) + 1)),
                    "last_command": self.last, "automatic_supported": False}

    def execute(self, data):
        if self.cfg.get("enabled") is not True:
            raise ValueError("真实空调手动控制未启用")
        if not isinstance(data, dict) or set(data) != {"command", "value"}:
            raise ValueError("需要 command 和 value")
        command, value = data["command"], data["value"]
        if command == "power":
            if value not in ("on", "off"): raise ValueError("开关应为 on/off")
            value = value == "on"
        elif command == "temp":
            low, high = max(16, self.safety["min_temperature"]), min(30, self.safety["max_temperature"])
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"温度必须为 {low}~{high} 的整数")
        elif command == "fan": value = fan_key(value)
        elif command == "mode": value = mode_key(value)
        elif command == "light": value = light_value(value)
        else: raise ValueError("不支持的空调命令")
        methods = {"power": "set_power", "temp": "set_temperature", "fan": "set_fan",
                   "mode": "set_mode", "light": "set_light"}
        with self.lock:
            now = time.monotonic()
            if self.last_sent is not None and now-self.last_sent < self.safety["min_action_interval"]:
                raise ValueError("操作太快，请稍后再试")
            if command == "power" and self.last_switch is not None and value != self.last_power and now-self.last_switch < self.safety["min_on_off_interval"]:
                raise ValueError("尚未达到最小开关机间隔，请稍后再试")
            result = {"command": command, "value": value, "communication_success": False,
                      "execution_verified": False, "execution_status": "uncertain", "target": "hardware",
                      "tx": "", "rx": ""}
            try:
                if self.device is None:
                    self.device = self.factory(self.cfg.get("port", "COM7"), self.cfg.get("baudrate", 9600),
                                               self.cfg.get("address", 2), timeout=self.cfg.get("timeout", 1))
                self.last_sent = now
                if command == "power":
                    if value != self.last_power: self.last_switch = now
                    self.last_power = value
                getattr(self.device, methods[command])(value)
                result.update(communication_success=True, execution_status="acknowledged")
            except (OSError, ValueError, RuntimeError) as exc:
                result["error"] = str(exc)
            finally:
                if self.device is not None:
                    result.update(tx=self.device.last_tx.hex(" ").upper(), rx=self.device.last_rx.hex(" ").upper())
                    if not result["communication_success"]:
                        self.device.close()
                        self.device = None
            self.last = result
            self.logger.event("cx_ir001_manual", **result)
            return result

    def close(self):
        with self.lock:
            if self.device is not None:
                self.device.close()
                self.device = None
