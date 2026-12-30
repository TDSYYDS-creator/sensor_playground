"""Python runtime: shared simulator, independent collection/control/API workers."""
import argparse
import asyncio
from collections import deque
import csv
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import io
import json
import logging
import math
import os
from pathlib import Path
import threading
import time
from urllib.parse import urlparse, parse_qs
from pymodbus.server import ModbusTcpServer
from Servers.telemetry import LOG_PATH, simulated_sample
from sensor_platform import config
from sensor_platform.ac_driver import ACDriver
from sensor_platform.ac_control.cx_ir001 import serial_port
from sensor_platform.ac_control.web_control import WebACControl
from sensor_platform.rs485_bus import CollectorBusDevice, SharedBus
from sensor_platform.fan_speed.sensor import FanSpeedSensor
from sensor_platform.ac_simulator import build_ac_context
from sensor_platform.action_mapping import ActionMapping, ActionSpace
from sensor_platform.action_logger import DatabaseActionLogger
from sensor_platform.control_manager import ControlManager
from sensor_platform.data_storage import MEASUREMENT_FILES
from sensor_platform.device_registry import DeviceRegistry
from sensor_platform.energy_simulator import simulated_energy
from sensor_platform.platform_storage import PlatformStorage
from sensor_platform.modbus_client import ModbusClient
from sensor_platform.platform_config import DEFAULT_CONFIG, ROOT, load_settings, positive, utcnow
from sensor_platform.policy_manager import PolicyManager, TEMPLATE
from sensor_platform.polling import PollGuard, build_read_plan, poll_once
from sensor_platform.room_environment import RoomEnvironment
from sensor_platform.safety_manager import SafetyManager
from sensor_platform.server_metrics import read_samples
from sensor_platform.sensor_simulator import build_context, update_registers
from sensor_platform.signal_generator import SignalGenerator
from sensor_platform.thermal_alarms import evaluate_server_alarms

CSV_FILES=set(MEASUREMENT_FILES.values())|{"fan_speed_raw.csv","readings.csv","actions.csv","control_events.csv","aligned_dataset.csv"}
MAX_SERIES_POINTS=800

class Runtime:
    def __init__(self,cfg):
        self.cfg=cfg
        self.monitor_only=cfg["ac_mode"]=="disabled"
        self.cx_mode = cfg["ac_mode"] == "cx_ir001"
        site_ac = self.monitor_only or self.cx_mode
        self.mapping = ActionSpace(cfg) if site_ac else ActionMapping(cfg)
        self.environment=RoomEnvironment(cfg["simulation"]) if cfg["sensor_mode"]=="simulation" else None
        self.fallback_environment=RoomEnvironment(cfg["simulation"]) if site_ac else None
        self.registry=DeviceRegistry() if cfg["sensors"].get("profile") == "site" else None
        self.points=self.registry.measurements(cfg["sensor_mode"]) if self.registry else config.active_measurements()
        self.data_lock=threading.RLock()
        self.align_lock=threading.Lock()
        self.state_lock=threading.RLock()
        self.stop=threading.Event()
        self.readings=[]
        self.history=deque(maxlen=2000)
        self.worker_errors={}
        mode="simulated" if self.environment else "hardware"
        self.storage=PlatformStorage(simulation_mode=mode)
        self.config_hash=self.storage.save_snapshot("config",cfg)
        self.device_hash=self.storage.save_snapshot("devices",self.registry.data) if self.registry else None
        if isinstance(self.mapping, ActionMapping):
            self.storage.save_snapshot("action_mapping",[
                {"T_set":t,"fan_level":f,"infrared_code_id":c,"register_address":hex(r),"simulation_mode":mode}
                for (t,f),(c,r) in self.mapping.table.items()
            ])
        self.data_dir=self.storage.db_path.parent
        self.logger=DatabaseActionLogger(self.storage,mode)
        self.safety=SafetyManager(cfg["safety"],self.mapping)
        self.policies=PolicyManager(self.mapping,self.safety,self.logger)
        cx = cfg.get("cx_ir001", {})
        shared_cx = (
            site_ac and cx.get("enabled") is True
            and serial_port(cx).casefold() == cfg["sensors"]["serial_port"].casefold()
        )
        self.sensor_client = ModbusClient(cfg) if shared_cx else None
        self.bus=SharedBus(cx) if cfg.get("fan_speed",{}).get("enabled") else None
        self.wind=FanSpeedSensor(self.bus,cfg["fan_speed"],self.data_dir) if self.bus else None
        if self.sensor_client is not None:
            self.cx = WebACControl(cx, cfg["safety"], self.logger,
                                   factory=lambda port, baud, address, timeout: CollectorBusDevice(
                                       self.sensor_client, address, timeout))
        elif self.bus:
            self.cx=WebACControl(cx,cfg["safety"],self.logger,
                                 factory=lambda port,baud,address,timeout: self.bus.device(address))
        else:
            self.cx=WebACControl(cx, cfg["safety"], self.logger)
        if self.cx_mode:
            self.driver = self.cx
        else:
            self.driver = None if self.monitor_only else ACDriver(cfg, self.mapping)
        self.control=ControlManager(self.driver,self.safety,self.policies,self.logger,self.environment)
        self.active_mode="manual"
        self.active_policy_id="Manual"
        self.active_policy_version=self.policies.version
        self.active_parameters={}
        self._switch_segment("manual","Manual",self.policies.version,{})
        self.logger.event("runtime_started",segment_id=self.storage.segment_id)

    def _switch_segment(self,mode,policy_id,policy_version,parameters):
        self.active_mode=mode or "manual"
        self.active_policy_id=policy_id or "Manual"
        self.active_policy_version=policy_version or ""
        self.active_parameters=dict(parameters or {})
        return self.storage.ensure_segment(
            self.active_mode,self.active_policy_id,self.active_policy_version,
            self.active_parameters,config_hash=self.config_hash,device_hash=self.device_hash,
        )

    def _validated_control_interval(self, value):
        interval = positive(value, "control_interval", 0.1)
        if not self.environment and interval < 300:
            raise ValueError("Short intervals only permitted in simulation")
        return interval

    def energy_telemetry(self, readings=None, display_fallback=False):
        now=utcnow()
        readings=list(self.readings if readings is None else readings)

        def point_value(sensor_id,measurement):
            for r in readings:
                p=r.point
                if (p.sensor_id==sensor_id and p.measurement==measurement and r.quality=="ok"
                        and r.value is not None and (now-r.read_at).total_seconds()<=self.cfg["safety"]["stale_seconds"]):
                    return r.value
            return None

        lab_temperature=point_value("DEV_19","temperature")
        lab_humidity=point_value("DEV_19","humidity")
        co2=point_value("DEV_28","co2")
        outdoor_co2=point_value("DEV_29","co2")
        light=point_value("DEV_30","illuminance")
        ac_power=point_value("DEV_09","power")
        server_power=point_value("DEV_10","power")
        other_it_power=point_value("DEV_11","power")

        mppt_pv_voltage=point_value("DEV_32","pv_voltage")
        mppt_battery_voltage=point_value("DEV_32","battery_voltage")
        mppt_charge_current=point_value("DEV_32","charge_current")
        mppt_discharge_current=point_value("DEV_32","discharge_current")
        mppt_pv_energy=point_value("DEV_32","pv_energy_total")
        mppt_discharge_energy=point_value("DEV_32","discharge_energy_total")
        mppt_machine_temperature=point_value("DEV_32","machine_temperature")
        mppt_battery_temperature=point_value("DEV_32","battery_temperature")
        mppt_battery_soc=point_value("DEV_32","battery_soc")
        mppt_fault_code=point_value("DEV_32","fault_code")
        mppt_charge_stage=point_value("DEV_32","charge_stage")
        mppt_discharge_stage=point_value("DEV_32","discharge_stage")
        mppt_fan_voltage=point_value("DEV_32","fan_voltage")
        mppt_fan_current=point_value("DEV_32","fan_charge_current")
        mppt_fan_status=point_value("DEV_32","fan_charge_status")
        coulomb_soc=point_value("DEV_33","battery_soc")
        coulomb_voltage=point_value("DEV_33","battery_voltage")
        coulomb_alarm=point_value("DEV_33","battery_alarm")

        # PV 功率只由 MPPT 的 PV 电压和充电电流计算，不再使用 DEV_27 的模拟功率。
        pv_power = (mppt_pv_voltage * mppt_charge_current
                    if mppt_pv_voltage is not None and mppt_charge_current is not None
                    else None)
        bike_power = (mppt_fan_voltage * mppt_fan_current
                      if mppt_fan_voltage is not None and mppt_fan_current is not None
                      else None)
        battery_soc = coulomb_soc if coulomb_soc is not None else mppt_battery_soc
        battery_voltage = coulomb_voltage if coulomb_voltage is not None else mppt_battery_voltage
        battery_power = None
        if battery_voltage is not None and (mppt_charge_current is not None or mppt_discharge_current is not None):
            battery_power = battery_voltage * ((mppt_charge_current or 0.0) - (mppt_discharge_current or 0.0))
        battery_state = "idle"
        if mppt_charge_current is not None and mppt_charge_current > 0.05:
            battery_state = "charging"
        elif mppt_discharge_current is not None and mppt_discharge_current > 0.05:
            battery_state = "discharging"

        if self.environment is not None:
            energy=simulated_energy(now,self.environment)
            snapshot=self.environment.snapshot()
            energy["lab"]["temperature_c"]=lab_temperature if lab_temperature is not None else snapshot.get("outdoor_temperature")
            energy["lab"]["humidity_pct"]=lab_humidity if lab_humidity is not None else snapshot.get("humidity")
            if co2 is not None: energy["lab"]["co2_ppm"]=co2
            if outdoor_co2 is not None: energy["lab"]["co2_outdoor_ppm"]=outdoor_co2
            if light is not None: energy["lab"]["illuminance_lux"]=light
            if pv_power is not None: energy["pv"]["power_w"]=pv_power
            if ac_power is not None: energy["loads"]["ac_power_w"]=ac_power
            if other_it_power is not None: energy["loads"]["other_it_power_w"]=other_it_power
            return energy

        energy={
            "timestamp":now.isoformat(),"quality":"not_connected",
            "lab":{"temperature_c":lab_temperature,"humidity_pct":lab_humidity,
                   "co2_ppm":co2,"co2_outdoor_ppm":outdoor_co2,"illuminance_lux":light},
            "pv":{"power_w":pv_power,"energy_today_kwh":None,"energy_total_kwh":mppt_pv_energy,
                  "voltage_v":mppt_pv_voltage,"current_a":mppt_charge_current,
                  "status":"online" if mppt_pv_voltage is not None or pv_power is not None else "unknown"},
            "bike":{"power_w":bike_power,"energy_today_kwh":None,"voltage_v":mppt_fan_voltage,
                    "current_a":mppt_fan_current,"charge_status":mppt_fan_status,
                    "status":"online" if bike_power is not None else "unknown"},
            "battery":{"soc_pct":battery_soc,"power_w":battery_power,
                       "voltage_v":battery_voltage,
                       "charge_current_a":mppt_charge_current,
                       "discharge_current_a":mppt_discharge_current,
                       "machine_temperature_c":mppt_machine_temperature,
                       "battery_temperature_c":mppt_battery_temperature,
                       "fault_code":mppt_fault_code,
                       "charge_stage":mppt_charge_stage,
                       "discharge_stage":mppt_discharge_stage,
                       "discharge_energy_total_kwh":mppt_discharge_energy,
                       "alarm":coulomb_alarm,
                       "state":battery_state,
                       "status":"online" if battery_soc is not None or battery_voltage is not None else "unknown"},
            "loads":{"ac_power_w":ac_power,"server_power_w":server_power,
                     "other_it_power_w":other_it_power},
            "devices":[
                {"key":"pv","label":"光伏板","status":"online" if mppt_pv_voltage is not None or pv_power is not None else "unknown"},
                {"key":"battery","label":"蓄电池","status":"online" if battery_soc is not None or battery_voltage is not None else "unknown"},
                {"key":"bike","label":"动感单车","status":"online" if bike_power is not None else "unknown"},
                {"key":"inverter","label":"能量转换","status":"online" if mppt_pv_voltage is not None else "unknown"},
            ],
        }
        if any(v is not None for v in (lab_temperature,lab_humidity,co2,outdoor_co2,light,pv_power,
                                       ac_power,server_power,other_it_power,bike_power,battery_soc,
                                       battery_voltage,mppt_pv_voltage,mppt_charge_current)):
            energy["quality"]="partial"
        if display_fallback and self.fallback_environment:
            simulated=simulated_energy(now,self.fallback_environment)
            room=self.fallback_environment.snapshot()
            simulated["lab"].update(temperature_c=room["outdoor_temperature"],humidity_pct=room["humidity"])
            simulated["loads"]["server_power_w"]=sum(room["server_powers"])
            simulated["loads"].pop("other_it_power_w", None)
            sources={"loads.other_it_power_w":"hardware"} if other_it_power is not None else {}
            for group in ("lab","pv","bike","battery","loads"):
                for key, value in simulated[group].items():
                    if key=="status" or (group=="pv" and key=="power_w"):
                        continue
                    if energy[group][key] is None:
                        if group=="lab" and key=="illuminance_lux":
                            continue
                        energy[group][key]=value
                        sources[f"{group}.{key}"]="simulated"
                    else:
                        sources[f"{group}.{key}"]="hardware"
            energy["sources"]=sources
            energy["quality"]="mixed" if "hardware" in sources.values() else "simulated"
        return energy

    def catalog(self, segment_id=None):
        measurement_label={"temperature":"温度","humidity":"湿度","velocity":"风速",
                           "power":"有功功率","voltage":"电压","current":"电流","power_factor":"功率因子",
                           "frequency":"频率","door":"门状态","co2":"CO₂","illuminance":"光照",
                           "battery_voltage":"电池电压","pv_voltage":"PV 光伏电压",
                           "charge_current":"充电电流","discharge_current":"放电电流",
                           "pv_energy_total":"累计发电量","discharge_energy_total":"累计放电量",
                           "machine_temperature":"机器温度","fault_code":"故障代码",
                           "battery_temperature":"电池温度","battery_soc":"电池电量",
                           "battery_strings":"电池串数","charge_stage":"充电状态",
                           "discharge_stage":"放电状态","device_type":"设备类型",
                           "software_version":"软件版本","max_discharge_current":"最大放电电流",
                           "fan_voltage":"风机电压","fan_charge_current":"风机充电电流",
                           "fan_charge_status":"风机充电状态","load_duty":"卸荷占空比",
                           "battery_alarm":"电池报警"}
        groups={
            "server":{"label":"服务器测点","series":[]},
            "server_hardware":{"label":"服务器硬件","series":[]},
            "ac":{"label":"空调","series":[]},
            "room":{"label":"机房","series":[]},
            "environment":{"label":"环境","series":[]},
            "other":{"label":"其他","series":[]},
        }

        def category(row):
            role=row.get("role") or ""
            twin=row.get("twin") or {}
            object_name=twin.get("objectName") or ""
            sensor_id=row["sensor_id"]
            measurement=row.get("measurement")
            location=row.get("location") or ""
            if sensor_id=="DEV_11" or role=="other_it_power":
                return "other"
            if role=="server_power" or sensor_id=="DEV_10" or (
                measurement=="power" and (location=="GPU服务器" or sensor_id in ("Sensor_34","Sensor_35","Sensor_36"))
            ):
                return "server_hardware"
            if role.startswith("server_") or location=="GPU服务器" or sensor_id in ("DEV_02","DEV_03","DEV_04","DEV_05","DEV_06","DEV_07"):
                return "server"
            if role in ("return_temperature","supply_temperature","supply_velocity","ac_power") or sensor_id in ("DEV_08","DEV_09","Sensor_37") or location.startswith("空调"):
                return "ac"
            if role in ("outdoor","illuminance") or sensor_id in ("DEV_19","DEV_29","DEV_30") or measurement=="illuminance":
                return "environment"
            if role in ("room","surface_temperature") or sensor_id=="DEV_28" or location in ("房间空气","墙体及地板") or object_name in ("Glass_Wall_Left","Glass_Wall_Right","Roof_glass"):
                return "room"
            return "other"

        segment=self.storage.segment(segment_id) if segment_id else None
        if segment_id and segment is None:
            raise ValueError("控制段不存在")
        rows=(self.registry.describe() if self.registry else [
            {"id":p.sensor_id,"sensor_id":p.sensor_id,"sensor_name":p.sensor_name,
             "measurement":p.measurement,"column":p.column,"unit":p.unit,
             "slave_id":p.slave_id,"channel":p.channel,
             "role":p.role,"location":p.location,"twin":None} for p in self.points
        ])
        if segment:
            digest=segment["device_hash"] or ""
            snapshot=self.storage.snapshot_dir / f"devices_{digest}.json"
            if len(digest)==16 and all(c in "0123456789abcdef" for c in digest) and snapshot.is_file():
                rows=DeviceRegistry(json.loads(snapshot.read_text(encoding="utf-8"))).describe()
                rows=[row for row in rows if row["binding_status"]!="protocol_pending" or row["installed"]]
            else:
                current={(row["sensor_id"],row["measurement"]):row for row in rows}
                rows=[{**current.get((row["sensor_id"],row["measurement"]),{}),**row}
                      for row in self.storage.recorded_sensor_points(segment_id)]
        for row in rows:
            group_name=category(row)
            key=f"sensor:{row['sensor_id']}:{row['measurement']}:{row['column']}"
            sensor_label="其他 IT 设备功率计" if row["sensor_id"]=="DEV_11" else row.get("sensor_name") or row["sensor_id"]
            label=f"{sensor_label} · {measurement_label.get(row['measurement'],row['measurement'])}"
            groups[group_name]["series"].append({
                "key":key,"label":label,"unit":row.get("unit") or "",
                "group":group_name,
                "sensor_id":row["sensor_id"],"measurement":row["measurement"],
                "role":row.get("role") or "",
                "slave_id":row.get("slave_id"),"channel":row.get("channel"),
                "binding_status":row.get("binding_status"),
            })

        for key,label,unit,group_name in (
            ("control:setpoint","空调设定温度（应答记录）","°C","ac"),
            ("energy:lab.co2_ppm","室内 CO₂ 浓度","ppm","room"),
            ("energy:lab.co2_outdoor_ppm","室外 CO₂ 浓度","ppm","environment"),
            ("energy:lab.illuminance_lux","光照强度","lx","environment"),
            ("energy:pv.power_w","光伏发电功率","W","other"),
            ("energy:pv.energy_today_kwh","光伏今日发电量","kWh","other"),
            ("energy:bike.power_w","动感单车功率","W","other"),
            ("energy:bike.energy_today_kwh","动感单车今日发电量","kWh","other"),
            ("energy:battery.soc_pct","蓄电池 SOC","%","other"),
            ("energy:battery.power_w","蓄电池充放功率","W","other"),
            ("energy:loads.ac_power_w","空调功率","W","ac"),
            ("energy:loads.server_power_w","服务器功率","W","server_hardware"),
            ("energy:loads.other_it_power_w","其他 IT 设备功率","W","other"),
            ("server:sample.cpu.usage_percent","整机 CPU 利用率","%","server_hardware"),
            ("server:sample.memory.usage_percent","内存利用率","%","server_hardware"),
            ("server:sample.system_power_w","整机输入功率","W","server_hardware"),
            ("server:avg:sample.cpu.packages.*.temperature_c","CPU 平均温度","°C","server_hardware"),
            ("server:avg:sample.gpus.*.gpu_utilization_percent","GPU 平均利用率","%","server_hardware"),
            ("server:max:sample.gpus.*.gpu_temperature_c","GPU 最高温度","°C","server_hardware"),
            ("server:sum:sample.gpus.*.gpu_power_w","GPU 总功率","W","server_hardware"),
            ("server:avg:sample.fans.*.rotor_a_rpm","风扇平均转速","rpm","server_hardware"),
            ("server:first:sample.network.0.rx_mbps","网络接收速率","Mbps","server_hardware"),
            ("server:first:sample.network.0.tx_mbps","网络发送速率","Mbps","server_hardware"),
        ):
            groups[group_name]["series"].append({
                "key":key,"label":label,"unit":unit,"group":group_name,
            })

        return {"groups":[{"id":key,**group} for key,group in groups.items()],
                "source":self.storage.history_source(segment_id),
                "segment":{key:segment[key] for key in ("segment_id","started_at","ended_at")} if segment else None}

    @staticmethod
    def _parse_time(value):
        if value.endswith("Z"):
            value=value[:-1]+"+00:00"
        parsed=datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed=parsed.replace(tzinfo=timezone.utc)
        return parsed

    def series_spec(self, query, raw=False):
        now=utcnow()
        from_text=(query.get("from") or [None])[0]
        to_text=(query.get("to") or [None])[0]
        start=self._parse_time(from_text) if from_text else now-timedelta(hours=1)
        end=self._parse_time(to_text) if to_text else now
        span=(end-start).total_seconds()
        span_ms=max(0,span*1000)
        segment=(query.get("segment_id") or [None])[0] or (query.get("run") or [None])[0] or None
        source=(query.get("source") or [self.storage.history_source(segment)])[0]
        if source not in ("hardware","simulated"):
            raise ValueError("Unknown history source")
        interval_ms=self.storage.sample_interval_ms(segment,source)
        if not interval_ms or interval_ms<=0:
            cfg=getattr(self,"cfg",None) or {}
            interval_ms=max(1,int(float(cfg.get("sampling_interval",1))*1000))
        bucket_text=(query.get("bucket") or [None])[0]
        if raw:
            bucket_ms=0
        elif bucket_text:
            bucket_ms=max(1000,int(float(bucket_text)*1000))
        elif span_ms<=0 or span_ms/interval_ms<=MAX_SERIES_POINTS:
            bucket_ms=0
        else:
            bucket_ms=max(interval_ms,math.ceil(span_ms/MAX_SERIES_POINTS))
            bucket_ms=int(math.ceil(bucket_ms/1000.0)*1000)
        keys=[]
        for value in query.get("series",[]):
            keys.extend(k for k in value.split(",") if k and k not in keys)
        catalog={item["key"]:item for group in self.catalog(segment)["groups"] for item in group["series"]}
        bindings={key:(item["slave_id"],item["channel"]) for key,item in catalog.items()
                  if item.get("slave_id") is not None and item.get("channel") is not None}
        return {"start":start,"end":end,"from_ms":int(start.timestamp()*1000),"to_ms":int(end.timestamp()*1000),
                "bucket_ms":bucket_ms,"interval_ms":interval_ms,"source":source,"segment":segment,
                "keys":keys,"catalog":catalog,"bindings":bindings,"raw":bool(raw)}

    def series_payload(self, spec, raw):
        result=[]
        for item in raw:
            meta=spec["catalog"].get(item["key"],{})
            result.append({
                **item,
                "label":meta.get("label",item["key"]),
                "unit":meta.get("unit",""),
                "group":meta.get("group","other"),
            })
        return {"from":spec["start"].isoformat(),"to":spec["end"].isoformat(),"bucket_ms":spec["bucket_ms"],
                "interval_ms":spec["interval_ms"],"source":spec["source"],"series":result}

    def series(self, query):
        spec=self.series_spec(query)
        raw=self.storage.series(spec["keys"], spec["from_ms"], spec["to_ms"],
                                spec["bucket_ms"], spec["segment"], spec["bindings"], spec["source"])
        return self.series_payload(spec, raw)

    def iter_series(self, spec):
        for key in spec["keys"]:
            meta=spec["catalog"].get(key,{})
            if spec.get("raw"):
                points=self.storage.iter_series(key, spec["from_ms"], spec["to_ms"],
                                                spec["segment"], spec["bindings"], spec["source"])
            else:
                points=self.storage.series([key], spec["from_ms"], spec["to_ms"],
                                           spec["bucket_ms"], spec["segment"], spec["bindings"], spec["source"])[0]["points"]
            yield {"key":key,"points":points,"label":meta.get("label",key),
                   "unit":meta.get("unit",""),"group":meta.get("group","other")}

    @staticmethod
    def estimate_export_rows(spec):
        if not spec["keys"] or spec["to_ms"] < spec["from_ms"]:
            return 0
        per_series=max(1, spec["to_ms"] // max(1, spec["interval_ms"]) - spec["from_ms"] // max(1, spec["interval_ms"]) + 1)
        return len(spec["keys"]) * per_series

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
                    "server_powers":[avg("power",lambda p:p.sensor_id=="DEV_10")],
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
        by_bus={}
        for point in self.points:
            by_bus.setdefault(point.bus,[]).append(point)
        clients={}
        deadline=time.monotonic()
        try:
            for bus in by_bus:
                if bus == "sensors":
                    clients[bus] = self.sensor_client or ModbusClient(self.cfg)
                else:
                    clients[bus] = ModbusClient(self.cfg, bus=bus)
            plans={bus:build_read_plan(points) for bus,points in by_bus.items()}
            guards={bus:PollGuard() for bus in by_bus}
            while not self.stop.is_set():  # 开关是否打开
                # self.stop = threading.Event() 是一个线程安全的开关，stop(timeout)等待开关打开，最多等到timeout s
                # if wait(0): 不等待，立即检查stop是否被set
                # if wait(>0): 等待特定时间，之后再检查stop，期间如果被set，就提前返回
                if self.stop.wait(max(0,deadline-time.monotonic())): 
                    # 情况 1：等待期间收到停止信号
                    # 采样进程正在等待，另一个调用stop.set()
                    # 情况 2：等待前停止信号已经存在
                    # 如果stop已经set了，再调用wait(0)
                    # 情况 3：等待超时，stop一直没有被set
                    break
                timestamp=utcnow()
                readings=[]
                for bus, client in clients.items():
                    bus_readings,failed=poll_once(client,plans[bus],guards[bus])
                    readings.extend(bus_readings)
                    skipped=guards[bus].take_new_skips()
                    if skipped:
                        self.logger.event("sensor_skipped",bus=bus,slaves=sorted(skipped),
                                          seconds=guards[bus].skip_seconds)
                    if failed: self.logger.event("sensor_communication_failure",bus=bus,slaves=sorted(failed))
                telemetry=None if self.cfg.get("server_receiver") else self.server_telemetry()
                energy=self.energy_telemetry(readings)
                with self.data_lock: self.storage.append_cycle(timestamp,readings,telemetry,energy)
                with self.state_lock:
                    self.readings=readings
                    self.history.append(self.observation())
                finished = time.monotonic()   # 本轮采集实际结束时间，该time.monotonic返回一个单调递增时钟，单位是s，不能直接转为年月日
                # 下一轮目标时间 = 上一轮目标时间 + 间隔
                interval = self.cfg["sampling_interval"]
                deadline += interval  # 下轮应该开始的时间
                # 如果下一轮目标时间已经过去了，说明本轮超时
                if deadline < finished: 
                    deadline = finished  #  time.monotonic()+interval
        finally:
            # 关闭 Modbus 连接，采集线程正常退出
            for client in clients.values():
                client.close()

    def display_sensor_fallback(self, rows):
        if not self.fallback_environment:
            return
        room=self.fallback_environment.snapshot()
        energy=simulated_energy(utcnow(),self.fallback_environment)
        fallback_power={"DEV_09":energy["loads"]["ac_power_w"],"DEV_10":sum(room["server_powers"])}
        pending={"DEV_18":int(room["door_open"]),
                 "DEV_28":energy["lab"]["co2_ppm"],"DEV_29":energy["lab"]["co2_outdoor_ppm"],
                 "DEV_30":energy["lab"]["illuminance_lux"]}
        points={(p.sensor_id,p.measurement):p for p in self.points}
        for row in rows:
            if (row["quality"]=="disabled" or row["value"] is not None or row["sensor_id"]=="DEV_11"
                    or (self.environment is None and row["measurement"]=="illuminance")):
                continue
            sensor, metric=row["sensor_id"],row["measurement"]
            if sensor in fallback_power:
                watts=fallback_power[sensor]
                value={"power":watts,"voltage":220.0,"current":watts/220.0,
                       "power_factor":1.0,"frequency":50.0}.get(metric)
            elif (point:=points.get((sensor,metric))) is not None:
                value=self.fallback_environment.measurement(point,int(room["seconds"]),self.cfg["simulation"]["seed"])
            else:
                value=pending.get(sensor)
            if value is not None:
                row.update(value=value,source="simulated",fallback=True)

    def control_loop(self):
        while not self.stop.wait(0.2):
            with self.state_lock: history=list(self.history)
            with self.control.lock:
                if self.cx_mode:
                    if not self.control.automatic and not self.control.pending_fallback:
                        continue
                elif self.cx.cfg.get("enabled"):
                    continue
                self.control.tick(self.observation(),history,self.cfg["control_interval"])

    def align(self):
        with self.align_lock:
            rows=self.storage.aligned(
                segment_id=None,
                interval=self.cfg["sampling_interval"],
                stale_seconds=self.cfg["safety"]["stale_seconds"],
                limit=None,
                source=self.storage.simulation_mode,
            )
            return len(rows)

    def worker(self,name,target):
        try: target()
        except Exception as exc:
            logging.exception("Worker failed: %s",name)
            self.worker_errors[name]=str(exc)
            self.logger.event("worker_failure",worker=name,error=str(exc))

    def status(self):
        obs=self.observation()
        server_telemetry=self.server_telemetry()
        energy=self.energy_telemetry(display_fallback=True)
        with self.state_lock:
            points=[{"sensor_id":r.point.sensor_id,"measurement":r.point.measurement,"column":r.point.column,"location":r.point.location,"unit":r.point.unit,"value":r.value,"quality":r.quality if (utcnow()-r.read_at).total_seconds()<=self.cfg["safety"]["stale_seconds"] else "stale","read_at":r.read_at.isoformat(),"slave_id":r.point.slave_id} for r in self.readings]
            if self.registry:
                points=self.registry.status(self.readings,self.cfg["sensor_mode"],self.cfg["safety"]["stale_seconds"],utcnow())
        thermal_alarms=evaluate_server_alarms(points,server_telemetry,self.cfg)
        self.display_sensor_fallback(points)
        pv_power=energy.get("pv",{}).get("power_w")
        pv_source=(energy.get("sources") or {}).get("pv.power_w")
        if self.environment is None and pv_power is not None and pv_source != "simulated":
            for point in points:
                if point.get("sensor_id")=="DEV_27" and point.get("measurement")=="power":
                    point.update(value=pv_power,quality="ok",source="hardware",
                                 fallback=False,read_at=utcnow().isoformat())
                    break
        segment=self.storage.current_segment() or {}
        with self.control.lock:
            return {"observation":obs,"points":points,"history":list(self.history)[-300:],
                    "run":self.storage.segment_id or "",
                    "segment_id":self.storage.segment_id or "",
                    "mode":segment.get("mode") or self.active_mode,
                    "policy_id":segment.get("policy_id") or self.active_policy_id,
                    "policy_version":segment.get("policy_version") or self.active_policy_version,
                    "deployment_started_at":segment.get("started_at"),
                    "server_telemetry":server_telemetry,"energy":energy,"thermal_alarms":thermal_alarms,
                    "control":{"policy":self.policies.selected,"version":self.policies.version,"parameters":self.policies.parameters,"automatic":self.control.automatic,"manual_override":self.control.manual_override,"action":asdict(self.control.current) if self.control.current else None,"uncertain":self.control.uncertain,"last_record":self.control.last_record},
                    "intervals":{"sampling_interval":self.cfg["sampling_interval"],"web_poll_interval":self.cfg["web_poll_interval"],
                                 "control_interval":self.cfg["control_interval"]},
                    "cx_ir001":{**self.cx.status(), "automatic_supported":self.cx_mode and self.cx.automatic_ready},
                    "sensor_mode":self.cfg["sensor_mode"],
                    "ac_mode":self.cfg["ac_mode"],
                    "control_enabled":not self.monitor_only and (not self.cx_mode or self.cx.cfg.get("enabled") is True),
                    "sensor_profile":self.cfg["sensors"].get("profile","legacy"),
                    "stale_seconds":self.cfg["safety"]["stale_seconds"],
                    "fan_speed":self.wind.status() if self.wind else {"enabled":False},
                    "actions":{"temperatures":self.mapping.temperatures,"fans":self.mapping.fans,
                               "fan_aliases":self.mapping.fan_aliases},"worker_errors":self.worker_errors}

    def import_server_history(self):
        while not self.stop.is_set():
            self.storage.import_server_samples(LOG_PATH)
            self.stop.wait(1)

    def server_telemetry(self):
        try:
            samples = read_samples(LOG_PATH)
            latest = {**samples[0], "quality": "ok"} if samples else {"quality": "invalid"}
        except FileNotFoundError:
            latest = {"quality": "missing"}
        except OSError:
            latest = {"quality": "invalid"}
        now = time.time()
        if latest["quality"] == "ok":
            if now - latest["timestamp"] / 1000 <= self.cfg["safety"]["stale_seconds"]:
                return latest
            latest["quality"] = "stale"
        if self.cfg["sensor_mode"] == "simulation":
            sample = simulated_sample(now, self.cfg["sampling_interval"])
            return {"quality": "simulated", "timestamp": datetime.fromisoformat(sample["timestamp"]).timestamp() * 1000,
                    "sample": sample}
        return latest

    def server_history(self):
        rows=self.storage.server_history(300,source=self.storage.simulation_mode)
        if rows:
            return rows
        try:
            return read_samples(LOG_PATH,limit=300)
        except OSError:
            return []

    def post(self,path,data):
        """
        根据请求发送过来的path来决定控制空调、采集周期和处理策略
        """
        c=self.control
        cx_mode = getattr(self, "cx_mode", False)
        if getattr(self,"monitor_only",False):
            if path in {"/manual", "/control"}:
                raise ValueError("实测监测模式只支持启用后的 CX-IR001 手动控制")
            if path == "/ac/manual" and self.cx.cfg.get("enabled") is not True:
                raise ValueError("实测监测模式尚未启用 CX-IR001 手动控制")
        if path=="/ac/manual":
            if cx_mode:
                with c.lock:
                    if self.cx.cfg.get("enabled") is not True:
                        raise ValueError("CX-IR001 手动控制未启用")
                    c.manual_takeover()
                    c.pending_fallback = False
                    c.current = None
                    self._switch_segment("manual", "Manual", self.policies.version, self.policies.parameters)
                    return self.cx.execute(data)
            self._switch_segment("manual","Manual",self.policies.version,self.policies.parameters)
            return self.cx.execute(data)
        if path=="/manual":
            if cx_mode or self.cx.cfg.get("enabled"): raise ValueError("请使用真实空调手动控制面板")
            self._switch_segment("manual","Manual",self.policies.version,self.policies.parameters)
            return c.manual(data["action"],self.observation())
        if path=="/control":
            if data.get("automatic"):
                if cx_mode and not self.cx.automatic_ready:
                    raise ValueError("CX-IR001 自动控制需要启用控制器并配置策略风速对应的学习通道")
                if not cx_mode and self.cx.cfg.get("enabled"):
                    raise ValueError("CX-IR001 当前为手动接入，尚未启用自动控制")
            with c.lock:
                interval = self._validated_control_interval(data["control_interval"]) if "control_interval" in data else None
                interval_changed = interval is not None and interval != self.cfg["control_interval"]
                if interval_changed:
                    config_hash = self.storage.save_snapshot("config", {**self.cfg, "control_interval": interval})
                c.select(data["policy"],data.get("parameters"),data.get("automatic",False))
                if interval_changed:
                    self.cfg["control_interval"] = interval
                    self.config_hash = config_hash
                mode="auto" if c.automatic else "manual"
                self._switch_segment(mode,self.policies.selected,self.policies.version,self.policies.parameters)
                if interval_changed:
                    self.logger.event("intervals_changed", sampling=self.cfg["sampling_interval"],
                                      web_poll=self.cfg["web_poll_interval"], control=interval)
                return {"policy":self.policies.selected,"version":self.policies.version}
        if path=="/intervals":
            sampling=positive(data["sampling_interval"],"sampling_interval",0.1)
            control=self._validated_control_interval(data["control_interval"])
            web_poll=positive(data.get("web_poll_interval", self.cfg["web_poll_interval"]), "web_poll_interval", 0.1)
            self.cfg.update(sampling_interval=sampling,web_poll_interval=web_poll,control_interval=control)
            self.config_hash=self.storage.save_snapshot("config",self.cfg)
            self._switch_segment(self.active_mode,self.active_policy_id,self.active_policy_version,self.active_parameters)
            self.logger.event("intervals_changed",sampling=sampling,web_poll_interval=web_poll,control=control)
            return self.status()["intervals"]
        if path=="/policies/save":
            return self.policies.save(data["name"],data["source"],data.get("parameters",{}))
        if path=="/policies/deploy":
            with c.lock:
                deployed=self.policies.deploy(data["name"],data["version"],data.get("confirmed",False))
                if self.policies.selected==data["name"]:
                    self._switch_segment(self.active_mode,self.policies.selected,self.policies.version,self.policies.parameters)
                return deployed
        if path=="/policies/deactivate":
            with c.lock:
                c.select("Manual",{},False)
                self._switch_segment("manual","Manual",self.policies.version,self.policies.parameters)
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
        def export_series(self,query):
            spec=runtime.series_spec(query, raw=True)
            filename=(f"runtime-raw-{spec['start'].strftime('%Y%m%dT%H%M%SZ')}"
                      f"-{spec['end'].strftime('%Y%m%dT%H%M%SZ')}.csv")
            self.send_response(200)
            self.send_header("Content-Type","text/csv; charset=utf-8")
            self.send_header("Content-Disposition",f'attachment; filename="{filename}"')
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.end_headers()
            columns=["timestamp","series","key","value","unit","quality","source"]
            try:
                header=io.StringIO()
                csv.writer(header,lineterminator="\n").writerow(columns)
                self.wfile.write(b"\xef\xbb\xbf"+header.getvalue().encode("utf-8"))
                self.wfile.flush()
                for item in runtime.iter_series(spec):
                    output=io.StringIO()
                    writer=csv.writer(output,lineterminator="\n")
                    for point in item["points"]:
                        stamp=datetime.fromtimestamp(point["t"]/1000,timezone.utc).isoformat(
                            timespec="milliseconds").replace("+00:00","Z")
                        writer.writerow([stamp,item["label"],item["key"],
                                         "" if point.get("v") is None else point["v"],
                                         item["unit"],point.get("q") or "",spec["source"]])
                    if output.tell():
                        self.wfile.write(output.getvalue().encode("utf-8"))
                        self.wfile.flush()
            except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
                return
            except Exception:
                logging.exception("CSV export failed after response started")
                self.close_connection=True

        def do_GET(self):
            if not hmac.compare_digest(self.headers.get("Authorization",""),"Bearer "+token):
                self.reply(401,{"error":"Authentication required"}); return
            try:
                url=urlparse(self.path)
                q=parse_qs(url.query)
                if url.path=="/status": 
                    result=runtime.status()
                elif url.path=="/catalog": 
                    result=runtime.catalog(q.get("segment_id",[None])[0] or None)
                elif url.path=="/series": 
                    result=runtime.series(q)
                elif url.path=="/export":
                    self.export_series(q); return
                elif url.path=="/export/meta":
                    spec=runtime.series_spec(q, raw=True)
                    result={"raw":True,"series":len(spec["keys"]),"interval_ms":spec["interval_ms"],
                            "from":spec["start"].isoformat(),"to":spec["end"].isoformat(),
                            "estimated_rows":runtime.estimate_export_rows(spec)}
                elif url.path=="/server-history":
                    result={"rows":runtime.server_history()}
                elif url.path=="/policies": 
                    result={"policies":runtime.policies.catalog(),"template":TEMPLATE}
                elif url.path=="/policies/source": 
                    result={"source":runtime.policies.source(q.get("name",["RBC"])[0])}
                elif url.path=="/runs": 
                    result={"runs":runtime.storage.segment_ids()}
                elif url.path in ("/history","/download"):
                    name=q.get("file",["actions.csv"])[0]
                    segment=q.get("run",[None])[0] or None
                    limit=min(2000,max(1,int(q.get("limit",[300])[0])))
                    if name=="aligned_dataset.csv":
                        q.setdefault("interval",[str(runtime.cfg["sampling_interval"])])
                        q.setdefault("stale_seconds",[str(runtime.cfg["safety"]["stale_seconds"])])
                    if url.path=="/download":
                        body=runtime.storage.export_csv(name,segment,q,limit=None)
                        self.reply(200,body,"text/csv; charset=utf-8"); return
                    result={"rows":runtime.storage.history_rows(name,segment,q,limit)}
                else: 
                    self.reply(404,{"error":"Not found"}); return
                self.reply(200,result)
            except (ValueError,KeyError,FileNotFoundError) as exc: 
                self.reply(400,{"error":str(exc)})
                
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
        targets=[("sampling",runtime.sample_loop),("api",api.serve_forever)]
        if cfg.get("server_receiver"):
            targets.append(("server_history", runtime.import_server_history))
        if not runtime.monitor_only:
            targets.append(("control",runtime.control_loop))
        if runtime.wind: targets.append(("fan_speed",lambda: runtime.wind.run(runtime.stop)))
        for name,target in targets:
            t=threading.Thread(target=runtime.worker,args=(name,target),name=name,daemon=True)
            threads.append(t); t.start()
        print(f"Python service ready; segment={runtime.storage.segment_id}",flush=True)
        tick=cfg["simulation"]["tick"]
        step=0
        while not runtime.stop.is_set():
            await asyncio.sleep(tick)
            if runtime.environment:
                runtime.environment.advance(tick*cfg["simulation"]["speed"])
                step+=1
                update_registers(sensor_context,runtime.points,generator,step)
            if runtime.fallback_environment:
                runtime.fallback_environment.advance(tick*cfg["simulation"]["speed"])
    finally:
        runtime.stop.set()
        if api: await asyncio.to_thread(api.shutdown); api.server_close()
        for t in threads: await asyncio.to_thread(t.join,3)
        runtime.cx.close()
        if runtime.sensor_client is not None:
            runtime.sensor_client.close()
        if runtime.bus: runtime.bus.close()
        if runtime.driver:
            runtime.driver.close()
        runtime.align()
        runtime.logger.event("runtime_stopped")
        for server in servers: await server.shutdown()
        runtime.storage.close()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--config",default=DEFAULT_CONFIG)
    args=parser.parse_args()
    config.log_dir.mkdir(exist_ok=True)
    logging.basicConfig(filename=config.log_dir/"platform.log",encoding="utf-8",level=logging.INFO)
    try: asyncio.run(serve(load_settings(args.config)))
    except KeyboardInterrupt: pass

if __name__=="__main__": 
    main()
