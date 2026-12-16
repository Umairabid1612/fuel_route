"""Phase 3 benchmark: fuel problem construction, optimizers, validator (offline fixtures).

Uses recorded Phase 0 routes and the configured database when private data is present.
No network. Run inside the web container:

    python benchmarks/optimizer.py --iterations 50
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import sys
import time
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

import numpy as np  # noqa: E402

from routing.services.fuel_inputs import problem_from_candidates  # noqa: E402
from routing.services.fuel_model import FuelPlan, FuelProblem, StationOption  # noqa: E402
from routing.services.fuel_simulation import validate_plan  # noqa: E402
from routing.services.geoapify import CallBudget, CallStats  # noqa: E402
from routing.services.locations import LatLon  # noqa: E402
from routing.services.optimizer import (  # noqa: E402
    baseline_plan,
    detour_aware_plan,
    fixed_route_plan,
    plan_trip,
)
from routing.services.recorded import load_recorded, recorded_client, recorded_params  # noqa: E402
from routing.services.route_corridor import corridor_candidates  # noqa: E402
from stations.services.import_pipeline import (  # noqa: E402
    import_fuel_stations_csv,
    import_station_coordinates_csv,
)

CSV = Path("data/input/fuel-prices-for-be-assessment.csv")
MATCHES = Path("data/processed/atp-match-full.csv")
MILE = 1609.344
INITIAL_GAL = (50, 35, 20, 10, 5, 0)


def pct(values: list[float]) -> dict[str, float]:
    arr = np.asarray(values)
    return {
        "n": int(arr.size),
        "p50": round(float(np.percentile(arr, 50)), 3),
        "p95": round(float(np.percentile(arr, 95)), 3),
        "max": round(float(arr.max()), 3),
    }


def timed(fn, iterations: int, warmup: int = 3) -> tuple[list[float], object]:
    out = None
    for _ in range(warmup):
        out = fn()
    samples = []
    for _ in range(iterations):
        t0 = time.perf_counter()
        out = fn()
        samples.append((time.perf_counter() - t0) * 1000)
    return samples, out


def synthetic_problem(
    n: int, *, detours: bool, distance_mi: int = 12_000, seed: int = 11
) -> FuelProblem:
    rng = random.Random(seed + n)
    stations = []
    for i in range(n):
        det = Fraction(rng.randint(0, 40), 10) if detours else Fraction(0)
        stations.append(
            StationOption(
                f"S{i}",
                Fraction(rng.randint(0, distance_mi)),
                Decimal(f"{rng.uniform(2.0, 5.0):.2f}"),
                det,
                location_id=f"L{i}",
            )
        )
    return FuelProblem(Fraction(distance_mi), tuple(stations), initial_fuel_gal=Fraction(25))


def summarize_plan(plan) -> dict:
    if not isinstance(plan, FuelPlan):
        return {"feasible": False, "reason": plan.reason}
    return {
        "feasible": True,
        "model": plan.model,
        "stops": len(plan.stops),
        "purchased_gal": float(plan.fuel_purchased_gal),
        "remaining_gal": float(plan.remaining_fuel_gal),
        "purchase_cost_usd": str(plan.purchase_cost_usd),
        "detour_miles": float(plan.detour_miles),
    }


def trip_summary(result) -> dict:
    out = {
        "optimized": summarize_plan(result.optimized),
        "fixed_route": summarize_plan(result.fixed_route),
        "baseline": summarize_plan(result.baseline),
        "savings_usd": None if result.savings_usd is None else str(result.savings_usd),
        "savings_note": result.savings_note,
    }
    if isinstance(result.optimized, FuelPlan):
        out["optimized_stops"] = [
            {
                "station_id": s.option.station_id,
                "encounter": s.option.encounter,
                "position_mi": float(s.option.position_mi),
                "price": str(s.option.price_per_gal),
                "purchase_gal": float(s.purchase_gal),
                "cost_usd": str(s.cost_usd),
            }
            for s in result.optimized.stops
        ]
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--iterations", type=int, default=50)
    ap.add_argument("--output", default="var/benchmarks/optimizer.json")
    args = ap.parse_args()
    it = args.iterations

    results: dict = {
        "environment": {
            "python": platform.python_version(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "iterations": it,
            "warmup": 3,
        },
        "synthetic_fixed_route_ms": {},
        "synthetic_detour_ms": {},
        "real_routes": {},
    }

    for n in (100, 1000, 10_000):
        problem = synthetic_problem(n, detours=False)
        ms, _ = timed(lambda p=problem: fixed_route_plan(p), it)
        results["synthetic_fixed_route_ms"][str(n)] = pct(ms)

    for n in (100, 500, 1000, 2000):
        problem = synthetic_problem(n, detours=True, distance_mi=8000)
        ms, _ = timed(lambda p=problem: detour_aware_plan(p), min(it, 30))
        results["synthetic_detour_ms"][str(n)] = pct(ms)

    recorded = load_recorded()
    if not recorded or not CSV.is_file() or not MATCHES.is_file():
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(json.dumps(results, indent=1), encoding="utf-8")
        print(json.dumps(results, indent=1))
        return

    import_fuel_stations_csv(CSV)
    import_station_coordinates_csv(MATCHES)
    client = recorded_client(recorded)

    for name, payload in recorded.items():
        a, b = recorded_params(payload)["waypoints"].split("|")
        route = client.route(
            LatLon(*map(float, a.split(","))),
            LatLon(*map(float, b.split(","))),
            CallBudget(),
            CallStats(),
        )
        build_ms, cc = timed(lambda r=route: corridor_candidates(r, MILE), it)
        candidates = cc.candidates
        route_block = {
            "distance_mi": round(route.distance_m / MILE, 2),
            "candidates_1mi": len(candidates),
            "corridor_candidates_ms": pct(build_ms),
            "initial_fuel_cases": {},
            "timings_ms": {},
        }
        problem50 = problem_from_candidates(candidates, route.distance_m, initial_fuel_gallons=50)
        route_block["timings_ms"]["fixed_route_plan"] = pct(
            timed(lambda p=problem50: fixed_route_plan(p), it)[0]
        )
        route_block["timings_ms"]["detour_aware_plan"] = pct(
            timed(lambda p=problem50: detour_aware_plan(p), it)[0]
        )
        route_block["timings_ms"]["baseline_plan"] = pct(
            timed(lambda p=problem50: baseline_plan(p, detours=True), it)[0]
        )
        trip50, out50 = timed(lambda p=problem50: plan_trip(p), it)
        route_block["timings_ms"]["plan_trip"] = pct(trip50)
        if isinstance(out50.optimized, FuelPlan):
            assert validate_plan(problem50, out50.optimized) == []
        route_block["timings_ms"]["validate_plan"] = pct(
            timed(
                lambda p=problem50, pl=out50.optimized: validate_plan(p, pl)
                if isinstance(pl, FuelPlan)
                else [],
                it,
            )[0]
        )

        for initial in INITIAL_GAL:
            problem = problem_from_candidates(
                candidates, route.distance_m, initial_fuel_gallons=initial
            )
            result = plan_trip(problem)
            case = trip_summary(result)
            if isinstance(result.optimized, FuelPlan):
                assert validate_plan(problem, result.optimized) == []
            route_block["initial_fuel_cases"][str(initial)] = case

        results["real_routes"][name] = route_block
        print(name, json.dumps(route_block["timings_ms"]), flush=True)

    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()