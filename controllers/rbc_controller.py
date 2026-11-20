from .base_controller import BaseController

class RBCController(BaseController):
    def compute(self, context):
        t = context.observation["air_temperature"]
        target = float(context.parameters.get("target", 26))
        band = float(context.parameters.get("deadband", 0.5))
        if t > target + band:
            return self.mapping.nearest(21, "High")
        if t < target - band:
            return self.mapping.nearest(27, "Low")
        return context.previous_action
