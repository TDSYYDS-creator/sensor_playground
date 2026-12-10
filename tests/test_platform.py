import ast
from copy import deepcopy
import csv
from dataclasses import asdict,replace
from datetime import timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sensor_platform import config
from sensor_platform.ac_simulator import build_ac_context
from sensor_platform.action_mapping import Action,ActionMapping
from sensor_platform.action_logger import ActionLogger
from sensor_platform.alignment import align_rows
from sensor_platform.control_manager import ControlManager
from controllers import RBCController,PIDController,MPCController,DRLController
from controllers.base_controller import ControlInput
from sensor_platform.data_parser import decode_value
from sensor_platform.data_storage import CsvStorage
from sensor_platform.platform_config import ROOT,load_settings,utcnow,validate_settings
from sensor_platform.policy_manager import PolicyManager,TEMPLATE,run_restricted
from sensor_platform.policy_worker import validate
from sensor_platform.polling import build_read_plan
from sensor_platform.room_environment import RoomEnvironment
from sensor_platform.safety_manager import SafetyManager
from sensor_platform.sensor_simulator import build_context,update_registers
from sensor_platform.signal_generator import SignalGenerator,encode_registers

class CoreTests(unittest.TestCase):
    def setUp(self):
        self.cfg=load_settings("configs/settings.json")
        self.mapping=ActionMapping(self.cfg)
        folder=ROOT/'runtime'/'tests';folder.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=folder)
        self.path=Path(self.temp.name)
    def tearDown(self): self.temp.cleanup()

    def test_preserve_38_devices_48_measurements(self):
        self.assertEqual(len({p.sensor_id for p in config.active_measurements()}),38)
        self.assertEqual(len(config.active_measurements()),48)
        self.assertEqual(len(build_read_plan(config.active_measurements())),38)

    def test_multichannel_plan_and_register_roundtrip(self):
        points=[replace(p,slave_id=11,channel=p.slave_id-10,register_address=p.slave_id-11) if p.sensor_type=='pt100' else p for p in config.MEASUREMENTS]
        blocks=build_read_plan(config.active_measurements(points))
        self.assertEqual(len(blocks),28)
        self.assertEqual(next(b for b in blocks if b.slave_id==11).end,11)
        for kind,value in [('Int16',-12.3),('UInt16',12.3),('Float32',-1.234),('Int32',12345),('UInt32',12345)]:
            for byte in ('big','little'):
                for word in ('big','little'):
                    p=replace(points[0],data_type=kind,register_count=config.register_formats[kind][1],byte_order=byte,word_order=word)
                    self.assertAlmostEqual(decode_value(p,encode_registers(p,value)),value,places=3)

    def test_all_48_register_values_shared_environment(self):
        e=RoomEnvironment(self.cfg['simulation']);g=SignalGenerator(42,e)
        ctx=build_context(config.MEASUREMENTS)
        update_registers(ctx,config.MEASUREMENTS,g,0)
        for p in config.MEASUREMENTS:
            values=ctx[p.slave_id].getValues(p.function_code,p.register_address,p.register_count)
            self.assertAlmostEqual(decode_value(p,values),g.value(p,0),delta=max(.1,p.scale_factor))
        self.assertEqual(g.value(config.MEASUREMENTS[0],10),SignalGenerator(42,e).value(config.MEASUREMENTS[0],10))

    def test_capacity_and_mapping(self):
        self.assertEqual(self.mapping.resolve(Action(20,'Low')),(1,0x1100))
        self.assertEqual(self.mapping.resolve(Action(28,'High')),(27,0x111a))
        cfg=deepcopy(self.cfg);cfg['actions']['temperatures']=list(range(16,31))
        with self.assertRaisesRegex(ValueError,'capacity'): ActionMapping(cfg)

    def test_thermal_inertia_temperature_load_fan_power_door(self):
        def env(action,load=None,door=False):
            e=RoomEnvironment(self.cfg['simulation']);e.apply(action)
            if load: e.server_powers=load
            e.door_open=door;e.advance(600);return e
        low=env(Action(20,'High'));warm=env(Action(28,'High'))
        self.assertLess(low.air,warm.air)
        self.assertGreater(env(Action(20,'High')).velocity,env(Action(20,'Low')).velocity)
        self.assertGreater(warm.ac_power,0)
        self.assertGreater(env(Action(24,'High'),[3500]*3).air,env(Action(24,'High')).air)
        self.assertGreater(env(Action(24,'High'),door=True).air,env(Action(24,'High')).air)
        e=RoomEnvironment(self.cfg['simulation']);before=e.air;e.apply(Action(20,'High'));self.assertEqual(e.air,before);e.advance(1);self.assertLess(abs(e.air-before),.1)

    def test_ac_fc06_repeated_commands_and_read(self):
        from pymodbus.constants import ExcCodes
        e=RoomEnvironment(self.cfg['simulation']);d=build_ac_context(self.mapping,e)[1]
        self.assertIsNone(d.setValues(6,0x1100,[1]));self.assertEqual(e.action,Action(20,'Low'))
        d.setValues(6,0x111a,[1]);d.setValues(6,0x1100,[1]);self.assertEqual(e.action,Action(20,'Low'))
        self.assertEqual(d.getValues(3,0x1100,1),[1])
        self.assertEqual(d.setValues(16,0x1100,[1]),ExcCodes.ILLEGAL_FUNCTION)
        self.assertEqual(d.setValues(6,0x1100,[0]),ExcCodes.ILLEGAL_VALUE)
        self.assertEqual(d.setValues(6,0x9999,[1]),ExcCodes.ILLEGAL_ADDRESS)
        for reg in [0x73,0x43,0xb3,*range(0x44,0x64)]:
            self.assertIsNone(d.setValues(6,reg,[0]));self.assertEqual(d.getValues(3,reg,1),[0])
            self.assertEqual(d.setValues(6,reg,[1]),ExcCodes.ILLEGAL_VALUE)

    def test_rbc_pid_and_unavailable(self):
        ctx=ControlInput({'air_temperature':31},[],Action(),utcnow().isoformat(),dt=300)
        self.assertEqual(RBCController(self.mapping).compute(ctx),Action(21,'High'))
        pid=PIDController(self.mapping)
        for _ in range(100): self.mapping.resolve(pid.compute(ctx))
        self.assertLessEqual(abs(pid.integral),300)
        self.assertEqual(pid.compute(ctx).T_set,20)
        for cls in (MPCController,DRLController):
            with self.assertRaises(NotImplementedError): cls(self.mapping).compute(ctx)

    def test_rbc_uses_configured_actions_outside_deadband(self):
        previous = Action(25, "High")
        parameters = {
            "target": 26, "deadband": 0.5,
            "hot_temperature": 23, "hot_fan_level": "Medium",
            "cold_temperature": 28, "cold_fan_level": "Low",
        }
        context = ControlInput({"air_temperature": 28}, [], previous, utcnow().isoformat(), parameters=parameters)
        controller = RBCController(self.mapping)
        self.assertEqual(controller.compute(context), Action(23, "Medium"))
        context.observation["air_temperature"] = 24
        self.assertEqual(controller.compute(context), Action(28, "Low"))
        for temperature in (25.5, 26, 26.5):
            context.observation["air_temperature"] = temperature
            self.assertEqual(controller.compute(context), previous)

    def test_pid_uses_configured_target_and_fixed_fan(self):
        parameters = {"target": 26, "fan_level": "Low", "ki": 0}
        context = ControlInput({"air_temperature": 26}, [], Action(), utcnow().isoformat(), parameters=parameters)
        controller = PIDController(self.mapping)
        self.assertEqual(controller.compute(context), Action(26, "Low"))
        context.observation["air_temperature"] = 29
        self.assertEqual(controller.compute(context), Action(22, "Low"))

    def test_safety_invalid_timing_and_protection(self):
        s=SafetyManager(self.cfg['safety'],self.mapping)
        for a in [Action(19),Action(24,'invalid'),Action(float('nan')),{'T_set':24,'fan_level':'Low','ac_on':1,'ac_mode':'cool'}]:
            with self.assertRaises(ValueError): s.validate(a)
        s.committed(Action())
        with self.assertRaises(ValueError): s.check(Action(21,'High'))
        with self.assertRaises(ValueError): s.check(Action(ac_on=False),s.last_sent+4)
        self.assertEqual(s.protective_action({'healthy':False})[1],'sensor_fault_or_stale')
        self.assertEqual(s.protective_action({'healthy':True,'air_temperature':36})[1],'high_temperature')

    def managers(self):
        log=ActionLogger(self.path)
        safe=SafetyManager(self.cfg['safety'],self.mapping)
        safe.cfg={**safe.cfg,'min_action_interval':0,'min_on_off_interval':0}
        pol=PolicyManager(self.mapping,safe,log);pol.root=self.path/'policies';pol.root.mkdir()
        return log,safe,pol

    def test_policy_validation_deploy_rollback_and_worker_restriction(self):
        log,safe,p=self.managers()
        v1=p.save('TestPolicy',TEMPLATE,{'target':26});v2=p.save('TestPolicy',TEMPLATE.replace('21','22'),{'target':26})
        with self.assertRaises(ValueError):p.deploy('TestPolicy',v1['version'])
        p.deploy('TestPolicy',v2['version'],True);p.select('TestPolicy')
        ctx=ControlInput({'air_temperature':30},[],Action(),utcnow().isoformat())
        self.assertEqual(p.compute(ctx).T_set,22)
        p.deploy('TestPolicy',v1['version'],True);self.assertEqual(p.compute(ctx).T_set,21)
        self.assertEqual(len(p.versions('TestPolicy')),2)
        for name in ('MPC','DRL'):
            with self.assertRaises(ValueError): p.select(name)
            with self.assertRaises(ValueError): p.save(name,TEMPLATE,{'target':26})
        for code in ['import os\ndef decide(context): return {}','def decide(context):\n return open("secret")','def decide(context):\n return context.__class__','def decide(context):\n while True: pass','@bad\ndef decide(context): return {}','def decide(context):\n return "x" * 999999999999']:
            with self.assertRaises((ValueError,TypeError)):
                validate(code);run_restricted(code,{})
        with self.assertRaises(ValueError): p.save('../escape',TEMPLATE,{'target':26})

    def test_policy_timeout(self):
        import subprocess
        with patch('sensor_platform.policy_manager.subprocess.run',side_effect=subprocess.TimeoutExpired('worker',.01)):
            with self.assertRaisesRegex(ValueError,'timeout'): run_restricted(TEMPLATE,{},.01)

    def test_communication_failure_preserves_current_and_logs(self):
        log,safe,p=self.managers()
        class Driver:
            mapping=self.mapping
            def send(self,a):
                if a.T_set==21: raise OSError('link lost')
        m=ControlManager(Driver(),safe,p,log)
        result=m.request(Action(24),'local_manual');self.assertTrue(result['communication_success'])
        previous=m.current
        result=m.request(Action(21),'web_manual')
        self.assertFalse(result['communication_success']);self.assertEqual(result['effective_timestamp'],'');self.assertEqual(m.current,previous);self.assertTrue(m.uncertain)
        with (self.path/'actions.csv').open() as f: self.assertEqual(len(list(csv.DictReader(f))),2)

    def test_algorithm_fault_fallback_and_manual_override(self):
        log,safe,p=self.managers()
        class Driver:
            mapping=self.mapping
            def send(self,a): pass
        m=ControlManager(Driver(),safe,p,log);m.select('PID',{},True)
        with patch.object(p,'compute',side_effect=ValueError('model error')):m.tick({'healthy':True,'air_temperature':28},[],1)
        self.assertFalse(m.automatic);self.assertEqual(m.current,safe.fallback)
        result=m.manual(Action(),{'healthy':True,'air_temperature':28});self.assertTrue(m.manual_override)
        self.assertFalse(m.pending_fallback);self.assertEqual(result['control_policy'],'Manual')
        m.select('Manual',{},True);self.assertFalse(m.automatic)

    def test_backward_alignment_missing_stale_failed_action(self):
        t=utcnow()
        def reading(seconds,value='28',quality='ok'):
            return {'ReadTimestamp':(t+timedelta(seconds=seconds)).isoformat(),'Measurement':'temperature','Column':'Sensor_01','Value':value,'Quality':quality}
        def action(seconds,value,success=True):
            return {'effective_timestamp':(t+timedelta(seconds=seconds)).isoformat(),'T_set':value,'communication_success':success}
        rows=list(align_rows([reading(1),reading(4,'','timeout')],[action(2,20),action(3,21,False),action(9,27)], [t+timedelta(seconds=s) for s in (0,1,2,3,4,10)],3))
        self.assertEqual(rows[0]['temperature__Sensor_01'],'')
        self.assertEqual(rows[1]['T_set'],'')
        self.assertEqual(rows[2]['T_set'],20);self.assertEqual(rows[3]['T_set'],20)
        self.assertEqual(rows[4]['temperature__Sensor_01'],'');self.assertEqual(rows[4]['temperature__Sensor_01__quality'],'timeout')
        self.assertEqual(rows[-1]['T_set'],27)
        stale=list(align_rows([reading(1)],[],[t+timedelta(seconds=6)],3))[0]
        self.assertEqual(stale['temperature__Sensor_01__quality'],'stale')

    def test_csv_legacy_columns_and_read_times(self):
        from sensor_platform.data_parser import Reading
        s=CsvStorage(self.path,config.MEASUREMENTS);t=utcnow()
        s.append_cycle(t,[Reading(p,None if i==0 else 0,t+timedelta(microseconds=i),'timeout' if i==0 else 'ok') for i,p in enumerate(config.MEASUREMENTS)])
        with (s.run_dir/'temperature.csv').open(encoding='utf-8') as f:
            rows=list(csv.reader(f));self.assertEqual(rows[0],['Timestamp']+[p.column for p in config.MEASUREMENTS if p.measurement=='temperature']);self.assertEqual(rows[1][1],'')
        with (s.run_dir/'readings.csv').open(encoding='utf-8') as f:
            rows=list(csv.DictReader(f));self.assertEqual(len(rows),48);self.assertNotEqual(rows[0]['ReadTimestamp'],rows[-1]['ReadTimestamp']);self.assertEqual(rows[0]['SimulationMode'],'simulated')

    def test_legacy_ac_hardware_mode_is_rejected_and_simulation_stays_loopback(self):
        cfg=deepcopy(self.cfg);cfg['ac_mode']='hardware'
        with self.assertRaisesRegex(ValueError,'Invalid ac_mode'):validate_settings(cfg)
        cfg=deepcopy(self.cfg);cfg['ac']['host']='0.0.0.0'
        with self.assertRaises(ValueError):validate_settings(cfg)

    def test_actual_tcp_failure_is_not_effective_action(self):
        import socket
        from sensor_platform.ac_driver import ACDriver
        with socket.socket() as reservation:
            reservation.bind(('127.0.0.1',0))
            cfg=deepcopy(self.cfg);cfg['ac']['port']=reservation.getsockname()[1]
            log,safe,p=self.managers()
            driver=ACDriver(cfg,self.mapping)
            try:
                manager=ControlManager(driver,safe,p,log)
                result=manager.request(Action(),'local_manual')
                self.assertEqual(result['execution_status'],'uncertain')
                self.assertFalse(result['communication_success'])
                self.assertEqual(result['effective_timestamp'],'')
                self.assertIsNone(manager.current)
            finally:driver.close()

    def test_fallback_retries_after_rate_limit(self):
        log,safe,p=self.managers()
        class Driver:
            mapping=self.mapping
            def send(self,a):pass
        m=ControlManager(Driver(),safe,p,log)
        m.request(Action())
        safe.cfg['min_action_interval']=10
        m.select('PID',{},True)
        with patch.object(p,'compute',side_effect=ValueError('failed')):
            m.tick({'healthy':True,'air_temperature':28},[],1)
        self.assertTrue(m.pending_fallback)
        self.assertEqual(m.current,Action())
        safe.last_sent-=11
        m.tick({'healthy':True,'air_temperature':28},[],1)
        self.assertEqual(m.current,safe.fallback)
        self.assertFalse(m.pending_fallback)

if __name__=='__main__':unittest.main()
