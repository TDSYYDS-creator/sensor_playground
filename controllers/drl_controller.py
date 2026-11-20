from .base_controller import BaseController

class DRLController(BaseController):
    deployed = False
    def compute(self, context):
        raise NotImplementedError("DRL not deployed: supply verified model weights and inference adapter")
