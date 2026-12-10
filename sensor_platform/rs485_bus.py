"""One physical serial owner; a lock covers the entire request and reply."""
import threading
import time
from sensor_platform.ac_control.cx_ir001 import Controller, serial_port


class SharedBus:
    def __init__(self, cfg, factory=Controller):
        self.cfg, self.factory = cfg, factory
        self.lock = threading.RLock()
        self.connection = None
        self.last_finished = time.monotonic()

    def device(self, address):
        return BusDevice(self, address)

    def exchange(self, device, function, register, value):
        with self.lock:
            gap = max(0.25, self.cfg.get('bus_gap_seconds', 0.25))
            time.sleep(max(0, gap - (time.monotonic() - self.last_finished)))
            device.last_tx = device.last_rx = b''
            try:
                if self.connection is None:
                    self.connection = self.factory(serial_port(self.cfg), self.cfg['baudrate'], device.address,
                                                   timeout=self.cfg.get('timeout', 1))
                self.connection.address = device.address
                return self.connection._exchange(function, register, value)
            except (OSError, ValueError, RuntimeError):
                if self.connection is not None:
                    device.last_tx, device.last_rx = self.connection.last_tx, self.connection.last_rx
                self.close()
                raise
            finally:
                self.last_finished = time.monotonic()
                if self.connection is not None:
                    device.last_tx, device.last_rx = self.connection.last_tx, self.connection.last_rx

    def close(self):
        with self.lock:
            if self.connection is not None:
                self.connection.close()
                self.connection = None


class BusDevice(Controller):
    def __init__(self, bus, address):
        if type(address) is not int or not 1 <= address <= 247:
            raise ValueError('Invalid RS485 address')
        self.bus, self.address = bus, address
        self.last_tx = self.last_rx = b''

    def _exchange(self, function, register, value):
        return self.bus.exchange(self, function, register, value)

    def close(self):
        # A logical device must not close the other device's shared serial port.
        pass


class CollectorBusDevice(Controller):
    """Run CX requests on the collector's existing serial connection."""

    def __init__(self, collector, address, timeout):
        self.collector = collector
        self.address = address
        self.timeout = timeout
        self.last_tx = self.last_rx = b""

    def _exchange(self, function, register, value):
        self.last_tx = self.last_rx = b""
        with self.collector.borrow_serial(self.timeout) as serial:
            self.ser = serial
            try:
                return super()._exchange(function, register, value)
            finally:
                self.ser = None

    def close(self):
        # The collector is the serial port owner.
        pass
