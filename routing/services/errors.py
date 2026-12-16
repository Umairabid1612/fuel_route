from __future__ import annotations

from typing import Any


class RoutingError(Exception):
    """Base error with a stable code, a caller-safe message and a suggested HTTP status."""

    code = "routing_error"
    http_status = 500

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class InvalidParameter(RoutingError):
    code = "invalid_parameter"
    http_status = 400


class InvalidLocation(RoutingError):
    code = "invalid_location"
    http_status = 400


class UnsupportedLocation(RoutingError):
    code = "unsupported_location"
    http_status = 422


class AmbiguousLocation(RoutingError):
    code = "ambiguous_location"
    http_status = 422


class LocationNotFound(RoutingError):
    code = "location_not_found"
    http_status = 422


class NoRouteFound(RoutingError):
    code = "no_route_found"
    http_status = 422


class MalformedProviderResponse(RoutingError):
    code = "provider_malformed_response"
    http_status = 502


class ProviderUnavailable(RoutingError):
    code = "provider_unavailable"
    http_status = 503


class ProviderQuotaExceeded(ProviderUnavailable):
    code = "provider_quota_exceeded"


class ProviderTimeout(RoutingError):
    code = "provider_timeout"
    http_status = 504


class CallBudgetExceeded(RoutingError):
    code = "call_budget_exceeded"
    http_status = 503
