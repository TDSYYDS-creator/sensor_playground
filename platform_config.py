"""Local configuration, UTC clock, and explicit fail-closed hardware gate."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def utcnow():
    return datetime.now(timezone.utc)

def local_path(value):
    path = (ROOT / value).resolve()
    if not path.is_relative_to(ROOT):
        raise ValueError("Path must remain inside project")
    return path

def load_settings(path=None):
    cfg = json.loads(local_path(path or "settings.json").read_text(encoding="utf-8"))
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
