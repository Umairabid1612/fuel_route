"""JSON-safe encoding of trip optimization results (Fraction, Decimal, GeoJSON)."""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction
from typing import Any

from routing.services.fuel_model import (
    MODEL_BASELINE,
    MODEL_ESTIMATED_DETOUR,
    MODEL_FIXED_ROUTE,
    FuelPlan,
    Infeasible,
    PlannedStop,
    TripFuelResult,
    round_cents,
    to_decimal,
)
from routing.services.geoapify import (
    ENDPOINT_SNAP_FAIL_M,
    ENDPOINT_SNAP_REPORT_M,
    PROVIDER,
    ProviderRoute,
    ResolvedEndpoint,
)
from routing.services.geometry import RouteGeometry
from routing.services.route_corridor import CandidateStation, RouteCorridorResult
from stations.constants import EXPECTED_SOURCE_SHA256, PHASE0_MATCHER_VERSION

SERIALIZER_VERSION = "v1"
OPTIMIZER_VERSION = "detour_dp_greedy_v1"

MONETARY_NOTE = (
    "USD amounts labeled *_usd are rounded half-up to cents for display. "
    "Fields ending in _exact use decimal strings derived from exact rational arithmetic. "
    "Gallon fields are exact rational strings unless noted. "
    "total_purchase_expenditure_usd is the sum of retail purchases only; "
    "estimated_total_fuel_consumed_value_usd includes on-board fuel only when "
    "initial_fuel_price_per_gallon was supplied."
)


def rational_str(value: Fraction) -> str:
    if value.denominator == 1:
        return str(value.numerator)
    return f"{value.numerator}/{value.denominator}"


def decimal_str(value: Decimal) -> str:
    return format(value, "f")


def geometry_to_geojson(geometry: RouteGeometry) -> dict[str, Any]:
    parts = geometry.parts()
    if len(parts) == 1:
        ring = parts[0]
        return {
            "type": "LineString",
            "coordinates": [[float(lon), float(lat)] for lon, lat in ring],
        }
    return {
        "type": "MultiLineString",
        "coordinates": [
            [[float(lon), float(lat)] for lon, lat in part] for part in parts
        ],
    }


def endpoint_json(ep: ResolvedEndpoint) -> dict[str, Any]:
    out: dict[str, Any] = {
        "lat": ep.lat,
        "lon": ep.lon,
        "source": ep.source,
    }
    if ep.label:
        out["label"] = ep.label
    if ep.confidence is not None:
        out["confidence"] = ep.confidence
    if ep.result_type:
        out["result_type"] = ep.result_type
    if ep.state_code:
        out["state_code"] = ep.state_code
    return out


def candidate_json(c: CandidateStation) -> dict[str, Any]:
    return {
        "opis_id": c.opis_id,
        "name": c.name,
        "address": c.address,
        "city": c.city,
        "state": c.state,
        "coordinates": {"lat": c.lat, "lon": c.lon},
        "physical_location_key": c.physical_location_key,
        "colocated_rank": c.colocated_rank,
        "colocated_count": c.colocated_count,
        "median_price_usd_per_gallon": decimal_str(c.median_price),
        "min_price_usd_per_gallon": decimal_str(c.min_price),
        "max_price_usd_per_gallon": decimal_str(c.max_price),
        "price_observation_count": c.price_observation_count,
        "distinct_price_count": c.distinct_price_count,
        "price_ambiguous": c.price_ambiguous,
        "chainage_m": round(c.chainage_m, 2),
        "lateral_m": round(c.lateral_m, 2),
        "estimated_detour_m": round(c.estimated_detour_m, 2),
        "detour_method": c.detour_method,
        "detour_verified": c.detour_verified,
        "projection_ambiguous": c.projection_ambiguous,
        "occurrence_count": len(c.occurrences),
        "location_source": c.location_source,
        "match_method": c.match_method,
        "matcher_version": c.matcher_version,
    }


def _stop_json(index: int, stop: PlannedStop) -> dict[str, Any]:
    opt = stop.option
    return {
        "stop_number": index,
        "station_id": opt.station_id,
        "location_id": opt.location_id,
        "encounter": opt.encounter,
        "coordinates": None,
        "chainage_mi": rational_str(opt.position_mi),
        "price_usd_per_gallon": decimal_str(opt.price_per_gal),
        "gallons_purchased": rational_str(stop.purchase_gal),
        "purchase_cost_usd": decimal_str(stop.cost_usd),
        "purchase_cost_usd_exact": decimal_str(
            to_decimal(stop.purchase_gal * Fraction(opt.price_per_gal))
        ),
        "route_miles_from_previous": rational_str(stop.route_miles_from_previous),
        "driving_miles_from_previous": rational_str(stop.driving_miles_from_previous),
        "fuel_on_arrival_gallons": rational_str(stop.fuel_on_arrival_gal),
        "fuel_on_departure_gallons": rational_str(stop.fuel_on_departure_gal),
    }


def enrich_stops_with_coordinates(
    stops: tuple[PlannedStop, ...], candidates: list[CandidateStation]
) -> list[dict[str, Any]]:
    by_id = {c.opis_id: c for c in candidates}
    out: list[dict[str, Any]] = []
    for i, stop in enumerate(stops, start=1):
        row = _stop_json(i, stop)
        cand = by_id.get(stop.option.station_id)
        if cand:
            row["coordinates"] = {"lat": cand.lat, "lon": cand.lon}
            row["station_name"] = cand.name
            row["station_address"] = f"{cand.address}, {cand.city}, {cand.state}"
        out.append(row)
    return out


def plan_summary(plan: FuelPlan) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": plan.model,
        "includes_detours": plan.includes_detours,
        "feasible": True,
        "route_distance_mi": rational_str(plan.route_distance_mi),
        "detour_miles": rational_str(plan.detour_miles),
        "driving_miles": rational_str(plan.driving_miles),
        "starting_fuel_gallons": rational_str(plan.starting_fuel_gal),
        "fuel_consumed_gallons": rational_str(plan.fuel_consumed_gal),
        "fuel_purchased_gallons": rational_str(plan.fuel_purchased_gal),
        "remaining_fuel_gallons": rational_str(plan.remaining_fuel_gal),
        "reserve_gallons": rational_str(plan.reserve_gal),
        "total_purchase_expenditure_usd": decimal_str(plan.purchase_cost_usd),
        "total_purchase_expenditure_usd_exact": decimal_str(to_decimal(plan.purchase_cost_exact)),
        "starting_fuel_consumed_gallons": rational_str(plan.starting_fuel_consumed_gal),
        "initial_fuel_consumed_cost_usd": (
            decimal_str(plan.starting_fuel_consumed_cost_usd)
            if plan.starting_fuel_consumed_cost_usd is not None
            else None
        ),
    }
    if plan.starting_fuel_consumed_cost_usd is not None:
        total_value = round_cents(plan.starting_fuel_consumed_cost_usd + plan.purchase_cost_usd)
        body["estimated_total_fuel_consumed_value_usd"] = decimal_str(total_value)
    return body


def infeasible_summary(plan: Infeasible) -> dict[str, Any]:
    out: dict[str, Any] = {
        "model": plan.model,
        "feasible": False,
        "reason": plan.reason,
        "message": plan.message,
    }
    if plan.reachable_mi is not None:
        out["reachable_mi"] = rational_str(plan.reachable_mi)
    if plan.blocked_at_mi is not None:
        out["blocked_at_mi"] = rational_str(plan.blocked_at_mi)
    return out


def route_block(route: ProviderRoute) -> dict[str, Any]:
    significant = (
        route.start_snap_m > ENDPOINT_SNAP_REPORT_M or route.finish_snap_m > ENDPOINT_SNAP_REPORT_M
    )
    return {
        "distance_m": round(route.distance_m, 2),
        "duration_s": round(route.duration_s, 1),
        "mode": route.mode,
        "geometry": geometry_to_geojson(route.geometry),
        "provider": route.provider,
        "source": route.source,
        "reconciliation_warning": route.reconciliation_warning,
        "endpoint_snapping": {
            "start_snap_m": round(route.start_snap_m, 1),
            "finish_snap_m": round(route.finish_snap_m, 1),
            "fail_threshold_m": ENDPOINT_SNAP_FAIL_M,
            "report_threshold_m": ENDPOINT_SNAP_REPORT_M,
            "significant_snap": significant,
        },
    }


def build_optimize_response(
    corridor_result: RouteCorridorResult,
    trip: TripFuelResult,
    *,
    optimizer_ms: float,
    tank_capacity_gallons: str = "50",
    miles_per_gallon: str = "10",
) -> tuple[int, dict[str, Any]]:
    optimized = trip.optimized
    feasible = isinstance(optimized, FuelPlan)
    status = 200 if feasible else 422

    body: dict[str, Any] = {
        "feasible": feasible,
        "start": endpoint_json(corridor_result.start),
        "finish": endpoint_json(corridor_result.finish),
        "route": route_block(corridor_result.route),
        "candidates": {
            "corridor_m": round(corridor_result.corridor.corridor_m, 2),
            "count": len(corridor_result.corridor.candidates),
            "physical_locations": corridor_result.corridor.physical_locations,
            "ambiguous_locations": corridor_result.corridor.ambiguous_locations,
            "unresolved_station_ids": corridor_result.corridor.unresolved,
            "stations": [candidate_json(c) for c in corridor_result.corridor.candidates],
        },
        "fuel_plan": (
            plan_summary(optimized)
            if feasible
            else infeasible_summary(optimized)
        ),
        "optimized_stops": (
            enrich_stops_with_coordinates(optimized.stops, corridor_result.corridor.candidates)
            if feasible
            else []
        ),
        "comparison": _comparison_block(trip),
        "assumptions": {
            "tank_capacity_gallons": tank_capacity_gallons,
            "miles_per_gallon": miles_per_gallon,
            "monetary_units": "USD",
            "serialization_note": MONETARY_NOTE,
        },
        "metadata": _metadata_block(corridor_result, optimizer_ms),
    }
    if not feasible:
        body["error"] = {
            "code": "fuel_plan_infeasible",
            "message": optimized.message,
            "reason": optimized.reason,
        }
    return status, body


def _comparison_block(trip: TripFuelResult) -> dict[str, Any]:
    baseline = trip.baseline
    baseline_cost: str | None = None
    if isinstance(baseline, FuelPlan):
        baseline_cost = decimal_str(baseline.purchase_cost_usd)
    savings = decimal_str(trip.savings_usd) if trip.savings_usd is not None else None
    return {
        "baseline_model": MODEL_BASELINE,
        "baseline_purchase_expenditure_usd": baseline_cost,
        "comparable_savings_usd": savings,
        "savings_note": trip.savings_note if savings else None,
        "reference_fixed_route_model": MODEL_FIXED_ROUTE,
        "fixed_route_feasible": isinstance(trip.fixed_route, FuelPlan),
    }


def _metadata_block(corridor_result: RouteCorridorResult, optimizer_ms: float) -> dict[str, Any]:
    cor = corridor_result.corridor
    timings = dict(corridor_result.timings_ms)
    timings["optimizer_ms"] = round(optimizer_ms, 2)
    return {
        "routing_provider": PROVIDER,
        "routing_profile": corridor_result.route.mode,
        "optimizer_methodology": MODEL_ESTIMATED_DETOUR,
        "optimizer_version": OPTIMIZER_VERSION,
        "response_serializer_version": SERIALIZER_VERSION,
        "dataset_source_hash_prefix": EXPECTED_SOURCE_SHA256[:16],
        "station_matcher_version": PHASE0_MATCHER_VERSION,
        "detour_verification_status": "estimated_lateral_x2_not_road_verified",
        "coverage": {
            "eligible_candidates": len(cor.candidates),
            "unresolved_in_corridor": len(cor.unresolved),
        },
        "limitations": [
            "Prices are median estimates from the assessment CSV, not live retail.",
            "Detours use 2× straight-line lateral offset, not verified road geometry.",
            "Optimization minimizes modeled purchase cost on this fixed route "
            "under those estimates.",
        ],
        "external_calls": corridor_result.stats.as_dict(),
        "timings_ms": timings,
    }


def routing_error_body(
    exc,
    stats,
    *,
    timings_ms: dict[str, float] | None = None,
) -> dict[str, Any]:
    external = stats.as_dict() if stats is not None else {"http_attempts": 0}
    return {
        "error": {
            "code": exc.code,
            "message": exc.message,
            "details": exc.details or {},
        },
        "external_calls": external,
        "timings_ms": timings_ms or {},
    }