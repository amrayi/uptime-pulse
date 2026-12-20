import secrets
import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_settings

bearer = HTTPBearer(auto_error=False)
_REQUESTS: dict[str, deque[float]] = defaultdict(deque)
_RATE_WINDOW_SECONDS = 60
_RATE_LIMIT = 60


def require_admin(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> None:
    now = time.monotonic()
    client = request.client.host if request.client else "unknown"
    requests = _REQUESTS[client]
    while requests and now - requests[0] >= _RATE_WINDOW_SECONDS:
        requests.popleft()
    if len(requests) >= _RATE_LIMIT:
        raise HTTPException(status_code=429, detail="Admin request rate limit exceeded")
    requests.append(now)
    if len(_REQUESTS) > 1024:
        for host in list(_REQUESTS):
            if not _REQUESTS[host] or now - _REQUESTS[host][-1] >= _RATE_WINDOW_SECONDS:
                _REQUESTS.pop(host, None)

    expected = get_settings().admin_token
    if credentials is None or not secrets.compare_digest(credentials.credentials, expected):
        raise HTTPException(
            status_code=401,
            detail="Invalid admin token",
            headers={"WWW-Authenticate": "Bearer"},
        )
