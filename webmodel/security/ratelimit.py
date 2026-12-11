"""Per-user request rate limit."""
from __future__ import annotations

import time


class RateLimiter:
    def __init__(self, per_min: int):
        self.rate = per_min / 60.0
        self.cap = max(per_min, 1)
        self.b: dict[str, tuple[float, float]] = {}

    def allow(self, key: str) -> bool:
        if self.rate <= 0:
            return True
        now = time.monotonic()
        tokens, last = self.b.get(key, (self.cap, now))
        tokens = min(self.cap, tokens + (now - last) * self.rate)
        if tokens < 1:
            self.b[key] = (tokens, now)
            return False
        self.b[key] = (tokens - 1, now)
        return True
