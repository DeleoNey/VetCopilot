import logging
import re
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware

from app.core.logging_setup import request_id_var

access_logger = logging.getLogger("app.access")
_SAFE = re.compile(r"[A-Za-z0-9._-]{1,64}")


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        incoming = request.headers.get("X-Request-ID", "")
        request_id = incoming if _SAFE.fullmatch(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        start = time.perf_counter()
        try:
            try:
                response = await call_next(request)
            except Exception:
                access_logger.exception(
                    "request failed",
                    extra={"method": request.method, "path": request.url.path, "status_code": 500},
                )
                raise
            response.headers["X-Request-ID"] = request_id
            access_logger.info(
                "request completed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": round((time.perf_counter() - start) * 1000, 2),
                },
            )
            return response
        finally:
            request_id_var.reset(token)
