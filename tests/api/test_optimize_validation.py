import httpx
import pytest
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APIClient

from routing.services.geoapify import GeoapifyClient


def mock_client(transport):
    return GeoapifyClient("k", http=httpx.Client(transport=transport), cache=cache)


@pytest.fixture
def api():
    return APIClient()


@pytest.mark.django_db
def test_invalid_fuel_makes_zero_external_calls(api, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500)

    client = mock_client(httpx.MockTransport(handler))
    monkeypatch.setattr("routing.views._provider_client", lambda: client)

    body = {
        "start": {"lat": 33.0, "lon": -97.0},
        "finish": {"lat": 33.1, "lon": -97.1},
        "initial_fuel_gallons": 75,
    }
    resp = api.post(reverse("optimize-route"), body, format="json")
    assert resp.status_code == 400
    assert calls == []
    assert resp.json()["external_calls"]["http_attempts"] == 0


@pytest.mark.django_db
def test_non_finite_coordinates_rejected_without_http(api, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500)

    monkeypatch.setattr(
        "routing.views._provider_client",
        lambda: mock_client(httpx.MockTransport(handler)),
    )
    body = {
        "start": {"lat": "not-a-number", "lon": -97.0},
        "finish": {"lat": 33.0, "lon": -97.0},
    }
    resp = api.post(reverse("optimize-route"), body, format="json")
    assert resp.status_code == 400
    assert calls == []


@pytest.mark.django_db
def test_corridor_miles_bounds(api, monkeypatch):
    monkeypatch.setattr(
        "routing.views._provider_client",
        lambda: mock_client(httpx.MockTransport(lambda r: httpx.Response(500))),
    )
    resp = api.post(
        reverse("optimize-route"),
        {
            "start": {"lat": 33.0, "lon": -97.0},
            "finish": {"lat": 33.1, "lon": -97.1},
            "corridor_miles": 10,
        },
        format="json",
    )
    assert resp.status_code == 400
    assert "corridor" in resp.json()["error"]["message"].lower()


@pytest.mark.django_db
def test_missing_start_or_finish(api):
    resp = api.post(reverse("optimize-route"), {"finish": "Dallas, TX"}, format="json")
    assert resp.status_code == 400