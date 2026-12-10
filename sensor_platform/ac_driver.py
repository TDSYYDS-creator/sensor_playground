"""One owner and one interface for the TCP simulation AC endpoint."""
import threading
from pymodbus.client import ModbusTcpClient

class ACDriver:
    def __init__(self, settings, mapping):
        self.cfg, self.mapping = settings, mapping
        ac = settings["ac"]
        self.lock = threading.RLock()
        if ac["host"] not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("Simulation must use loopback")
        self.client = ModbusTcpClient(ac["host"], port=ac["port"], timeout=ac["timeout"], retries=0)
        self.initialized = False

    def write(self, address, value):
        if not self.client.connected and not self.client.connect():
            raise OSError("AC connection failed")
        response = self.client.write_register(address, value, device_id=self.cfg["ac"]["slave_id"])
        if response.isError() or response.function_code != 6 or response.address != address or response.registers != [value]:
            raise OSError(f"Invalid AC acknowledgement: {response}")

    def send(self, action):
        code, register = self.mapping.resolve(action)
        with self.lock:
            try:
                if not self.initialized:
                    p = self.mapping.profile
                    addresses = [p[key] for key in ("control_mode", "power_restore", "rotation_enable")] + p["timer_registers"]
                    for address in addresses:
                        self.write(address, 0)
                        response = self.client.read_holding_registers(address, count=1, device_id=self.cfg["ac"]["slave_id"])
                        if response.isError() or response.registers != [0]:
                            raise OSError(f"Configuration readback failed at {address:#06x}")
                    self.initialized = True
                self.write(register, self.mapping.profile["trigger_value"])
            except Exception:
                self.initialized = False
                self.client.close()
                raise
        return code, register

    def close(self):
        with self.lock:
            self.client.close()
