"""In-memory rate limiting. Limits are per process, so run a single worker."""

import ipaddress
import math
import threading
import time
from collections import OrderedDict

from fastapi import HTTPException, Request

MAX_KEYS = 50_000


class RateLimiter:
    """Token buckets that hold one minute's allowance and refill steadily."""

    def __init__(self) -> None:
        self._buckets: OrderedDict[tuple[str, str], tuple[float, float]] = OrderedDict()
        self._lock = threading.Lock()

    def check(self, group: str, key: str, per_minute: int) -> None:
        """Raise a 429 if `key` is over its limit. A limit of 0 means no limit."""
        if per_minute <= 0:
            return
        now = time.monotonic()
        with self._lock:
            tokens, updated = self._buckets.pop((group, key), (float(per_minute), now))
            tokens = min(per_minute, tokens + (now - updated) * per_minute / 60)
            allowed = tokens >= 1
            self._buckets[group, key] = (tokens - 1 if allowed else tokens, now)
            if len(self._buckets) > MAX_KEYS:
                self._buckets.popitem(last=False)
        if not allowed:
            wait = math.ceil((1 - tokens) * 60 / per_minute)
            raise HTTPException(
                429, "too many requests, slow down", headers={"Retry-After": str(wait)}
            )


def client_key(request: Request) -> str:
    host = request.client.host if request.client else "unknown"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if address.version == 6:
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        # One customer usually controls a whole /64.
        return str(ipaddress.ip_network((address, 64), strict=False))
    return host
