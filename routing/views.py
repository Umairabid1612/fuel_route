from __future__ import annotations

import logging

from django.conf import settings
from django.db import connection
from django.http import JsonResponse
from django.views import View
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from routing.serializers import OptimizeTripSerializer
from routing.services.errors import InvalidParameter, RoutingError
from routing.services.geoapify import CallStats
from routing.services.route_corridor import default_client
from routing.services.trip_optimize import optimize_trip
from routing.services.trip_serialization import routing_error_body
from routing.services.trip_share import (
    load_shared_trip,
    new_share_token,
    save_shared_trip,
    trip_share_ttl_s,
)

logger = logging.getLogger("routing")


class HealthView(View):
    """Readiness probe: DB connectivity and PostGIS availability."""

    def get(self, request, *args, **kwargs):
        checks: dict[str, object] = {"django": True, "debug": settings.DEBUG}
        try:
            with connection.cursor() as cur:
                cur.execute("SELECT 1")
                checks["database"] = cur.fetchone()[0] == 1
                cur.execute("SELECT PostGIS_Version()")
                checks["postgis_version"] = cur.fetchone()[0]
                cur.execute(
                    """
                    SELECT COUNT(*)
                    FROM pg_extension
                    WHERE extname = 'postgis'
                    """
                )
                checks["postgis_extension"] = cur.fetchone()[0] == 1
            status_code = 200 if checks.get("database") and checks.get("postgis_extension") else 503
        except Exception as exc:  # noqa: BLE001 — health endpoint reports failure type only
            checks["database"] = False
            checks["error"] = exc.__class__.__name__
            status_code = 503
        label = "ok" if status_code == 200 else "unavailable"
        return JsonResponse({"status": label, "checks": checks}, status=status_code)


def _provider_client():
    return default_client()


class OptimizeRouteView(APIView):
    authentication_classes: list = []
    permission_classes: list = []

    _trip_stats: CallStats | None = None
    _trip_timings: dict | None = None

    @extend_schema(
        request=OptimizeTripSerializer,
        responses={200: dict, 422: dict, 400: dict, 502: dict, 503: dict, 504: dict},
        summary="Optimize fuel stops along a truck route",
    )
    def post(self, request, *args, **kwargs):
        serializer = OptimizeTripSerializer(data=request.data)
        if not serializer.is_valid():
            exc = InvalidParameter(
                "Invalid request body.", details={"validation_errors": serializer.errors}
            )
            return Response(
                routing_error_body(exc, None),
                status=status.HTTP_400_BAD_REQUEST,
            )

        self._trip_stats = CallStats()
        try:
            code, body = optimize_trip(
                request.data,
                client=_provider_client(),
                stats=self._trip_stats,
            )
            if isinstance(body, dict) and "route" in body:
                _publish_shared_trip(request, body)
            self._trip_timings = body.get("metadata", {}).get("timings_ms")
            return Response(body, status=code)
        except RoutingError as exc:
            return Response(
                routing_error_body(exc, self._trip_stats),
                status=exc.http_status,
            )


def _publish_shared_trip(request, body: dict) -> None:
    token = new_share_token()
    ttl = trip_share_ttl_s()
    body["map_url"] = request.build_absolute_uri(f"/plan/{token}")
    body["plan"] = {
        "id": token,
        "ttl_seconds": ttl,
        "persistent": False,
    }
    try:
        save_shared_trip(token, body)
    except Exception:  # noqa: BLE001 — a cache miss must not fail a computed trip
        logger.warning("shared trip cache write failed")
        body.pop("map_url", None)
        body.pop("plan", None)


class SharedTripView(APIView):
    """Return a cached optimize response. Does not call the router or optimizer."""

    authentication_classes: list = []
    permission_classes: list = []

    @extend_schema(summary="Fetch a short-lived cached trip without recomputing it")
    def get(self, request, token: str, *args, **kwargs):
        body = load_shared_trip(token)
        if body is None:
            ttl = trip_share_ttl_s()
            response = Response(
                {
                    "error": {
                        "code": "plan_expired",
                        "message": (
                            "This trip link is unknown or has expired. "
                            f"Shared trips stay in the cache for {ttl} seconds "
                            "and are not stored permanently."
                        ),
                    }
                },
                status=status.HTTP_404_NOT_FOUND,
            )
            response["Cache-Control"] = "private, no-store"
            return response
        response = Response(body)
        response["Cache-Control"] = "private, no-store"
        return response