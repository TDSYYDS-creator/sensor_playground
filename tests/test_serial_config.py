import json
import unittest
from unittest.mock import Mock, patch
from sensor_platform.ac_control.cx_ir001 import Controller, configured_port

class Tests(unittest.TestCase):
    def test_default_port_reads_settings(self):
        with patch('pathlib.Path.read_text',return_value=json.dumps({'cx_ir001':{'serial_port':'COM19'}})), \
                patch('serial.Serial') as serial:
            Controller()
            self.assertEqual(serial.call_args.args[0],'COM19')

    def test_legacy_port_key_is_still_accepted(self):
        with patch('pathlib.Path.read_text',return_value=json.dumps({'cx_ir001':{'port':'COM19'}})), \
                patch('serial.Serial') as serial:
            Controller()
            self.assertEqual(serial.call_args.args[0],'COM19')

    def test_explicit_override_is_preserved(self):
        with patch('sensor_platform.ac_control.cx_ir001.configured_port') as configured, patch('serial.Serial') as serial:
            Controller('COM20')
            configured.assert_not_called()
            self.assertEqual(serial.call_args.args[0],'COM20')

    def test_missing_setting_has_no_hardcoded_fallback(self):
        with patch('pathlib.Path.read_text',return_value='{}'):
            with self.assertRaisesRegex(ValueError,'cx_ir001.serial_port'):configured_port()

if __name__=='__main__':unittest.main()
