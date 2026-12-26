"""One log line per request. No personal data: no messages, names, PNRs, IPs or session IDs.

A session ID counts too: whoever has it can read the chat.
"""

import json
import logging
import time
import uuid
from contextvars import ContextVar

logger = logging.getLogger("app.request")

_request_id: ContextVar[str] = ContextVar("request_id", default="-")


class _AddRequestId(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = _request_id.get()
        return True


def setup_logging() -> None:
    """Every line has the ID of its request, so an error can be found by the ID in the user's response."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(request_id)s] %(name)s: %(message)s")
    for handler in logging.getLogger().handlers:
        handler.addFilter(_AddRequestId())
    # Uvicorn's own line has the IP and the whole address, with the IDs and email addresses in it.
    logging.getLogger("uvicorn.access").disabled = True


class RequestLogMiddleware:
    """Plain ASGI, not BaseHTTPMiddleware, which gets between a stream and a user who leaves."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        request_id = uuid.uuid4().hex[:12]
        token = _request_id.set(request_id)
        fields = scope.setdefault("state", {})["log"] = {}  # request.state.log: a route adds its own fields
        started = time.perf_counter()
        status, finished = 500, False

        async def send_with_id(message):
            nonlocal status, finished
            if message["type"] == "http.response.start":
                status = message["status"]
                message = {**message, "headers": [*message["headers"], (b"x-request-id", request_id.encode())]}
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                finished = True

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            # The pattern, not the address itself, which can have an ID in it.
            path = getattr(scope.get("route"), "path", "unknown")
            if path != "/" or status != 200:  # not every health check
                line = {"request_id": request_id, "method": scope["method"], "path": path, "status": status,
                        "seconds": round(time.perf_counter() - started, 2), **fields}
                if not finished:
                    line["unfinished"] = True  # the user left, or the app failed
                logger.info(json.dumps(line))
            _request_id.reset(token)
