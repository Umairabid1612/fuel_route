import json

import numpy as np
import pytest
import requests

import phase0_enrichment as m
import phase0_geoapify as g
import phase0_routes as r


def result(name, cat="service.vehicle.fuel", rtype="amenity", state="NH", lat=43.1, lon=-72.4, cc="us"):
    return {"name": name, "category": cat, "result_type": rtype, "state_code": state, "country_code": cc,
            "lat": lat, "lon": lon, "city": "Walpole", "place_id": "x"}


def test_geoapify_parser_drops_non_amenity_non_fuel_and_foreign():
    body = {"results": [result("Jiffy Mart"), result(None, cat=None, rtype="building"),
                        result("Swanton Public Library", cat="education.library"),
                        result("Jiffy Mart", cc="ca"), result("Jiffy Mart", cat="commercial.convenience")]}
    feats = m.features_from_geoapify(body)
    assert [f.name for f in feats["NH"]] == ["Jiffy Mart", "Jiffy Mart"]
    assert feats["NH"][0].families == {"JIFFYMART"}


def test_geoapify_parser_handles_empty_body():
    assert m.features_from_geoapify(None) == {}


@pytest.mark.parametrize("dist_m,credits", [(333_000, 1), (500_000, 1), (1_558_000, 4), (4_639_002, 10)])
def test_route_credits_match_published_formula(dist_m, credits):
    assert g.route_credits(2, dist_m) == credits


def test_min_stops_and_infeasible_gap():
    assert r.min_stops(np.array([]), 400.0) == 0
    assert r.min_stops(np.array([450.0, 900.0]), 1100.0) == 2
    assert r.min_stops(np.array([100.0, 700.0]), 900.0) is None


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("GEOAPIFY_API_KEY", "dummy-key-for-tests")
    return g.Client(ledger=str(tmp_path / "ledger.jsonl"))


def test_quota_reserve_blocks_non_reserve_spend(client):
    client.adjust("geocode", g.DAILY_CREDITS - g.RESERVE_CREDITS - 1, "seed")
    client.check(1, use_reserve=False)
    with pytest.raises(g.QuotaExceeded):
        client.check(2, use_reserve=False)
    client.check(2, use_reserve=True)


def test_transport_error_is_recorded_without_key(client, monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError("https://api.geoapify.com/v1/geocode/search?apiKey=dummy-key-for-tests")

    monkeypatch.setattr(client.session, "request", boom)
    assert client.request("GET", "https://example.invalid", "geocode", 1) is None
    text = open(client.ledger, encoding="utf-8").read()
    assert "dummy-key-for-tests" not in text
    assert json.loads(text.splitlines()[-1])["status"] == "error:ConnectionError"
