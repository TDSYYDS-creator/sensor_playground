"""生成可复现的模拟物理量，并转换成 Modbus 原始寄存器。"""

import math
import random
import struct

from sensor_platform import config
from sensor_platform.data_parser import reorder_register_bytes


class SignalGenerator:
    def __init__(self, seed, environment=None):
        self.seed = random.SystemRandom().getrandbits(64) if seed is None else seed
        self.environment = environment

    def value(self, point, step):
        """相同种子、测点及仿真步产生同一个值，与轮询次数无关。"""
        if self.environment is not None:
            return self.environment.measurement(point, step, self.seed)
        key = f"{self.seed}/{point.sensor_id}/{point.channel}/{point.measurement}"
        profile = random.Random(key)
        phase = profile.uniform(0, math.tau)
        variation = profile.uniform(-1, 1)
        seconds = step * config.simulation_update_interval

        match point.measurement:
            case "temperature":
                period, amplitude = (420, 0.8) if point.sensor_type == "pt100" else (65, 2.1)
                center = 24.0 if point.location == "空调出风口" else 25.0
                base = center + variation + amplitude * math.sin(math.tau * seconds / period + phase)
                low, high = 20.0, 30.0
            case "humidity":
                base = 50 + 2 * variation + 5 * math.sin(math.tau * seconds / 90 + phase)
                low, high = 40.0, 60.0
            case "velocity":
                base = 2.4 + 0.6 * variation + 1.25 * math.sin(math.tau * seconds / 28 + phase)
                low, high = 0.0, 5.0
            case "power":
                levels = (650, 1400, 2500, 1100)
                level = (int(seconds // 12) + int(phase / math.tau * len(levels))) % len(levels)
                base = levels[level] + 150 * variation
                low, high = 0.0, 3000.0
            case "door":
                return int(7 <= seconds % 45 < 13)
            case _:
                raise ValueError(f"未知的仿真量 {point.measurement}")

        std = config.simulation_noise_std[point.measurement] if point.noise_std is None else point.noise_std
        noise = random.Random(f"{key}/{step}").gauss(0.0, std)
        return min(high, max(low, base + noise))

    def registers(self, point, step):
        # 漂移和异常值可在 value() 与编码之间注入。
        return encode_registers(point, self.value(point, step))


def encode_registers(point, physical_value):
    """反解物理量公式。整数寄存器取最近整数，超出类型范围时报告错误。"""
    format_code, _ = config.register_formats[point.data_type]
    raw_value = (physical_value - point.offset) / point.scale_factor
    label = f"{point.sensor_id}/{point.measurement}"
    if not math.isfinite(raw_value):
        raise ValueError(f"{label} 的仿真值无法编码为有限寄存器值")
    if point.data_type != "Float32":
        raw_value = round(raw_value)
    if point.data_type == "SignMagnitude16":
        if abs(raw_value) > 0x7FFF:
            raise ValueError(f"{label} 超出符号位温度编码范围")
        raw_value = abs(raw_value) | (0x8000 if raw_value < 0 else 0)
    if raw_value in point.invalid_raw_values:
        raise ValueError(f"{label} 的仿真值与设备故障码冲突")
    try:
        packed = struct.pack(f">{format_code}", raw_value)
    except (OverflowError, struct.error) as exc:
        raise ValueError(f"{label} 的原始值 {raw_value} 超出 {point.data_type} 范围") from exc
    wire_bytes = reorder_register_bytes(point, packed)
    return [int.from_bytes(wire_bytes[index:index + 2], "big") for index in range(0, len(wire_bytes), 2)]
