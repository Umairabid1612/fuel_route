import httpx
import pytest
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APIClient

from routing.services.geoapify import GeoapifyClient
from tests.routing_support import coords, walk

ORIGIN = (-97.0, 33.0)
LEG = walk(ORIGIN, [(90, 20_000)])


@pytest.fixture
def api():
    return APIClient()


def client_from(handler):
    transport = httpx.MockTransport(handler)
    return GeoapifyClient("k", http=httpx.Client(transport=transport), cache=cache)


@pytest.mark.django_db
def test_provider_quota_maps_to_503(api, monkeypatch):
    def handler(request):
        return httpx.Response(429, json={"message": "rate"})

    monkeypatch.setattr("routing.views._provider_client", lambda: client_from(handler))
    resp = api.post(
        reverse("optimize-route"),
        {"start": coords(LEG[0]), "finish": coords(LEG[-1])},
        format="json",
    )
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "provider_quota_exceeded"
    assert resp.json()["external_calls"]["http_attempts"] == 1


@pytest.mark.django_db
def test_malformed_route_response_502(api, monkeypatch):
    def handler(request):
        return httpx.Response(200, text="not-json")

    monkeypatch.setattr("routing.views._provider_client", lambda: client_from(handler))
    resp = api.post(
        reverse("optimize-route"),
        {"start": coords(LEG[0]), "finish": coords(LEG[-1])},
        format="json",
    )
    assert resp.status_code == 502
    assert resp.json()["external_calls"]["http_attempts"] == 1