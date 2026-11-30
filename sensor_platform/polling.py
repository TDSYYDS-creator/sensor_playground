"""顺序轮询 Modbus 从站的命令行入口。"""

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import math
import time

from sensor_platform import config
from sensor_platform.data_parser import Reading, SensorFault, parse_reading
from sensor_platform.data_storage import CsvStorage
from sensor_platform.modbus_client import ModbusClient, ReadError


logger = logging.getLogger(__name__)
MAX_READ_REGISTERS = 125


@dataclass
class ReadBlock:
    slave_id: int
    function_code: int
    start: int
    end: int
    points: list[config.Measurement] = field(default_factory=list)


def build_read_plan(points):
    """按从站和功能码合并连续范围，不跨过空洞或超出单请求上限。"""
    ordered = sorted(points, key=lambda point: (point.slave_id, point.function_code, point.register_address))
    blocks = []
    for point in ordered:
        start = point.register_address
        end = start + point.register_count
        previous = blocks[-1] if blocks else None
        if (previous is not None
                and previous.slave_id == point.slave_id
                and previous.function_code == point.function_code
                and start <= previous.end
                and end - previous.start <= MAX_READ_REGISTERS):
            previous.end = max(previous.end, end)
            previous.points.append(point)
        else:
            blocks.append(ReadBlock(point.slave_id, point.function_code, start, end, [point]))
    return blocks


def poll_once(client, blocks):
    readings = []
    failed = set()
    for block in blocks:
        try:
            registers = client.read_registers(
                block.slave_id, block.function_code, block.start, block.end - block.start
            )
        except ReadError as exc:
            finished_at = datetime.now(timezone.utc)
            failed.add(block.slave_id)
            readings.extend(Reading(point, None, finished_at, exc.quality) for point in block.points)
            continue

        read_at = datetime.now(timezone.utc)
        for point in block.points:
            index = point.register_address - block.start
            try:
                readings.append(parse_reading(point, registers[index:index + point.register_count], read_at))
            except ValueError as exc:
                logger.warning("从站=%d %s/%s 解析失败: %s", point.slave_id, point.column, point.measurement, exc)
                readings.append(Reading(point, None, read_at, "sensor_fault" if isinstance(exc, SensorFault) else "parse_error"))
    return readings, failed


def run(client, points, storage, cycles):
    interval = config.sampling_interval
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError("采集间隔必须为有限正数")
    blocks = build_read_plan(points)
    device_count = len({block.slave_id for block in blocks})
    next_start = time.monotonic()
    completed = 0
    while cycles is None or completed < cycles:
        remaining = next_start - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)
        started = time.monotonic()
        timestamp = datetime.now(timezone.utc)
        readings, failed = poll_once(client, blocks)
        storage.append_cycle(timestamp, readings)
        finished = time.monotonic()
        elapsed = finished - started
        completed += 1
        success_count = device_count - len(failed)
        print(
            f"{timestamp.isoformat(sep=' ', timespec='milliseconds')} | 第 {completed} 轮 | "
            f"成功 {success_count} | 失败 {len(failed)} | "
            f"成功率 {success_count / device_count:.1%} | 耗时 {elapsed:.4f} s",
            flush=True,
        )
        if elapsed > interval:
            logger.warning("第 %d 轮耗时 %.4f s，超过 %.2f s 采集周期", completed, elapsed, interval)

        # 从计划的起始时刻推进周期，超时后跳过已错过的槽位，避免补发积压请求。
        next_start += interval
        if next_start < finished:
            next_start += math.ceil((finished - next_start) / interval) * interval


def main(argv=None):
    parser = argparse.ArgumentParser(description="采集 Modbus 传感器数据并写入 CSV")
    parser.add_argument("--cycles", type=int, help="采集的轮数，省略时持续运行")
    args = parser.parse_args(argv)
    if args.cycles is not None and args.cycles < 1:
        parser.error("--cycles 必须大于 0")

    config.log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=config.log_dir / "communication.log",
        encoding="utf-8",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    client = None
    try:
        points = config.active_measurements()
        client = ModbusClient()
        storage = CsvStorage(config.output_dir, points, "hardware" if config.communication_mode == "RTU" else "simulated")
        logging.info("开始采集 %s，输出目录 %s", config.communication_mode, storage.run_dir)
        print(f"采集输出目录 {storage.run_dir}", flush=True)
        run(client, points, storage, args.cycles)
    except KeyboardInterrupt:
        print("采集已停止。", flush=True)
    except (OSError, ValueError) as exc:
        logger.error("采集无法继续: %s", exc)
        print(f"采集无法继续。{exc}", flush=True)
        return 1
    finally:
        if client is not None:
            client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
