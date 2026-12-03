"""Bounded end-to-end experiment through Node auth → Python → Modbus → RC room.
Run from project root. Uses alternate loopback ports, an isolated SQLite database, no real hardware.
"""
from copy import deepcopy
import csv
from datetime import datetime, timedelta, timezone
import http.cookiejar
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request,build_opener,HTTPCookieProcessor,urlopen

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from sensor_platform.platform_config import load_settings
from sensor_platform.policy_manager import TEMPLATE

def main():
    cfg=deepcopy(load_settings())
    cfg['sensors']['profile']='site' if '--site' in sys.argv else 'legacy'
    cfg["sensor_mode"]=cfg["ac_mode"]="simulation"
    cfg["cx_ir001"]["enabled"]=False
    cfg["fan_speed"]["enabled"]=False
    for key,port in [('sensors',11502),('ac',11503),('api',18765),('web',13000)]:cfg[key]['port']=port
    cfg['web']['host']='127.0.0.1'
    cfg['sampling_interval']=.3;cfg['control_interval']=.6
    cfg['simulation'].update(speed=60,tick=.05)
    cfg['safety'].update(min_action_interval=.05,min_on_off_interval=.05,stale_seconds=3)
    runtime=ROOT/'runtime';runtime.mkdir(exist_ok=True)
    cfg_path=runtime/'e2e_settings.json';cfg_path.write_text(json.dumps(cfg),encoding='utf-8')
    token,password=secrets.token_urlsafe(32),secrets.token_urlsafe(24)
    db_path=runtime/'e2e_platform.db'
    for suffix in ('','-wal','-shm'):
        try: (Path(str(db_path)+suffix)).unlink()
        except FileNotFoundError: pass
    env=os.environ.copy();env.update(PLAYGROUND_API_TOKEN=token,PLAYGROUND_WEB_PASSWORD=password,PLAYGROUND_CONFIG='runtime/e2e_settings.json',PLAYGROUND_DB_PATH=str(db_path),PYTHONUNBUFFERED='1')
    auth_dir=Path(tempfile.mkdtemp(prefix='e2e-auth-',dir=runtime))
    env['PLAYGROUND_USER_STORE']=str((auth_dir/'users.json').relative_to(ROOT))
    log_path=runtime/'e2e_process.log'
    children=[];checks=[];csrf='';run=None
    opener=build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def call(path,data=None):
        req=Request('http://127.0.0.1:13000/api'+path,data=None if data is None else json.dumps(data).encode(),headers={'Content-Type':'application/json','X-CSRF-Token':csrf})
        with opener.open(req,timeout=12) as response:return json.load(response)
    def check(name,condition):
        if not condition: raise AssertionError(name)
        checks.append(name);print('PASS',name,flush=True)
    try:
        with log_path.open('w',encoding='utf-8') as log:
            children.append(subprocess.Popen([sys.executable,'-u','-m','sensor_platform.platform_service','--config','runtime/e2e_settings.json'],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT))
            children.append(subprocess.Popen(['node',str(ROOT/'web/server.js')],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0))
            for _ in range(100):
                try:
                    with urlopen('http://127.0.0.1:13000/',timeout=.3):break
                except OSError:time.sleep(.1)
            try:call('/status');raise AssertionError('No auth accepted')
            except HTTPError as e:check('Anonymous control API rejected',e.code==401)
            csrf=call('/login',{'username':'admin','password':password})['csrf']
            member=call('/login',{'username':'TAN Disheng','password':'TDSTDS'})
            csrf=member['csrf']
            check('Named member receives HVAC and policy-deployment permissions',member['username']=='TAN Disheng' and member['permissions']['control'] and member['permissions']['deploy'])
            time.sleep(.5)
            status=call('/status');run=status['run']
            if cfg['sensors']['profile']=='site':
                check('Site registry exposes 51 points; 37 configured readings are simulated',len(status['points'])==51 and sum(p['quality']=='ok' for p in status['points'])==37)
                check('Preset PT100 channels produce values; unknown protocols remain empty',all(p['value'] is not None for p in status['points'] if p['sensor_id'].startswith('PT_')) and all(p['value'] is None for p in status['points'] if p['binding_status']=='protocol_pending'))
                point_history=call('/history?file=readings.csv&sensor_id=DEV_19&measurement=temperature&column=DEV_19&limit=10')['rows']
                check('Point history filters identity and measurement before limiting',bool(point_history) and all(r['SensorID']=='DEV_19' and r['Measurement']=='temperature' for r in point_history))
                (runtime/'site_status_fixture.json').write_text(json.dumps(status,ensure_ascii=False),encoding='utf-8')
            else:
                check('All 38 devices / 48 points polled over Modbus TCP',len(status['points'])==48 and len({p['sensor_id'] for p in status['points']})==38 and all(p['quality']=='ok' for p in status['points']))
            catalog=call('/catalog')
            keys=[item['key'] for group in catalog.get('groups',[]) for item in group.get('series',[])]
            check('Catalog exposes database time-series',len(keys)>0)
            now=datetime.now(timezone.utc)
            series=call('/series?'+urlencode({'from':(now-timedelta(minutes=10)).isoformat(),'to':now.isoformat(),'series':','.join(keys[:6])}))
            check('Series endpoint returns database points',bool(series.get('series')) and any(item.get('points') for item in series['series']))
            action={'T_set':28,'fan_level':'Low','ac_on':True,'ac_mode':'cool'}
            response=call('/manual',{'action':action});check('Node manual command acknowledged and simulated AC verified',response['execution_status']=='simulated_verified')
            from pymodbus.client import ModbusTcpClient
            ac=ModbusTcpClient('127.0.0.1',port=11503,timeout=.5)
            try:
                ac.connect()
                check('Remote, restore, rotation and all timer registers read back disabled',all(ac.read_holding_registers(a,count=1,device_id=1).registers==[0] for a in [0x73,0x43,0xb3,*range(0x44,0x64)]))
            finally:ac.close()
            time.sleep(2)
            warm=call('/status')['observation']
            action.update(T_set=20,fan_level='High');response=call('/manual',{'action':action});check('New cooling command succeeds',response['communication_success'])
            time.sleep(3)
            cool=call('/status')['observation']
            check('Increasing fan changes measured supply velocity',cool['supply_velocity']>warm['supply_velocity']+1)
            check('Stronger cooling changes room response',cool['air_temperature']<warm['air_temperature'])
            for name in ('RBC','PID'):
                call('/control',{'policy':name,'automatic':True,'parameters':{'target':26}})
                time.sleep(1.5)
                check(name+' active without restart',call('/status')['control']['policy']==name)
            for name in ('MPC','DRL'):
                try:call('/control',{'policy':name,'automatic':True});raise AssertionError(name+' unexpectedly activated')
                except HTTPError as e:check(name+' undeployed activation rejected',e.code==400)
            v1=call('/policies/save',{'name':'E2EPolicy','source':TEMPLATE,'parameters':{'target':26}})
            v2=call('/policies/save',{'name':'E2EPolicy','source':TEMPLATE.replace('21','22'),'parameters':{'target':26}})
            try:call('/policies/deploy',{'name':'E2EPolicy','version':v2['version']});raise AssertionError('No confirmation accepted')
            except HTTPError as e:check('Deployment requires human confirmation',e.code==400)
            call('/policies/deploy',{'name':'E2EPolicy','version':v2['version'],'confirmed':True})
            call('/control',{'policy':'E2EPolicy','automatic':True});time.sleep(.8)
            check('Validated policy activated',call('/status')['control']['version']==v2['version'])
            call('/policies/deploy',{'name':'E2EPolicy','version':v1['version'],'confirmed':True})
            check('Rollback while running',call('/status')['control']['version']==v1['version'])
            time.sleep(.2)
            invalid=call('/manual',{'action':{**action,'T_set':16}})
            check('Unsafe action rejected and logged',invalid['execution_status']=='rejected')
            call('/disturbances',{'server_powers':[2500,2300,2100],'outdoor_temperature':35,'door_open':True})
            call('/intervals',{'sampling_interval':.25,'control_interval':.5})
            check('Runtime independent intervals configurable',call('/status')['intervals']['sampling_interval']==.25)
            result=call('/align',{});check('Aligned dataset generated',result['rows']>10)
            actions=call('/history?file=actions.csv')['rows']
            check('Manual / RBC / PID requests all UTC logged',all(any(a['control_policy']==p for a in actions) for p in ('Manual','RBC','PID')) and all(a['requested_timestamp'].endswith('+00:00') for a in actions))
            rows=call('/history?file=aligned_dataset.csv')['rows']
            check('No future effective action in aligned dataset',all(not r['effective_timestamp'] or r['effective_timestamp']<=r['Timestamp'] for r in rows))
            check('All generated readings marked simulated',all(r['SimulationMode']=='simulated' for r in call('/history?file=readings.csv')['rows']))
            check('All runtime workers healthy',not call('/status')['worker_errors'])
            events=call('/history?file=control_events.csv')['rows']
            check('Control and deployment audit retain member identity',any(r['event']=='user_operation' and json.loads(r['details']).get('actor')=='TAN Disheng' for r in events))
            req=Request('http://127.0.0.1:13000/api/download?file=actions.csv')
            with opener.open(req) as response:check('Authenticated CSV download',response.read().startswith(b'action_id,'))
    finally:
        try:
            with urlopen(Request('http://127.0.0.1:18765/shutdown',data=b'{}',headers={'Authorization':'Bearer '+token}),timeout=2):pass
        except OSError:pass
        for child in children:
            try:child.wait(timeout=8 if child==children[0] else .5)
            except subprocess.TimeoutExpired:child.terminate();child.wait(timeout=5)
        report={'passed':len(checks),'checks':checks,'run':run,'simulation_mode':'simulated','log':str(log_path.relative_to(ROOT))}
        (runtime/'e2e_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
