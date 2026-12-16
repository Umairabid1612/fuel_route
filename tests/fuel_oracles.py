"""Independent reference solvers for the fuel model (SciPy/HiGHS; test and benchmark use only).

They are written directly from the constraints, over the raw station options (no colocation
collapse, no greedy structure), so they share nothing with the optimizer except the inputs.
"""

from __future__ import annotations

import numpy as np
from scipy.optimize import LinearConstraint, linprog, milp

from routing.services.fuel_model import MILES_PER_GALLON, TANK_CAPACITY_GAL, FuelProblem

MPG = float(MILES_PER_GALLON)
CAP = float(TANK_CAPACITY_GAL)
ORACLE_TOLERANCE_USD = 1e-6


def _ordered(problem: FuelProblem):
    return sorted(problem.stations, key=lambda s: (s.position_mi, s.station_id, s.encounter))


def lp_fixed_route_cost(problem: FuelProblem) -> float | None:
    """LP: min purchase cost with fuel ≥ 0 at stations, ≤ capacity, ≥ reserve at end."""
    stations = _ordered(problem)
    n = len(stations)
    f0 = float(problem.initial_fuel_gal)
    end_slack = f0 - float(problem.route_distance_mi) / MPG - float(problem.reserve_gal)
    if n == 0:
        return 0.0 if end_slack >= -1e-12 else None
    x = np.array([float(s.position_mi) for s in stations])
    lower = np.tril(np.ones((n, n)), -1)
    upto = np.tril(np.ones((n, n)))
    a_ub = np.vstack([-lower, upto, -np.ones((1, n))])
    b_ub = np.concatenate([f0 - x / MPG, CAP - f0 + x / MPG, [end_slack]])
    res = linprog(
        [float(s.price_per_gal) for s in stations],
        A_ub=a_ub,
        b_ub=b_ub,
        bounds=(0, None),
        method="highs",
    )
    if res.status == 2:
        return None
    assert res.status == 0, res.message
    return float(res.fun)


def milp_detour_cost(problem: FuelProblem) -> float | None:
    """MILP: binary visit y_k, purchase b_k ≤ C·y_k; a visit drives detour e_k out and back.

    Fuel on the route at station k: A_k = F0 + Σ_{i<k}(b_i − 2 e_i y_i / mpg) − x_k / mpg.
    Constraints: A_k − e_k y_k / mpg ≥ 0, A_k − e_k y_k / mpg + b_k ≤ C, final fuel ≥ reserve.
    """
    stations = _ordered(problem)
    n = len(stations)
    f0 = float(problem.initial_fuel_gal)
    end_slack = f0 - float(problem.route_distance_mi) / MPG - float(problem.reserve_gal)
    if n == 0:
        return 0.0 if end_slack >= -1e-12 else None
    x = np.array([float(s.position_mi) for s in stations])
    d = np.array([float(s.detour_one_way_mi) for s in stations]) / MPG
    rows, ub = [], []
    for k in range(n):
        reach = np.zeros(2 * n)
        reach[:k] = -1.0
        reach[n : n + k] = 2 * d[:k]
        reach[n + k] = d[k]
        rows.append(reach)
        ub.append(f0 - x[k] / MPG)
        cap = -reach.copy()
        cap[k] = 1.0
        rows.append(cap)
        ub.append(CAP - f0 + x[k] / MPG)
        link = np.zeros(2 * n)
        link[k] = 1.0
        link[n + k] = -CAP
        rows.append(link)
        ub.append(0.0)
    final = np.concatenate([-np.ones(n), 2 * d])
    rows.append(final)
    ub.append(end_slack)
    res = milp(
        c=np.concatenate([[float(s.price_per_gal) for s in stations], np.zeros(n)]),
        constraints=LinearConstraint(np.array(rows), -np.inf, np.array(ub)),
        integrality=np.concatenate([np.zeros(n), np.ones(n)]),
        bounds=(np.zeros(2 * n), np.concatenate([np.full(n, CAP), np.ones(n)])),
        options={"mip_rel_gap": 1e-12},
    )
    if res.status == 2:
        return None
    assert res.status == 0, res.message
    return float(res.fun)
