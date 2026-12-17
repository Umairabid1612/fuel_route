"""OpenAPI component schemas (documentation only; not used for response rendering)."""

from __future__ import annotations

from drf_spectacular.utils import extend_schema_field, inline_serializer
from rest_framework import serializers

from routing.services.trip_serialization import MONETARY_NOTE

RATIONAL_STR = (
    "Exact rational serialized as a decimal string or reduced fraction "
    "`numerator/denominator` (e.g. `75/2` for 37.5). Integer values omit the denominator."
)
USD_DISPLAY = (
    "USD decimal string; amounts are rounded half-up to cents for display. "
    "Use the paired `*_exact` field when present for the unrounded decimal string."
)
USD_EXACT = "USD decimal string from exact rational arithmetic before display rounding."


@extend_schema_field(
    {
        "oneOf": [
            {
                "type": "string",
                "minLength": 1,
                "description": "US address or place name (Geoapify geocode, contiguous US).",
                "example": "Chicago, IL",
            },
            {
                "type": "object",
                "required": ["lat", "lon"],
                "properties": {
                    "lat": {
                        "type": "number",
                        "format": "double",
                        "minimum": -90,
                        "maximum": 90,
                        "description": "WGS84 latitude.",
                    },
                    "lon": {
                        "type": "number",
                        "format": "double",
                        "minimum": -180,
                        "maximum": 180,
                        "description": "WGS84 longitude.",
                    },
                },
                "description": "Coordinate endpoint (contiguous US bounds enforced).",
                "example": {"lat": 32.7767, "lon": -96.797},
            },
        ]
    }
)
class EndpointInputField(serializers.JSONField):
    pass


class RationalField(serializers.CharField):
    def __init__(self, **kwargs):
        kwargs.setdefault("help_text", RATIONAL_STR)
        super().__init__(**kwargs)


class UsdDisplayField(serializers.CharField):
    def __init__(self, **kwargs):
        kwargs.setdefault("help_text", USD_DISPLAY)
        super().__init__(**kwargs)


class UsdExactField(serializers.CharField):
    def __init__(self, **kwargs):
        kwargs.setdefault("help_text", USD_EXACT)
        super().__init__(**kwargs)


LatLonDocSerializer = inline_serializer(
    name="LatLon",
    fields={
        "lat": serializers.FloatField(),
        "lon": serializers.FloatField(),
    },
)

ResolvedEndpointDocSerializer = inline_serializer(
    name="ResolvedEndpoint",
    fields={
        "lat": serializers.FloatField(),
        "lon": serializers.FloatField(),
        "source": serializers.CharField(
            help_text="How the endpoint was resolved (`coordinates`, `geocode`, etc.)."
        ),
        "label": serializers.CharField(required=False),
        "confidence": serializers.FloatField(required=False),
        "result_type": serializers.CharField(required=False),
        "state_code": serializers.CharField(required=False),
    },
)

GeoJsonGeometryDocSerializer = inline_serializer(
    name="RouteGeoJsonGeometry",
    fields={
        "type": serializers.ChoiceField(
            choices=["LineString", "MultiLineString"],
            help_text="GeoJSON geometry type for the truck route polyline.",
        ),
        "coordinates": serializers.JSONField(
            help_text=(
                "GeoJSON coordinate ring(s) as `[lon, lat]` pairs. Production responses "
                "include every routed vertex (often thousands of points); Swagger examples "
                "abbreviate this array."
            )
        ),
    },
)

RouteBlockDocSerializer = inline_serializer(
    name="RouteBlock",
    fields={
        "distance_m": serializers.FloatField(),
        "duration_s": serializers.FloatField(),
        "mode": serializers.CharField(),
        "geometry": GeoJsonGeometryDocSerializer,
        "provider": serializers.CharField(),
        "source": serializers.CharField(help_text="`live` or cache/fixture label."),
        "reconciliation_warning": serializers.CharField(allow_null=True, required=False),
        "endpoint_snapping": inline_serializer(
            name="EndpointSnapping",
            fields={
                "start_snap_m": serializers.FloatField(required=False),
                "finish_snap_m": serializers.FloatField(required=False),
                "fail_threshold_m": serializers.FloatField(required=False),
                "report_threshold_m": serializers.FloatField(required=False),
                "significant_snap": serializers.BooleanField(required=False),
            },
        ),
    },
)

_CANDIDATE_STATION_FIELDS = {
        "opis_id": serializers.CharField(),
        "name": serializers.CharField(),
        "address": serializers.CharField(),
        "city": serializers.CharField(),
        "state": serializers.CharField(),
        "coordinates": LatLonDocSerializer,
        "physical_location_key": serializers.CharField(required=False),
        "colocated_rank": serializers.IntegerField(required=False),
        "colocated_count": serializers.IntegerField(required=False),
        "median_price_usd_per_gallon": UsdExactField(),
        "min_price_usd_per_gallon": UsdExactField(required=False),
        "max_price_usd_per_gallon": UsdExactField(required=False),
        "price_observation_count": serializers.IntegerField(),
        "distinct_price_count": serializers.IntegerField(required=False),
        "price_ambiguous": serializers.BooleanField(),
        "chainage_m": serializers.FloatField(required=False),
        "lateral_m": serializers.FloatField(required=False),
        "estimated_detour_m": serializers.FloatField(),
        "detour_method": serializers.CharField(required=False),
        "detour_verified": serializers.BooleanField(),
        "projection_ambiguous": serializers.BooleanField(required=False),
        "occurrence_count": serializers.IntegerField(required=False),
        "location_source": serializers.CharField(),
        "match_method": serializers.CharField(),
        "matcher_version": serializers.CharField(required=False),
}

CandidateStationListDocSerializer = inline_serializer(
    name="CandidateStation",
    fields=_CANDIDATE_STATION_FIELDS,
    many=True,
)

FuelPlanFeasibleDocSerializer = inline_serializer(
    name="FuelPlanFeasible",
    fields={
        "model": serializers.CharField(),
        "includes_detours": serializers.BooleanField(),
        "feasible": serializers.BooleanField(),
        "route_distance_mi": RationalField(),
        "detour_miles": RationalField(),
        "driving_miles": RationalField(),
        "starting_fuel_gallons": RationalField(),
        "fuel_consumed_gallons": RationalField(),
        "fuel_purchased_gallons": RationalField(),
        "remaining_fuel_gallons": RationalField(),
        "reserve_gallons": RationalField(),
        "total_purchase_expenditure_usd": UsdDisplayField(),
        "total_purchase_expenditure_usd_exact": UsdExactField(),
        "starting_fuel_consumed_gallons": RationalField(),
        "initial_fuel_consumed_cost_usd": UsdDisplayField(allow_null=True, required=False),
        "estimated_total_fuel_consumed_value_usd": UsdDisplayField(
            allow_null=True,
            required=False,
            help_text="Present when initial_fuel_price_per_gallon was supplied.",
        ),
    },
)

FuelPlanInfeasibleDocSerializer = inline_serializer(
    name="FuelPlanInfeasible",
    fields={
        "model": serializers.CharField(),
        "feasible": serializers.BooleanField(),
        "reason": serializers.CharField(),
        "message": serializers.CharField(),
        "reachable_mi": RationalField(required=False),
        "blocked_at_mi": RationalField(required=False),
    },
)

_OPTIMIZED_STOP_FIELDS = {
        "stop_number": serializers.IntegerField(),
        "station_id": serializers.CharField(),
        "location_id": serializers.CharField(required=False),
        "encounter": serializers.IntegerField(required=False),
        "coordinates": LatLonDocSerializer,
        "chainage_mi": RationalField(required=False),
        "price_usd_per_gallon": UsdExactField(),
        "gallons_purchased": RationalField(),
        "purchase_cost_usd": UsdDisplayField(),
        "purchase_cost_usd_exact": UsdExactField(required=False),
        "route_miles_from_previous": RationalField(),
        "driving_miles_from_previous": RationalField(),
        "fuel_on_arrival_gallons": RationalField(),
        "fuel_on_departure_gallons": RationalField(),
        "station_name": serializers.CharField(required=False),
        "station_address": serializers.CharField(required=False),
}

OptimizedStopListDocSerializer = inline_serializer(
    name="OptimizedStop",
    fields=_OPTIMIZED_STOP_FIELDS,
    many=True,
)

TripComparisonDocSerializer = inline_serializer(
    name="TripComparison",
    fields={
        "baseline_model": serializers.CharField(required=False),
        "baseline_purchase_expenditure_usd": UsdDisplayField(allow_null=True, required=False),
        "comparable_savings_usd": UsdDisplayField(allow_null=True, required=False),
        "savings_note": serializers.CharField(allow_null=True, required=False),
        "reference_fixed_route_model": serializers.CharField(required=False),
        "fixed_route_feasible": serializers.BooleanField(required=False),
    },
)

TripAssumptionsDocSerializer = inline_serializer(
    name="TripAssumptions",
    fields={
        "tank_capacity_gallons": serializers.CharField(default="50"),
        "miles_per_gallon": serializers.CharField(default="10"),
        "monetary_units": serializers.CharField(default="USD"),
        "serialization_note": serializers.CharField(default=MONETARY_NOTE),
    },
)

ExternalCallsDocSerializer = inline_serializer(
    name="ExternalCalls",
    fields={
        "http_attempts": serializers.IntegerField(),
        "attempts_by_api": serializers.JSONField(required=False),
        "cache_hits_by_api": serializers.JSONField(required=False),
        "estimated_credits": serializers.IntegerField(required=False),
        "provider_ms": serializers.FloatField(required=False),
        "cache_ms": serializers.FloatField(required=False),
        "calls": serializers.JSONField(required=False),
    },
)

TripMetadataDocSerializer = inline_serializer(
    name="TripMetadata",
    fields={
        "routing_provider": serializers.CharField(),
        "routing_profile": serializers.CharField(),
        "optimizer_methodology": serializers.CharField(),
        "optimizer_version": serializers.CharField(),
        "response_serializer_version": serializers.CharField(),
        "dataset_source_hash_prefix": serializers.CharField(),
        "station_matcher_version": serializers.CharField(),
        "detour_verification_status": serializers.CharField(),
        "coverage": inline_serializer(
            name="CorridorCoverage",
            fields={
                "eligible_candidates": serializers.IntegerField(),
                "unresolved_in_corridor": serializers.IntegerField(),
            },
        ),
        "limitations": serializers.ListField(child=serializers.CharField()),
        "external_calls": ExternalCallsDocSerializer,
        "timings_ms": serializers.JSONField(),
    },
)

PlanShareDocSerializer = inline_serializer(
    name="PlanShare",
    fields={
        "id": serializers.CharField(help_text="Opaque token; treat as a secret."),
        "ttl_seconds": serializers.IntegerField(),
        "persistent": serializers.BooleanField(),
    },
)

FuelPlanErrorDocSerializer = inline_serializer(
    name="FuelPlanError",
    fields={
        "code": serializers.CharField(),
        "message": serializers.CharField(),
        "reason": serializers.CharField(required=False),
    },
)


class OptimizeTripRequestDocSerializer(serializers.Serializer):
    start = EndpointInputField(help_text="Trip origin (address or coordinates).")
    finish = EndpointInputField(help_text="Trip destination (address or coordinates).")
    initial_fuel_gallons = serializers.FloatField(
        required=False,
        default=50,
        min_value=0,
        max_value=50,
        help_text="Fuel on board at departure (0–50 gal, tank capacity 50).",
    )
    initial_fuel_price_per_gallon = serializers.CharField(
        required=False,
        help_text=(
            "Optional decimal string or number: values on-board fuel for "
            "`initial_fuel_consumed_cost_usd`; purchases still use corridor retail medians."
        ),
    )
    reserve = serializers.FloatField(
        required=False,
        default=0,
        min_value=0,
        max_value=50,
        help_text="Gallons kept in reserve (0–50; with initial cannot exceed tank).",
    )
    corridor_miles = serializers.FloatField(
        required=False,
        default=1.0,
        min_value=0,
        help_text="Half-width of the station search corridor along the route (miles).",
    )


CorridorCandidatesDocSerializer = inline_serializer(
    name="CorridorCandidates",
    fields={
        "corridor_m": serializers.FloatField(required=False),
        "count": serializers.IntegerField(),
        "physical_locations": serializers.IntegerField(required=False),
        "ambiguous_locations": serializers.IntegerField(required=False),
        "unresolved_station_ids": serializers.ListField(child=serializers.CharField()),
        "stations": CandidateStationListDocSerializer,
    },
)

CorridorCandidatesInfeasibleDocSerializer = inline_serializer(
    name="CorridorCandidatesInfeasible",
    fields={
        "count": serializers.IntegerField(required=False),
        "stations": CandidateStationListDocSerializer,
        "unresolved_station_ids": serializers.ListField(
            child=serializers.CharField(), required=False
        ),
    },
)


class OptimizeTripSuccessDocSerializer(serializers.Serializer):
    feasible = serializers.BooleanField()
    start = ResolvedEndpointDocSerializer
    finish = ResolvedEndpointDocSerializer
    route = RouteBlockDocSerializer
    candidates = CorridorCandidatesDocSerializer
    fuel_plan = FuelPlanFeasibleDocSerializer
    optimized_stops = OptimizedStopListDocSerializer
    comparison = TripComparisonDocSerializer
    assumptions = TripAssumptionsDocSerializer
    metadata = TripMetadataDocSerializer
    map_url = serializers.URLField(
        required=False,
        help_text="Present when the shared-plan cache write succeeded.",
    )
    plan = PlanShareDocSerializer


class OptimizeTripInfeasibleDocSerializer(serializers.Serializer):
    feasible = serializers.BooleanField()
    start = ResolvedEndpointDocSerializer
    finish = ResolvedEndpointDocSerializer
    route = RouteBlockDocSerializer
    candidates = CorridorCandidatesInfeasibleDocSerializer
    fuel_plan = FuelPlanInfeasibleDocSerializer
    optimized_stops = OptimizedStopListDocSerializer
    comparison = TripComparisonDocSerializer
    assumptions = TripAssumptionsDocSerializer
    metadata = TripMetadataDocSerializer
    error = FuelPlanErrorDocSerializer


RoutingErrorBodyDocSerializer = inline_serializer(
    name="RoutingErrorBody",
    fields={
        "code": serializers.CharField(
            help_text="Stable machine-readable code (e.g. invalid_parameter, plan_expired)."
        ),
        "message": serializers.CharField(),
        "details": serializers.JSONField(
            required=False,
            help_text="Optional structured context (validation errors, provider status, …).",
        ),
    },
)

PlanExpiredErrorDocSerializer = inline_serializer(
    name="PlanExpiredError",
    fields={
        "code": serializers.ChoiceField(choices=["plan_expired"]),
        "message": serializers.CharField(),
    },
)


class RoutingErrorDocSerializer(serializers.Serializer):
    error = RoutingErrorBodyDocSerializer
    external_calls = ExternalCallsDocSerializer
    timings_ms = serializers.JSONField(required=False)


class PlanExpiredDocSerializer(serializers.Serializer):
    error = PlanExpiredErrorDocSerializer


OPTIMIZE_SUCCESS_EXAMPLE = {
    "feasible": True,
    "start": {"lat": 32.78, "lon": -96.8, "source": "coordinates", "label": "Start"},
    "finish": {"lat": 33.2, "lon": -96.6, "source": "coordinates"},
    "route": {
        "distance_m": 321868.8,
        "duration_s": 12600,
        "mode": "truck",
        "geometry": {
            "type": "LineString",
            "coordinates": [[-96.8, 32.78], [-96.72, 32.95], [-96.6, 33.2]],
        },
        "provider": "geoapify",
        "source": "live",
        "reconciliation_warning": None,
        "endpoint_snapping": {
            "start_snap_m": 12,
            "finish_snap_m": 18,
            "significant_snap": False,
        },
    },
    "candidates": {
        "corridor_m": 1609.34,
        "count": 1,
        "physical_locations": 1,
        "ambiguous_locations": 0,
        "unresolved_station_ids": [],
        "stations": [
            {
                "opis_id": "12345",
                "name": "Example Travel Center",
                "address": "1 Example Rd",
                "city": "Exampleton",
                "state": "TX",
                "coordinates": {"lat": 32.95, "lon": -96.72},
                "median_price_usd_per_gallon": "3.00",
                "price_observation_count": 2,
                "price_ambiguous": False,
                "estimated_detour_m": 400,
                "detour_verified": False,
                "location_source": "atp_match",
                "match_method": "overture",
            }
        ],
    },
    "fuel_plan": {
        "model": "estimated_detour",
        "includes_detours": True,
        "feasible": True,
        "route_distance_mi": "200",
        "detour_miles": "0",
        "driving_miles": "200",
        "starting_fuel_gallons": "75/2",
        "fuel_consumed_gallons": "20",
        "fuel_purchased_gallons": "12",
        "remaining_fuel_gallons": "42",
        "reserve_gallons": "0",
        "total_purchase_expenditure_usd": "36.00",
        "total_purchase_expenditure_usd_exact": "36.00",
        "starting_fuel_consumed_gallons": "20",
        "initial_fuel_consumed_cost_usd": None,
    },
    "optimized_stops": [
        {
            "stop_number": 1,
            "station_id": "12345",
            "coordinates": {"lat": 32.95, "lon": -96.72},
            "price_usd_per_gallon": "3.00",
            "gallons_purchased": "12",
            "purchase_cost_usd": "36.00",
            "purchase_cost_usd_exact": "36.00",
            "route_miles_from_previous": "120",
            "driving_miles_from_previous": "120",
            "fuel_on_arrival_gallons": "38",
            "fuel_on_departure_gallons": "50",
            "station_name": "Example Travel Center",
            "station_address": "1 Example Rd, Exampleton, TX",
        }
    ],
    "comparison": {
        "baseline_model": "baseline_fill",
        "baseline_purchase_expenditure_usd": "48.00",
        "comparable_savings_usd": "12.00",
        "savings_note": "Same assumptions as the optimized plan.",
        "fixed_route_feasible": True,
    },
    "assumptions": {
        "tank_capacity_gallons": "50",
        "miles_per_gallon": "10",
        "monetary_units": "USD",
        "serialization_note": MONETARY_NOTE,
    },
    "metadata": {
        "routing_provider": "geoapify",
        "routing_profile": "truck",
        "optimizer_methodology": "estimated_detour",
        "optimizer_version": "detour_dp_greedy_v1",
        "response_serializer_version": "v1",
        "external_calls": {"http_attempts": 1, "estimated_credits": 4},
        "timings_ms": {"optimizer_ms": 3.25},
        "limitations": [],
        "coverage": {"eligible_candidates": 1, "unresolved_in_corridor": 0},
        "detour_verification_status": "estimated_lateral_x2_not_road_verified",
        "dataset_source_hash_prefix": "abcd1234",
        "station_matcher_version": "phase0",
    },
    "map_url": "http://127.0.0.1:8082/plan/example-token",
    "plan": {"id": "example-token", "ttl_seconds": 1800, "persistent": False},
}

OPTIMIZE_INFEASIBLE_EXAMPLE = {
    "feasible": False,
    "start": {"lat": 40.71, "lon": -74.01, "source": "coordinates"},
    "finish": {"lat": 34.05, "lon": -118.24, "source": "coordinates"},
    "route": {
        "distance_m": 4500000,
        "duration_s": 160000,
        "mode": "truck",
        "geometry": {
            "type": "LineString",
            "coordinates": [[-74.01, 40.71], [-96.0, 38.0], [-118.24, 34.05]],
        },
        "provider": "geoapify",
        "source": "live",
    },
    "candidates": {"count": 0, "stations": [], "unresolved_station_ids": []},
    "fuel_plan": {
        "model": "estimated_detour",
        "feasible": False,
        "reason": "cannot_reach_first_station",
        "message": "Starting fuel cannot reach the first fueling location.",
        "reachable_mi": "50",
    },
    "optimized_stops": [],
    "comparison": {},
    "assumptions": {"tank_capacity_gallons": "50", "miles_per_gallon": "10"},
    "metadata": {
        "external_calls": {"http_attempts": 1},
        "timings_ms": {"optimizer_ms": 1.1},
        "limitations": [],
        "coverage": {"eligible_candidates": 0, "unresolved_in_corridor": 0},
        "detour_verification_status": "estimated_lateral_x2_not_road_verified",
        "routing_provider": "geoapify",
        "routing_profile": "truck",
        "optimizer_methodology": "estimated_detour",
        "optimizer_version": "detour_dp_greedy_v1",
        "response_serializer_version": "v1",
        "dataset_source_hash_prefix": "abcd1234",
        "station_matcher_version": "phase0",
    },
    "error": {
        "code": "fuel_plan_infeasible",
        "message": "Starting fuel cannot reach the first fueling location.",
        "reason": "cannot_reach_first_station",
    },
}

ROUTING_ERROR_EXAMPLE = {
    "error": {
        "code": "invalid_parameter",
        "message": "Invalid request body.",
        "details": {"validation_errors": {"start": ["This field is required."]}},
    },
    "external_calls": {"http_attempts": 0},
    "timings_ms": {},
}

PLAN_EXPIRED_EXAMPLE = {
    "error": {
        "code": "plan_expired",
        "message": (
            "This trip link is unknown or has expired. Shared trips stay in the cache "
            "for 1800 seconds and are not stored permanently."
        ),
    },
}