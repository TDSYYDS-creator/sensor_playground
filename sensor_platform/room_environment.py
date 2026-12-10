"""Shared two-node RC thermal model. SI units; deterministic bounded Euler steps."""
from dataclasses import asdict
import math
import random
import threading
from sensor_platform.action_mapping import Action
from sensor_platform import config

class RoomEnvironment:
    def __init__(self, settings):
        self.cfg = settings
        self.lock = threading.RLock()
        self.seconds = 0.0
        self.air = settings["initial_temperature"]
        self.wall = self.air
        self.humidity = 50.0
        self.outdoor = settings["outdoor_temperature"]
        self.server_powers = list(settings["server_powers"])
        self.door_open = False
        self.action = Action(ac_on=False)
        self.cooling = self.ac_power = self.velocity = 0.0
        self.supply = self.air

    def apply(self, action):
        with self.lock:
            self.action = Action.parse(action)

    def advance(self, dt):
        with self.lock:
            while dt > 1e-9:
                h = min(dt, 1.0)
                a = self.action
                fan = {"Low": 0.55, "Medium": 0.78, "High": 1.0, "Auto": 0.8}[a.fan_level]
                demand = min(1, max(0, (self.air-a.T_set+0.5)/6)) if a.ac_on else 0
                self.cooling = self.cfg["cooling_capacity"] * fan * demand
                self.velocity = 4.2 * fan if a.ac_on else 0
                self.ac_power = self.cooling / 3.2 + 100 * fan if a.ac_on else 0
                self.supply = self.air - self.cooling / (1.2 * 1005 * max(0.25, fan))
                exchange = 90 + (500 if self.door_open else 0)
                air_flux = sum(self.server_powers) + 220*(self.wall-self.air) + exchange*(self.outdoor-self.air) - self.cooling
                wall_flux = 100*(self.outdoor-self.wall) - 220*(self.wall-self.air)
                self.air += air_flux*h/self.cfg["air_capacity"]
                self.wall += wall_flux*h/self.cfg["wall_capacity"]
                self.humidity += (48-self.humidity)*h/1200 - demand*h*0.0005
                self.seconds += h
                dt -= h

    def snapshot(self):
        with self.lock:
            return {"simulation_mode": "simulated", "seconds": self.seconds, "air_temperature": self.air,
                    "wall_temperature": self.wall, "humidity": self.humidity, "outdoor_temperature": self.outdoor,
                    "server_powers": list(self.server_powers), "door_open": self.door_open,
                    "supply_temperature": self.supply, "supply_velocity": self.velocity,
                    "ac_power": self.ac_power, "cooling_watts": self.cooling, "action": asdict(self.action)}

    def measurement(self, point, step, seed):
        s = self.snapshot()
        number = int(point.sensor_id.split("_")[-1])
        if point.measurement == "door":
            return int(s["door_open"])
        if point.role:
            if point.measurement == "humidity":
                base = s["humidity"]
            elif point.role == "outdoor":
                base = s["outdoor_temperature"]
            elif point.role == "surface_temperature":
                base = s["wall_temperature"]
            elif point.role == "supply_temperature":
                base = s["supply_temperature"]
            elif point.role == "supply_velocity":
                base = s["supply_velocity"]
            elif point.measurement == "velocity":
                base = 1.2 + sum(s["server_powers"]) / len(s["server_powers"]) / 2500
            else:
                base = s["air_temperature"] + (3 if point.role == "server_outlet_temperature" else 0)
        elif point.measurement == "temperature":
            if point.sensor_type == "pt100":
                base = s["wall_temperature"]
            elif point.location == "空调出风口":
                # Preserve original identities/locations; 07/09 are return, 08/10 supply in this virtual model.
                base = s["air_temperature"] if number in (7,9) else s["supply_temperature"]
            else:
                base = s["air_temperature"] + (number-3.5)*0.12
        elif point.measurement == "humidity":
            base = s["humidity"]
        elif point.measurement == "velocity":
            base = s["supply_velocity"] if point.location == "空调出风口" else 1.2 + s["server_powers"][(number-22)//2]/2500
        elif point.measurement == "power":
            base = s["ac_power"] if number == 37 else s["server_powers"][number-34]
        else:
            return int(s["door_open"])
        std = config.simulation_noise_std[point.measurement] if point.noise_std is None else point.noise_std
        noise = random.Random(f"{seed}/{step}/{point.sensor_id}/{point.channel}/{point.measurement}").gauss(0,std)
        return max(0,base+noise) if point.measurement != "temperature" else base+noise
