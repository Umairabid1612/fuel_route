"""Orchestrate corridor build + fuel optimization for the public API."""

from __future__ import annotations

import time
from collections.abc import Mapping

from routing.services.api_validation import OptimizeTripParams, validate_optimize_payload
from routing.services.fuel_inputs import problem_from_candidates
from routing.services.optimizer import plan_trip
from routing.services.route_corridor import build_route_corridor, default_client
from routing.services.trip_serialization import build_optimize_response

__all__ = ["optimize_trip", "validate_optimize_payload", "OptimizeTripParams"]


def optimize_trip(
    payload: Mapping,
    *,
    client=None,
    stats=None,
) -> tuple[int, dict]:
    """Full server pipeline for ``POST /api/v1/routes/optimize/``.

    Validates JSON first (no provider I/O), builds the corridor (≤3 HTTP attempts),
    constructs ``FuelProblem`` from corridor candidates, runs ``plan_trip``, and returns
    ``(status_code, body)`` with 422 when the fuel plan is infeasible but the route exists.
    """
    params = validate_optimize_payload(payload)
    client = client or default_client()
    corridor_result = build_route_corridor(
        params.start,
        params.finish,
        client=client,
        corridor_m=params.corridor_m,
        stats=stats,
    )
    problem = problem_from_candidates(
        corridor_result.corridor.candidates,
        corridor_result.route.distance_m,
        initial_fuel_gallons=params.initial_fuel_gallons,
        reserve_gallons=params.reserve_gallons,
        initial_fuel_price_per_gallon=params.initial_fuel_price_per_gallon,
    )
    opt0 = time.perf_counter()
    trip = plan_trip(problem)
    optimizer_ms = (time.perf_counter() - opt0) * 1000

    return build_optimize_response(corridor_result, trip, optimizer_ms=optimizer_ms)