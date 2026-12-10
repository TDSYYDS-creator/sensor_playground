"""Immutable policy versions; validation and explicit confirmation before deployment."""
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import uuid
from sensor_platform.action_mapping import Action
from controllers import ManualController,RBCController,PIDController,MPCController,DRLController
from sensor_platform.platform_config import ROOT, utcnow
from sensor_platform.policy_worker import validate
from sensor_platform.room_environment import RoomEnvironment

BUILTINS={
    "RBC":RBCController,
    "PID":PIDController,
    "MPC":MPCController,
    "DRL":DRLController
}
TEMPLATE='''def decide(context):
    temperature = context["observation"]["air_temperature"]
    if temperature > context["parameters"]["target"]:
        return {"T_set": 21, "fan_level": "High", "ac_on": True, "ac_mode": "cool"}
    return {"T_set": 26, "fan_level": "Low", "ac_on": True, "ac_mode": "cool"}
'''

def run_restricted(source, context, timeout=2):
    env={k:v for k,v in os.environ.items() if k in ("SystemRoot","WINDIR")}
    try:
        run=subprocess.run([sys.executable,"-I",str(ROOT/"sensor_platform"/"policy_worker.py")],input=json.dumps({"source":source,"context":context},allow_nan=False),text=True,capture_output=True,timeout=timeout,env=env,cwd=ROOT,encoding="utf-8")
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Policy execution timeout") from exc
    try: result=json.loads(run.stdout)
    except ValueError as exc: raise ValueError("Policy worker failed") from exc
    if run.returncode or "error" in result:
        raise ValueError(result.get("error","Policy worker failed"))
    return Action.parse(result["result"])

class PolicyManager:
    def __init__(self, mapping, safety, logger):
        self.mapping,self.safety,self.logger=mapping,safety,logger
        self.root=ROOT/"runtime"/"policies"
        self.root.mkdir(parents=True,exist_ok=True)
        self.lock=threading.RLock()
        self.active_versions={}
        self.selected="Manual"
        self.controller=ManualController(mapping)
        self.parameters={"target":26}

    def identity(self, name):
        if not isinstance(name,str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,39}",name):
            raise ValueError("Invalid policy name")
        return name

    def version_path(self,name,version):
        self.identity(name)
        if not isinstance(version,str) or not re.fullmatch(r"[0-9a-f]{32}",version):
            raise ValueError("Invalid version")
        return self.root/name/(version+".json")

    def versions(self,name):
        self.identity(name)
        folder=self.root/name
        if not folder.exists(): return []
        return sorted([json.loads(p.read_text(encoding="utf-8")) for p in folder.glob("*.json")],key=lambda v:v["created_at"],reverse=True)

    def catalog(self):
        names=set(BUILTINS) | {p.name for p in self.root.iterdir() if p.is_dir()}
        return [{"name":n,"deployed":n in self.active_versions or (n in BUILTINS and BUILTINS[n].deployed),"version":self.active_versions.get(n,"builtin-1" if n in BUILTINS and BUILTINS[n].deployed else None),"versions":self.versions(n)} for n in sorted(names)]

    def source(self,name):
        self.identity(name)
        if name in self.active_versions:
            return json.loads(self.version_path(name,self.active_versions[name]).read_text(encoding="utf-8"))["source"]
        if name in BUILTINS:
            modules={"Manual":"manual","RBC":"rbc","PID":"pid","MPC":"mpc","DRL":"drl"}
            return (ROOT/"controllers"/(modules[name]+"_controller.py")).read_text(encoding="utf-8")
        return TEMPLATE

    def validate_version(self,source,parameters):
        validate(source)
        cases=[]
        for t in (18,23,26,29,36):
            ctx={"observation":{"air_temperature":t,"healthy":True},"history":[],"previous_action":asdict(Action()),"timestamp":utcnow().isoformat(),"parameters":parameters,"disturbances":{},"dt":300}
            action=run_restricted(source,ctx,self.safety.cfg["policy_timeout"])
            self.safety.validate(action)
            cases.append({"air_temperature":t,"action":asdict(action)})
        room=RoomEnvironment({"initial_temperature":29,"outdoor_temperature":33,"server_powers":[1800]*3,"cooling_capacity":10000,"air_capacity":180000,"wall_capacity":2400000})
        history=[]
        previous=Action()
        for _ in range(6):
            observation={**room.snapshot(),"healthy":True}
            ctx={"observation":observation,"history":history,"previous_action":asdict(previous),"timestamp":utcnow().isoformat(),"parameters":parameters,"disturbances":{},"dt":60}
            previous=run_restricted(source,ctx,self.safety.cfg["policy_timeout"])
            self.safety.validate(previous)
            room.apply(previous);room.advance(60)
            history.append(observation)
        return cases,{"steps":6,"duration_seconds":360,"final_air_temperature":room.air,"simulation_mode":"simulated"}

    def save(self,name,source,parameters):
        self.identity(name)
        if name in ("MPC","DRL"):
            raise ValueError("MPC/DRL reserved until a trusted solver/model adapter is implemented")
        if not isinstance(parameters,dict) or len(json.dumps(parameters,allow_nan=False))>8000:
            raise ValueError("Parameters must be a small JSON object")
        cases,rollout=self.validate_version(source,parameters)
        version=uuid.uuid4().hex
        data={"name":name,"version":version,"created_at":utcnow().isoformat(),"source":source,"parameters":parameters,"sha256":hashlib.sha256(source.encode()).hexdigest(),"validated":True,"validation_cases":cases,"closed_loop_validation":rollout,"simulation_mode":"simulated"}
        path=self.version_path(name,version)
        with self.lock:
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("x",encoding="utf-8") as f: json.dump(data,f,ensure_ascii=False,indent=2)
            self.logger.event("policy_version_saved",name=name,version=version)
        return data

    def deploy(self,name,version,confirmed=False):
        if name in ("MPC","DRL"):
            raise ValueError("MPC/DRL require a trusted implementation")
        if confirmed is not True:
            raise ValueError("Human confirmation required for deployment or rollback")
        data=json.loads(self.version_path(name,version).read_text(encoding="utf-8"))
        if not data["validated"] or hashlib.sha256(data["source"].encode()).hexdigest()!=data["sha256"]:
            raise ValueError("Version validation/hash mismatch")
        # Recheck against today's action/safety configuration before deployment.
        self.validate_version(data["source"],data["parameters"])
        with self.lock:
            previous=self.active_versions.get(name)
            self.active_versions[name]=version
            if self.selected==name: self.parameters=data["parameters"]
            self.logger.event("policy_deployed",name=name,version=version,previous=previous,confirmed=True)
        return data

    def select(self,name,parameters=None):
        if parameters is not None and (not isinstance(parameters,dict) or len(json.dumps(parameters,allow_nan=False))>8000):
            raise ValueError("Parameters must be a small finite JSON object")
        with self.lock:
            self.identity(name)
            if name not in self.active_versions:
                controller = ManualController if name == "Manual" else BUILTINS.get(name)
                if controller is None or not controller.deployed:
                    raise ValueError("Policy is not deployed")
                self.controller=controller(self.mapping)
            self.selected=name
            if name in self.active_versions:
                self.parameters=json.loads(self.version_path(name,self.active_versions[name]).read_text(encoding="utf-8"))["parameters"]
            else: self.parameters={"target":26}
            if parameters is not None:
                if not isinstance(parameters,dict): raise ValueError("Parameters must be an object")
                self.parameters=parameters
            self.logger.event("policy_switch",name=name,version=self.version)

    @property
    def version(self):
        return self.active_versions.get(self.selected,"builtin-1")

    def compute(self,context):
        with self.lock:
            context.parameters=self.parameters.copy()
            if self.selected in self.active_versions:
                data=json.loads(self.version_path(self.selected,self.version).read_text(encoding="utf-8"))
                payload=asdict(context)
                return run_restricted(data["source"],payload,self.safety.cfg["policy_timeout"])
            return self.controller.compute(context)
