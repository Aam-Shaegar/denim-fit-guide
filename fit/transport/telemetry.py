from collections import Counter, defaultdict
from datetime import UTC, datetime
from threading import Lock


class Traffic:
    def __init__(self):
        self.since = datetime.now(UTC)
        self.lock = Lock()
        self.counters = defaultdict(Counter)

    def record(self, shop: str | None, status: int, duration: float):
        if not shop:
            return
        with self.lock:
            values = self.counters[shop]
            values["requests"] += 1
            values[f"http_{status // 100}xx"] += 1
            values["server_ms"] += duration
            values["over_300ms"] += int(duration > 300)

    def read(self, shop: str) -> dict:
        with self.lock:
            return {"since": self.since, **self.counters[shop]}
