"""Typed service errors. The API layer maps each to an HTTP status and a readable message."""


class ServiceError(Exception):
    status = 500

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.field = field


class ValidationFailure(ServiceError):
    status = 400


class NoRouteError(ServiceError):
    status = 400


class ForecastUnavailable(ServiceError):
    status = 400


class UpstreamError(ServiceError):
    """A third-party service answered with an error or garbage."""

    status = 502


class UpstreamTimeout(UpstreamError):
    status = 504
