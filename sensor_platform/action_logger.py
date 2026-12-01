"""Append-only UTC action and event audit, private per experiment."""
import csv
import json
import threading
import uuid
from sensor_platform.platform_config import utcnow

ACTION_COLUMNS = ["action_id","requested_timestamp","sent_timestamp","acknowledged_timestamp","effective_timestamp","T_set","fan_level","ac_on","ac_mode","control_policy","policy_version","control_source","infrared_code_id","register_address","communication_success","execution_status","simulation_mode","execution_verified","error"]
EVENT_COLUMNS = ["timestamp","event","details","simulation_mode"]

class ActionLogger:
    def __init__(self, directory, mode="simulated"):
        self.directory, self.mode = directory, mode
        self.lock = threading.Lock()
        for filename, columns in (("actions.csv", ACTION_COLUMNS), ("control_events.csv", EVENT_COLUMNS)):
            with (directory/filename).open("x",encoding="utf-8",newline="") as f:
                csv.DictWriter(f,fieldnames=columns).writeheader()

    def append(self, filename, columns, row):
        with self.lock, (self.directory/filename).open("a",encoding="utf-8",newline="") as f:
            csv.DictWriter(f,fieldnames=columns).writerow(row)

    def action(self, row):
        result = {k: "" for k in ACTION_COLUMNS}
        result.update(action_id=uuid.uuid4().hex, simulation_mode=self.mode)
        result.update(row)
        self.append("actions.csv", ACTION_COLUMNS, result)
        return result

    def event(self, event, **details):
        self.append("control_events.csv", EVENT_COLUMNS, {"timestamp":utcnow().isoformat(),"event":event,"details":json.dumps(details,ensure_ascii=False),"simulation_mode":self.mode})


class DatabaseActionLogger:
    """Action/event audit backed by the continuous platform database."""

    def __init__(self, storage, mode="simulated"):
        self.storage = storage
        self.mode = mode
        self.lock = threading.RLock()

    def action(self, row):
        result = {k: "" for k in ACTION_COLUMNS}
        result.update(action_id=uuid.uuid4().hex, simulation_mode=self.mode)
        result.update(row)
        with self.lock:
            return self.storage.insert_action(result)

    def event(self, event, **details):
        with self.lock:
            return self.storage.insert_event(event, details, self.mode)
