"""CX-IR001 manual commands and strategy actions using one lazy serial owner."""
import threading
import time
from sensor_platform.ac_control.cx_ir001 import Controller, fan_key, mode_key, light_value, serial_port


METHODS = {"power": "set_power", "temp": "set_temperature", "fan": "set_fan",
           "mode": "set_mode", "light": "set_light"}


class WebACControl:
    def __init__(self, cfg, safety, logger, factory=Controller):
        self.cfg, self.safety, self.logger, self.factory = cfg, safety, logger, factory
        self.lock = threading.RLock()
        self.device = None
        self.last = None
        self.last_sent = None
        self.last_power = None
        self.last_switch = None
        self.last_temperature = None  # 最近一次控制器收到的目标温度

    @property
    def automatic_ready(self):
        return self.cfg.get("enabled") is True and bool(self.cfg.get("fan_levels"))

    def status(self):
        with self.lock:
            return {"enabled": self.cfg.get("enabled") is True, "port": self.cfg.get("serial_port") or self.cfg.get("port"),
                    "baudrate": self.cfg.get("baudrate", 9600), "address": self.cfg.get("address", 1),
                    "min_action_interval": self.safety["min_action_interval"],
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
        with self.lock:
            if command == "fan" and self.last_temperature is None:
                raise ValueError("请先设置一次温度，再调整风速，以便自动恢复原温度")
            self._check_interval(value if command == "power" else None)
            result = {"command": command, "value": value, "communication_success": False,
                      "execution_verified": False, "execution_status": "uncertain", "target": "hardware",
                      "tx": "", "rx": "", "steps": []}
            commands = [(command, value)]
            if command == "fan":
                result["restore_temperature"] = self.last_temperature
                commands.append(("temp", self.last_temperature))
            self._run_commands(commands, result)
            self.last = result
            self.logger.event("cx_ir001_manual", **result)
            return result

    def send(self, action):
        """Send a validated policy action, raising if a command is not acknowledged."""
        if not self.automatic_ready:
            raise ValueError("CX-IR001 自动控制需要启用控制器并配置策略风速对应的学习通道")
        with self.lock:
            self._check_interval(action.ac_on)
            commands = []
            if action.ac_on != self.last_power:
                commands.append(("power", action.ac_on))
            if action.ac_on:
                # A learned fan frame may change mode or temperature.
                commands.extend([
                    ("fan", fan_key(self.cfg["fan_levels"].get(action.fan_level, action.fan_level))),
                    ("mode", mode_key(action.ac_mode)),
                    ("temp", int(action.T_set)),
                ])
            result = {"communication_success": False, "execution_status": "uncertain",
                      "target": "hardware", "tx": "", "rx": "", "steps": []}
            self._run_commands(commands, result)
            self.logger.event("cx_ir001_strategy", **result)
            if not result["communication_success"]:
                raise OSError(result["error"])

    def _check_interval(self, requested_power):
        now = time.monotonic()
        if self.last_sent is not None and now - self.last_sent < self.safety["min_action_interval"]:
            raise ValueError("操作太快，请稍后再试")
        if (requested_power is not None and self.last_switch is not None and requested_power != self.last_power
                and now - self.last_switch < self.safety["min_on_off_interval"]):
            raise ValueError("尚未达到最小开关机间隔，请稍后再试")

    def _run_commands(self, commands, result):
        try:
            if commands and self.device is None:
                self.device = self.factory(serial_port(self.cfg), self.cfg.get("baudrate", 9600),
                                           self.cfg.get("address", 2), timeout=self.cfg.get("timeout", 1))
            previous = None
            for command, value in commands:
                if previous == "fan":
                    time.sleep(0.5)
                step = {"command": command, "value": value, "communication_success": False}
                result["steps"].append(step)
                if command == "power" and value != self.last_power:
                    self.last_switch = time.monotonic()
                try:
                    getattr(self.device, METHODS[command])(value)
                    step["communication_success"] = True
                    if command == "power":
                        self.last_power = value
                    elif command == "temp":
                        self.last_temperature = value
                except (OSError, ValueError, RuntimeError) as exc:
                    step["error"] = str(exc)
                    if command == "power":
                        self.last_power = None
                    raise
                finally:
                    step["tx"] = self.device.last_tx.hex(" ").upper()
                    step["rx"] = self.device.last_rx.hex(" ").upper()
                    self.last_sent = time.monotonic()
                previous = command
            result.update(communication_success=True, execution_status="acknowledge")
        except (OSError, ValueError, RuntimeError) as exc:
            result["error"] = str(exc)
        finally:
            if commands and self.device is not None:
                result.update(tx=self.device.last_tx.hex(" ").upper(), rx=self.device.last_rx.hex(" ").upper())
                if not result["communication_success"]:
                    self.close()

    def close(self):
        with self.lock:
            if self.device is not None:
                self.device.close()
                self.device = None
