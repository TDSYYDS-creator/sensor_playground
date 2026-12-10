from .base_controller import BaseController

class PIDController(BaseController):
    def __init__(self, mapping):
        super().__init__(mapping)
        self.integral = 0
        self.previous_error = None

    def compute(self, context):
        parameters = context.parameters
        target = float(parameters.get("target", 26))
        error = context.observation["air_temperature"] - target
        fan = parameters.get("fan_level", "High" if error > 1 else "Medium")
        if "fan_level" in parameters and (
            not isinstance(fan, str) or self.mapping.normalize_fan(fan) not in self.mapping.fans
        ):
            raise ValueError("PID 风档超出允许范围")

        dt = max(0.001, context.dt)
        limit = abs(float(parameters.get("integral_limit", 300)))
        self.integral = max(-limit, min(limit, self.integral + error * dt))
        derivative = 0 if self.previous_error is None else (error - self.previous_error) / dt
        self.previous_error = error
        bias = float(parameters.get("bias", target))
        output = (
            bias
            - float(parameters.get("kp", 1.2)) * error
            - float(parameters.get("ki", 0.006)) * self.integral
            - float(parameters.get("kd", 0)) * derivative
        )
        output = min(max(self.mapping.temperatures), max(min(self.mapping.temperatures), output))
        return self.mapping.nearest(output, fan)
