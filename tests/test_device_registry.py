from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from sensor_platform.device_registry import DeviceRegistry
from sensor_platform.data_parser import decode_value, SensorFault
from sensor_platform.data_storage import CsvStorage
from sensor_platform.alignment import read_csv
from sensor_platform.polling import build_read_plan, poll_once
from sensor_platform.platform_config import load_settings, utcnow, validate_settings
from sensor_platform.platform_service import Runtime
from sensor_platform.room_environment import RoomEnvironment
from sensor_platform.sensor_simulator import build_context, update_registers
from sensor_platform.signal_generator import SignalGenerator, encode_registers
from sensor_platform.modbus_client import ModbusClient


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = DeviceRegistry()

    def bound_registry(self):
        data = deepcopy(self.registry.data)
        for p in data['probes']:
            n = int(p['id'].split('_')[1])
            p.update(channel=n if n <= 10 else n - 10, installed=True)
        return DeviceRegistry(data)

    def test_sheet_addresses_and_user_module_assignment(self):
        self.assertEqual({d['address'] for d in self.registry.devices.values()}, set(range(1,31)))
        self.assertEqual({p['module_id'] for p in self.registry.data['probes'][:10]}, {'DEV_26'})
        self.assertEqual({p['module_id'] for p in self.registry.data['probes'][10:]}, {'DEV_25'})
        self.assertEqual(
            [p['channel'] for p in self.registry.data['probes']],
            [*range(1,11),*range(1,9)],
        )
        points = self.registry.measurements('simulation')
        self.assertEqual(len(points),37)
        self.assertEqual({p.slave_id for p in points},set(range(2,9))|set(range(19,27)))
        self.assertEqual({p.slave_id for p in self.registry.measurements('hardware')},{2,3,19})

    def test_manual_examples_and_fault_do_not_pollute_csv(self):
        points = self.bound_registry().measurements('simulation')
        temp = next(p for p in points if p.sensor_id=='DEV_19' and p.measurement=='temperature')
        humidity = next(p for p in points if p.sensor_id=='DEV_19' and p.measurement=='humidity')
        self.assertEqual((humidity.register_address,temp.register_address),(0,1))
        self.assertAlmostEqual(decode_value(temp,[0xFF9B]),-10.1)
        self.assertAlmostEqual(decode_value(humidity,[0x0292]),65.8)
        wind = next(p for p in points if p.sensor_id=='DEV_02')
        self.assertAlmostEqual(decode_value(wind,[0x006C]),10.8)
        pt = next(p for p in points if p.sensor_id=='PT_01')
        self.assertEqual((pt.slave_id,pt.function_code,pt.register_address),(26,4,0))
        for raw,value in [(0x01F4,50),(0x81F4,-50),(0x8000,0),(0,0)]:
            self.assertEqual(decode_value(pt,[raw]),value)
            self.assertEqual(decode_value(pt,encode_registers(pt,value)),value)
        with self.assertRaises(SensorFault): decode_value(pt,[0xFFFF])
        class Client:
            def read_registers(self,*args): return [0xFFFF]
        readings,failed=poll_once(Client(),build_read_plan([pt]))
        self.assertEqual(failed,set())
        self.assertEqual(readings[0].quality,'sensor_fault')
        self.assertIsNone(readings[0].value)
        with tempfile.TemporaryDirectory() as folder:
            storage=CsvStorage(Path(folder),[pt]);storage.append_cycle(utcnow(),readings)
            self.assertEqual(read_csv(storage.run_dir/'readings.csv')[0]['Value'],'')

    def test_module_channel_validation_and_read_plan(self):
        registry=self.bound_registry()
        blocks=build_read_plan(registry.measurements('simulation'))
        self.assertEqual([(b.slave_id,b.function_code,b.start,b.end) for b in blocks if b.slave_id>=25],[(25,4,0,8),(26,4,0,10)])
        for channel in (0,17,True):
            data=deepcopy(registry.data);data['probes'][0]['channel']=channel
            with self.assertRaises(ValueError):DeviceRegistry(data)
        data=deepcopy(registry.data);data['probes'][1]['channel']=1
        with self.assertRaisesRegex(ValueError,'同一个'):DeviceRegistry(data)

    def test_pending_points_never_gain_simulated_values(self):
        rows=self.registry.status([], 'simulation',20,utcnow())
        self.assertEqual(sum(p['quality']=='channel_pending' for p in rows),0)
        self.assertEqual(sum(p['binding_status']=='ready' for p in rows),37)
        self.assertTrue(all(p['value'] is None for p in rows))
        self.assertTrue(all(p['quality']=='protocol_pending' for p in rows if p['measurement'] in ('power','door','co2','illuminance')))

    def test_registry_simulator_parser_and_stale_status(self):
        registry=self.bound_registry();points=registry.measurements('simulation')
        environment=RoomEnvironment(load_settings()['simulation'])
        context=build_context(points);update_registers(context,points,SignalGenerator(42,environment),0)
        class Client:
            def read_registers(self,slave,fc,start,count):return context[slave].getValues(fc,start,count)
        readings,failed=poll_once(Client(),build_read_plan(points))
        self.assertFalse(failed);self.assertTrue(all(r.quality=='ok' for r in readings))
        runtime=Runtime.__new__(Runtime)
        import threading
        runtime.state_lock=threading.RLock();runtime.readings=readings;runtime.registry=registry
        runtime.points=points;runtime.cfg=load_settings();runtime.environment=environment
        obs=runtime.observation()
        self.assertTrue(obs['healthy'])
        self.assertGreater(obs['outdoor_temperature'],obs['air_temperature']+3)
        self.assertEqual(obs['server_powers'],[None]*4)
        rows=registry.status(readings,'simulation',20,utcnow()+timedelta(seconds=21))
        self.assertTrue(all(p['value'] is None for p in rows))
        self.assertTrue(all(p['quality']=='stale' for p in rows if p['binding_status']=='ready'))

    def test_serial_uses_settings_and_paces_reads(self):
        cfg=load_settings();cfg['sensor_mode']='hardware';cfg['sensors']['serial_port']='COM77'
        with patch('sensor_platform.platform_config.hardware_gate'),patch('sensor_platform.modbus_client.ModbusSerialClient') as serial:
            client=ModbusClient(cfg)
            self.assertEqual(serial.call_args.args[0],'COM77')
            self.assertEqual(serial.call_args.kwargs['timeout'],1)
            serial.return_value.read_holding_registers.return_value.isError.return_value=False
            serial.return_value.read_holding_registers.return_value.function_code=3
            serial.return_value.read_holding_registers.return_value.registers=[108]
            with patch('sensor_platform.modbus_client.time.monotonic',return_value=10),patch('sensor_platform.modbus_client.time.sleep') as sleep:
                client.last_finished=10
                self.assertEqual(client.read_registers(2,3,0,1),[108]);sleep.assert_called_with(.25)

    def test_site_rejects_duplicate_serial_workers(self):
        cfg=load_settings();cfg['fan_speed']['enabled']=True
        with self.assertRaisesRegex(ValueError,'legacy fan_speed'):validate_settings(cfg)


if __name__=='__main__':unittest.main()
