"""Virtual RS-KTC device: FC03 reads and FC06 IR trigger writes."""
from pymodbus.constants import ExcCodes
from pymodbus.datastore import ModbusDeviceContext, ModbusServerContext, ModbusSparseDataBlock
from sensor_platform.action_mapping import Action

class ACDeviceContext(ModbusDeviceContext):
    def __init__(self, mapping, environment):
        self.mapping, self.environment = mapping, environment
        p = mapping.profile
        self.configuration_addresses = [p[k] for k in ("control_mode","power_restore","rotation_enable")] + p["timer_registers"]
        addresses = p["custom_registers"] + self.configuration_addresses + [p[k] for k in ("cool_on","heat_on","off")]
        super().__init__(hr=ModbusSparseDataBlock({a+1: 0 for a in addresses}, mutable=False))

    def setValues(self, func_code, address, values):
        p = self.mapping.profile
        if func_code != 6 or len(values) != 1:
            return ExcCodes.ILLEGAL_FUNCTION
        value = values[0]
        if address in self.configuration_addresses:
            if value != 0:  # Host exclusively owns all control in this experiment.
                return ExcCodes.ILLEGAL_VALUE
        else:
            if value != p["trigger_value"]:
                return ExcCodes.ILLEGAL_VALUE
            action = self.mapping.reverse(address)
            if address == p["off"]:
                old = self.environment.action
                action = Action(old.T_set, old.fan_level, False)
            elif address == p["cool_on"]:
                action = Action()
            if action is None:
                return ExcCodes.ILLEGAL_ADDRESS
            self.environment.apply(action)
        return super().setValues(func_code, address, values)

def build_ac_context(mapping, environment, slave_id=1):
    return ModbusServerContext(devices={slave_id: ACDeviceContext(mapping, environment)}, single=False)
