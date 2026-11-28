"""在本机运行独立的虚拟 Modbus TCP 从站集合。"""

import asyncio
from collections import defaultdict
import logging
import math

from pymodbus.datastore import (
    ModbusDeviceContext,
    ModbusSequentialDataBlock,
    ModbusServerContext,
    ModbusSparseDataBlock,
)
from pymodbus.server import ModbusTcpServer

from sensor_platform import config
from sensor_platform.signal_generator import SignalGenerator


def _data_block(values):
    if values:
        low, high = min(values), max(values)
        if high - low + 1 == len(values):
            return ModbusSequentialDataBlock(low, [values[address] for address in range(low, high + 1)])
    # 保留地址空洞，查询未配置的寄存器会收到 Modbus 异常响应。
    return ModbusSparseDataBlock(values, mutable=False)


def build_context(points):
    tables = defaultdict(lambda: {0x03: {}, 0x04: {}})
    for point in points:
        table = tables[point.slave_id][point.function_code]
        # 3.11.4 的 DeviceContext.getValues()/setValues() 内部将 PDU 地址加 1。
        # 数据块用加 1 后的地址，客户端和 setValues() 仍传原始 PDU 地址。
        internal_start = point.register_address + 1
        for address in range(internal_start, internal_start + point.register_count):
            if address in table:
                raise ValueError(f"从站 {point.slave_id} FC{point.function_code:02X} 地址 {address - 1} 重叠")
            table[address] = 0

    devices = {
        slave_id: ModbusDeviceContext(
            hr=_data_block(registers[0x03]),
            ir=_data_block(registers[0x04]),
            di=_data_block({}),
            co=_data_block({}),
        )
        for slave_id, registers in tables.items()
    }
    return ModbusServerContext(devices=devices, single=False)


def update_registers(context, points, generator, step):
    # 单次更新不让出事件循环，同一个 Modbus 请求读到同一仿真步的数据。
    for point in points:
        registers = generator.registers(point, step)
        result = context[point.slave_id].setValues(point.function_code, point.register_address, registers)
        if result is not None:
            raise RuntimeError(f"写入从站 {point.slave_id} 地址 {point.register_address} 失败: {result}")


async def serve(points=None):
    points = config.active_measurements(points)
    if config.host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("虚拟传感器仅允许回环地址")
    if not math.isfinite(config.simulation_update_interval) or config.simulation_update_interval <= 0:
        raise ValueError("仿真更新间隔必须为有限正数")
    context = build_context(points)
    generator = SignalGenerator(config.simulation_random_seed)
    update_registers(context, points, generator, step=0)
    # 使用 StartAsyncTcpServer 的底层 Server 接口，便于确认已监听并在 finally 中关闭。
    server = ModbusTcpServer(context, address=(config.host, config.port))
    try:
        await server.serve_forever(background=True)
        device_count = len({point.slave_id for point in points})
        print(f"虚拟 Modbus TCP Server 已启动于 {config.host}:{config.port}，{device_count} 个从站", flush=True)
        step = 0
        while True:
            await asyncio.sleep(config.simulation_update_interval)
            step += 1
            update_registers(context, points, generator, step)
    finally:
        await server.shutdown()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        print("虚拟传感器已停止。")
    except (OSError, RuntimeError, ValueError) as exc:
        logging.error("虚拟传感器运行失败: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
