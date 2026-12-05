"""Local configuration, UTC clock, and explicit fail-closed hardware gate."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_WEB_POLL_INTERVAL = 2

def utcnow():
    return datetime.now(timezone.utc)

def local_path(value):
    path = (ROOT / value).resolve()
    if not path.is_relative_to(ROOT):
        raise ValueError("Path must remain inside project")
    return path

def load_settings(path=None):
    cfg = json.loads(local_path(path or "configs/settings.json").read_text(encoding="utf-8"))
    cfg.setdefault("web_poll_interval", DEFAULT_WEB_POLL_INTERVAL)
    validate_settings(cfg)
    return cfg

def positive(value, name, low=0.01, high=86400):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name} must be finite in [{low}, {high}]")
    return float(value)

def hardware_gate(cfg):
    flags = cfg["hardware"]
    if not all(flags.get(k) is True for k in ("enabled", "protocol_confirmed", "operator_authorized", "timers_disabled_confirmed")) or os.environ.get("SENSOR_PLAYGROUND_HARDWARE_AUTH") != "I_HAVE_VERIFIED_THE_HARDWARE":
        raise ValueError("Hardware disabled: protocol, timers, operator and explicit environment authorization required")

def validate_settings(cfg):
    sensors = cfg["sensors"]
    sensor_mode, ac_mode = cfg["sensor_mode"], cfg["ac_mode"]
    cx_mode = ac_mode == "cx_ir001"
    site_monitor = sensor_mode == "hardware" and ac_mode in ("disabled", "cx_ir001")
    if site_monitor and sensors.get("profile") != "site":
        raise ValueError("Hardware monitoring requires the site registry")
    if sensors.get("profile", "legacy") not in ("legacy", "site"):
        raise ValueError("Unknown sensor profile")
    if sensors.get("profile") == "site":
        from sensor_platform.device_registry import DeviceRegistry
        registry = DeviceRegistry()
        registry.measurements(cfg["sensor_mode"])
        if cfg.get("fan_speed", {}).get("enabled"):
            raise ValueError("site profile uses registry wind sensors; disable legacy fan_speed worker")
        if not isinstance(sensors.get("serial_port"), str) or not sensors["serial_port"].strip():
            raise ValueError("sensors.serial_port required")
        if sensors.get("baudrate") not in (4800,9600,19200,38400,57600,115200) or sensors.get("bytesize") != 8 or sensors.get("parity") != "N" or sensors.get("stopbits") != 1:
            raise ValueError("Site sensor bus needs a common baudrate and 8N1")
        positive(sensors.get("timeout"), "sensor timeout", 0.201, 5)
        positive(sensors.get("bus_gap_seconds"), "sensor bus gap", 0.201, 5)
        if type(sensors.get("retries")) is not int or not 0 <= sensors["retries"] <= 3:
            raise ValueError("sensor retries must be 0~3")
        if cfg["ac_mode"] == "hardware" and sensors["serial_port"].casefold() == cfg["ac"]["serial_port"].casefold():
            raise ValueError("Sensor collector and legacy AC driver must use distinct serial ports")
        if cfg["sensor_mode"] == "hardware":
            power = cfg.get("power_meters", {})
            port = power.get("serial_port")
            if (not isinstance(port, str) or not port.strip()
                    or port.casefold() == sensors["serial_port"].casefold()
                    or (cfg["ac_mode"] == "hardware" and port.casefold() == cfg["ac"]["serial_port"].casefold())):
                raise ValueError("Power meters need a distinct serial port")
            if (power.get("baudrate"), power.get("bytesize"), power.get("parity"), power.get("stopbits")) != (9600, 8, "E", 1):
                raise ValueError("Site power meter bus needs 9600 8E1")
            positive(power.get("timeout"), "power meter timeout", 0.201, 5)
            positive(power.get("bus_gap_seconds"), "power meter bus gap", 0.201, 5)
            if type(power.get("retries")) is not int or not 0 <= power["retries"] <= 3:
                raise ValueError("power meter retries must be 0~3")
    cx = cfg.get("cx_ir001", {})
    if type(cx.get("enabled", False)) is not bool:
        raise ValueError("cx_ir001.enabled must be boolean")
    if cx.get("enabled"):
        if not site_monitor and (sensor_mode != "simulation" or ac_mode != "simulation"):
            raise ValueError("CX manual control cannot run alongside the legacy hardware AC driver")
        if not isinstance(cx.get("port"), str) or not cx["port"].strip():
            raise ValueError("CX serial port required")
        if type(cx.get("address")) is not int or not 1 <= cx["address"] <= 255:
            raise ValueError("CX address must be 1~255")
        if type(cx.get("baudrate")) is not int or cx["baudrate"] <= 0:
            raise ValueError("Invalid CX baudrate")
        positive(cx.get("timeout", 1), "CX timeout", 0.01, 5)
        if site_monitor:
            port = cx["port"].casefold()
            if port == cfg["power_meters"]["serial_port"].casefold():
                raise ValueError("CX uses 8N1 and cannot share the 8E1 power meter port")
            if port == sensors["serial_port"].casefold():
                if cx["baudrate"] != sensors["baudrate"]:
                    raise ValueError("CX and sensors must use the same baudrate on a shared port")
                device = next((device for device in registry.devices.values() if device["address"] == cx["address"]), None)
                if not device or device["kind"] != "control" or not device["enabled"] or not device["installed"]:
                    raise ValueError("Shared-port CX needs an installed control address in the site registry")
    if cx_mode and any(type(temperature) is not int or not 16 <= temperature <= 30
                       for temperature in cfg["actions"]["temperatures"]):
        raise ValueError("CX strategy temperatures must be integers from 16 to 30")
    # if cx_mode and "fan_levels" in cx:
    #     from sensor_platform.ac_control.cx_ir001 import fan_key
    #     fan_levels = cx["fan_levels"]
    #     if not isinstance(fan_levels, dict) or set(fan_levels) != set(cfg["actions"]["fans"]):
    #         raise ValueError("cx_ir001.fan_levels must map every configured strategy fan level")
    #     for channel in fan_levels.values():
    #         fan_key(channel)
    if cx_mode and "fan_levels" in cx:
        from sensor_platform.ac_control.cx_ir001 import fan_key

        fan_levels = cx["fan_levels"]
        required_aliases = {"Low", "Medium", "High"}
        if (
            not isinstance(fan_levels, dict)
            or not required_aliases.issubset(fan_levels)
            or not set(fan_levels).issubset(required_aliases | {"Auto"})
        ):
            raise ValueError("cx_ir001.fan_levels 必须配置 Low、Medium、High 的对应档位")

        allowed_channels = {
            fan_key(fan_levels.get(fan, fan)) for fan in cfg["actions"]["fans"]
        }
        if any(fan_key(channel) not in allowed_channels for channel in fan_levels.values()):
            raise ValueError("策略风速别名必须对应 actions.fans 中允许的档位")
        
    wind = cfg.get("fan_speed", {})
    if wind.get("enabled"):
        if not cx.get("enabled"): raise ValueError("Shared fan sensor requires CX serial bus")
        if type(wind.get("address")) is not int or not 1 <= wind["address"] <= 247 or wind["address"] == cx["address"]:
            raise ValueError("Fan sensor needs a distinct address 1~247")
        if type(wind.get("register")) is not int or not 0 <= wind["register"] <= 65535:
            raise ValueError("Invalid fan register")
        positive(wind.get("interval"), "fan interval", 1, 3600)
        positive(cx.get("timeout", 1), "fan response timeout", 0.201, 5)
        positive(cx.get("bus_gap_seconds", 0.25), "shared bus gap", 0.201, 5)
        if wind.get("protocol_confirmed") is True:
            positive(wind.get("scale"), "fan scale", 0.000001, 1000)
    if sensor_mode not in ("simulation", "hardware"):
        raise ValueError("Invalid sensor_mode")
    if ac_mode not in ("simulation", "hardware") and not site_monitor:
        raise ValueError("Invalid ac_mode")
    if sensor_mode != ac_mode and not site_monitor:
        raise ValueError("Mixed simulated/hardware experiments are disabled")
    if ac_mode == "hardware":
        hardware_gate(cfg)
    for name in ("sampling_interval", "control_interval"):
        positive(cfg[name], name)
    positive(cfg.get("web_poll_interval", DEFAULT_WEB_POLL_INTERVAL), "web_poll_interval", 0.1)
    for endpoint in ("sensors", "api") if site_monitor else ("sensors", "ac", "api"):
        if cfg[endpoint]["host"] not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError(f"{endpoint} must bind/connect to loopback")
    sim = cfg["simulation"]
    positive(sim["tick"], "tick", 0.01, 5)
    positive(sim["speed"], "speed", 0.01, 1000)
    for k in ("air_capacity", "wall_capacity", "cooling_capacity"):
        positive(sim[k], k, 1, 1e9)
    for k in ("min_action_interval", "min_on_off_interval", "stale_seconds", "policy_timeout"):
        positive(cfg["safety"][k], k, 0, 86400)
    return deepcopy(cfg)
