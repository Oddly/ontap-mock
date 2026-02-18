"""EMS event store — shared between the REST API and syslog generator.

Events accumulate in a ring buffer. The syslog generator writes events,
the REST API reads them.
"""

import threading
import time
from collections import deque
from datetime import datetime, timezone

from . import model


class EMSStore:
    def __init__(self, maxlen: int = 5000):
        self._events: deque = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._index_counters: dict[str, int] = {
            n["name"]: 1 for n in model.NODES
        }

    def add_event(self, node_name: str, message_name: str, severity: str,
                  log_message: str, params: list[dict] | None = None) -> dict:
        node = next(n for n in model.NODES if n["name"] == node_name)
        with self._lock:
            idx = self._index_counters[node_name]
            self._index_counters[node_name] = idx + 1

        event = {
            "node": {"name": node["name"], "uuid": node["uuid"],
                     "_links": {"self": {"href": f"/api/cluster/nodes/{node['uuid']}"}}},
            "index": idx,
            "time": datetime.now(timezone.utc).isoformat(),
            "message": {"severity": severity, "name": message_name},
            "log_message": log_message,
            "source": "ontap-mock",
        }
        if params:
            event["parameters"] = params

        with self._lock:
            self._events.append(event)

        return event

    def get_events(self) -> list[dict]:
        with self._lock:
            return list(self._events)


ems_store = EMSStore()
