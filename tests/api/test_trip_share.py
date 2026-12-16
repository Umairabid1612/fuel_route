import httpx
import pytest
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APIClient

from routing.services.geoapify import GeoapifyClient
from routing.services.trip_share import load_shared_trip, new_share_token, save_shared_trip
from tests.routing_support import coords, route_payload, walk

ORIGIN = (-97.0, 33.0)
SHORT = walk(ORIGIN, [(90, 10_000)], spacing_m=500)


def pipeline_client(payload, calls):
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=payload)

    return GeoapifyClient(
        "k", http=httpx.Client(transport=httpx.MockTransport(handler)), cache=cache
    )


@pytest.fixture
def api():
    return APIClient()


@pytest.mark.django_db
def test_optimize_map_url_reopens_without_another_provider_call(api, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "routing.views._provider_client",
        lambda: pipeline_client(route_payload([SHORT]), calls),
    )
    created = api.post(
        reverse("optimize-route"),
        {"start": coords(SHORT[0]), "finish": coords(SHORT[-1])},
        format="json",
    )
    assert created.status_code == 200, created.json()
    body = created.json()
    token = body["plan"]["id"]
    assert body["plan"]["persistent"] is False
    assert body["plan"]["ttl_seconds"] == 1800
    assert body["map_url"].endswith(f"/plan/{token}")
    assert "?" not in body["map_url"]
    assert token.isascii()
    assert all(ch.isalnum() or ch in "-_" for ch in token)

    def boom():
        raise AssertionError("retrieval must not construct a provider client")

    monkeypatch.setattr("routing.views._provider_client", boom)
    opened = api.get(reverse("shared-trip", kwargs={"token": token}))
    assert opened.status_code == 200
    assert opened.json()["route"]["geometry"] == body["route"]["geometry"]
    assert opened.json()["fuel_plan"] == body["fuel_plan"]
    assert opened["Cache-Control"] == "private, no-store"
    assert len(calls) == 1


@pytest.mark.django_db
def test_unknown_or_expired_plan_is_404_without_provider(api, monkeypatch):
    def boom():
        raise AssertionError("retrieval must not construct a provider client")

    monkeypatch.setattr("routing.views._provider_client", boom)
    missing = api.get(reverse("shared-trip", kwargs={"token": "a" * 22}))
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "plan_expired"
    assert "1800" in missing.json()["error"]["message"]

    token = new_share_token()
    save_shared_trip(token, {"feasible": True, "route": {"distance_m": 1}})
    assert load_shared_trip(token)["route"]["distance_m"] == 1
    cache.delete(f"tripshare:v1:{token}")
    expired = api.get(reverse("shared-trip", kwargs={"token": token}))
    assert expired.status_code == 404

    odd = api.get(reverse("shared-trip", kwargs={"token": "a" * 21 + "."}))
    assert odd.status_code == 404
