"""Request limits, keys and response headers."""

import hashlib
import hmac
import ipaddress
import math
import time
from collections import OrderedDict
from collections.abc import Callable

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_TRACKED_CLIENTS = 10_000

HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
        "connect-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


class RateLimiter:
    """A token bucket per client, in the memory of this instance only. It slows one
    client down; it is not a global quota when several instances run."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._capacity = float(per_minute)
        self._per_second = per_minute / 60
        self._clock = clock
        self._buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()

    def wait_time(self, client: str) -> int:
        """Take one token. Returns 0, or the seconds to wait if there is none."""
        now = self._clock()
        tokens, last = self._buckets.pop(client, (self._capacity, now))
        tokens = min(self._capacity, tokens + (now - last) * self._per_second)
        allowed = tokens >= 1
        self._buckets[client] = (tokens - 1 if allowed else tokens, now)
        if len(self._buckets) > MAX_TRACKED_CLIENTS:
            self._buckets.popitem(last=False)
        return 0 if allowed else math.ceil((1 - tokens) / self._per_second)


def client_key(request: Request, behind_platform: bool) -> str:
    """The client address. X-Forwarded-For counts only on the platform, which
    overwrites it; anywhere else a client could send a new value each time."""
    address = request.client.host if request.client else "unknown"
    if behind_platform:
        address = request.headers.get("x-forwarded-for", address).split(",")[0].strip()
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    # One IPv6 customer usually holds a whole /64.
    return str(ipaddress.ip_network((ip, 64), strict=False)) if ip.version == 6 else address


def bearer_matches(header: str | None, secret: str) -> bool:
    token = (header or "").removeprefix("Bearer ")
    return hmac.compare_digest(
        hashlib.sha256(token.encode()).digest(), hashlib.sha256(secret.encode()).digest()
    )


class SecurityHeaders:
    """Plain ASGI, so that streamed answers pass through without buffering."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(HEADERS)
            await send(message)

        await self._app(scope, receive, send_with_headers)
