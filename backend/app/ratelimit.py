"""Small in-memory sliding-window limiter, so a public demo cannot burn the free LLM quota.

One process only. If the app ever runs on several servers, move the counters to Redis.
"""

import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable


class SlidingWindowLimiter:
    def __init__(self, max_events: int, window_seconds: float, clock: Callable[[], float] = time.monotonic):
        self.max_events = max_events
        self.window = window_seconds
        self.clock = clock
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _trim(self, key: str, now: float) -> deque[float]:
        q = self._events[key]
        while q and now - q[0] >= self.window:
            q.popleft()
        return q

    def allow(self, key: str) -> bool:
        """Record one event for key if allowed. max_events <= 0 turns the limit off."""
        if self.max_events <= 0:
            return True
        now = self.clock()
        with self._lock:
            q = self._trim(key, now)
            if len(q) >= self.max_events:
                return False
            q.append(now)
            return True

    def retry_after(self, key: str) -> int:
        now = self.clock()
        with self._lock:
            q = self._trim(key, now)
            if len(q) < self.max_events or not q:
                return 0
            return max(1, int(self.window - (now - q[0])) + 1)


def client_ip(forwarded_for: str | None, peer: str | None, trust_proxy: bool) -> str:
    """The caller's address. X-Forwarded-For is only believed when we sit behind our own proxy."""
    if trust_proxy and forwarded_for:
        first = forwarded_for.split(",")[0].strip()
        if first:
            return first
    return peer or "unknown"
