"""Korrelasjons-ID og trygg forespørselslogging."""

from __future__ import annotations

import json
import logging
from time import perf_counter

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from ..services.request_observability import current_stats, start_request

logger = logging.getLogger(__name__)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        incoming = request.headers.get("x-request-id")
        stats = start_request(request.url.path, incoming)
        started = perf_counter()
        status = 500
        response_size = 0
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-Id"] = stats.request_id
            body = getattr(response, "body", None)
            if isinstance(body, (bytes, bytearray)):
                response_size = len(body)
            return response
        except Exception as exc:
            stats.error_type = type(exc).__name__
            raise
        finally:
            duration_ms = round((perf_counter() - started) * 1000, 2)
            snapshot = current_stats() or stats
            logger.info(
                "request %s",
                json.dumps(
                    {
                        "request_id": snapshot.request_id,
                        "endpoint": snapshot.endpoint,
                        "http_status": status,
                        "duration_ms": duration_ms,
                        "queue_wait_ms": snapshot.queue_wait_ms,
                        "database_time_ms": round(snapshot.database_time_ms, 2),
                        "database_query_count": snapshot.database_query_count,
                        "fit_read_time_ms": round(snapshot.fit_read_time_ms, 2),
                        "fit_read_count": snapshot.fit_read_count,
                        "cache_status": snapshot.cache_status,
                        "background_job_id": snapshot.background_job_id,
                        "error_type": snapshot.error_type,
                        "response_size_bytes": response_size,
                    }
                ),
            )
