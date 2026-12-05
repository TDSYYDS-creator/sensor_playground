"""Deterministic lab energy/environment simulation and runtime shaping.

The site registry currently has no protocols for PV, battery, bike, light or
CO2. In simulation mode this module produces a stable, reproducible demo
snapshot. Hardware mode leaves unsupported fields empty instead of inventing
measurements.
"""
import math
from datetime import datetime, timedelta, timezone

LOCAL_TZ = timezone(timedelta(hours=8))
DAY_SECONDS = 24 * 3600


def _clamp(value, low, high):
    return max(low, min(high, value))


def _seconds_since_midnight(now):
    local = now.astimezone(LOCAL_TZ)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return (local - midnight).total_seconds(), local


def _pv_power(seconds):
    hour = (seconds % DAY_SECONDS) / 3600
    if hour < 6 or hour >= 18:
        return 0.0
    daylight = math.sin(math.pi * (hour - 6) / 12)
    return max(0.0, 3200 * daylight * (0.92 + 0.08 * math.sin(seconds / 1800)))


def _bike_power(seconds):
    hour = (seconds % DAY_SECONDS) / 3600
    if hour < 7 or hour >= 22:
        return 0.0
    return max(0.0, 60 + 140 * math.sin(math.pi * (hour - 7) / 15) + 20 * math.sin(seconds / 60))


def _integrate_kwh(power_fn, seconds, step=300):
    total_ws = 0.0
    start = 0.0
    while start < seconds:
        width = min(step, seconds - start)
        total_ws += power_fn(start + width / 2) * width
        start += width
    return total_ws / 3_600_000


def _load_power(seconds, ac_power, other_power):
    return (ac_power or 0) + other_power


def simulated_energy(now, environment=None):
    seconds, local = _seconds_since_midnight(now)
    hour = local.hour + local.minute / 60
    daylight = max(0.0, math.sin(math.pi * (hour - 6) / 12)) if 6 <= hour < 18 else 0.0

    pv_power = _pv_power(seconds)
    bike_power = _bike_power(seconds)
    other_it = 650 + 80 * math.sin(seconds / 2400) + 30 * math.sin(seconds / 300)
    ac_power = None
    if environment is not None:
        ac_power = environment.snapshot().get("ac_power")
    if ac_power is None:
        ac_power = 900.0
    load = _load_power(seconds, ac_power, other_it)
    net_power = pv_power + bike_power - load
    battery_power = _clamp(net_power, -2500, 2500)
    soc = _clamp(
        62 + 18 * math.sin(seconds / DAY_SECONDS * math.tau - math.pi / 2) + battery_power / 120,
        15,
        96,
    )
    co2 = _clamp(680 + 130 * math.sin(seconds / 1800) + 35 * math.sin(seconds / 420), 420, 1400)
    light = round(18 + daylight * 620, 1)

    pv_today = _integrate_kwh(_pv_power, seconds)
    bike_today = _integrate_kwh(_bike_power, seconds)

    return {
        "timestamp": now.isoformat(),
        "quality": "simulated",
        "lab": {
            "temperature_c": None,
            "humidity_pct": None,
            "co2_ppm": round(co2, 1),
            "co2_outdoor_ppm": 420.0,
            "illuminance_lux": light,
        },
        "pv": {
            "power_w": round(pv_power, 1),
            "energy_today_kwh": round(pv_today, 3),
            "status": "online",
        },
        "bike": {
            "power_w": round(bike_power, 1),
            "energy_today_kwh": round(bike_today, 3),
            "status": "online",
        },
        "battery": {
            "soc_pct": round(soc, 1),
            "power_w": round(battery_power, 1),
            "status": "online",
        },
        "loads": {
            "ac_power_w": round(ac_power, 1),
            "other_it_power_w": round(other_it, 1),
        },
        "devices": [
            {"key": "pv", "label": "光伏板", "status": "online"},
            {"key": "battery", "label": "蓄电池", "status": "online"},
            {"key": "bike", "label": "动感单车", "status": "online"},
            {"key": "inverter", "label": "能量转换", "status": "online"},
        ],
    }
