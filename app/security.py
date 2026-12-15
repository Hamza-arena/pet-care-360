from collections import defaultdict, deque
from threading import Lock
from time import monotonic


class LoginRateLimiter:
    """Process-local limiter for Phase 1; shared storage is Phase 6 work."""

    def __init__(self, max_failures=5, window_seconds=900):
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._failures = defaultdict(deque)
        self._lock = Lock()

    def _prune(self, key, now):
        failures = self._failures[key]
        while failures and now - failures[0] >= self.window_seconds:
            failures.popleft()
        return failures

    def allowed(self, key):
        with self._lock:
            return len(self._prune(key, monotonic())) < self.max_failures

    def record_failure(self, key):
        with self._lock:
            failures = self._prune(key, monotonic())
            failures.append(monotonic())

    def reset(self, key):
        with self._lock:
            self._failures.pop(key, None)
