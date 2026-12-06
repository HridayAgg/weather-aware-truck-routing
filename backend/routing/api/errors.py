"""Uniform ``{"error": ..., "field": ...}`` error bodies for every failure."""
from __future__ import annotations

import logging
from typing import Any

from rest_framework import exceptions, status
from rest_framework.response import Response

from ..services.errors import ServiceError

logger = logging.getLogger(__name__)


def error_response(message: str, http_status: int, field: str | None = None) -> Response:
    body: dict[str, str] = {"error": message}
    if field:
        body["field"] = field
    return Response(body, status=http_status)


def handle_exception(exc: Exception, context: dict[str, Any]) -> Response:
    if isinstance(exc, ServiceError):
        return error_response(exc.message, exc.status, exc.field)
    if isinstance(exc, exceptions.ValidationError):
        field, message = _first_error(exc.detail)
        return error_response(message, status.HTTP_400_BAD_REQUEST, field)
    if isinstance(exc, exceptions.ParseError):
        return error_response("Request body must be valid JSON.", status.HTTP_400_BAD_REQUEST)
    if isinstance(exc, exceptions.Throttled):
        wait = f" Try again in {int(exc.wait) + 1} s." if exc.wait else ""
        return error_response(f"Too many requests.{wait}", status.HTTP_429_TOO_MANY_REQUESTS)
    if isinstance(exc, exceptions.APIException):
        return error_response(str(exc.detail), exc.status_code)
    logger.exception("Unhandled error in %s", context.get("view"))
    return error_response("Internal server error.", status.HTTP_500_INTERNAL_SERVER_ERROR)


def _first_error(detail: Any, path: str = "") -> tuple[str | None, str]:
    """Flatten DRF's nested error detail to the first ``(field path, message)``."""
    if isinstance(detail, dict):
        for key, value in detail.items():
            return _first_error(value, f"{path}.{key}" if path else str(key))
    if isinstance(detail, list) and detail:
        first = detail[0]
        if isinstance(first, (dict, list)):
            return _first_error(first, path)
        return (path or None, str(first))
    return (path or None, str(detail))
