"""PID controller for the trusted cooling loop.

The web UI exposes ``target``, ``fan_level``, ``kp``, ``ki``, ``kd`` and
``integral_limit``.  The controller keeps the same parameter names so that
the existing policy panel can deploy it without a special case.

The sign convention is:

    error = room_temperature - target

A positive error means the room is too warm, so the AC setpoint is lowered.
The output is quantized to the configured action space by ``mapping.nearest``.
"""
import math

from .base_controller import BaseController


class PIDController(BaseController):
    def __init__(self, mapping):
        super().__init__(mapping)
        self.integral = 0.0
        self.previous_error = None
        self.target = None

    @staticmethod
    def _parameter(parameters, name, default):
        value = parameters.get(name, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"PID 参数 {name} 无效")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(f"PID 参数 {name} 无效")
        return number

    def _fan(self, parameters):
        fan = parameters.get("fan_level")
        if fan is None:
            # Older callers do not send fan_level. Prefer the legacy levels,
            # then fall back to the first level supported by the action space.
            for candidate in ("High", "3", "Medium", "2", "Low", "1"):
                if candidate in self.mapping.fans:
                    fan = candidate
                    break
            else:
                fan = self.mapping.fans[-1]
        if not isinstance(fan, str) or not fan.strip():
            raise ValueError("PID 风档无效")
        fan = self.mapping.normalize_fan(fan)
        if fan not in self.mapping.fans:
            raise ValueError("PID 风档超出允许范围")
        return fan

    def compute(self, context):
        parameters = context.parameters or {}
        observation = context.observation or {}

        temperature = observation.get("air_temperature")
        if isinstance(temperature, bool) or not isinstance(temperature, (int, float)):
            raise ValueError("PID 需要有效室温")
        temperature = float(temperature)
        if not math.isfinite(temperature):
            raise ValueError("PID 需要有效室温")

        target = self._parameter(parameters, "target", 26)
        if self.target is not None and abs(target - self.target) > 1e-9:
            # Do not carry integral/derivative state across a setpoint change.
            self.integral = 0.0
            self.previous_error = None
        self.target = target

        kp = self._parameter(parameters, "kp", 1.2)
        ki = self._parameter(parameters, "ki", 0.006)
        kd = self._parameter(parameters, "kd", 0)
        integral_limit = abs(self._parameter(parameters, "integral_limit", 300))
        bias = self._parameter(parameters, "bias", target)
        fan = self._fan(parameters)

        dt = context.dt
        if isinstance(dt, bool) or not isinstance(dt, (int, float)) or not math.isfinite(float(dt)) or dt <= 0:
            dt = 1.0
        dt = float(dt)

        error = temperature - target
        candidate_integral = self.integral + error * dt
        if integral_limit > 0:
            candidate_integral = max(-integral_limit, min(integral_limit, candidate_integral))
        else:
            candidate_integral = 0.0

        derivative = 0.0 if self.previous_error is None else (error - self.previous_error) / dt
        output = bias - kp * error - ki * candidate_integral - kd * derivative

        low, high = min(self.mapping.temperatures), max(self.mapping.temperatures)
        clamped = min(high, max(low, output))

        # Anti-windup: stop accumulating when the output is already saturated
        # in the direction the error would push it further.
        saturated = (output <= low and error > 0) or (output >= high and error < 0)
        if not saturated:
            self.integral = candidate_integral
        self.previous_error = error

        return self.mapping.nearest(clamped, fan)
