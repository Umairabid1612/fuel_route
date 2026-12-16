from decimal import Decimal

from stations.services.physical_locations import (
    StationGeo,
    assign_physical_location_keys,
    colocated_selection_order,
    haversine_m,
)


def test_same_source_ref_shares_physical_key():
    a = StationGeo("1", "KWIK TRIP #1", 44.0, -90.0, "atp:x:kwik", "489", True)
    b = StationGeo("2", "KWIK TRIP #1", 44.0, -90.0, "atp:x:kwik", "489", True)
    keys = assign_physical_location_keys([a, b])
    assert keys["1"] == keys["2"]


def test_different_brands_close_do_not_merge():
    a = StationGeo("1", "PILOT #1", 35.0, -90.0, "atp:x:pilot", "1", True)
    b = StationGeo("2", "LOVES #1", 35.0001, -90.0001, "atp:x:loves", "1", True)
    keys = assign_physical_location_keys([a, b])
    assert keys["1"] != keys["2"]


def test_same_brand_nearby_distinct_stores_do_not_merge():
    a = StationGeo(
        "70793", "LOVES TRAVEL STOPS #119", 38.994620, -110.183997, "atp:x:loves", "119", True
    )
    b = StationGeo(
        "1914", "LOVES TRAVEL STOP #792", 38.995129, -110.185162, "atp:x:loves", "792", True
    )
    assert haversine_m(a.lat, a.lon, b.lat, b.lon) < 150
    keys = assign_physical_location_keys([a, b])
    assert keys["70793"] != keys["1914"]


def test_opposite_carriageway_same_number_distinct_features_do_not_merge():
    nb = StationGeo("1", "7-ELEVEN #40275", 40.0500, -78.5000, "atp:x:7eleven", "40275_NB", True)
    sb = StationGeo("2", "7-ELEVEN #40275", 40.0503, -78.5003, "atp:x:7eleven", "40275_SB", True)
    keys = assign_physical_location_keys([nb, sb])
    assert keys["1"] != keys["2"]


def test_colocated_order_by_median_then_id():
    order = colocated_selection_order(
        ["200", "100"],
        {"100": Decimal("3.50"), "200": Decimal("3.40")},
    )
    assert order == ["200", "100"]


def test_haversine_short_distance():
    assert haversine_m(44.0, -90.0, 44.001, -90.0) < 200
