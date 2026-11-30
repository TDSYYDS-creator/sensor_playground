"""解析原始 Modbus 寄存器并记录测点数据质量。"""

from dataclasses import dataclass
from datetime import datetime
import math
import struct

from sensor_platform import config


@dataclass(frozen=True)
class Reading:
    point: config.Measurement
    value: float | None
    read_at: datetime
    quality: str = "ok"


class SensorFault(ValueError):
    """设备返回了手册定义的探头故障码。"""


def reorder_register_bytes(point, data):
    """转换规范大端表示与配置指定的线序，两个方向使用同一个操作。"""
    words = [data[index:index + 2] for index in range(0, len(data), 2)]
    if point.byte_order == "little":
        words = [word[::-1] for word in words]
    if point.word_order == "little":
        words.reverse()
    return b"".join(words)


def decode_value(point, registers):
    format_code, count = config.register_formats[point.data_type]
    if len(registers) != count:
        raise ValueError(f"需要 {count} 个寄存器，收到 {len(registers)} 个")
    if any(not isinstance(value, int) or not 0 <= value <= 0xFFFF for value in registers):
        raise ValueError("原始寄存器必须是 0 到 65535 的整数")
    data = b"".join(value.to_bytes(2, "big") for value in registers)
    raw_value, = struct.unpack(f">{format_code}", reorder_register_bytes(point, data))
    if raw_value in point.invalid_raw_values:
        raise SensorFault(f"探头未接入或线路故障：0x{raw_value:04X}")
    if point.data_type == "SignMagnitude16":
        raw_value = -(raw_value & 0x7FFF) if raw_value & 0x8000 else raw_value
    physical_value = raw_value * point.scale_factor + point.offset
    if not math.isfinite(physical_value):
        raise ValueError("解析结果为 NaN 或无穷值")
    if point.measurement == "door" and physical_value not in (0, 1):
        raise ValueError("门禁状态必须是 0 或 1")
    return physical_value


def parse_reading(point, registers, read_at):
    return Reading(point, decode_value(point, registers), read_at)
