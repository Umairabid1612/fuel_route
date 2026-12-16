"""Offline replay of previously recorded Geoapify route responses (labelled as fixtures).

A recorded response is served only when the outgoing request parameters (waypoints, mode, format)
exactly match those it was recorded with; anything else is answered with HTTP 599 so it can never
masquerade as a live result for a different trip.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from routing.services.geoapify import ROUTE_PATH, GeoapifyClient

PHASE0_ROUTES_DIR = Path("data/processed/geoapify/routes")
PHASE0_ROUTE_NAMES = (
    "dallas_austin",
    "chicago_dallas",
    "newyork_losangeles",
    "kansascity_saltlakecity",
)
FIXTURE_SOURCE = "phase0_recorded_fixture"
MATCH_KEYS = ("waypoints", "mode", "format")


def load_recorded(routes_dir: Path = PHASE0_ROUTES_DIR) -> dict[str, dict]:
    out = {}
    for name in PHASE0_ROUTE_NAMES:
        path = routes_dir / f"{name}.json"
        if path.is_file():
            out[name] = json.loads(path.read_text(encoding="utf-8"))
    return out


def recorded_params(payload: dict) -> dict[str, str]:
    return {k: str(payload["_phase0"]["params"][k]) for k in MATCH_KEYS}


def recorded_transport(recorded: dict[str, dict]) -> httpx.MockTransport:
    index = {tuple(recorded_params(p).items()): p for p in recorded.values()}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != ROUTE_PATH:
            return httpx.Response(599, json={"message": "no recorded fixture for this endpoint"})
        key = tuple((k, request.url.params.get(k, "")) for k in MATCH_KEYS)
        payload = index.get(key)
        if payload is None:
            return httpx.Response(599, json={"message": "no recorded fixture for these parameters"})
        body = {k: v for k, v in payload.items() if k != "_phase0"}
        return httpx.Response(200, json=body)

    return httpx.MockTransport(handler)


def recorded_client(recorded: dict[str, dict], cache=None) -> GeoapifyClient:
    return GeoapifyClient(
        "fixture-no-key",
        http=httpx.Client(transport=recorded_transport(recorded)),
        cache=cache,
        source_label=FIXTURE_SOURCE,
    )
