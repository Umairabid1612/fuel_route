"""Fuel purchase optimization on a fixed route (pure Python).

* ``fixed_route_plan``: exact greedy for the zero-detour model (stations on the route).
* ``detour_aware_plan``: exact dynamic program choosing which stations to visit when each visit
  costs an estimated out-and-back detour, then the same exact greedy on the chosen stops.
* ``baseline_plan``: furthest-reachable / fill-up policy used only to report savings.
* ``plan_trip``: all three plus savings.

Every returned plan is replayed by ``fuel_simulation.validate_plan`` before it is returned.

**Optimality (independent oracles in ``tests/fuel_oracles.py``):**

* ``fixed_route_plan`` — Proven minimum purchase cost on the zero-detour model (stations on the
  route polyline, no visit binaries). Validated against SciPy ``linprog`` on small fixtures.
* ``detour_aware_plan`` — Exact MILP on the same detour fuel accounting when station count is
  small; production DP picks which (location, encounter) to visit then runs the exact greedy.
  Not claimed globally optimal for all corridors; detours are 2× lateral meters, not road legs.
* ``baseline_plan`` — Furthest-reachable fill policy for comparable savings only.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction

from routing.services.fuel_model import (
    MILES_PER_GALLON,
    MODEL_BASELINE,
    MODEL_ESTIMATED_DETOUR,
    MODEL_FIXED_ROUTE,
    TANK_CAPACITY_GAL,
    FuelPlan,
    FuelProblem,
    Infeasible,
    PlannedStop,
    PlanResult,
    StationOption,
    TripFuelResult,
    to_decimal,
)
from routing.services.fuel_simulation import validate_plan

DP_FUEL_EPS = 1e-9
DP_COST_EPS = 1e-9


class PlanValidationError(RuntimeError):
    """An optimizer produced a plan that fails the independent trajectory replay (a bug)."""


@dataclass(frozen=True)
class _Node:
    option: StationOption
    x: Fraction
    e: Fraction
    price: Fraction


def _nodes(problem: FuelProblem, *, detours: bool) -> list[_Node]:
    """One node per (physical location, encounter): the cheapest colocated member, sorted."""
    best: dict[tuple[str, int], StationOption] = {}
    for st in problem.stations:
        key = st.visit_key
        cur = best.get(key)
        if cur is None or (st.price_per_gal, st.colocated_rank, st.station_id) < (
            cur.price_per_gal,
            cur.colocated_rank,
            cur.station_id,
        ):
            best[key] = st
    nodes = [
        _Node(
            st,
            st.position_mi,
            st.detour_one_way_mi if detours else Fraction(0),
            Fraction(st.price_per_gal),
        )
        for st in best.values()
    ]
    nodes.sort(key=lambda n: (n.x, n.price, n.e, n.option.colocated_rank, n.option.station_id))
    return nodes


def _cumulative_consumption(nodes: Sequence[_Node], distance: Fraction):
    """Fuel used from the start to each station (incl. visited detours) and to the end."""
    cum = Fraction(0)
    prev_x, prev_e = Fraction(0), Fraction(0)
    at = []
    for nd in nodes:
        cum += (prev_e + (nd.x - prev_x) + nd.e) / MILES_PER_GALLON
        at.append(cum)
        prev_x, prev_e = nd.x, nd.e
    return at, cum + (prev_e + (distance - prev_x)) / MILES_PER_GALLON


def _next_cheaper(nodes: Sequence[_Node]) -> list[int]:
    """Index of the first later node with a strictly lower price; len(nodes) = destination."""
    out = [len(nodes)] * len(nodes)
    stack: list[int] = []
    for i in range(len(nodes) - 1, -1, -1):
        while stack and nodes[stack[-1]].price >= nodes[i].price:
            stack.pop()
        if stack:
            out[i] = stack[-1]
        stack.append(i)
    return out


def _greedy(nodes: Sequence[_Node], problem: FuelProblem) -> tuple[list[Fraction], int | None]:
    """Exact greedy for stations visited in order. Returns (purchases, failed_index).

    At each station: if a strictly cheaper station (or the destination, price 0) is within one
    tank, leave with exactly enough to reach it; otherwise fill the tank. ``failed_index`` is
    the first station that cannot be reached, ``len(nodes)`` if the destination (with reserve)
    cannot be reached, or None when feasible.
    """
    at, to_end = _cumulative_consumption(nodes, problem.route_distance_mi)
    nxt = _next_cheaper(nodes)
    capacity, reserve = TANK_CAPACITY_GAL, problem.reserve_gal
    bought = Fraction(0)
    purchases: list[Fraction] = []
    for i in range(len(nodes)):
        fuel = problem.initial_fuel_gal + bought - at[i]
        if fuel < 0:
            return purchases, i
        j = nxt[i]
        need = at[j] - at[i] if j < len(nodes) else to_end - at[i] + reserve
        target = need if need <= capacity else capacity
        buy = target - fuel if target > fuel else Fraction(0)
        purchases.append(buy)
        bought += buy
    if problem.initial_fuel_gal + bought - to_end < reserve:
        return purchases, len(nodes)
    return purchases, None


def _assemble(
    problem: FuelProblem,
    model: str,
    detours: bool,
    nodes: Sequence[_Node],
    purchases: Sequence[Fraction],
) -> FuelPlan:
    stops: list[PlannedStop] = []
    fuel = problem.initial_fuel_gal
    position = Fraction(0)
    prev_e = Fraction(0)
    purchased = Fraction(0)
    cost = Fraction(0)
    detour_miles = Fraction(0)
    for nd, buy in zip(nodes, purchases, strict=True):
        if buy == 0:
            continue
        leg = nd.x - position
        on_route = fuel - leg / MILES_PER_GALLON
        at_station = on_route - nd.e / MILES_PER_GALLON
        departure = at_station + buy
        rejoin = departure - nd.e / MILES_PER_GALLON
        stop_cost = nd.price * buy
        stops.append(
            PlannedStop(
                option=nd.option,
                route_miles_from_previous=leg,
                driving_miles_from_previous=prev_e + leg + nd.e,
                route_fuel_on_arrival_gal=on_route,
                fuel_on_arrival_gal=at_station,
                purchase_gal=buy,
                fuel_on_departure_gal=departure,
                route_fuel_on_rejoin_gal=rejoin,
                cost_usd=to_decimal(stop_cost),
            )
        )
        fuel, position, prev_e = rejoin, nd.x, nd.e
        purchased += buy
        cost += stop_cost
        detour_miles += 2 * nd.e
    distance = problem.route_distance_mi
    remaining = fuel - (distance - position) / MILES_PER_GALLON
    consumed = (distance + detour_miles) / MILES_PER_GALLON
    starting_used = min(problem.initial_fuel_gal, consumed)
    price0 = problem.initial_fuel_price_per_gal
    plan = FuelPlan(
        model=model,
        includes_detours=detours,
        stops=tuple(stops),
        route_distance_mi=distance,
        detour_miles=detour_miles,
        starting_fuel_gal=problem.initial_fuel_gal,
        fuel_consumed_gal=consumed,
        fuel_purchased_gal=purchased,
        remaining_fuel_gal=remaining,
        reserve_gal=problem.reserve_gal,
        purchase_cost_exact=cost,
        purchase_cost_usd=to_decimal(cost),
        starting_fuel_consumed_gal=starting_used,
        starting_fuel_consumed_cost_usd=(
            None if price0 is None else to_decimal(Fraction(price0) * starting_used)
        ),
    )
    violations = validate_plan(problem, plan)
    if violations:
        raise PlanValidationError("; ".join(violations))
    return plan


def _miles(value: Fraction) -> str:
    return f"{float(value):,.1f}"


def _classify_fixed_failure(
    problem: FuelProblem, nodes: Sequence[_Node], failed: int, model: str
) -> Infeasible:
    capacity_mi = TANK_CAPACITY_GAL * MILES_PER_GALLON
    start_range = problem.initial_fuel_gal * MILES_PER_GALLON
    reserve_note = (
        f" while keeping a {float(problem.reserve_gal):g} gal reserve"
        if problem.reserve_gal
        else ""
    )
    if failed == 0 or (failed == len(nodes) and not nodes):
        if not nodes:
            return Infeasible(
                model,
                "no_fuel_stations",
                f"No usable fuel station is on this route and the starting fuel "
                f"({_miles(start_range)} mi of range) cannot reach the destination{reserve_note}.",
                reachable_mi=start_range,
                blocked_at_mi=problem.route_distance_mi,
            )
        return Infeasible(
            model,
            "first_station_unreachable",
            f"With {float(problem.initial_fuel_gal):g} gal ({_miles(start_range)} mi of range) "
            f"the vehicle cannot reach the first fuel station at mile {_miles(nodes[0].x)}.",
            reachable_mi=start_range,
            blocked_at_mi=nodes[0].x,
        )
    previous = nodes[failed - 1]
    if failed == len(nodes):
        return Infeasible(
            model,
            "destination_unreachable",
            f"The last fuel station is at mile {_miles(previous.x)}; the remaining "
            f"{_miles(problem.route_distance_mi - previous.x)} mi to the destination{reserve_note} "
            f"exceed one full tank ({_miles(capacity_mi)} mi).",
            reachable_mi=previous.x + capacity_mi,
            blocked_at_mi=problem.route_distance_mi,
        )
    return Infeasible(
        model,
        "station_gap_exceeds_range",
        f"No fuel station between mile {_miles(previous.x)} and mile {_miles(nodes[failed].x)}: "
        f"the gap exceeds one full tank ({_miles(capacity_mi)} mi).",
        reachable_mi=previous.x + capacity_mi,
        blocked_at_mi=nodes[failed].x,
    )


def fixed_route_plan(problem: FuelProblem) -> PlanResult:
    """Minimum purchase cost when stations are on the route (detours ignored). Exact."""
    nodes = _nodes(problem, detours=False)
    purchases, failed = _greedy(nodes, problem)
    if failed is not None:
        return _classify_fixed_failure(problem, nodes, failed, MODEL_FIXED_ROUTE)
    return _assemble(problem, MODEL_FIXED_ROUTE, False, nodes, purchases)


def _better(cost: float, stops: int, other_cost: float, other_stops: int) -> bool:
    if cost < other_cost - DP_COST_EPS:
        return True
    return abs(cost - other_cost) <= DP_COST_EPS and stops < other_stops


def _select_visits(nodes: Sequence[_Node], problem: FuelProblem) -> list[int] | None:
    """Dynamic program over visit sequences; returns indices of the stations to visit.

    State: (station, fuel on arrival at the station). In some optimal plan every visited station
    buys fuel, and the arrival level at a visited station is one of: starting fuel minus the
    distance from the start, 0 (the previous stop bought exactly enough), or a full tank minus
    the distance from the previous stop. Floats are used for speed; the chosen sequence is then
    re-solved exactly.
    """
    capacity = float(TANK_CAPACITY_GAL)
    mpg = float(MILES_PER_GALLON)
    window = capacity * mpg
    distance = float(problem.route_distance_mi)
    initial = float(problem.initial_fuel_gal)
    reserve = float(problem.reserve_gal)
    n = len(nodes)
    xs = [float(nd.x) for nd in nodes]
    es = [float(nd.e) for nd in nodes]
    ps = [float(nd.price) for nd in nodes]

    arrivals: list[list[tuple[float, float, int, tuple[int, int] | None]]] = [[] for _ in nodes]
    empty: list[tuple[float, int, tuple[int, int]] | None] = [None] * n
    frozen: list[list[tuple[float, float, int, tuple[int, int] | None]]] = [[] for _ in nodes]
    for j in range(n):
        level = initial - (xs[j] + es[j]) / mpg
        if level >= -DP_FUEL_EPS:
            arrivals[j].append((max(level, 0.0), 0.0, 1, None))
    best: tuple[float, int, tuple[int, int] | None] | None = None
    if initial - distance / mpg >= reserve - DP_FUEL_EPS:
        best = (0.0, 0, None)

    for j in range(n):
        states = arrivals[j]
        if empty[j] is not None:
            cost0, stops0, back0 = empty[j]
            states.append((0.0, cost0, stops0, back0))
        frozen[j] = states
        if not states:
            continue
        price = ps[j]

        full_cost, full_stops, full_idx = None, 0, -1
        for k, (level, cost, stops, _) in enumerate(states):
            c = cost + price * (capacity - level)
            if full_cost is None or _better(c, stops, full_cost, full_stops):
                full_cost, full_stops, full_idx = c, stops, k

        order = sorted(range(len(states)), key=lambda k: states[k][0])
        levels = [states[k][0] for k in order]
        prefix: list[tuple[float, int, int]] = []
        run: tuple[float, int, int] | None = None
        for k in order:
            level, cost, stops, _ = states[k]
            cand = (cost - price * level, stops, k)
            if run is None or _better(cand[0], cand[1], run[0], run[1]):
                run = cand
            prefix.append(run)

        t = j + 1
        while t < n and xs[t] - xs[j] <= window + DP_FUEL_EPS:
            need = (es[j] + xs[t] - xs[j] + es[t]) / mpg
            if need <= capacity + DP_FUEL_EPS:
                arrivals[t].append(
                    (max(capacity - need, 0.0), full_cost, full_stops + 1, (j, full_idx))
                )
                pos = bisect_right(levels, need + DP_FUEL_EPS) - 1
                if pos >= 0:
                    value, stops, k = prefix[pos]
                    cost = value + price * need
                    cur = empty[t]
                    if cur is None or _better(cost, stops + 1, cur[0], cur[1]):
                        empty[t] = (cost, stops + 1, (j, k))
            t += 1

        need_end = (es[j] + distance - xs[j]) / mpg + reserve
        if need_end <= capacity + DP_FUEL_EPS:
            for k, (level, cost, stops, _) in enumerate(states):
                total = cost + price * max(0.0, need_end - level)
                if best is None or _better(total, stops, best[0], best[1]):
                    best = (total, stops, (j, k))

    if best is None:
        return None
    sequence: list[int] = []
    back = best[2]
    while back is not None:
        j, k = back
        sequence.append(j)
        back = frozen[j][k][3]
    return sequence[::-1]


def _furthest_reach_with_detours(nodes: Sequence[_Node], problem: FuelProblem) -> Fraction:
    """Furthest route mile reachable when every reachable station could fill the tank."""
    capacity_mi = TANK_CAPACITY_GAL * MILES_PER_GALLON
    reach = problem.initial_fuel_gal * MILES_PER_GALLON
    for nd in nodes:
        if nd.x + nd.e > reach:
            continue
        reach = max(reach, nd.x + capacity_mi - nd.e)
    return min(reach, problem.route_distance_mi)


def detour_aware_plan(problem: FuelProblem) -> PlanResult:
    """Minimum purchase cost when each visit drives the estimated detour out and back.

    Exact for the model (straight-line lateral offsets, constant 10 MPG); the stop selection uses
    floating-point costs with a 1e-9 USD tie tolerance, the purchases are then exact.
    """
    nodes = _nodes(problem, detours=True)
    selected = _select_visits(nodes, problem)
    if selected is not None:
        chosen = [nodes[i] for i in selected]
        while True:
            purchases, failed = _greedy(chosen, problem)
            if failed is not None:
                selected = None
                break
            if all(buy > 0 for buy in purchases):
                return _assemble(problem, MODEL_ESTIMATED_DETOUR, True, chosen, purchases)
            chosen = [nd for nd, buy in zip(chosen, purchases, strict=True) if buy > 0]

    fixed = fixed_route_plan(problem)
    if isinstance(fixed, Infeasible):
        return Infeasible(
            MODEL_ESTIMATED_DETOUR,
            fixed.reason,
            fixed.message,
            fixed.reachable_mi,
            fixed.blocked_at_mi,
        )
    start_range = problem.initial_fuel_gal * MILES_PER_GALLON
    if all(nd.x + nd.e > start_range for nd in nodes):
        first = min(nodes, key=lambda nd: nd.x + nd.e)
        return Infeasible(
            MODEL_ESTIMATED_DETOUR,
            "first_station_unreachable",
            f"With {float(problem.initial_fuel_gal):g} gal ({_miles(start_range)} mi of range) "
            f"the vehicle cannot reach any fuel station including its estimated detour "
            f"(nearest needs {_miles(first.x + first.e)} mi).",
            reachable_mi=start_range,
            blocked_at_mi=first.x,
        )
    reach = _furthest_reach_with_detours(nodes, problem)
    return Infeasible(
        MODEL_ESTIMATED_DETOUR,
        "infeasible_with_estimated_detours",
        "The trip is feasible only if stations were directly on the route; including the "
        f"estimated detours to reach them, the vehicle can get no further than mile "
        f"{_miles(reach)}.",
        reachable_mi=reach,
        blocked_at_mi=None,
    )


def baseline_plan(problem: FuelProblem, *, detours: bool = True) -> PlanResult:
    """Price-blind policy: drive to the furthest reachable station, fill up (capped to need)."""
    nodes = _nodes(problem, detours=detours)
    distance, reserve = problem.route_distance_mi, problem.reserve_gal
    capacity = TANK_CAPACITY_GAL
    fuel, position, last = problem.initial_fuel_gal, Fraction(0), -1
    chosen: list[_Node] = []
    purchases: list[Fraction] = []
    while fuel < (distance - position) / MILES_PER_GALLON + reserve:
        pick = None
        for k in range(last + 1, len(nodes)):
            nd = nodes[k]
            if nd.x - position > fuel * MILES_PER_GALLON:
                break
            if fuel - (nd.x - position + nd.e) / MILES_PER_GALLON >= 0 and (
                pick is None or nd.x > nodes[pick].x
            ):
                pick = k
        if pick is None:
            return _baseline_failure(problem, chosen, position, fuel)
        nd = nodes[pick]
        at_station = fuel - (nd.x - position + nd.e) / MILES_PER_GALLON
        need = (nd.e + distance - nd.x) / MILES_PER_GALLON + reserve
        buy = min(capacity, need) - at_station
        if buy <= 0:
            return _baseline_failure(problem, chosen, position, fuel)
        chosen.append(nd)
        purchases.append(buy)
        fuel = at_station + buy - nd.e / MILES_PER_GALLON
        position, last = nd.x, pick
    return _assemble(problem, MODEL_BASELINE, detours, chosen, purchases)


def _baseline_failure(
    problem: FuelProblem, chosen: Sequence[_Node], position: Fraction, fuel: Fraction
) -> Infeasible:
    reach = position + fuel * MILES_PER_GALLON
    reason = "first_station_unreachable" if not chosen else "baseline_stranded"
    return Infeasible(
        MODEL_BASELINE,
        reason,
        f"The furthest-reachable fill-up policy runs out of reachable stations after mile "
        f"{_miles(reach)}.",
        reachable_mi=reach,
    )


def plan_trip(problem: FuelProblem) -> TripFuelResult:
    """Optimized (estimated-detour) plan, zero-detour reference, baseline and savings."""
    optimized = detour_aware_plan(problem)
    fixed = fixed_route_plan(problem)
    baseline = baseline_plan(problem, detours=True)
    if isinstance(optimized, Infeasible):
        return TripFuelResult(optimized, fixed, baseline, None, "no feasible optimized plan")
    if isinstance(baseline, Infeasible):
        return TripFuelResult(
            optimized, fixed, baseline, None, "baseline policy is infeasible under the same model"
        )
    if baseline.remaining_fuel_gal != optimized.remaining_fuel_gal:
        return TripFuelResult(
            optimized, fixed, baseline, None, "baseline ends with a different amount of fuel"
        )
    savings = to_decimal(baseline.purchase_cost_exact - optimized.purchase_cost_exact)
    note = "same fuel, reserve and detour model"
    return TripFuelResult(optimized, fixed, baseline, savings, note)
