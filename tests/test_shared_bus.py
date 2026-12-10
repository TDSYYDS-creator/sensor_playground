import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from sensor_platform.rs485_bus import SharedBus
from sensor_platform.fan_speed.sensor import FanSpeedSensor
from sensor_platform.ac_control.cx_ir001 import Controller, crc16


class Fake:
    instances=[]
    def __init__(self,*args,**kwargs):
        self.last_tx=self.last_rx=b''
        self.active=False
        self.address=args[2]
        self.calls=[]
        Fake.instances.append(self)
    def _exchange(self,fc,reg,value):
        assert not self.active
        self.active=True
        address=self.address
        time.sleep(.005)
        assert self.address==address
        self.calls.append((address,fc,reg,value))
        self.last_tx=bytes([address,fc]);self.last_rx=bytes([address,fc,2,0,12])
        self.active=False
        return self.last_rx
    def close(self):pass


class Tests(unittest.TestCase):
    def test_manual_v36_example_through_parser_and_csv(self):
        class Serial:
            baudrate=9600
            timeout=1
            response=bytes.fromhex('01 03 02 00 6C B8 69')
            def reset_input_buffer(self): pass
            def write(self, data): self.sent=data
            def read(self, count):
                chunk,self.response=self.response[:count],self.response[count:]
                return chunk
        dev=Controller.__new__(Controller)
        dev.address=1;dev.timeout=1;dev.ser=Serial()
        bus=Mock();bus.device.return_value=dev
        cfg={'address':1,'register':0,'interval':5,'protocol_confirmed':True,'scale':0.1}
        with tempfile.TemporaryDirectory() as folder:
            sensor=FanSpeedSensor(bus,cfg,Path(folder))
            row=sensor.poll()
            self.assertEqual(dev.ser.sent,bytes.fromhex('01 03 00 00 00 01 84 0A'))
            self.assertEqual(row['quality'],'ok')
            self.assertEqual(row['raw'],108)
            self.assertEqual(row['value'],10.8)
            self.assertEqual(row['unit'],'m/s')
            self.assertIn('108,10.8,m/s,ok',sensor.path.read_text(encoding='utf-8'))

    def test_transaction_gap(self):
        bus=SharedBus({'serial_port':'COM7','baudrate':9600},Fake)
        with patch('sensor_platform.rs485_bus.time.monotonic',return_value=10), patch('sensor_platform.rs485_bus.time.sleep') as sleep:
            bus.last_finished=10
            bus.device(1).read_register(0)
            sleep.assert_any_call(0.25)

    def test_one_connection_for_concurrent_addresses(self):
        Fake.instances=[]
        bus=SharedBus({'serial_port':'COM7','baudrate':9600},Fake)
        d1,d2=bus.device(1),bus.device(2)
        errors=[]
        def run(d):
            try:
                for _ in range(5):self.assertEqual(d.read_register(0),12)
            except Exception as e:errors.append(e)
        threads=[threading.Thread(target=run,args=(d,)) for d in (d1,d2)]
        for t in threads:t.start()
        for t in threads:t.join()
        self.assertFalse(errors);self.assertEqual(len(Fake.instances),1)
        self.assertEqual(d1.last_tx[0],1);self.assertEqual(d2.last_tx[0],2)

    def test_unverified_raw_is_not_meters_per_second(self):
        bus=SharedBus({'serial_port':'COM7','baudrate':9600},Fake)
        with tempfile.TemporaryDirectory() as folder:
            sensor=FanSpeedSensor(bus,{'address':1,'register':0,'interval':5,'protocol_confirmed':False},Path(folder))
            row=sensor.poll()
            self.assertEqual(row['raw'],12)
            self.assertIsNone(row['value']);self.assertIsNone(row['unit'])
            self.assertEqual(row['quality'],'raw_unverified')

if __name__=='__main__':unittest.main()
