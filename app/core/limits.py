from fastapi import HTTPException, Request
from redis.asyncio import Redis
from starlette.responses import JSONResponse

from app.core.config import get_settings


async def limit_auth_attempts(request: Request) -> None:
    # Local-only deployment: proxy requests share one local address. Forwarded IPs
    # are deliberately not trusted. No email/user data is stored in Redis keys.
    address = request.client.host if request.client else "unknown"
    try:
        async with Redis.from_url(
            get_settings().redis_url, socket_timeout=2, socket_connect_timeout=2
        ) as redis:
            key = f"auth-attempts:{address}"
            attempts = await redis.incr(key)
            await redis.expire(key, 900, nx=True)
    except Exception as exc:
        raise HTTPException(503, "Authentication rate limiter unavailable") from exc
    if attempts > 100:
        raise HTTPException(429, "Too many authentication attempts. Try again in 15 minutes.")


class RequestSizeLimit:
    """Bound multipart parsing and chunked bodies before temporary disk writes."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        maximum = get_settings().max_upload_bytes + 65536
        headers = dict(scope["headers"])
        content_length = headers.get(b"content-length", b"0")
        try:
            too_large = int(content_length) > maximum
        except ValueError:
            too_large = True
        if too_large:
            response = JSONResponse(
                {
                    "code": "http_413",
                    "message": "Request body too large",
                    "details": None,
                    "request_id": scope.get("state", {}).get("request_id"),
                },
                status_code=413,
            )
            await response(scope, receive, send)
            return
        consumed = 0

        async def bounded_receive():
            nonlocal consumed
            message = await receive()
            consumed += len(message.get("body", b""))
            if consumed > maximum:
                raise HTTPException(413, "Request body too large")
            return message

        await self.app(scope, bounded_receive, send)
