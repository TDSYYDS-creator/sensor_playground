import csv
import threading
import time
from datetime import datetime, timezone
import math

# TODO: 这里需要设计一下，风速有很多个，服务器前后，空调那里。所以需要好好设计一下这个文件，目前只是实现了一个风速读取，还没有指定是哪个风速，需要有一个统一的风速框架，然后分别记录每一个位置的风速。注意，参数的设置需要放置在统一的参数配置文件里面，目前存放于configs/settings.json

class FanSpeedSensor:
    def __init__(self, bus, cfg, folder):
        self.cfg = cfg
        self.device = bus.device(cfg['address'])
        self.lock = threading.RLock()
        self.last = {'quality': 'waiting', 'raw': None, 'value': None, 'unit': None}
        self.updated = None
        self.path = folder/'fan_speed_raw.csv'
        with self.path.open('w', newline='', encoding='utf-8') as f:
            csv.DictWriter(f, fieldnames=self.columns).writeheader()

    columns = ['timestamp', 'address', 'register', 'raw', 'value', 'unit', 'quality', 'tx', 'rx', 'error']

    def poll(self):
        row = dict.fromkeys(self.columns, '')
        row.update(timestamp=datetime.now(timezone.utc).isoformat(), address=self.cfg['address'],
                   register=self.cfg['register'], raw=None, value=None, unit=None, quality='error')
        try:
            row['raw'] = self.device.read_register(self.cfg['register'])
            row['quality'] = 'raw_unverified'
            if self.cfg.get('protocol_confirmed') is True:
                row.update(value=round(row['raw']*self.cfg['scale'], 1), unit='m/s', quality='ok')
        except (OSError, ValueError, RuntimeError) as exc:
            row['error'] = str(exc)
        
        # 无有效风速时按 0 保存，保留 quality 和 error 以区分故障与真实零风速。
        if (
            row['quality'] != 'ok'
            or row['value'] is None
            or not math.isfinite(row['value'])
        ):
            row['value'] = 0.0

        row['unit'] = 'm/s'

        row.update(tx=self.device.last_tx.hex(' ').upper(), rx=self.device.last_rx.hex(' ').upper())
        with self.lock:
            self.last, self.updated = row, time.monotonic()
            with self.path.open('a', newline='', encoding='utf-8') as f:
                csv.DictWriter(f, fieldnames=self.columns).writerow(row)
        return row

    def status(self):
        with self.lock:
            row = dict(self.last)
            row.update(enabled=True, address=self.cfg['address'], protocol_confirmed=self.cfg.get('protocol_confirmed', False))
            if self.updated is not None and time.monotonic()-self.updated > max(10, self.cfg['interval']*3):
                row.update(quality='stale', value=None)
            return row

    def run(self, stop):
        while not stop.is_set():
            self.poll()
            if stop.wait(self.cfg['interval']): break
