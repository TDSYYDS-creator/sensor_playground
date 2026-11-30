"""Python runtime: shared simulator, independent collection/control/API workers."""
import argparse
import asyncio
from collections import deque
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import logging
import os
from pathlib import Path
import threading
import time
from urllib.parse import urlparse, parse_qs
from pymodbus.server import ModbusTcpServer
from sensor_platform import config
from sensor_platform.ac_driver import ACDriver
from sensor_platform.ac_control.web_control import WebACControl
from sensor_platform.rs485_bus import SharedBus
from sensor_platform.fan_speed.sensor import FanSpeedSensor
from sensor_platform.ac_simulator import build_ac_context
from sensor_platform.action_mapping import ActionMapping
from sensor_platform.action_logger import ActionLogger
from sensor_platform.alignment import build_dataset, read_csv
from sensor_platform.control_manager import ControlManager
from sensor_platform.data_storage import CsvStorage, MEASUREMENT_FILES
from sensor_platform.device_registry import DeviceRegistry
from sensor_platform.modbus_client import ModbusClient
from sensor_platform.platform_config import ROOT, load_settings, positive, utcnow
from sensor_platform.policy_manager import PolicyManager, TEMPLATE
from sensor_platform.polling import build_read_plan, poll_once
from sensor_platform.room_environment import RoomEnvironment
from sensor_platform.safety_manager import SafetyManager
from sensor_platform.sensor_simulator import build_context, update_registers
from sensor_platform.signal_generator import SignalGenerator

CSV_FILES=set(MEASUREMENT_FILES.values())|{"fan_speed_raw.csv","readings.csv","actions.csv","control_events.csv","aligned_dataset.csv"}

class Runtime:
    def __init__(self,cfg):
        self.cfg=cfg
        self.mapping=ActionMapping(cfg)
        self.environment=RoomEnvironment(cfg["simulation"]) if cfg["sensor_mode"]=="simulation" else None
        self.registry=DeviceRegistry() if cfg["sensors"].get("profile") == "site" else None
        self.points=self.registry.measurements(cfg["sensor_mode"]) if self.registry else config.active_measurements()
        self.data_lock=threading.RLock()
        self.align_lock=threading.Lock()
        self.state_lock=threading.RLock()
        self.stop=threading.Event()
        self.readings=[]
        self.history=deque(maxlen=2000)
        self.worker_errors={}
        self.storage=CsvStorage(config.output_dir,self.points,"simulated" if self.environment else "hardware")
        self.logger=ActionLogger(self.storage.run_dir,"simulated" if self.environment else "hardware")
        self.safety=SafetyManager(cfg["safety"],self.mapping)
        self.policies=PolicyManager(self.mapping,self.safety,self.logger)
        self.bus=SharedBus(cfg["cx_ir001"]) if cfg.get("fan_speed",{}).get("enabled") else None
        self.wind=FanSpeedSensor(self.bus,cfg["fan_speed"],self.storage.run_dir) if self.bus else None
        if self.bus:
            self.cx=WebACControl(cfg["cx_ir001"],cfg["safety"],self.logger,
                                 factory=lambda port,baud,address,timeout: self.bus.device(address))
        else:
            self.cx=WebACControl(cfg.get("cx_ir001", {}), cfg["safety"], self.logger)
        self.driver=ACDriver(cfg,self.mapping)
        self.control=ControlManager(self.driver,self.safety,self.policies,self.logger,self.environment)
        (self.storage.run_dir/"settings_snapshot.json").write_text(json.dumps(cfg,indent=2),encoding="utf-8")
        if self.registry:
            (self.storage.run_dir/"devices_snapshot.json").write_text(json.dumps(self.registry.data,ensure_ascii=False,indent=2),encoding="utf-8")
        (self.storage.run_dir/"action_mapping.json").write_text(json.dumps([{"T_set":t,"fan_level":f,"infrared_code_id":c,"register_address":hex(r),"simulation_mode":self.storage.simulation_mode} for (t,f),(c,r) in self.mapping.table.items()],indent=2),encoding="utf-8")
        self.logger.event("runtime_started",run=self.storage.run_dir.name)

    def observation(self):
        with self.state_lock:
            readings=list(self.readings)
        now=utcnow()
        def good(r):
            return r.quality=="ok" and r.value is not None and (now-r.read_at).total_seconds()<=self.cfg["safety"]["stale_seconds"]
        is_room=lambda p: p.role=="room" if self.registry else p.location=="房间空气"
        room=[r for r in readings if r.point.measurement=="temperature" and is_room(r.point)]
        expected=sum(p.measurement=="temperature" and is_room(p) for p in self.points)
        healthy=expected>0 and len(room)==expected and all(good(r) and -10<=r.value<=70 for r in room)
        def avg(measurement,where):
            values=[r.value for r in readings if r.point.measurement==measurement and where(r.point) and good(r)]
            return sum(values)/len(values) if values else None
        if self.registry:
            return {"timestamp":now.isoformat(),"healthy":healthy,
                    "air_temperature":avg("temperature",is_room), "humidity":avg("humidity",is_room),
                    "outdoor_temperature":avg("temperature",lambda p:p.role=="outdoor"),
                    "wall_temperature":avg("temperature",lambda p:p.role=="surface_temperature"),
                    "server_velocity":avg("velocity",lambda p:p.role.startswith("server_")),
                    "supply_temperature":avg("temperature",lambda p:p.role=="supply_temperature"),
                    "supply_velocity":avg("velocity",lambda p:p.role=="supply_velocity"),
                    "server_powers":[avg("power",lambda p,n=n:p.sensor_id==f"DEV_{n}") for n in range(10,14)],
                    "ac_power":avg("power",lambda p:p.role=="ac_power"),
                    "door_open":avg("door",lambda p:True),
                    "simulation_mode":"simulated" if self.environment else "hardware"}
        return {"timestamp":now.isoformat(),"healthy":healthy,
                "air_temperature":avg("temperature",lambda p:p.location=="房间空气"),
                "humidity":avg("humidity",lambda p:p.location=="房间空气"),
                "wall_temperature":avg("temperature",lambda p:p.sensor_type=="pt100"),
                "server_velocity":avg("velocity",lambda p:p.location=="GPU服务器"),
                "supply_temperature":avg("temperature",lambda p:p.sensor_id in ("Sensor_08","Sensor_10")),
                "supply_velocity":avg("velocity",lambda p:p.location=="空调出风口"),
                "server_powers":[avg("power",lambda p,n=n:p.sensor_id==f"Sensor_{n}") for n in (34,35,36)],
                "ac_power":avg("power",lambda p:p.sensor_id=="Sensor_37"),
                "door_open":avg("door",lambda p:True),"simulation_mode":"simulated" if self.environment else "hardware"}

    def sample_loop(self):
        client=ModbusClient(self.cfg)
        plan=build_read_plan(self.points)
        deadline=time.monotonic()
        try:
            while not self.stop.is_set():
                if self.stop.wait(max(0,deadline-time.monotonic())): break
                timestamp=utcnow()
                readings,failed=poll_once(client,plan)
                with self.data_lock: self.storage.append_cycle(timestamp,readings)
                with self.state_lock:
                    self.readings=readings
                    self.history.append(self.observation())
                if failed: self.logger.event("sensor_communication_failure",slaves=sorted(failed))
                interval=self.cfg["sampling_interval"]
                deadline+=interval
                if deadline<time.monotonic(): deadline=time.monotonic()+interval
        finally: client.close()

    def control_loop(self):
        while not self.stop.wait(0.2):
            with self.state_lock: history=list(self.history)
            if not self.cx.cfg.get("enabled"):
                self.control.tick(self.observation(),history,self.cfg["control_interval"])

    def align(self):
        with self.align_lock:
            with self.data_lock, self.logger.lock:
                readings=read_csv(self.storage.run_dir/"readings.csv")
                actions=read_csv(self.storage.run_dir/"actions.csv")
            # Keep the potentially long grid calculation outside collection/action locks.
            return build_dataset(self.storage.run_dir,self.cfg["sampling_interval"],self.cfg["safety"]["stale_seconds"],readings,actions)

    def align_loop(self):
        while not self.stop.wait(5): self.align()

    def worker(self,name,target):
        try: target()
        except Exception as exc:
            logging.exception("Worker failed: %s",name)
            self.worker_errors[name]=str(exc)
            self.logger.event("worker_failure",worker=name,error=str(exc))

    def status(self):
        obs=self.observation()
        with self.state_lock:
            points=[{"sensor_id":r.point.sensor_id,"measurement":r.point.measurement,"column":r.point.column,"location":r.point.location,"unit":r.point.unit,"value":r.value,"quality":r.quality if (utcnow()-r.read_at).total_seconds()<=self.cfg["safety"]["stale_seconds"] else "stale","read_at":r.read_at.isoformat(),"slave_id":r.point.slave_id} for r in self.readings]
            if self.registry:
                points=self.registry.status(self.readings,self.cfg["sensor_mode"],self.cfg["safety"]["stale_seconds"],utcnow())
        with self.control.lock:
            return {"observation":obs,"points":points,"history":list(self.history)[-300:],"run":self.storage.run_dir.name,
                    "control":{"policy":self.policies.selected,"version":self.policies.version,"parameters":self.policies.parameters,"automatic":self.control.automatic,"manual_override":self.control.manual_override,"action":asdict(self.control.current) if self.control.current else None,"uncertain":self.control.uncertain,"last_record":self.control.last_record},
                    "intervals":{"sampling_interval":self.cfg["sampling_interval"],"control_interval":self.cfg["control_interval"]},
                    "cx_ir001":self.cx.status(),
                    "sensor_mode":self.cfg["sensor_mode"],
                    "sensor_profile":self.cfg["sensors"].get("profile","legacy"),
                    "stale_seconds":self.cfg["safety"]["stale_seconds"],
                    "fan_speed":self.wind.status() if self.wind else {"enabled":False},
                    "actions":{"temperatures":self.mapping.temperatures,"fans":self.mapping.fans},"worker_errors":self.worker_errors}

    def file_path(self,name,run=None):
        if name not in CSV_FILES: raise ValueError("CSV file not allowed")
        folder=self.storage.run_dir if not run else (config.output_dir/run).resolve()
        if folder.parent!=config.output_dir.resolve() or not folder.is_dir(): raise ValueError("Invalid experiment")
        path=(folder/name).resolve()
        if path.parent!=folder.resolve(): raise ValueError("Invalid file")
        return path

    def post(self,path,data):
        c=self.control
        if path=="/ac/manual":
            return self.cx.execute(data)
        if path=="/manual":
            if self.cx.cfg.get("enabled"): raise ValueError("请使用真实空调手动控制面板")
            return c.manual(data["action"],self.observation())
        if path=="/control":
            if self.cx.cfg.get("enabled") and data.get("automatic"):
                raise ValueError("CX-IR001 当前为手动接入，尚未启用自动控制")
            c.select(data["policy"],data.get("parameters"),data.get("automatic",False))
            return {"policy":self.policies.selected,"version":self.policies.version}
        if path=="/intervals":
            sampling=positive(data["sampling_interval"],"sampling_interval",0.1)
            control=positive(data["control_interval"],"control_interval",0.1)
            if not self.environment and control<300: raise ValueError("Short intervals only permitted in simulation")
            self.cfg.update(sampling_interval=sampling,control_interval=control)
            self.logger.event("intervals_changed",sampling=sampling,control=control)
            return self.status()["intervals"]
        if path=="/policies/save":
            return self.policies.save(data["name"],data["source"],data.get("parameters",{}))
        if path=="/policies/deploy":
            with c.lock: return self.policies.deploy(data["name"],data["version"],data.get("confirmed",False))
        if path=="/policies/deactivate":
            with c.lock:
                c.select("Manual",{},False)
                self.logger.event("policy_deactivated",name=data.get("name"))
            return {"policy":"Manual"}
        if path=="/align": return {"rows":self.align()}
        if path=="/disturbances":
            if not self.environment: raise ValueError("Virtual disturbances only")
            e=self.environment
            powers=data.get("server_powers",e.server_powers)
            if not isinstance(powers,list) or len(powers)!=3: raise ValueError("Three server powers required")
            for p in powers: positive(p,"server_power",0,10000)
            outdoor=positive(data.get("outdoor_temperature",e.outdoor),"outdoor_temperature",0,60)
            door=data.get("door_open",e.door_open)
            if type(door) is not bool: raise ValueError("Door must be boolean")
            with e.lock: e.server_powers=list(powers); e.outdoor=outdoor; e.door_open=door
            self.logger.event("simulated_disturbance",**data)
            return e.snapshot()
        if path=="/audit":
            self.logger.event("web_audit",operation=str(data.get("operation",""))[:100],actor=str(data.get("actor",""))[:100],target=str(data.get("target",""))[:100])
            return {"ok":True}
        if path=="/shutdown":
            self.logger.event("runtime_shutdown_requested")
            self.stop.set()
            return {"ok":True}
        raise ValueError("Unknown endpoint")

def handler_for(runtime,token):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def reply(self,status,data,content_type="application/json"):
            body=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False,allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type",content_type)
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            self.wfile.write(body)
        def do_GET(self):
            if not hmac.compare_digest(self.headers.get("Authorization",""),"Bearer "+token):
                self.reply(401,{"error":"Authentication required"}); return
            try:
                url=urlparse(self.path); q=parse_qs(url.query)
                if url.path=="/status": result=runtime.status()
                elif url.path=="/policies": result={"policies":runtime.policies.catalog(),"template":TEMPLATE}
                elif url.path=="/policies/source": result={"source":runtime.policies.source(q.get("name",["RBC"])[0])}
                elif url.path=="/runs": result={"runs":sorted([p.name for p in config.output_dir.iterdir() if p.is_dir()],reverse=True)}
                elif url.path in ("/history","/download"):
                    name=q.get("file",["actions.csv"])[0]
                    path=runtime.file_path(name,q.get("run",[None])[0])
                    if url.path=="/download":
                        self.reply(200,path.read_bytes(),"text/csv; charset=utf-8"); return
                    rows=read_csv(path)
                    if name=="readings.csv":
                        for key,column in (("sensor_id","SensorID"),("measurement","Measurement"),("column","Column")):
                            if key in q: rows=[r for r in rows if r.get(column)==q[key][0]]
                    result={"rows":rows[-min(2000,max(1,int(q.get("limit",[300])[0]))):]}
                else: self.reply(404,{"error":"Not found"}); return
                self.reply(200,result)
            except (ValueError,KeyError,FileNotFoundError) as exc: self.reply(400,{"error":str(exc)})
        def do_POST(self):
            if not hmac.compare_digest(self.headers.get("Authorization",""),"Bearer "+token):
                self.reply(401,{"error":"Authentication required"}); return
            try:
                length=int(self.headers.get("Content-Length","0"))
                if not 0<length<=100000: raise ValueError("Invalid payload size")
                data=json.loads(self.rfile.read(length))
                if not isinstance(data,dict): raise ValueError("JSON object required")
                result=runtime.post(urlparse(self.path).path,data)
                from urllib.parse import unquote
                actor=unquote(self.headers.get("X-Playground-Actor",""))[:100]
                if actor:
                    self_event={"actor":actor,"role":self.headers.get("X-Playground-Role","")[:30],"path":urlparse(self.path).path}
                    if isinstance(result,dict) and result.get("action_id"):self_event["action_id"]=result["action_id"]
                    runtime.logger.event("user_operation",**self_event)
                self.reply(200,result)
            except (ValueError,TypeError,KeyError,OSError) as exc: self.reply(400,{"error":str(exc)})
            except Exception as exc:
                logging.exception("API request failed")
                self.reply(500,{"error":"Internal request failure; see service log"})
    return Handler

async def serve(cfg):
    token=os.environ.get("PLAYGROUND_API_TOKEN","")
    if len(token)<24: raise ValueError("Launcher must supply a private API token")
    runtime=Runtime(cfg)
    servers=[]
    threads=[]
    api=None
    try:
        if runtime.environment:
            sensor_context=build_context(runtime.points)
            generator=SignalGenerator(cfg["simulation"]["seed"],runtime.environment)
            update_registers(sensor_context,runtime.points,generator,0)
            for context,endpoint in ((sensor_context,cfg["sensors"]),(build_ac_context(runtime.mapping,runtime.environment,cfg["ac"]["slave_id"]),cfg["ac"])):
                server=ModbusTcpServer(context,address=(endpoint["host"],endpoint["port"]))
                servers.append(server)
                await server.serve_forever(background=True)
        api=ThreadingHTTPServer((cfg["api"]["host"],cfg["api"]["port"]),handler_for(runtime,token))
        api.daemon_threads=True
        targets=[("sampling",runtime.sample_loop),("control",runtime.control_loop),("alignment",runtime.align_loop),("api",api.serve_forever)]
        if runtime.wind: targets.append(("fan_speed",lambda: runtime.wind.run(runtime.stop)))
        for name,target in targets:
            t=threading.Thread(target=runtime.worker,args=(name,target),name=name,daemon=True)
            threads.append(t); t.start()
        print(f"Python service ready; run={runtime.storage.run_dir.name}",flush=True)
        tick=cfg["simulation"]["tick"]
        step=0
        while not runtime.stop.is_set():
            await asyncio.sleep(tick)
            if runtime.environment:
                runtime.environment.advance(tick*cfg["simulation"]["speed"])
                step+=1
                update_registers(sensor_context,runtime.points,generator,step)
    finally:
        runtime.stop.set()
        if api: await asyncio.to_thread(api.shutdown); api.server_close()
        for t in threads: await asyncio.to_thread(t.join,3)
        runtime.cx.close()
        if runtime.bus: runtime.bus.close()
        runtime.driver.close()
        runtime.align()
        runtime.logger.event("runtime_stopped")
        for server in servers: await server.shutdown()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--config",default="configs/settings.json")
    args=parser.parse_args()
    config.log_dir.mkdir(exist_ok=True)
    logging.basicConfig(filename=config.log_dir/"platform.log",encoding="utf-8",level=logging.INFO)
    try: asyncio.run(serve(load_settings(args.config)))
    except KeyboardInterrupt: pass

if __name__=="__main__": 
    main()
