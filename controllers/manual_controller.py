from .base_controller import BaseController

class ManualController(BaseController):
    def compute(self, context):
        return context.previous_action
