"""封装串行发出的 Modbus 读请求，不处理物理量或 CSV。"""

import logging

from pymodbus.client import ModbusSerialClient, ModbusTcpClient
from pymodbus.exceptions import ConnectionException, ModbusException, ModbusIOException

from sensor_platform import config


logger = logging.getLogger(__name__)


class ReadError(Exception):
    def __init__(self, quality, message):
        super().__init__(message)
        self.quality = quality


class ModbusClient:
    def __init__(self, settings=None):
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
            hardware_gate(settings or load_settings())
            self.client = ModbusSerialClient(
                config.serial_port,
                baudrate=config.baudrate,
                bytesize=config.bytesize,
                parity=config.parity,
                stopbits=config.stopbits,
                **options,
            )
        else:
            raise ValueError(f"不支持的通信模式 {config.communication_mode}")
        self.readers = {
            0x03: self.client.read_holding_registers,
            0x04: self.client.read_input_registers,
        }

    def close(self):
        self.client.close()

    def read_registers(self, slave_id, function_code, address, count):
        try:
            return self._read_registers(slave_id, function_code, address, count)
        except ReadError as exc:
            logger.warning(
                "从站=%d FC=0x%02X 地址=0x%04X 数量=%d 质量=%s %s",
                slave_id, function_code, address, count, exc.quality, exc,
            )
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

        if response.isError():
            code = response.exception_code
            raise ReadError("modbus_exception", f"Modbus 异常码 0x{code:02X}")
        registers = getattr(response, "registers", ())
        if response.function_code != function_code or len(registers) != count:
            self.close()
            raise ReadError("communication_error", "响应功能码或寄存器数量与请求不符")
        return registers
