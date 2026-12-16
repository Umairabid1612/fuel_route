import math

import numpy as np
import pytest
import shapely

from routing.services.errors import MalformedProviderResponse
from routing.services.geometry import chunked_multilinestring, locate_points, normalize_route
from tests.routing_support import (
    GEOD,
    geodesic_path,
    offset,
    path_length,
    route_payload,
    walk,
)

MILE = 1609.344


def locate(route, points, corridor=MILE, **kw):
    lats = np.array([p[1] for p in points])
    lons = np.array([p[0] for p in points])
    return locate_points(route, lats, lons, corridor, **kw)


def test_linestring_and_multilinestring_give_same_chainage():
    leg = walk((-97.0, 32.0), [(0, 20_000)])
    station = offset(*offset(-97.0, 32.0, 0, 7_000), 90, 300)
    a, _ = normalize_route(route_payload([leg], geometry_type="LineString"))
    b, _ = normalize_route(route_payload([leg]))
    oa, ob = locate(a, [station])[0], locate(b, [station])[0]
    assert oa[0].chainage_m == pytest.approx(ob[0].chainage_m, abs=1e-6)
    assert oa[0].chainage_m == pytest.approx(7_000, abs=2)
    assert oa[0].lateral_m == pytest.approx(300, abs=0.5)


def test_repeated_coordinates_are_harmless():
    leg = walk((-97.0, 32.0), [(0, 10_000)])
    doubled = [p for p in leg for _ in (0, 1)]
    station = offset(*offset(-97.0, 32.0, 0, 4_000), 270, 200)
    clean, _ = normalize_route(route_payload([leg]))
    dup, _ = normalize_route(route_payload([doubled]))
    assert np.isfinite(dup.vertex_chainage_m).all()
    assert dup.total_m == pytest.approx(clean.total_m)
    assert locate(dup, [station])[0][0].chainage_m == pytest.approx(
        locate(clean, [station])[0][0].chainage_m, abs=1e-6
    )


def test_multilinestring_chainage_continues_across_legs():
    leg1 = walk((-96.0, 35.0), [(0, 30_000)])
    leg2 = walk(leg1[-1], [(90, 40_000)])
    route, meta = normalize_route(route_payload([leg1, leg2]))
    assert route.leg_offsets == (0, len(leg1), len(leg1) + len(leg2))
    assert len(meta["legs"]) == 2
    station = offset(*leg2[200], 180, 500)
    occ = locate(route, [station])[0]
    assert len(occ) == 1
    assert occ[0].chainage_m == pytest.approx(path_length(leg1) + path_length(leg2[:201]), abs=1)
    assert occ[0].lateral_m == pytest.approx(500, abs=1)
    assert route.total_m == pytest.approx(path_length(leg1) + path_length(leg2))


def test_gap_between_legs_is_never_bridged():
    a = (-96.0, 35.0)
    b = offset(*a, 90, 10_000)
    b2 = offset(*b, 90, 20_000)
    leg1, leg2 = walk(a, [(90, 10_000)]), walk(b2, [(90, 10_000)])
    route, _ = normalize_route(route_payload([leg1, leg2]))
    in_gap = offset(*b, 90, 10_000)
    assert locate(route, [in_gap], corridor=1_000)[0] == []
    assert route.segment_starts().size == len(leg1) - 1 + len(leg2) - 1


def test_provider_step_distances_calibrate_chainage():
    leg = walk((-100.0, 40.0), [(0, 20_000)], spacing_m=500)
    k = 20
    geo = path_length(leg[: k + 1])
    rest = path_length(leg[k:])
    steps = [
        [
            {"from_index": 0, "to_index": k, "distance": geo * 1.03},
            {"from_index": k, "to_index": len(leg) - 1, "distance": rest * 0.98},
        ]
    ]
    payload = route_payload([leg], steps=steps)
    payload["features"][0]["properties"]["legs"][0]["distance"] = geo * 1.03 + rest * 0.98
    payload["features"][0]["properties"]["distance"] = geo * 1.03 + rest * 0.98
    route, _ = normalize_route(payload)
    assert route.calibration == "provider_steps"
    assert route.steps_used == 2
    assert route.vertex_chainage_m[k] == pytest.approx(geo * 1.03, abs=1e-6)
    assert route.vertex_chainage_m[-1] == pytest.approx(route.total_m)
    station = offset(*leg[k], 90, 250)
    assert locate(route, [station])[0][0].chainage_m == pytest.approx(geo * 1.03, abs=1)


def test_invalid_step_indices_fall_back_to_leg_scaling():
    leg = walk((-100.0, 40.0), [(0, 5_000)])
    steps = [[{"from_index": 0, "to_index": 999, "distance": 10.0}, {"from_index": "x"}]]
    route, _ = normalize_route(route_payload([leg], steps=steps, scale=1.004))
    assert route.calibration == "provider_legs"
    assert route.steps_rejected == 2
    assert route.vertex_chainage_m[-1] == pytest.approx(route.total_m)


def test_missing_legs_fall_back_to_total_distance():
    payload = route_payload([walk((-100.0, 40.0), [(0, 5_000)])], scale=1.002)
    del payload["features"][0]["properties"]["legs"]
    route, _ = normalize_route(payload)
    assert route.calibration == "provider_total"
    assert route.vertex_chainage_m[-1] == pytest.approx(route.total_m)


def test_reconciliation_ratio_and_failure():
    leg = walk((-100.0, 40.0), [(0, 5_000)])
    route, meta = normalize_route(route_payload([leg], scale=1.005))
    assert route.reconciliation_ratio == pytest.approx(1.005, rel=1e-9)
    assert meta["reconciliation_warning"] is False
    _, meta = normalize_route(route_payload([leg], scale=1.05))
    assert meta["reconciliation_warning"] is True
    with pytest.raises(MalformedProviderResponse):
        normalize_route(route_payload([leg], scale=2.0))


def _mutate(path, value):
    payload = route_payload([walk((-100.0, 40.0), [(0, 2_000)])])
    target = payload
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return payload


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"features": []},
        {"features": ["x"]},
        _mutate(["features", 0, "geometry", "type"], "Point"),
        _mutate(["features", 0, "geometry", "coordinates"], []),
        _mutate(["features", 0, "geometry", "coordinates", 0, 1], [float("nan"), 40.0]),
        _mutate(["features", 0, "geometry", "coordinates", 0, 1], [-100.0, 95.0]),
        _mutate(["features", 0, "geometry", "coordinates", 0, 1], ["a", "b"]),
        _mutate(["features", 0, "properties", "distance"], -5),
        _mutate(["features", 0, "properties", "distance"], float("inf")),
        _mutate(["features", 0, "properties", "distance"], "1000"),
        _mutate(["features", 0, "properties", "distance_units"], "miles"),
        _mutate(["features", 0, "properties", "time"], None),
        _mutate(["features", 0, "properties", "legs", 0, "distance"], 1.0),
    ],
)
def test_malformed_payloads_are_rejected(payload):
    with pytest.raises(MalformedProviderResponse):
        normalize_route(payload)


def test_road_distance_ordering_not_straight_line_from_origin():
    origin = (-97.0, 33.0)
    leg = walk(origin, [(0, 50_000), (90, 10_000), (180, 50_000)])
    route, _ = normalize_route(route_payload([leg]))
    top = offset(*offset(*origin, 0, 50_000), 90, 5_000)
    near_origin_but_late = offset(*offset(*origin, 90, 10_000), 0, 2_000)
    straight = [GEOD.inv(*origin, *p)[2] for p in (top, near_origin_but_late)]
    assert straight[1] < straight[0]
    occ = locate(route, [top, near_origin_but_late])
    assert occ[0][0].chainage_m == pytest.approx(55_000, abs=10)
    assert occ[1][0].chainage_m == pytest.approx(108_000, abs=10)
    assert occ[0][0].chainage_m < occ[1][0].chainage_m


def test_curved_route_chainage_follows_the_arc():
    center = (-105.0, 39.0)
    radius = 10_000
    arc = [offset(*center, 270 + az, radius) for az in np.linspace(0, 180, 361)]
    route, _ = normalize_route(route_payload([arc]))
    far_end = offset(*center, 90, radius + 400)
    occ = locate(route, [far_end])[0]
    assert len(occ) == 1
    assert occ[0].chainage_m == pytest.approx(path_length(arc), abs=1)
    assert occ[0].chainage_m == pytest.approx(math.pi * radius, rel=1e-3)
    assert GEOD.inv(*arc[0], *far_end)[2] < 0.7 * occ[0].chainage_m


def test_hairpin_yields_two_ordered_occurrences():
    start = (-110.0, 38.0)
    leg = walk(start, [(0, 5_000), (90, 300), (180, 5_000)], spacing_m=50)
    route, _ = normalize_route(route_payload([leg]))
    station = offset(*offset(*start, 0, 2_500), 90, 150)
    occ = locate(route, [station])[0]
    assert len(occ) == 2
    assert occ[0].chainage_m == pytest.approx(2_500, abs=5)
    assert occ[1].chainage_m == pytest.approx(5_300 + 2_500, abs=5)
    assert all(o.lateral_m == pytest.approx(150, abs=1) for o in occ)


def test_corridor_edge_jitter_is_one_encounter():
    start = (-100.0, 40.0)
    station = offset(*offset(*start, 90, 5_000), 0, 1_590)
    leg = walk(start, [(90, 4_950), (180, 40), (90, 100), (0, 40), (90, 4_950)], spacing_m=25)
    route, _ = normalize_route(route_payload([leg]))
    assert len(locate(route, [station], tolerance_m=1, merge_gap_m=0)[0]) == 2
    occ = locate(route, [station], tolerance_m=1)[0]
    assert len(occ) == 1


def test_loop_route_preserves_both_passes():
    start = (-95.0, 41.0)
    leg = walk(
        start, [(90, 5_000), (0, 3_000), (90, 3_000), (180, 3_000), (270, 3_000), (90, 5_000)]
    )
    route, _ = normalize_route(route_payload([leg]))
    junction = offset(*start, 90, 5_000)
    station = offset(*junction, 200, 100)
    occ = locate(route, [station])[0]
    assert len(occ) == 2
    assert occ[0].chainage_m == pytest.approx(5_000, abs=60)
    assert occ[1].chainage_m == pytest.approx(5_000 + 12_000, abs=60)
    assert occ[0].chainage_m < occ[1].chainage_m


def test_duplicate_station_points_get_identical_results():
    leg = walk((-90.0, 35.0), [(45, 10_000)])
    route, _ = normalize_route(route_payload([leg]))
    p = offset(*offset(-90.0, 35.0, 45, 3_000), 135, 400)
    a, b = locate(route, [p, p])
    assert a == b and len(a) == 1


def test_empty_inputs_and_far_points():
    route, _ = normalize_route(route_payload([walk((-90.0, 35.0), [(0, 5_000)])]))
    assert locate(route, []) == []
    far = offset(-90.0, 35.0, 90, 10_000)
    assert locate(route, [far]) == [[]]


def test_long_meridian_route_precision():
    lats = np.arange(30.0, 48.0001, 0.05)
    leg = [(-100.0, float(lat)) for lat in lats]
    route, _ = normalize_route(route_payload([leg]))
    station = offset(-100.0, 40.0, 90, 1_000)
    occ = locate(route, [station])[0]
    expected = GEOD.inv(-100.0, 30.0, -100.0, 40.0)[2]
    assert occ[0].chainage_m == pytest.approx(expected, abs=1.0)
    assert occ[0].lateral_m == pytest.approx(1_000, abs=0.5)


def test_cross_country_great_circle_precision():
    leg = geodesic_path(-74.0, 40.7, -118.2, 34.05, 4_000)
    route, _ = normalize_route(route_payload([leg]))
    i = 2_500
    az_fwd = GEOD.inv(*leg[i], *leg[i + 1])[0]
    station = offset(*leg[i], az_fwd + 90, 1_200)
    occ = locate(route, [station])[0]
    assert occ[0].chainage_m == pytest.approx(path_length(leg[: i + 1]), abs=2.0)
    assert occ[0].lateral_m == pytest.approx(1_200, abs=1.0)
    assert route.total_m == pytest.approx(GEOD.inv(-74.0, 40.7, -118.2, 34.05)[2], rel=1e-6)


@pytest.mark.parametrize("lat", [48.9, 64.0])
def test_high_latitude_lateral_and_chainage(lat):
    leg = walk((-100.0, lat), [(90, 30_000)])
    route, _ = normalize_route(route_payload([leg]))
    station = offset(*leg[120], 0, 1_000)
    occ = locate(route, [station])[0]
    assert occ[0].lateral_m == pytest.approx(1_000, abs=1.0)
    assert occ[0].chainage_m == pytest.approx(path_length(leg[:121]), abs=1.0)


def test_degrees_are_not_miles():
    leg = [(-100.0 + i * 0.01, 45.0) for i in range(101)]
    route, _ = normalize_route(route_payload([leg]))
    assert route.total_m == pytest.approx(78_850, rel=2e-3)
    assert route.total_m < 0.75 * 111_195


def test_chunked_multilinestring_covers_route_with_overlap():
    leg = walk((-90.0, 35.0), [(0, 20_000)])
    route, _ = normalize_route(route_payload([leg, walk(leg[-1], [(90, 5_000)])]))
    multi = chunked_multilinestring(route, 16)
    coords = shapely.get_coordinates(multi)
    assert {tuple(c) for c in coords} == {tuple(c) for c in np.column_stack([route.lon, route.lat])}
    parts = list(multi.geoms)
    assert all(len(p.coords) <= 16 for p in parts)
    assert tuple(parts[0].coords[-1]) == tuple(parts[1].coords[0])
