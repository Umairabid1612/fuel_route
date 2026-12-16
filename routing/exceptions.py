from __future__ import annotations

from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from routing.services.errors import RoutingError
from routing.services.trip_serialization import routing_error_body


def routing_exception_handler(exc, context):
    if isinstance(exc, RoutingError):
        stats = getattr(context.get("view"), "_trip_stats", None)
        timings = getattr(context.get("view"), "_trip_timings", None)
        body = routing_error_body(exc, stats, timings_ms=timings)
        return Response(body, status=exc.http_status)
    return drf_exception_handler(exc, context)