from .base_controller import BaseController

class PIDController(BaseController):
    def __init__(self, mapping):
        super().__init__(mapping)
        self.integral = 0
        self.previous_error = None

    def compute(self, context):
        p = context.parameters
        error = context.observation["air_temperature"] - float(p.get("target",26))
        dt = max(0.001, context.dt)
        limit = abs(float(p.get("integral_limit",300)))
        self.integral = max(-limit, min(limit, self.integral + error*dt))
        derivative = 0 if self.previous_error is None else (error-self.previous_error)/dt
        self.previous_error = error
        output = float(p.get("bias",25)) - float(p.get("kp",1.2))*error - float(p.get("ki",0.006))*self.integral - float(p.get("kd",0))*derivative
        output = min(max(self.mapping.temperatures), max(min(self.mapping.temperatures), output))
        return self.mapping.nearest(output, "High" if error>1 else "Medium")
