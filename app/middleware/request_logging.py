import logging
import time
import uuid

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import request_id_var

logger = logging.getLogger("app.request")

REQUEST_ID_HEADER = "X-Request-ID"


class RequestLoggingMiddleware:
    """Logs one line per request (method, path, status, duration) tagged with a correlation id.

    The id comes from an inbound X-Request-ID header if present (so it survives a reverse proxy),
    otherwise a new one is generated; it's echoed back on the response and attached to every log
    record emitted while handling the request via `request_id_var`.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = Headers(scope=scope).get(REQUEST_ID_HEADER) or uuid.uuid4().hex
        token = request_id_var.set(request_id)
        start = time.perf_counter()
        status_code: int | None = None

        async def send_with_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        fields = {"method": scope["method"], "path": scope["path"]}
        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            logger.exception("request failed", extra={**fields, "duration_ms": _since(start)})
            raise
        else:
            client = scope.get("client")
            logger.info(
                "request completed",
                extra={
                    **fields,
                    "status_code": status_code,
                    "duration_ms": _since(start),
                    "client": client[0] if client else None,
                },
            )
        finally:
            request_id_var.reset(token)


def _since(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)
