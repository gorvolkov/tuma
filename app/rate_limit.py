import math
import time
from collections import deque

from fastapi import HTTPException, Request

MAX_ATTEMPTS = 10
WINDOW_SECONDS = 60.0

_attempts: dict[tuple[str, str], deque[float]] = {}
_last_cleanup = 0.0


def limit_auth_requests(request: Request) -> None:
    global _last_cleanup

    now = time.monotonic()
    client_host = request.client.host if request.client is not None else "unknown"
    key = (request.url.path, client_host)
    attempts = _attempts.setdefault(key, deque())
    cutoff = now - WINDOW_SECONDS

    while attempts and attempts[0] <= cutoff:
        attempts.popleft()

    if len(attempts) >= MAX_ATTEMPTS:
        retry_after = max(1, math.ceil(attempts[0] + WINDOW_SECONDS - now))
        raise HTTPException(
            status_code=429,
            detail="Слишком много попыток. Попробуйте позже.",
            headers={"Retry-After": str(retry_after)},
        )

    attempts.append(now)

    if now - _last_cleanup >= WINDOW_SECONDS:
        for stored_key, stored_attempts in list(_attempts.items()):
            while stored_attempts and stored_attempts[0] <= cutoff:
                stored_attempts.popleft()
            if not stored_attempts:
                del _attempts[stored_key]
        _last_cleanup = now
