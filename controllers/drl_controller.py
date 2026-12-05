from .base_controller import BaseController

class DRLController(BaseController):
    deployed =True
    def compute(self, context):
        raise NotImplementedError("DRL not deployed: supply verified model weights and inference adapter")
