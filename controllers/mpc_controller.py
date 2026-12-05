from .base_controller import BaseController

class MPCController(BaseController):
    deployed = True
    def compute(self, context):
        raise NotImplementedError("MPC not deployed: supply a validated model and optimizer")
