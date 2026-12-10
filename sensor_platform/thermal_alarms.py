"""Evaluate server thermal warnings from registry points and server telemetry.

Thresholds are initial operating values, not device specifications.  They live
in ``configs/settings.monitor.json`` under ``alarms.server`` and can be tightened after
a field baseline is available.
"""
from __future__ import annotations

import math

DEFAULT_SERVER_ALARMS = {
    "inlet": {"warning": 27.0, "critical": 32.0},
    "outlet": {
        "warning": 40.0,
        "critical": 45.0,
        "delta_warning": 15.0,
        "delta_critical": 20.0,
    },
    "cpu": {"warning": 85.0, "critical": 95.0},
    "gpu": {"warning": 80.0, "critical": 85.0},
}

LEVEL_RANK = {"normal": 0, "fault": 1, "warning": 2, "critical": 3}


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _level(value, warning, critical):
    if value >= critical:
        return "critical"
    if value >= warning:
        return "warning"
    return "normal"


def _worst(*levels):
    return max(levels, key=lambda level: LEVEL_RANK.get(level, 0))


def _fmt(value):
    return f"{float(value):g}"


def _threshold_text(low, high, unit="°C"):
    return f"阈值 {_fmt(low)}/{_fmt(high)}{unit}"


def _settings(cfg):
    alarms = (cfg or {}).get("alarms")
    server = alarms.get("server") if isinstance(alarms, dict) else None
    if not isinstance(server, dict):
        server = {}

    merged = {}
    for key, defaults in DEFAULT_SERVER_ALARMS.items():
        setting = dict(defaults)
        override = server.get(key)
        if isinstance(override, dict):
            for name, value in override.items():
                number = _number(value)
                if number is not None:
                    setting[name] = number
        merged[key] = setting
    return merged


def _points(points, role):
    return [point for point in points if point.get("role") == role]


def _valid(points):
    rows = []
    for point in points:
        value = _number(point.get("value"))
        if point.get("quality") == "ok" and value is not None:
            rows.append((point, value))
    return rows


def _history(point):
    sensor_id = point.get("sensor_id")
    return {
        "sensorId": sensor_id,
        "measurement": point.get("measurement") or "temperature",
        "column": point.get("column") or sensor_id,
        "unit": "°C",
    }


def _detail(values, prefix):
    parts = []
    for point, value in values:
        name = str(point.get("sensor_name") or point.get("sensor_id") or "")
        if name.startswith(prefix):
            name = name[len(prefix):]
        parts.append(f"{name} {value:.1f}°C")
    return " / ".join(parts)


def _fault(key, label, rows, message):
    return {
        "key": key,
        "label": label,
        "level": "fault",
        "value": None,
        "unit": "°C",
        "threshold": "无有效数据",
        "detail": message,
        "sensor_ids": [point.get("sensor_id") for point in rows if point.get("sensor_id")],
        "alert_sensor_ids": [],
        "history": None,
    }


def _inlet(points, cfg):
    rows = _points(points, "server_inlet_temperature")
    if not rows:
        return None
    values = _valid(rows)
    if not values:
        return _fault("inlet", "进风", rows, "进风测点无有效读数")

    point, value = max(values, key=lambda item: item[1])
    warning, critical = cfg["inlet"]["warning"], cfg["inlet"]["critical"]
    level = _level(value, warning, critical)
    return {
        "key": "inlet",
        "label": "进风",
        "level": level,
        "value": round(value, 1),
        "unit": "°C",
        "threshold": _threshold_text(warning, critical),
        "detail": _detail(values, "服务器进风"),
        "sensor_ids": [row.get("sensor_id") for row in rows if row.get("sensor_id")],
        "alert_sensor_ids": [
            row.get("sensor_id")
            for row, reading in values
            if row.get("sensor_id") and _level(reading, warning, critical) != "normal"
        ],
        "history": _history(point),
    }


def _outlet(points, cfg):
    rows = _points(points, "server_outlet_temperature")
    if not rows:
        return None
    values = _valid(rows)
    if not values:
        return _fault("outlet", "出风", rows, "出风测点无有效读数")

    inlet_values = _valid(_points(points, "server_inlet_temperature"))
    point, absolute = max(values, key=lambda item: item[1])
    setting = cfg["outlet"]
    level = _level(absolute, setting["warning"], setting["critical"])

    if inlet_values:
        inlet_mean = sum(value for _, value in inlet_values) / len(inlet_values)
        outlet_mean = sum(value for _, value in values) / len(values)
        delta = outlet_mean - inlet_mean
        level = _worst(level, _level(delta, setting["delta_warning"], setting["delta_critical"]))
        detail = f"ΔT {delta:.1f}K（进风 {inlet_mean:.1f}°C）"
        threshold = (
            f"阈值 {_fmt(setting['warning'])}/{_fmt(setting['critical'])}°C，"
            f"ΔT {_fmt(setting['delta_warning'])}/{_fmt(setting['delta_critical'])}K"
        )
    else:
        detail = "缺少进风测点，无法计算 ΔT"
        threshold = _threshold_text(setting["warning"], setting["critical"])

    if level == "normal":
        alert_ids = []
    elif _level(absolute, setting["warning"], setting["critical"]) != "normal":
        alert_ids = [
            row.get("sensor_id")
            for row, reading in values
            if row.get("sensor_id")
            and _level(reading, setting["warning"], setting["critical"]) != "normal"
        ]
    else:
        alert_ids = [row.get("sensor_id") for row in rows if row.get("sensor_id")]

    return {
        "key": "outlet",
        "label": "出风",
        "level": level,
        "value": round(absolute, 1),
        "unit": "°C",
        "threshold": threshold,
        "detail": detail,
        "sensor_ids": [row.get("sensor_id") for row in rows if row.get("sensor_id")],
        "alert_sensor_ids": alert_ids,
        "history": _history(point),
    }


def _sample(telemetry):
    if not isinstance(telemetry, dict):
        return {}, "missing"
    return telemetry.get("sample") or {}, telemetry.get("quality") or "missing"


def _component_source(quality):
    if quality in ("ok", "simulated"):
        return None
    labels = {
        "stale": "服务器遥测已过期",
        "missing": "未收到服务器遥测",
        "invalid": "服务器遥测无效",
    }
    return labels.get(quality, f"服务器遥测不可用（{quality}）")


def _cpu(telemetry, cfg):
    sample, quality = _sample(telemetry)
    reason = _component_source(quality)
    if reason:
        return _fault("cpu", "CPU 最高", [], reason)

    values = []
    for package in (sample.get("cpu", {}).get("packages") or []):
        value = _number(package.get("temperature_c"))
        if value is not None:
            values.append((package.get("socket_index"), value))
    if not values:
        return _fault("cpu", "CPU 最高", [], "服务器遥测未包含 CPU 温度")

    index, value = max(values, key=lambda item: item[1])
    setting = cfg["cpu"]
    return {
        "key": "cpu",
        "label": "CPU 最高",
        "level": _level(value, setting["warning"], setting["critical"]),
        "value": round(value, 1),
        "unit": "°C",
        "threshold": _threshold_text(setting["warning"], setting["critical"]),
        "detail": f"CPU {index} 最高" + (f" · 共 {len(values)} 颗" if len(values) > 1 else ""),
        "sensor_ids": [],
        "alert_sensor_ids": [],
        "history": {"kind": "server", "metric": f"CPU {index} 封装温度 (°C)"},
    }


def _gpu(telemetry, cfg):
    sample, quality = _sample(telemetry)
    reason = _component_source(quality)
    if reason:
        return _fault("gpu", "GPU 最高", [], reason)

    values = []
    for gpu in (sample.get("gpus") or []):
        value = _number(gpu.get("gpu_temperature_c"))
        if value is not None:
            values.append((gpu.get("gpu_index"), value))
    if not values:
        return _fault("gpu", "GPU 最高", [], "服务器遥测未包含 GPU 温度")

    index, value = max(values, key=lambda item: item[1])
    setting = cfg["gpu"]
    over = sum(1 for _, reading in values if reading >= setting["warning"])
    detail = f"GPU {index} 最高"
    if len(values) > 1:
        detail += f" · {over}/{len(values)} 超预警"
    return {
        "key": "gpu",
        "label": "GPU 最高",
        "level": _level(value, setting["warning"], setting["critical"]),
        "value": round(value, 1),
        "unit": "°C",
        "threshold": _threshold_text(setting["warning"], setting["critical"]),
        "detail": detail,
        "sensor_ids": [],
        "alert_sensor_ids": [],
        "history": {"kind": "server", "metric": f"GPU {index} 核心温度 (°C)"},
    }


def evaluate_server_alarms(points, telemetry, cfg):
    """Return one aggregate server status plus four card rows.

    ``points`` is the registry status list (``role``/``quality``/``value``).
    ``telemetry`` is the server receiver payload.  Missing data becomes a
    ``fault`` row, never a silent ``normal``.
    """
    points = points or []
    settings = _settings(cfg)
    items = [
        item
        for item in (
            _inlet(points, settings),
            _outlet(points, settings),
            _cpu(telemetry, settings),
            _gpu(telemetry, settings),
        )
        if item
    ]
    counts = {level: 0 for level in ("critical", "warning", "fault", "normal")}
    for item in items:
        counts[item["level"]] = counts.get(item["level"], 0) + 1
    level = (
        "critical" if counts["critical"]
        else "warning" if counts["warning"]
        else "fault" if counts["fault"]
        else "normal"
    )
    return {"level": level, "counts": counts, "items": items, "thresholds": settings}
