import logging

import httpx
import pytest

from routing.services.errors import (
    AmbiguousLocation,
    CallBudgetExceeded,
    LocationNotFound,
    MalformedProviderResponse,
    NoRouteFound,
    ProviderQuotaExceeded,
    ProviderTimeout,
    ProviderUnavailable,
    RoutingError,
    UnsupportedLocation,
)
from routing.services.geoapify import (
    CallBudget,
    CallStats,
    GeoapifyClient,
    cache_key,
    route_credits,
    select_geocode_result,
)
from routing.services.locations import LatLon
from routing.services.recorded import FIXTURE_SOURCE, recorded_client
from tests.routing_support import PickleCache, geodesic_path, offset, route_payload, walk

KEY = "test-secret-key-0123456789"
DALLAS = LatLon(32.7767, -96.7970)
AUSTIN = LatLon(30.2672, -97.7431)


def geo_result(lat, lon, conf=1.0, cc="us", rtype="city", formatted="X", state="TX"):
    return {
        "lat": lat,
        "lon": lon,
        "country_code": cc,
        "state_code": state,
        "result_type": rtype,
        "formatted": formatted,
        "rank": {"confidence": conf},
    }


def short_route(start: LatLon, finish: LatLon) -> dict:
    leg = walk((start.lon, start.lat), [(180, 3_000)])
    leg[-1] = (finish.lon, finish.lat)
    return route_payload([leg], scale=1.0)


class Recorder:
    """httpx handler that records every request and replies from a per-path script."""

    def __init__(self, responses: dict[str, list]):
        self.responses = responses
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        queue = self.responses[request.url.path]
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        if callable(item):
            return item(request)
        return item


def make_client(responses, cache=None):
    rec = Recorder(responses)
    client = GeoapifyClient(KEY, http=httpx.Client(transport=httpx.MockTransport(rec)), cache=cache)
    return client, rec


def near(p: LatLon) -> LatLon:
    lon, lat = offset(p.lon, p.lat, 0, 10)
    return LatLon(lat, lon)


def route_ok(start, finish):
    return lambda req: httpx.Response(200, json=short_route(start, finish))


def test_coordinate_route_uses_exactly_one_call_with_expected_params():
    finish = LatLon(*reversed(offset(DALLAS.lon, DALLAS.lat, 180, 3_000)))
    client, rec = make_client({"/v1/routing": [route_ok(DALLAS, finish)]})
    stats = CallStats()
    route = client.route(DALLAS, finish, CallBudget(), stats)
    assert stats.http_attempts == 1 and len(rec.requests) == 1
    params = rec.requests[0].url.params
    assert (
        params["waypoints"]
        == f"{DALLAS.lat:.6f},{DALLAS.lon:.6f}|{finish.lat:.6f},{finish.lon:.6f}"
    )
    assert params["mode"] == "truck" and params["format"] == "geojson"
    assert params["apiKey"] == KEY
    assert route.distance_m > 0 and route.mode == "truck"
    assert stats.estimated_credits == 1
    assert KEY not in repr(stats.as_dict()) and KEY not in repr(route)


def _geocode_then_route_client(cache=None):
    responses = {
        "/v1/geocode/search": [
            httpx.Response(
                200, json={"results": [geo_result(DALLAS.lat, DALLAS.lon, formatted="Dallas, TX")]}
            ),
            httpx.Response(
                200, json={"results": [geo_result(AUSTIN.lat, AUSTIN.lon, formatted="Austin, TX")]}
            ),
        ],
        "/v1/routing": [lambda req: httpx.Response(200, json=_route_for(req))],
    }
    return make_client(responses, cache)


def _route_for(request: httpx.Request) -> dict:
    a, b = request.url.params["waypoints"].split("|")
    (s_lat, s_lon), (f_lat, f_lon) = map(float, a.split(",")), map(float, b.split(","))
    return route_payload([geodesic_path(s_lon, s_lat, f_lon, f_lat, 200)])


def _trip(client, budget=None, stats=None):
    budget = budget or CallBudget(3)
    stats = stats or CallStats()
    s = client.geocode("Dallas, TX", budget, stats)
    f = client.geocode("Austin, TX", budget, stats)
    client.route(LatLon(s.lat, s.lon), LatLon(f.lat, f.lon), budget, stats)
    return stats


def test_address_trip_uses_three_attempts_then_cache_uses_zero():
    cache = PickleCache()
    client, rec = _geocode_then_route_client(cache)
    first = _trip(client)
    assert first.http_attempts == 3
    assert first.attempts_by_api() == {"geocode": 2, "route": 1}
    assert first.estimated_credits == 3
    second = _trip(client)
    assert second.http_attempts == 0
    assert second.cache_hits_by_api() == {"geocode": 2, "route": 1}
    assert len(rec.requests) == 3
    assert all(KEY not in k for k in cache.data)


def test_fourth_attempt_is_refused_before_any_http():
    client, rec = _geocode_then_route_client()
    budget, stats = CallBudget(3), CallStats()
    client.geocode("Dallas, TX", budget, stats)
    client.geocode("Austin, TX", budget, stats)
    budget.acquire(1.0)
    with pytest.raises(CallBudgetExceeded):
        client.route(DALLAS, AUSTIN, budget, stats)
    assert len(rec.requests) == 2


def test_deadline_is_enforced_before_http():
    now = [0.0]
    budget = CallBudget(3, deadline_s=5.0, clock=lambda: now[0])
    now[0] = 10.0
    client, rec = make_client({"/v1/routing": [route_ok(DALLAS, AUSTIN)]})
    with pytest.raises(ProviderTimeout):
        client.route(DALLAS, AUSTIN, budget, CallStats())
    assert rec.requests == []


def test_missing_api_key_fails_before_http_and_spends_no_attempt():
    rec = Recorder({"/v1/routing": [route_ok(DALLAS, AUSTIN)]})
    client = GeoapifyClient("", http=httpx.Client(transport=httpx.MockTransport(rec)))
    budget, stats = CallBudget(3), CallStats()
    with pytest.raises(ProviderUnavailable, match="not configured"):
        client.route(DALLAS, AUSTIN, budget, stats)
    assert rec.requests == [] and budget.attempts == 0 and stats.http_attempts == 0


@pytest.mark.parametrize(
    "item, error",
    [
        (httpx.ReadTimeout("slow"), ProviderTimeout),
        (httpx.ConnectTimeout("slow"), ProviderTimeout),
        (httpx.ConnectError("refused"), ProviderUnavailable),
        (httpx.Response(500, text="oops"), ProviderUnavailable),
        (httpx.Response(503, text="oops"), ProviderUnavailable),
        (httpx.Response(429, json={"message": "Too many"}), ProviderQuotaExceeded),
        (httpx.Response(401, json={"message": f"Invalid apiKey={KEY}"}), ProviderUnavailable),
        (httpx.Response(400, json={"message": f"Route not found apiKey={KEY}"}), NoRouteFound),
        (httpx.Response(418, text="teapot"), MalformedProviderResponse),
        (httpx.Response(200, text="<html>not json</html>"), MalformedProviderResponse),
        (httpx.Response(200, json={"type": "FeatureCollection"}), MalformedProviderResponse),
        (httpx.Response(200, json={"type": "FeatureCollection", "features": []}), NoRouteFound),
    ],
)
def test_route_failures_count_as_attempts_and_never_leak_key(item, error, caplog):
    caplog.set_level(logging.DEBUG)
    client, rec = make_client({"/v1/routing": [item]})
    stats = CallStats()
    with pytest.raises(error) as err:
        client.route(DALLAS, AUSTIN, CallBudget(), stats)
    assert stats.http_attempts == 1 and len(rec.requests) == 1
    text = f"{err.value!s} {err.value.details!r} {err.value.__cause__!r} {stats.as_dict()!r}"
    assert KEY not in text
    assert KEY not in caplog.text
    assert err.value.__cause__ is None


def test_route_geometry_far_from_requested_endpoints_is_malformed():
    elsewhere = LatLon(40.0, -100.0)
    client, _ = make_client({"/v1/routing": [route_ok(elsewhere, LatLon(39.97, -100.0))]})
    with pytest.raises(MalformedProviderResponse, match="endpoints"):
        client.route(DALLAS, AUSTIN, CallBudget(), CallStats())


def test_failed_route_is_not_cached():
    cache = PickleCache()
    client, rec = make_client(
        {"/v1/routing": [httpx.Response(503), route_ok(DALLAS, near(DALLAS))]}, cache
    )
    with pytest.raises(ProviderUnavailable):
        client.route(DALLAS, near(DALLAS), CallBudget(), CallStats())
    assert cache.data == {}


def test_cache_keys_are_deterministic_and_parameter_specific():
    base = {
        "waypoints": "1.000000,2.000000|3.000000,4.000000",
        "mode": "truck",
        "format": "geojson",
    }
    assert cache_key("route", base) == cache_key("route", dict(reversed(base.items())))
    assert cache_key("route", base) != cache_key("route", {**base, "mode": "drive"})
    assert cache_key("route", base) != cache_key(
        "route", {**base, "waypoints": "1.000001,2.000000|3.000000,4.000000"}
    )
    assert cache_key("route", base) != cache_key("geocode", base)
    assert cache_key("route", base).startswith("fuelroute:geoapify:route:v1:")


def test_geocode_cache_normalizes_case_and_whitespace():
    cache = PickleCache()
    body = {"results": [geo_result(DALLAS.lat, DALLAS.lon)]}
    client, rec = make_client({"/v1/geocode/search": [httpx.Response(200, json=body)]}, cache)
    client.geocode("Dallas, TX", CallBudget(), CallStats())
    stats = CallStats()
    client.geocode("dallas, tx", CallBudget(), stats)
    assert len(rec.requests) == 1 and stats.cache_hits_by_api() == {"geocode": 1}
    assert rec.requests[0].url.params["bias"] == "countrycode:us"


def test_ambiguous_geocode_is_cached_and_raised_again_without_http():
    cache = PickleCache()
    body = {
        "results": [
            geo_result(39.7817, -89.6501, formatted="Springfield, IL", state="IL"),
            geo_result(37.2090, -93.2923, formatted="Springfield, MO", state="MO"),
            geo_result(42.1015, -72.5898, formatted="Springfield, MA", state="MA"),
        ]
    }
    client, rec = make_client({"/v1/geocode/search": [httpx.Response(200, json=body)]}, cache)
    for _ in range(2):
        with pytest.raises(AmbiguousLocation) as err:
            client.geocode("Springfield", CallBudget(), CallStats())
        assert len(err.value.details["candidates"]) == 3
    assert len(rec.requests) == 1


@pytest.mark.parametrize(
    "results, error",
    [
        ([], LocationNotFound),
        ([geo_result(43.65, -79.38, cc="ca", state="ON")], UnsupportedLocation),
        (
            [
                geo_result(43.65, -79.38, cc="ca", state="ON"),
                geo_result(41.42, -80.85, conf=0.9, state="OH"),
            ],
            AmbiguousLocation,
        ),
        ([geo_result(32.78, -96.80, conf=0.3)], AmbiguousLocation),
        ([geo_result(31.0, -99.0, rtype="state")], AmbiguousLocation),
        ([geo_result(61.2181, -149.9003, state="AK")], UnsupportedLocation),
        ([geo_result(21.3069, -157.8583, state="HI")], UnsupportedLocation),
    ],
)
def test_geocode_selection_rejects_rather_than_guesses(results, error):
    parsed = [
        {
            "lat": r["lat"],
            "lon": r["lon"],
            "confidence": r["rank"]["confidence"],
            "country_code": r["country_code"],
            "state_code": r["state_code"],
            "result_type": r["result_type"],
            "formatted": r["formatted"],
        }
        for r in results
    ]
    with pytest.raises(error):
        select_geocode_result("query", parsed)


def test_geocode_accepts_clear_match_and_same_place_duplicates():
    parsed = [
        {
            "lat": 32.7767,
            "lon": -96.7970,
            "confidence": 1.0,
            "country_code": "us",
            "state_code": "TX",
            "result_type": "city",
            "formatted": "Dallas, TX",
        },
        {
            "lat": 32.79,
            "lon": -96.80,
            "confidence": 0.95,
            "country_code": "us",
            "state_code": "TX",
            "result_type": "postcode",
            "formatted": "75201",
        },
        {
            "lat": 33.9,
            "lon": -84.0,
            "confidence": 0.5,
            "country_code": "us",
            "state_code": "GA",
            "result_type": "street",
            "formatted": "Dallas Hwy, GA",
        },
    ]
    ep = select_geocode_result("Dallas, TX", parsed)
    assert (ep.lat, ep.lon, ep.source) == (32.7767, -96.7970, "geoapify_geocode")


def test_geocode_malformed_payload():
    client, _ = make_client({"/v1/geocode/search": [httpx.Response(200, json={"oops": 1})]})
    with pytest.raises(MalformedProviderResponse):
        client.geocode("Dallas, TX", CallBudget(), CallStats())


def test_httpx_log_records_are_redacted(caplog):
    caplog.set_level(logging.INFO, logger="httpx")
    logging.getLogger("httpx").info(
        'HTTP Request: GET https://x/v1/routing?a=1&apiKey=%s "200"', KEY
    )
    assert KEY not in caplog.text and "apiKey=[REDACTED]" in caplog.text


def test_route_credit_estimates_match_published_pricing():
    assert route_credits(2, 333_362) == 1
    assert route_credits(2, 1_558_023) == 4
    assert route_credits(2, 4_639_002) == 10
    assert route_credits(2, 500_000) == 1


def test_errors_share_stable_codes():
    for cls in (ProviderTimeout, NoRouteFound, AmbiguousLocation, CallBudgetExceeded):
        assert issubclass(cls, RoutingError) and cls.code and cls.http_status >= 400


def test_recorded_fixture_serves_only_exact_parameter_matches():
    start, finish = DALLAS, LatLon(*reversed(offset(DALLAS.lon, DALLAS.lat, 180, 3_000)))
    payload = short_route(start, finish)
    payload["_phase0"] = {
        "params": {
            "waypoints": f"{start.lat:.6f},{start.lon:.6f}|{finish.lat:.6f},{finish.lon:.6f}",
            "mode": "truck",
            "format": "geojson",
        }
    }
    client = recorded_client({"synthetic": payload})
    route = client.route(start, finish, CallBudget(), CallStats())
    assert route.source == FIXTURE_SOURCE
    with pytest.raises(ProviderUnavailable):
        client.route(start, near(finish), CallBudget(), CallStats())
