"""CX-IR001 最小串口接口。安装依赖：python -m pip install pyserial"""
import argparse
import json
import os
from pathlib import Path
import struct
import time

CODEBOOK_FAN_NAMES = {0: "自动", 1: "1 档", 2: "2 档", 3: "3 档"}
MODE_CODES = {"auto": 0, "cool": 1, "dry": 2, "fan": 3, "heat": 4}
MODE_NAMES = {0: "自动", 1: "制冷", 2: "除湿", 3: "送风", 4: "制热"}
LIGHT_NAMES = {0: "关灯", 1: "开灯"}
# 用户确认的学习通道。风速通过 0x0018 重放，不向 0x0028 写入新档位。
FAN_CHANNELS = {"1": 1, "2": 2, "3": 3, "4": 4, "5": 5,
                "strong": 6, "auto": 7, "quiet": 8}
FAN_NAMES = {"1": "1 档", "2": "2 档", "3": "3 档", "4": "4 档", "5": "5 档",
             "strong": "强劲", "auto": "自动", "quiet": "静音"}


def fan_key(value):
    key = str(value).strip().lower()
    key = {"0": "auto", "6": "strong", "7": "auto", "8": "quiet",
           "自动": "auto", "强劲": "strong", "静音": "quiet"}.get(key, key)
    if key not in FAN_CHANNELS:
        raise ValueError("风速应为 1~5、strong（强劲）、auto（自动）、quiet（静音）")
    return key


def mode_key(value):
    key = str(value).strip().lower()
    aliases = {str(code): key for key, code in MODE_CODES.items()}
    aliases.update({MODE_NAMES[code]: key for key, code in MODE_CODES.items()})
    key = aliases.get(key, key)
    if key not in MODE_CODES:
        raise ValueError("模式应为 auto/自动、cool/制冷、dry/除湿、fan/送风、heat/制热（或 0~4）")
    return key


def light_value(value):
    if isinstance(value, bool):
        return int(value)
    key = str(value).strip().lower()
    values = {"off": 0, "0": 0, "关灯": 0, "on": 1, "1": 1, "开灯": 1}
    if key not in values:
        raise ValueError("灯光应为 on/开灯/1 或 off/关灯/0")
    return values[key]


def crc16(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return crc.to_bytes(2, "little")


def serial_port(cfg):
    """Return the configured CX serial port, accepting the legacy 'port' key."""
    value = cfg.get("serial_port") or cfg.get("port")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("请在配置文件的 cx_ir001.serial_port 设置串口")
    return value.strip()


def configured_port(config_path=None):
    """Resolve relative to the project, never the caller's working directory."""
    value = config_path or os.environ.get("PLAYGROUND_CONFIG") or "configs/settings.monitor.json"
    path = Path(value)
    if not path.is_absolute():
        path = Path(__file__).resolve().parents[2] / path
    cfg = json.loads(path.read_text(encoding="utf-8"))
    return serial_port(cfg.get("cx_ir001", {}))


class Controller:
    """单个串口顺序调用；不要从多个线程同时操作。"""

    def __init__(self, port=None, baudrate=9600, address=1, timeout=1.0):
        import serial
        if port is None:
            port = configured_port()
        if not 1 <= address <= 255:
            raise ValueError("设备地址应为 1~255，使用原软件显示的地址")
        if timeout <= 0 or baudrate <= 0:
            raise ValueError("波特率和超时必须大于零")
        self.address = address
        self.timeout = timeout
        self.ser = serial.Serial(port, baudrate, bytesize=8, parity="N",
                                 stopbits=1, timeout=timeout, write_timeout=timeout)
        self.last_tx = b""
        self.last_rx = b""

    def close(self):
        self.ser.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def _exchange(self, function, register, value):
        body = struct.pack(">BBHH", self.address, function, register, value)
        request = body + crc16(body)
        # 留出帧间隔；每次只处理一个请求，应答结束后再发下一条。
        time.sleep(max(0.01, 40 / self.ser.baudrate))
        self.ser.reset_input_buffer()
        self.last_tx, self.last_rx = request, b""
        self.ser.write(request)
        deadline = time.monotonic() + self.timeout

        def receive(count):
            result = bytearray()
            while len(result) < count:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("应答超时/不完整；检查端口、波特率、地址和接线。RX="
                                       + self.last_rx.hex(" "))
                self.ser.timeout = remaining
                chunk = self.ser.read(count - len(result))
                result.extend(chunk)
                self.last_rx += chunk
            return bytes(result)

        head = receive(3)
        if head[0] != self.address:
            raise ValueError("应答地址不匹配：" + head.hex(" "))
        if head[1] == (function | 0x80):
            response = head + receive(2)
        elif head[1] != function:
            raise ValueError("应答功能码不匹配：" + head.hex(" "))
        elif function == 3:
            if head[2] != value * 2:
                raise ValueError("返回的寄存器数量不匹配")
            response = head + receive(head[2] + 2)
        else:
            response = head + receive(5)
        if crc16(response[:-2]) != response[-2:]:
            raise ValueError("应答 CRC 校验失败：" + response.hex(" "))
        if response[1] & 0x80:
            raise RuntimeError(f"控制器返回异常码 0x{response[2]:02X}")
        if function == 6 and response != request:
            raise ValueError("写入应答与指令不一致")
        return response

    def read_register(self, register):
        """读取一个寄存器的整数值。原始应答保存在 last_rx。"""
        response = self._exchange(3, register, 1)
        return int.from_bytes(response[3:5], "big")

    def write_register(self, register, value):
        """写一个寄存器，返回控制器确认帧；不自动重试写入。"""
        return self._exchange(6, register, value)

    def read_status(self):
        # 与原软件一致，逐个读取，不假定固件支持合并读取。
        power = self.read_register(0x0025)
        temperature = self.read_register(0x0026)
        mode = self.read_register(0x0027)
        fan = self.read_register(0x0028)
        light = self.read_register(0x0029)
        return {"power": power, "set_temperature": temperature + 16,
                "codebook_mode": mode, "codebook_mode_name": MODE_NAMES.get(mode, f"未知编码 {mode}"),
                "codebook_fan": fan,
                "codebook_fan_name": CODEBOOK_FAN_NAMES.get(fan, f"未知编码 {fan}"),
                "codebook_light": light, "codebook_light_name": LIGHT_NAMES.get(light, f"未知编码 {light}"),
                "actual_fan": None}  # 码库寄存器无法确认学习信号重放后的实际档位

    def set_power(self, on):
        return self.write_register(0x0025, int(bool(on)))

    def set_temperature(self, celsius):
        if not isinstance(celsius, int) or not 16 <= celsius <= 30:
            raise ValueError("温度必须是 16~30 之间的整数")
        return self.write_register(0x0026, celsius - 16)

    def set_fan(self, speed):
        """重放学习风速：1~5 档、strong/auto/quiet；0 仍作为自动的别名。"""
        return self.replay_ir(FAN_CHANNELS[fan_key(speed)])

    def set_mode(self, mode):
        """使用码库设置模式，与 CX-IR001 的模式设置按钮一致。"""
        return self.write_register(0x0027, MODE_CODES[mode_key(mode)])

    def set_light(self, on):
        """使用码库设置空调灯光；接受布尔值或 on/off 等明确值。"""
        return self.write_register(0x0029, light_value(on))

    def replay_ir(self, channel):
        """重放已学习的通道，等同于原软件的“测试红外学习”。"""
        if not isinstance(channel, int) or not 0 <= channel <= 63:
            raise ValueError("红外通道必须为 0~63 的整数")
        return self.write_register(0x0018, channel)


def main():
    parser = argparse.ArgumentParser(description="CX-IR001 串口读取/控制")
    parser.add_argument("--config", default=None, help="配置文件，默认读取 PLAYGROUND_CONFIG 或 configs/settings.monitor.json")
    parser.add_argument("--port", default=None, help="串口，默认读取配置文件的 cx_ir001.serial_port")
    parser.add_argument("--baud", type=int, default=9600, help="波特率，默认 9600")
    parser.add_argument("--addr", type=int, default=1, help="设备地址，默认 1")
    parser.add_argument("action", choices=["status", "on", "off", "temp", "fan", "mode", "light", "ir", "set", "limits"])
    parser.add_argument("value", nargs="?")
    parser.add_argument("--power", choices=["on", "off"], help="set：开关")
    parser.add_argument("--temp", type=int, help="set：温度 16~30℃")
    parser.add_argument("--fan", help="set：学习风速 1~5 / strong / auto / quiet")
    parser.add_argument("--mode", help="set：auto/cool/dry/fan/heat（自动/制冷/除湿/送风/制热）")
    parser.add_argument("--light", help="set：on 开灯 / off 关灯")
    args = parser.parse_args()
    ranges = {"temp": (16, 30), "ir": (0, 63)}
    if args.action in ranges:
        low, high = ranges[args.action]
        try:
            args.value = int(args.value)
        except (TypeError, ValueError):
            parser.error(f"{args.action} 后需要填写 {low}~{high} 的整数")
        if not low <= args.value <= high:
            parser.error(f"{args.action} 后需要填写 {low}~{high} 的整数")
    elif args.action in ("fan", "mode", "light"):
        try:
            args.value = {"fan": fan_key, "mode": mode_key, "light": light_value}[args.action](args.value)
        except ValueError as exc:
            parser.error(str(exc))
    elif args.value is not None:
        parser.error(f"{args.action} 不接受位置数值")
    if args.fan is not None:
        try:
            args.fan = fan_key(args.fan)
        except ValueError as exc:
            parser.error(str(exc))
    try:
        if args.mode is not None:
            args.mode = mode_key(args.mode)
        if args.light is not None:
            args.light = light_value(args.light)
    except ValueError as exc:
        parser.error(str(exc))
    if args.temp is not None and not 16 <= args.temp <= 30:
        parser.error("--temp 必须为 16~30 的整数")
    has_options = any(v is not None for v in (args.power, args.temp, args.fan, args.mode, args.light))
    if args.action == "set" and not has_options:
        parser.error("set 至少需要 --power、--temp、--fan、--mode、--light 之一")
    if args.action != "set" and has_options:
        parser.error("--power、--temp、--fan、--mode、--light 只能与 set 一起使用")
    if args.action == "limits":
        print("温度：16~30℃（码库控制）；风速：按用户提供的学习通道重放。")
        print("模式：auto=自动，cool=制冷，dry=除湿，fan=送风，heat=制热（0~4）。")
        print("灯光：off=关灯（0），on=开灯（1）。模式和灯光使用码库控制。")
        for key, channel in FAN_CHANNELS.items():
            print(f"fan {key}: {FAN_NAMES[key]} -> 学习通道 {channel}")
        print("别名：0/7=自动，6=强劲，8=静音。本命令不连接设备，不扫描学习记录。")
        return
    completed = []
    try:
        port = args.port if args.port is not None else configured_port(args.config)
        with Controller(port, args.baud, args.addr) as dev:
            if args.action == "status":
                print(dev.read_status())
                print("codebook_fan 是码库记录；actual_fan=None 表示实际风速未知，不能确认学习重放结果。")
            else:
                actions = []
                if args.action in ("on", "off"):
                    actions.append(("开关=" + args.action, dev.set_power, args.action == "on"))
                elif args.action == "temp":
                    actions.append((f"温度={args.value}℃", dev.set_temperature, args.value))
                elif args.action == "fan":
                    actions.append((f"风速={FAN_NAMES[args.value]}", dev.set_fan, args.value))
                elif args.action == "mode":
                    actions.append((f"模式={MODE_NAMES[MODE_CODES[args.value]]}", dev.set_mode, args.value))
                elif args.action == "light":
                    actions.append((f"灯光={LIGHT_NAMES[args.value]}", dev.set_light, args.value))
                elif args.action == "ir":
                    actions.append((f"重放红外通道={args.value}", dev.replay_ir, args.value))
                else:
                    # 分别写入，非原子操作；最后写开关。混用码库和学习信号可能互相覆盖。
                    if args.fan is not None and any(v is not None for v in (args.temp, args.power, args.mode, args.light)):
                        print("注意：学习的红外帧可能包含完整温度/模式/开关设置；组合指令可能互相覆盖，请核对空调实际状态。")
                    if args.mode is not None:
                        actions.append((f"模式={MODE_NAMES[MODE_CODES[args.mode]]}", dev.set_mode, args.mode))
                    if args.temp is not None:
                        actions.append((f"温度={args.temp}℃", dev.set_temperature, args.temp))
                    if args.fan is not None:
                        actions.append((f"风速={FAN_NAMES[args.fan]}", dev.set_fan, args.fan))
                    if args.light is not None:
                        actions.append((f"灯光={LIGHT_NAMES[args.light]}", dev.set_light, args.light))
                    if args.power is not None:
                        actions.append(("开关=" + args.power, dev.set_power, args.power == "on"))
                for label, method, value in actions:
                    print("正在发送：" + label, flush=True)
                    method(value)
                    completed.append(label)
                    print("控制器已确认：" + label)
                    print("TX:", dev.last_tx.hex(" ").upper(), "RX:", dev.last_rx.hex(" ").upper())
                    if len(actions) > 1:
                        time.sleep(0.3)
                print("以上是控制器确认；请观察空调是否实际执行。")
            print("最后发送 TX:", dev.last_tx.hex(" ").upper())
            print("最后收到 RX:", dev.last_rx.hex(" ").upper())
    except (OSError, ValueError, RuntimeError, ImportError) as exc:
        if completed:
            print("部分操作已确认：" + "、".join(completed))
        if args.action not in ("status", "limits"):
            print("写入出错不代表设备未执行；请检查状态，不自动重试。")
        parser.exit(1, f"错误：{exc}\n")


if __name__ == "__main__":
    main()
