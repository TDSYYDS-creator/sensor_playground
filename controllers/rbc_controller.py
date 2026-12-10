import math

from .base_controller import BaseController

class RBCController(BaseController):
    def compute(self, context):
        room_temperature = context.observation["air_temperature"]
        parameters = context.parameters
        target = float(parameters.get("target", 26))
        band = float(parameters.get("deadband", 0.5))
        if not math.isfinite(target) or not math.isfinite(band) or band < 0:
            raise ValueError("RBC 目标温度或死区无效")

        if room_temperature > target + band:
            temperature_key, fan_key = "hot_temperature", "hot_fan_level"
            default_temperature, default_fan = 21, "High"
        elif room_temperature < target - band:
            temperature_key, fan_key = "cold_temperature", "cold_fan_level"
            default_temperature, default_fan = 27, "Low"
        else:
            return context.previous_action

        temperature = float(parameters.get(temperature_key, default_temperature))
        fan = parameters.get(fan_key, default_fan)
        if not math.isfinite(temperature):
            raise ValueError("RBC 设定温度无效")
        if fan_key in parameters and (
            not isinstance(fan, str) or self.mapping.normalize_fan(fan) not in self.mapping.fans
        ):
            raise ValueError("RBC 风档超出允许范围")
        return self.mapping.nearest(temperature, fan)
