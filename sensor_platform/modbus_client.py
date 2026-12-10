"""封装串行发出的 Modbus 读请求，不处理物理量或 CSV。"""

from contextlib import contextmanager
import logging
import threading
import time

from pymodbus.client import ModbusSerialClient, ModbusTcpClient
from pymodbus.exceptions import ConnectionException, ModbusException, ModbusIOException

from sensor_platform import config


logger = logging.getLogger(__name__)


class ReadError(Exception):
    def __init__(self, quality, message):
        super().__init__(message)
        self.quality = quality


class ModbusClient:
    def __init__(self, settings=None, bus="sensors"):
        serial = settings.get(bus, {}) if settings else {}
        options = {"timeout": config.timeout, "retries": config.retries}
        mode = config.communication_mode
        if settings is not None:
            mode = "TCP" if settings["sensor_mode"] == "simulation" else "RTU"
        if mode == "TCP":
            address = settings["sensors"] if settings else {"host":config.host,"port":config.port}
            if address["host"] not in ("127.0.0.1", "localhost", "::1"):
                raise ValueError("Simulation TCP must use loopback")
            self.client = ModbusTcpClient(address["host"], port=address["port"], **options)
        elif mode == "RTU":
            from sensor_platform.platform_config import hardware_gate, load_settings
            if not settings or settings.get("ac_mode") not in ("disabled", "cx_ir001"):
                hardware_gate(settings or load_settings())
            options.update(timeout=serial.get("timeout",config.timeout), retries=serial.get("retries",config.retries))
            self.client = ModbusSerialClient(
                serial.get("serial_port",config.serial_port),
                baudrate=serial.get("baudrate",config.baudrate),
                bytesize=serial.get("bytesize",config.bytesize),
                parity=serial.get("parity",config.parity),
                stopbits=serial.get("stopbits",config.stopbits),
                **options,
            )
        else:
            raise ValueError(f"不支持的通信模式 {config.communication_mode}")
        self.readers = {
            0x03: self.client.read_holding_registers,
            0x04: self.client.read_input_registers,
        }
        self.gap = serial.get("bus_gap_seconds",0.25) if mode == "RTU" else 0
        self.last_finished = 0
        self.lock = threading.RLock()
        # PyModbus can keep waiting forever when a station keeps sending
        # frames with another unit id. Close the port from a watchdog so the
        # caller always gets an error instead of blocking the whole cycle.
        self.request_timeout = max(0.5, float(options.get("timeout", config.timeout)) + 1.0)

    def close(self):
        with self.lock:
            self.client.close()

    @contextmanager
    def transaction(self):
        with self.lock:
            if self.gap:
                time.sleep(max(0,self.gap-(time.monotonic()-self.last_finished)))
            try:
                yield
            finally:
                self.last_finished = time.monotonic()

    def read_registers(self, slave_id, function_code, address, count):
        with self.transaction():
            watchdog = threading.Timer(self.request_timeout, self._abort_read)
            watchdog.daemon = True
            watchdog.start()
            try:
                return self._read_registers(slave_id, function_code, address, count)
            except ReadError as exc:
                logger.warning(
                    "从站=%d FC=0x%02X 地址=0x%04X 数量=%d 质量=%s %s",
                    slave_id, function_code, address, count, exc.quality, exc,
                )
                raise
            finally:
                watchdog.cancel()

    def _abort_read(self):
        """Interrupt a stuck read; the next request will reconnect."""
        try:
            self.client.close()
        except Exception:
            logger.debug("watchdog close failed", exc_info=True)

    @contextmanager
    def borrow_serial(self, timeout):
        with self.transaction():
            if not self.client.connected and not self.client.connect():
                raise OSError("无法连接共用串口")
            serial = self.client.socket
            read_timeout, write_timeout = serial.timeout, serial.write_timeout
            try:
                serial.timeout = serial.write_timeout = timeout
                yield serial
                serial.timeout, serial.write_timeout = read_timeout, write_timeout
            except (OSError, ValueError, RuntimeError):
                self.close()
                raise

    def _read_registers(self, slave_id, function_code, address, count):
        try:
            if not self.client.connected and not self.client.connect():
                raise ReadError("connection_error", "无法建立连接")
            # PyModbus 3.11.4 使用 device_id，地址直接传 PDU 的零基地址。
            response = self.readers[function_code](address, count=count, device_id=slave_id)
        except (ConnectionException, OSError) as exc:
            self.close()
            raise ReadError("connection_error", str(exc)) from exc
        except ModbusIOException as exc:
            self.close()  # 丢弃迟到的响应，下一次请求会重建连接。
            quality = "timeout" if "No response received" in str(exc) else "communication_error"
            raise ReadError(quality, str(exc)) from exc
        except ModbusException as exc:
            self.close()
            raise ReadError("communication_error", str(exc)) from exc
        except (AttributeError, TypeError) as exc:
            # The watchdog may have closed the socket while PyModbus was
            # draining unexpected frames.
            self.close()
            raise ReadError("connection_error", str(exc)) from exc

        if response is None:
            self.close()
            raise ReadError("connection_error", "读取被中断")
        if response.isError():
            code = response.exception_code
            raise ReadError("modbus_exception", f"Modbus 异常码 0x{code:02X}")
        registers = getattr(response, "registers", ())
        if response.function_code != function_code or len(registers) != count:
            self.close()
            raise ReadError("communication_error", "响应功能码或寄存器数量与请求不符")
        return registers
