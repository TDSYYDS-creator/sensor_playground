"""Local configuration, UTC clock, and explicit fail-closed hardware gate."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def utcnow():
    return datetime.now(timezone.utc)

def local_path(value):
    path = (ROOT / value).resolve()
    if not path.is_relative_to(ROOT):
        raise ValueError("Path must remain inside project")
    return path

def load_settings(path=None):
    cfg = json.loads(local_path(path or "configs/settings.json").read_text(encoding="utf-8"))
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
    cx = cfg.get("cx_ir001", {})
    if type(cx.get("enabled", False)) is not bool:
        raise ValueError("cx_ir001.enabled must be boolean")
    if cx.get("enabled"):
        # This initial integration is explicit manual hardware control with simulated observations.
        if cfg["sensor_mode"] != "simulation" or cfg["ac_mode"] != "simulation":
            raise ValueError("CX manual panel currently requires simulated sensor/legacy AC backends")
        if not isinstance(cx.get("port"), str) or not cx["port"].strip():
            raise ValueError("CX serial port required")
        if type(cx.get("address")) is not int or not 1 <= cx["address"] <= 255:
            raise ValueError("CX address must be 1~255")
        if type(cx.get("baudrate")) is not int or cx["baudrate"] <= 0:
            raise ValueError("Invalid CX baudrate")
        positive(cx.get("timeout", 1), "CX timeout", 0.01, 5)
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
    for name in ("sensor_mode", "ac_mode"):
        if cfg[name] not in ("simulation", "hardware"):
            raise ValueError(f"Invalid {name}")
        if cfg[name] == "hardware":
            hardware_gate(cfg)
    if cfg["sensor_mode"] != cfg["ac_mode"]:
        raise ValueError("Mixed simulated/hardware experiments are disabled")
    for name in ("sampling_interval", "control_interval"):
        positive(cfg[name], name)
    for endpoint in ("sensors", "ac", "api"):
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
