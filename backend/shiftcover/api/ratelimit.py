"""In-memory per-IP rate limit for write requests. Fine for a single-instance demo server."""

import threading
import time
from collections import defaultdict, deque

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
EXEMPT_PREFIXES = ("/api/twilio/",)


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, per_minute: int):
        super().__init__(app)
        self.per_minute = per_minute
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    async def dispatch(self, request: Request, call_next):
        if request.method in WRITE_METHODS and not request.url.path.startswith(EXEMPT_PREFIXES):
            ip = client_ip(request)
            now = time.monotonic()
            with self.lock:
                q = self.hits[ip]
                while q and now - q[0] > 60:
                    q.popleft()
                if len(q) >= self.per_minute:
                    return JSONResponse(
                        {"detail": "Too many requests on this shared demo. Wait a minute."},
                        status_code=429,
                    )
                q.append(now)
        return await call_next(request)
