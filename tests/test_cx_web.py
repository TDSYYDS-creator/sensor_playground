import unittest
from unittest.mock import Mock
from sensor_platform.ac_control.web_control import WebACControl
from sensor_platform.platform_service import Runtime


class Tests(unittest.TestCase):
    def setUp(self):
        self.device=Mock(last_tx=b'\x02\x06',last_rx=b'\x02\x06')
        self.factory=Mock(return_value=self.device)
        self.log=Mock()
        self.cx=WebACControl({'enabled':True,'port':'COM7','baudrate':9600,'address':2},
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
        result=runtime.post('/ac/manual',{'command':'temp','value':21})
        self.assertTrue(result['communication_success'])
        with self.assertRaises(ValueError):runtime.post('/manual',{'action':{}})
        with self.assertRaises(ValueError):runtime.post('/control',{'policy':'RBC','automatic':True})
        runtime.control.select.assert_not_called()


if __name__=='__main__':unittest.main()
