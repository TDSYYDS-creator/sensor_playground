"""Single serialized control owner: manual, algorithms, safety and fallback."""
from dataclasses import asdict
import threading
import time
from sensor_platform.action_mapping import Action
from controllers.base_controller import ControlInput
from sensor_platform.platform_config import utcnow

class ControlManager:
    def __init__(self,driver,safety,policies,logger,environment=None):
        self.driver,self.safety,self.policies,self.logger,self.environment=driver,safety,policies,logger,environment
        self.lock=threading.RLock()
        self.current=None
        self.last_record=None
        self.uncertain=False
        self.automatic=False
        self.manual_override=False
        self.last_auto=None
        self.pending_fallback=False

    def request(self,value,source="web_manual",protect=False):
        with self.lock:
            row={"requested_timestamp":utcnow().isoformat(),"control_policy":self.policies.selected,"policy_version":self.policies.version,"control_source":source,"communication_success":False,"execution_verified":False}
            if source in ("local_manual","web_manual"):
                row.update(control_policy="Manual",policy_version="builtin-1")
            if isinstance(value,Action): value=asdict(value)
            if isinstance(value,dict): row.update({k:v for k,v in value.items() if k in ("T_set","fan_level","ac_on","ac_mode")})
            try:
                action=self.safety.check(value)
                if self.current==action and not self.uncertain:
                    row["execution_status"]="held"
                else:
                    mapping = getattr(self.driver, "mapping", None)
                    if mapping is not None:
                        code, reg = mapping.resolve(action)
                        row.update(infrared_code_id=code, register_address=hex(reg))
                    row["sent_timestamp"] = utcnow().isoformat()
                    self.driver.send(action)
                    row.update(communication_success=True,acknowledged_timestamp=utcnow().isoformat())
                    if self.environment is not None:
                        actual=self.environment.snapshot()["action"]
                        verified=actual["ac_on"]==action.ac_on and (not action.ac_on or actual==asdict(action))
                        if not verified: raise OSError("Simulator did not apply acknowledged action")
                        row.update(effective_timestamp=utcnow().isoformat(),execution_status="simulated_verified",execution_verified=True)
                    else:
                        row.update(effective_timestamp=utcnow().isoformat(),execution_status="assumed_executed",execution_verified=False)
                    self.current=action
                    self.uncertain=False
                    self.safety.committed(action)
            except (ValueError,TypeError,KeyError) as exc:
                row.update(execution_status="rejected",error=str(exc))
                self.logger.event("action_rejected",source=source,error=str(exc))
            except Exception as exc:
                self.uncertain=True
                row.update(execution_status="uncertain",error=str(exc),effective_timestamp="")
                self.logger.event("communication_failure",source=source,error=str(exc))
            self.last_record=self.logger.action(row)
            return self.last_record

    def tick(self,observation,history,interval):
        with self.lock:
            action,reason=self.safety.protective_action(observation)
            if action is None and self.pending_fallback:
                action,reason=self.safety.fallback,"policy_failure_retry"
            if action is not None:
                if self.current!=action or self.uncertain:
                    now=time.monotonic()
                    if now-getattr(self,"last_protection_attempt",-1e9)>=max(1,self.safety.cfg["min_action_interval"]):
                        self.last_protection_attempt=now
                        self.logger.event("safety_protection",reason=reason)
                        self.request(action,"safety_protection",True)
                if self.current==action and not self.uncertain:
                    self.pending_fallback=False
                return
            if not self.automatic or self.manual_override or self.policies.selected=="Manual": return
            now=time.monotonic()
            if self.last_auto is not None and now-self.last_auto<interval: return
            dt=interval if self.last_auto is None else now-self.last_auto
            self.last_auto=now
            try:
                ctx=ControlInput(observation,history[-50:],self.current or Action(),utcnow().isoformat(),dt=dt)
                start=time.monotonic()
                action=self.policies.compute(ctx)
                if time.monotonic()-start>self.safety.cfg["policy_timeout"]:
                    raise ValueError("Controller timeout")
                self.safety.validate(action)
                self.request(action,"algorithm")
            except Exception as exc:
                self.automatic=False
                self.pending_fallback=True
                self.logger.event("policy_failure_fallback",error=str(exc))
                self.request(self.safety.fallback,"fault_fallback",True)

    def select(self,name,parameters,automatic):
        if type(automatic) is not bool: raise ValueError("automatic must be boolean")
        with self.lock:
            self.policies.select(name,parameters)
            self.automatic=automatic and name!="Manual"
            self.manual_override=False
            self.last_auto=None
            self.pending_fallback=False

    def manual(self,action,observation):
        with self.lock:
            self.manual_takeover()
            protective,reason=self.safety.protective_action(observation)
            if protective is not None:
                rejected=self.logger.action({"requested_timestamp":utcnow().isoformat(),**asdict(Action.parse(action)),"control_policy":self.policies.selected,"policy_version":self.policies.version,"control_source":"web_manual","communication_success":False,"execution_verified":False,"execution_status":"rejected","error":reason})
                self.request(protective,"safety_protection",True)
                return rejected
            result=self.request(action)
            if result["execution_status"] in ("held","simulated_verified","assumed_executed"):
                self.pending_fallback=False
            return result

    def manual_takeover(self):
        with self.lock:
            self.manual_override = True
            self.automatic = False
            self.logger.event("manual_takeover")
