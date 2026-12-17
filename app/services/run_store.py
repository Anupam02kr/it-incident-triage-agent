"""Bounded in-memory storage for recent triage run results."""

from collections import OrderedDict
from threading import Lock
from typing import Optional

from app.api.schemas import TriageResponse


class InMemoryRunStore:
    """Thread-safe LRU-bounded store for recent triage runs."""

    def __init__(self, max_entries: int = 200) -> None:
        self._max_entries = max_entries
        self._lock = Lock()
        self._runs: OrderedDict[str, TriageResponse] = OrderedDict()

    def save(self, response: TriageResponse) -> None:
        with self._lock:
            self._runs[response.run_id] = response
            self._runs.move_to_end(response.run_id)
            while len(self._runs) > self._max_entries:
                self._runs.popitem(last=False)

    def get(self, run_id: str) -> Optional[TriageResponse]:
        with self._lock:
            item = self._runs.get(run_id)
            if item is not None:
                self._runs.move_to_end(run_id)
            return item
