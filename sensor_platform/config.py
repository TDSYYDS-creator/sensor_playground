"""采集、仿真和测点的统一配置。"""

from dataclasses import dataclass, replace
from math import isfinite
from pathlib import Path


# 寄存器地址使用协议 PDU 的零基地址，例如 40001 通常对应 FC03 的地址 0。
communication_mode = "TCP"
host = "127.0.0.1"
port = 1502
timeout = 0.3
retries = 0

serial_port = "COM3"
baudrate = 9600
bytesize = 8
parity = "N"
stopbits = 1

sampling_interval = 5.0
simulation_update_interval = 1.0
simulation_random_seed = 42

project_dir = Path(__file__).resolve().parents[1]
output_dir = project_dir / "outputs"
log_dir = project_dir / "logs"

# 高斯噪声的标准差，单位与测量量一致。测点可单独设置 noise_std。
simulation_noise_std = {
    "temperature": 0.12,
    "humidity": 0.30,
    "velocity": 0.05,
    "power": 25.0,
    "voltage": 0.0,
    "current": 0.0,
    "power_factor": 0.0,
    "frequency": 0.0,
    "illuminance": 0.0, 
    "co2": 0.0,
    "door": 0.0,
    "battery_voltage": 0.0,
    "pv_voltage": 0.0,
    "charge_current": 0.0,
    "discharge_current": 0.0,
    "pv_energy_total": 0.0,
    "discharge_energy_total": 0.0,
    "machine_temperature": 0.0,
    "fault_code": 0.0,
    "battery_temperature": 0.0,
    "battery_soc": 0.0,
    "battery_strings": 0.0,
    "charge_stage": 0.0,
    "discharge_stage": 0.0,
    "device_type": 0.0,
    "software_version": 0.0,
    "max_discharge_current": 0.0,
    "fan_voltage": 0.0,
    "fan_charge_current": 0.0,
    "fan_charge_status": 0.0,
    "load_duty": 0.0,
    "battery_alarm": 0.0,
}

# 数据类型对应 struct 格式及所占的 Modbus 寄存器数量。
register_formats = {
    "Int16": ("h", 1),
    "UInt16": ("H", 1),
    "Int32": ("i", 2),
    "UInt32": ("I", 2),
    "Float32": ("f", 2),
    "SignMagnitude16": ("H", 1),
}


@dataclass(frozen=True)
class Measurement:
    sensor_id: str
    sensor_name: str
    sensor_type: str
    location: str
    slave_id: int
    channel: int
    measurement: str
    register_address: int
    unit: str
    function_code: int = 0x03
    register_count: int = 1
    data_type: str = "UInt16"
    byte_order: str = "big"
    word_order: str = "big"
    scale_factor: float = 1.0
    offset: float = 0.0
    enabled: bool = True
    noise_std: float | None = None
    role: str = ""
    invalid_raw_values: tuple[int, ...] = ()
    bus: str = "sensors"

    @property
    def column(self):
        # 一个物理传感器若有同类多通道，通道 2 及以上用后缀区分。
        return self.sensor_id if self.channel == 1 else f"{self.sensor_id}_CH{self.channel}"


def _default_measurements():
    """按位置展开默认设备。实际设备可直接在 MEASUREMENTS 中添加独立测点。"""
    for number in range(1, 39):
        identity = {"sensor_id": f"Sensor_{number:02d}", "slave_id": number, "channel": 1}
        if number <= 10:
            location = "房间空气" if number <= 6 else "空调出风口"
            device = Measurement(**identity, sensor_name=f"空气温湿度 {number:02d}",
                                 sensor_type="air_temperature_humidity", location=location,
                                 measurement="temperature", register_address=0x0000,
                                 unit="°C", data_type="Int16", scale_factor=0.1)
            yield device
            yield replace(device, measurement="humidity", register_address=0x0001, unit="%RH", data_type="UInt16")
        elif number <= 21:
            yield Measurement(**identity, sensor_name=f"PT100 {number - 10:02d}",
                              sensor_type="pt100", location="墙体及地板",
                              measurement="temperature", register_address=0x0000, unit="°C",
                              data_type="Int16", scale_factor=0.1)
        elif number <= 33:
            yield Measurement(**identity, sensor_name=f"风速 {number - 21:02d}",
                              sensor_type="air_velocity", location="GPU服务器" if number <= 27 else "空调出风口",
                              measurement="velocity", register_address=0x0000, unit="m/s", scale_factor=0.01)
        elif number <= 37:
            yield Measurement(**identity, sensor_name=f"功率 {number - 33:02d}",
                              sensor_type="power", location="GPU服务器" if number <= 36 else "空调",
                              measurement="power", register_address=0x0000, unit="W")
        else:
            yield Measurement(**identity, sensor_name="机房门门禁", sensor_type="door", location="机房门",
                              measurement="door", register_address=0x0000, unit="0=关闭，1=开启")


MEASUREMENTS = list(_default_measurements())


def active_measurements(measurements=None):
    """检查启用测点的配置，使错误在启动时定位到具体测点。"""
    points = [point for point in (MEASUREMENTS if measurements is None else measurements) if point.enabled]
    if not points:
        raise ValueError("至少需要启用一个测点")
    columns = set()
    for point in points:
        label = f"{point.sensor_id}/{point.measurement}/通道{point.channel}"
        if point.measurement not in simulation_noise_std:
            raise ValueError(f"{label} 的测量量未知")
        if not 1 <= point.slave_id <= 247 or point.channel < 1:
            raise ValueError(f"{label} 的从站地址或通道无效")
        if point.function_code not in (0x03, 0x04):
            raise ValueError(f"{label} 目前只支持功能码 0x03 和 0x04")
        if point.data_type not in register_formats or point.register_count != register_formats[point.data_type][1]:
            raise ValueError(f"{label} 的数据类型与寄存器数量不匹配")
        if not 0 <= point.register_address <= 65536 - point.register_count:
            raise ValueError(f"{label} 的寄存器范围无效")
        if point.byte_order not in ("big", "little") or point.word_order not in ("big", "little"):
            raise ValueError(f"{label} 的字节序和字序只能使用 big 或 little")
        if not isfinite(point.scale_factor) or point.scale_factor == 0 or not isfinite(point.offset):
            raise ValueError(f"{label} 的缩放系数或偏移量无效")
        noise = simulation_noise_std[point.measurement] if point.noise_std is None else point.noise_std
        if not isfinite(noise) or noise < 0:
            raise ValueError(f"{label} 的噪声标准差无效")
        key = point.measurement, point.column
        if key in columns or point.column == "Timestamp" or not point.sensor_id.strip():
            raise ValueError(f"{label} 的 CSV 列名无效或重复")
        columns.add(key)
    return points
