"""Trusted controller contract; uploaded Python subsets use decide(context)."""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from sensor_platform.action_mapping import Action

@dataclass
class ControlInput:
    observation: dict
    history: list
    previous_action: Action
    timestamp: str
    parameters: dict = field(default_factory=dict)
    disturbances: dict = field(default_factory=dict)
    dt: float = 300

class BaseController(ABC):
    deployed = True

    def __init__(self, mapping):
        self.mapping = mapping

    @abstractmethod
    def compute(self, context: ControlInput) -> Action:
        raise NotImplementedError
