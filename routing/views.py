from __future__ import annotations

import logging

from django.conf import settings
from django.db import connection
from django.http import JsonResponse
from django.views import View
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiResponse,
    PolymorphicProxySerializer,
    extend_schema,
)
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from routing.openapi_schemas import (
    OPTIMIZE_INFEASIBLE_EXAMPLE,
    OPTIMIZE_SUCCESS_EXAMPLE,
    PLAN_EXPIRED_EXAMPLE,
    ROUTING_ERROR_EXAMPLE,
    OptimizeTripInfeasibleDocSerializer,
    OptimizeTripRequestDocSerializer,
    OptimizeTripSuccessDocSerializer,
    PlanExpiredDocSerializer,
    RoutingErrorDocSerializer,
)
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
        request=OptimizeTripRequestDocSerializer,
        responses={
            200: OpenApiResponse(
                response=OptimizeTripSuccessDocSerializer,
                description="Feasible fuel plan on the fixed truck route.",
            ),
            422: OpenApiResponse(
                response=PolymorphicProxySerializer(
                    component_name="OptimizeTrip422",
                    serializers=[
                        OptimizeTripInfeasibleDocSerializer,
                        RoutingErrorDocSerializer,
                    ],
                    resource_type_field_name=None,
                ),
                description=(
                    "Fuel plan infeasible (full trip payload) or routing/location rejected "
                    "after validation (compact `error` body)."
                ),
            ),
            400: OpenApiResponse(
                response=RoutingErrorDocSerializer,
                description="Invalid JSON or parameter bounds (no provider calls).",
            ),
            502: OpenApiResponse(
                response=RoutingErrorDocSerializer,
                description="Provider returned a malformed response.",
            ),
            503: OpenApiResponse(
                response=RoutingErrorDocSerializer,
                description="Provider unavailable, quota exceeded, or HTTP call budget exhausted.",
            ),
            504: OpenApiResponse(
                response=RoutingErrorDocSerializer,
                description="Provider or routing deadline exceeded.",
            ),
        },
        summary="Optimize fuel stops along a truck route",
        description=(
            "Builds a Geoapify truck route, loads priced corridor stations, and returns a "
            "detour-aware purchase plan. Gallon fields use exact rational strings; USD purchase "
            "fields use decimal strings with cent rounding — see `assumptions.serialization_note`."
        ),
        examples=[
            OpenApiExample(
                "Coordinates (Dallas → Austin)",
                value={
                    "start": {"lat": 32.7767, "lon": -96.797},
                    "finish": {"lat": 30.2672, "lon": -97.7431},
                    "initial_fuel_gallons": 50,
                },
                request_only=True,
            ),
            OpenApiExample(
                "Addresses (Chicago → Dallas)",
                value={
                    "start": "Chicago, IL",
                    "finish": "Dallas, TX",
                    "initial_fuel_gallons": 37.5,
                },
                request_only=True,
            ),
            OpenApiExample(
                "Feasible plan (compact)",
                value=OPTIMIZE_SUCCESS_EXAMPLE,
                response_only=True,
                status_codes=["200"],
            ),
            OpenApiExample(
                "Infeasible fuel plan",
                value=OPTIMIZE_INFEASIBLE_EXAMPLE,
                response_only=True,
                status_codes=["422"],
            ),
            OpenApiExample(
                "Validation error",
                value=ROUTING_ERROR_EXAMPLE,
                response_only=True,
                status_codes=["400"],
            ),
        ],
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

    @extend_schema(
        summary="Fetch a short-lived cached trip without recomputing it",
        description=(
            "Returns the exact JSON previously produced by `POST /api/v1/routes/optimize/` "
            "(including `map_url` and `plan` when present). Does not call Geoapify or the optimizer."
        ),
        parameters=[
            OpenApiParameter(
                name="token",
                type=str,
                location=OpenApiParameter.PATH,
                description="Opaque `plan.id` from an optimize response or `/plan/<token>` URL.",
            ),
        ],
        responses={
            200: OpenApiResponse(
                response=OptimizeTripSuccessDocSerializer,
                description="Cached trip still within TTL.",
                examples=[
                    OpenApiExample(
                        "Cached optimize payload",
                        value=OPTIMIZE_SUCCESS_EXAMPLE,
                    ),
                ],
            ),
            404: OpenApiResponse(
                response=PlanExpiredDocSerializer,
                description="Unknown or expired share token.",
                examples=[
                    OpenApiExample("Expired plan link", value=PLAN_EXPIRED_EXAMPLE),
                ],
            ),
        },
    )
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