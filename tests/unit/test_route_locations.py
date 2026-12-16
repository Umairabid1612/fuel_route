import pytest

from routing.services.errors import InvalidLocation, UnsupportedLocation
from routing.services.locations import LatLon, parse_location, us_region


def test_valid_conus_coordinates():
    assert parse_location({"lat": 30.2672, "lon": -97.7431}) == LatLon(30.2672, -97.7431)
    assert parse_location({"lat": 47, "lon": -122}) == LatLon(47.0, -122.0)


@pytest.mark.parametrize(
    "value",
    [
        {"lat": True, "lon": -97.0},
        {"lat": "30.2", "lon": -97.0},
        {"lat": None, "lon": -97.0},
        {"lat": float("nan"), "lon": -97.0},
        {"lat": 30.0, "lon": float("inf")},
        {"lat": 30.0},
        {"lon": -97.0},
        [30.0, -97.0],
        None,
        42,
    ],
)
def test_invalid_coordinate_values(value):
    with pytest.raises(InvalidLocation):
        parse_location(value)


@pytest.mark.parametrize("value", [{"lat": 95.0, "lon": 10.0}, {"lat": 10.0, "lon": 190.0}])
def test_out_of_range(value):
    with pytest.raises(InvalidLocation, match="within"):
        parse_location(value)


@pytest.mark.parametrize(
    "lat, lon",
    [
        (-97.7431, 30.2672),
        (-80.1918, 25.7617),
        (-87.6298, 41.8781),
    ],
)
def test_swapped_coordinates_are_rejected_not_swapped(lat, lon):
    with pytest.raises(InvalidLocation, match="swapped"):
        parse_location({"lat": lat, "lon": lon})


@pytest.mark.parametrize(
    "lat, lon",
    [
        (43.6532, -79.3832),
        (42.3149, -83.0364),
        (19.4326, -99.1332),
        (32.5149, -117.0382),
        (51.5074, -0.1278),
        (0.0, 0.0),
    ],
)
def test_non_us_coordinates(lat, lon):
    with pytest.raises(UnsupportedLocation, match="outside the United States"):
        parse_location({"lat": lat, "lon": lon})


@pytest.mark.parametrize(
    "lat, lon, region", [(61.2181, -149.9003, "AK"), (21.3069, -157.8583, "HI")]
)
def test_alaska_hawaii_unsupported(lat, lon, region):
    with pytest.raises(UnsupportedLocation) as err:
        parse_location({"lat": lat, "lon": lon})
    assert err.value.details["region"] == region


@pytest.mark.parametrize(
    "lat, lon",
    [(42.3314, -83.0458), (32.7157, -117.1611), (48.9937, -122.7471), (24.5551, -81.78)],
)
def test_border_and_coastal_us_points(lat, lon):
    assert us_region(lat, lon) == "CONUS"


def test_text_normalization_and_rejections():
    assert parse_location("  Dallas,   TX ") == "Dallas, TX"
    for bad in ("", "   ", "x" * 201, "30.27,-97.74", "-97.74 30.27", "30.27; -97.74"):
        with pytest.raises(InvalidLocation):
            parse_location(bad)
