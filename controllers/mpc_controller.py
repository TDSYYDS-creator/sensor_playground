from .base_controller import BaseController

class MPCController(BaseController):
    deployed = False
    def compute(self, context):
        raise NotImplementedError("MPC not deployed: supply a validated model and optimizer")
