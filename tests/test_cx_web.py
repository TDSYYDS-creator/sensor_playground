import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from sensor_platform.ac_control.cx_ir001 import crc16
from sensor_platform.ac_control.web_control import WebACControl
from sensor_platform.action_mapping import Action, ActionSpace
from sensor_platform.modbus_client import ModbusClient
from sensor_platform.platform_config import load_settings, validate_settings
from sensor_platform.platform_service import Runtime
from sensor_platform.rs485_bus import CollectorBusDevice


class Tests(unittest.TestCase):
    def setUp(self):
        self.device=Mock(last_tx=b'\x02\x06',last_rx=b'\x02\x06')
        self.factory=Mock(return_value=self.device)
        self.log=Mock()
        self.cx=WebACControl({'enabled':True,'serial_port':'COM7','baudrate':9600,'address':2},
                            {'min_temperature':20,'max_temperature':28,'min_action_interval':0,'min_on_off_interval':120},
                            self.log,self.factory)

    def test_lazy_and_status_do_not_open_serial(self):
        self.cx.status();self.factory.assert_not_called()

    def test_all_commands_reach_copied_driver(self):
        for command,value,method,expected in [('power','on','set_power',True),('temp',21,'set_temperature',21),
                ('fan','5','set_fan','5'),('fan','strong','set_fan','strong'),('fan','auto','set_fan','auto'),
                ('fan','quiet','set_fan','quiet'),('mode','heat','set_mode','heat'),('light','off','set_light',0)]:
            result=self.cx.execute({'command':command,'value':value})
            self.assertTrue(result['communication_success'])
            self.assertFalse(result['execution_verified'])
            getattr(self.device,method).assert_called_with(expected)
        self.factory.assert_called_once_with('COM7',9600,2,timeout=1)
        self.cx.close();self.device.close.assert_called_once()

    def test_validation_precedes_serial(self):
        for command,value in [('temp',100),('temp',True),('fan',9),('mode','invalid'),('light','bad'),('power',1),('unknown',0)]:
            with self.assertRaises(ValueError):self.cx.execute({'command':command,'value':value})
        self.factory.assert_not_called()

    def test_failure_closes_connection_and_is_uncertain(self):
        self.cx.execute({'command':'temp','value':24})
        self.device.set_fan.side_effect=TimeoutError('no response')
        result=self.cx.execute({'command':'fan','value':'1'})
        self.assertFalse(result['communication_success']);self.assertEqual(result['execution_status'],'uncertain')
        self.device.close.assert_called_once();self.assertIsNone(self.cx.device)

    def test_rate_limits(self):
        self.cx.execute({'command':'power','value':'on'})
        with self.assertRaises(ValueError):self.cx.execute({'command':'power','value':'off'})
        self.cx.safety['min_action_interval']=3
        with self.assertRaises(ValueError):self.cx.execute({'command':'fan','value':'5'})

    def test_disabled_never_opens(self):
        self.cx.cfg['enabled']=False
        with self.assertRaises(ValueError):self.cx.execute({'command':'power','value':'on'})
        self.factory.assert_not_called()

    def test_runtime_routes_and_automatic_rejected(self):
        runtime=Runtime.__new__(Runtime);runtime.cx=self.cx;runtime.control=Mock()
        runtime.policies=Mock(version="builtin-1", parameters={})
        runtime._switch_segment=Mock()
        result=runtime.post('/ac/manual',{'command':'temp','value':21})
        self.assertTrue(result['communication_success'])
        with self.assertRaises(ValueError):runtime.post('/manual',{'action':{}})
        with self.assertRaises(ValueError):runtime.post('/control',{'policy':'RBC','automatic':True})
        runtime.control.select.assert_not_called()

    def test_monitor_mode_rejects_all_air_conditioner_commands(self):
        runtime=Runtime.__new__(Runtime);runtime.monitor_only=True;runtime.control=Mock();runtime.cx=Mock()
        runtime.cx.cfg = {"enabled": False}
        for path in ("/manual", "/ac/manual", "/control"):
            with self.assertRaisesRegex(ValueError, "实测监测"):
                runtime.post(path,{})
        self.assertEqual(runtime.control.mock_calls,[])
        self.assertEqual(runtime.cx.mock_calls,[])

    def test_start_strategy_changes_only_the_control_interval(self):
        runtime = Runtime.__new__(Runtime)
        runtime.cx = self.cx
        runtime.cx.cfg["enabled"] = False
        runtime.environment = None
        runtime.control = Mock(automatic=True, lock=threading.RLock())
        runtime.cfg = {"sampling_interval": 5, "web_poll_interval": 2, "control_interval": 300}
        runtime.storage = Mock()
        runtime.logger = Mock()
        runtime.policies = Mock(selected="PID", version="builtin-1", parameters={"target": 26})
        runtime._switch_segment = Mock()
        request = {"policy": "PID", "parameters": {"target": 26}, "automatic": True}

        with self.assertRaisesRegex(ValueError, "Short intervals"):
            runtime.post("/control", {**request, "control_interval": 299})
        runtime.control.select.assert_not_called()
        runtime.post("/control", {**request, "control_interval": 600})

        self.assertEqual(runtime.cfg, {"sampling_interval": 5, "web_poll_interval": 2, "control_interval": 600})
        runtime.storage.save_snapshot.assert_called_once_with("config", runtime.cfg)
        runtime.control.select.assert_called_once_with("PID", {"target": 26}, True)
        self.factory.assert_not_called()

    def test_monitor_mode_routes_only_enabled_cx_manual_commands(self):
        runtime = Runtime.__new__(Runtime)
        runtime.monitor_only = True
        runtime.control = Mock()
        runtime.cx = self.cx
        runtime.policies = Mock(version="builtin-1", parameters={})
        runtime._switch_segment = Mock()
        result = runtime.post("/ac/manual", {"command": "power", "value": "on"})
        self.assertTrue(result["communication_success"])
        self.device.set_power.assert_called_once_with(True)
        for path in ("/manual", "/control"):
            with self.assertRaisesRegex(ValueError, "实测监测"):
                runtime.post(path, {})
        self.assertEqual(runtime.control.mock_calls, [])

    def test_monitor_configuration_reserves_shared_control_address(self):
        settings = load_settings("configs/settings.json")
        settings.update(sensor_mode="hardware", ac_mode="disabled")
        settings["cx_ir001"].update(enabled=True, serial_port=settings["sensors"]["serial_port"],
                                     baudrate=settings["sensors"]["baudrate"], address=1)
        validate_settings(settings)
        settings["cx_ir001"]["address"] = 2
        with self.assertRaisesRegex(ValueError, "installed control address"):
            validate_settings(settings)
        settings["cx_ir001"]["serial_port"] = settings["power_meters"]["serial_port"]
        with self.assertRaisesRegex(ValueError, "8E1 power meter port"):
            validate_settings(settings)

    def test_shared_cx_uses_collector_connection_and_restores_timeout(self):
        settings = load_settings("configs/settings.json")
        settings.update(sensor_mode="hardware", ac_mode="disabled")
        serial = Mock(baudrate=9600, timeout=0.8, write_timeout=None)
        reply = bytes.fromhex("01 03 02 00 01")
        serial.read.side_effect = [reply[:3], reply[3:] + crc16(reply)]
        with patch("sensor_platform.modbus_client.ModbusSerialClient") as connect:
            serial_client = connect.return_value
            serial_client.connected = True
            serial_client.socket = serial
            collector = ModbusClient(settings)
            device = CollectorBusDevice(collector, address=1, timeout=0.5)
            self.assertEqual(device.read_register(0x25), 1)
            self.assertEqual(serial.write.call_args.args[0][:-2], bytes.fromhex("01 03 00 25 00 01"))
            self.assertEqual((serial.timeout, serial.write_timeout), (0.8, None))
            device.close()
            serial_client.close.assert_not_called()

    def test_live_cx_runs_strategy_without_legacy_firmware_and_manual_takes_over(self):
        settings = load_settings("configs/settings.json")
        settings.update(sensor_mode="hardware", ac_mode="cx_ir001")
        del settings["ac"]
        settings["safety"]["min_action_interval"] = 0
        settings["cx_ir001"].update(enabled=True, serial_port=settings["sensors"]["serial_port"],
                                     baudrate=settings["sensors"]["baudrate"], address=1)
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"PLAYGROUND_DB_PATH": str(Path(directory) / "test.db")}):
                runtime = Runtime(validate_settings(settings))
            try:
                self.assertIs(type(runtime.mapping), ActionSpace)
                self.assertIs(runtime.driver, runtime.cx)
                runtime.cx.factory = self.factory
                runtime.post("/control", {"policy": "RBC", "automatic": False})
                self.factory.assert_not_called()
                with self.assertRaisesRegex(ValueError, "学习通道"):
                    runtime.post("/control", {"policy": "RBC", "automatic": True})
                runtime.cx.cfg["fan_levels"] = {"Low": "1", "Medium": "3", "High": "5"}
                runtime.post("/control", {"policy": "RBC", "automatic": True})
                with patch.object(runtime.policies, "compute", return_value=Action(24)), patch(
                    "sensor_platform.ac_control.web_control.time.sleep"
                ):
                    runtime.control.tick({"healthy": True, "air_temperature": 26}, [], 300)
                self.assertTrue(runtime.control.last_record["communication_success"])
                self.device.set_power.assert_called_once_with(True)
                self.device.set_fan.assert_called_once_with("3")
                self.device.set_temperature.assert_called_once_with(24)
                result = runtime.post("/ac/manual", {"command": "temp", "value": 25})
                self.assertTrue(result["communication_success"])
                self.assertFalse(runtime.control.automatic)
                self.assertTrue(runtime.control.manual_override)
                self.factory.assert_called_once()
            finally:
                runtime.cx.close()
                runtime.sensor_client.close()
                runtime.storage.close()


if __name__=='__main__':unittest.main()
