"""Geoapify geocoding and truck routing adapter (single HTTPX transport boundary).

The API key is only ever placed in the outgoing query string. It never appears in exceptions,
log records, cache keys or returned metadata.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any

import httpx

from routing.services.errors import (
    AmbiguousLocation,
    CallBudgetExceeded,
    LocationNotFound,
    MalformedProviderResponse,
    NoRouteFound,
    ProviderQuotaExceeded,
    ProviderTimeout,
    ProviderUnavailable,
    UnsupportedLocation,
)
from routing.services.geometry import GEOD, RouteGeometry, normalize_route
from routing.services.locations import LatLon, us_region

logger = logging.getLogger("routing.provider")

PROVIDER = "geoapify"
BASE_URL = "https://api.geoapify.com"
ROUTE_PATH = "/v1/routing"
GEOCODE_PATH = "/v1/geocode/search"
CACHE_VERSION = "v1"

GEOCODE_LIMIT = 5
GEOCODE_MIN_CONFIDENCE = 0.5
GEOCODE_CONFIDENCE_MARGIN = 0.2
GEOCODE_DISTINCT_PLACE_M = 25_000.0
GEOCODE_COARSE_TYPES = frozenset({"country", "state"})
ENDPOINT_SNAP_FAIL_M = 5_000.0
ENDPOINT_SNAP_REPORT_M = 250.0
LONG_ROUTE_SURCHARGE_M = 500_000.0

_REDACT = re.compile(r"(apiKey=)[^&\s\"']+", re.IGNORECASE)


class _RedactApiKey(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = _REDACT.sub(r"\1[REDACTED]", message)
        if redacted != message:
            record.msg, record.args = redacted, None
        return True


for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).addFilter(_RedactApiKey())


def redact(text: str, secret: str | None = None) -> str:
    out = _REDACT.sub(r"\1[REDACTED]", text)
    return out.replace(secret, "[REDACTED]") if secret else out


@dataclass
class CallRecord:
    api: str
    outcome: str
    latency_ms: float
    estimated_credits: int


@dataclass
class CacheRecord:
    api: str
    hit: bool
    latency_ms: float


@dataclass
class CallStats:
    """Per-trip accounting of provider HTTP attempts, cache lookups and estimated credits."""

    calls: list[CallRecord] = field(default_factory=list)
    cache: list[CacheRecord] = field(default_factory=list)

    @property
    def http_attempts(self) -> int:
        return len(self.calls)

    @property
    def provider_ms(self) -> float:
        return sum(c.latency_ms for c in self.calls)

    @property
    def cache_ms(self) -> float:
        return sum(c.latency_ms for c in self.cache)

    @property
    def estimated_credits(self) -> int:
        return sum(c.estimated_credits for c in self.calls)

    def attempts_by_api(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for c in self.calls:
            out[c.api] = out.get(c.api, 0) + 1
        return out

    def cache_hits_by_api(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for c in self.cache:
            if c.hit:
                out[c.api] = out.get(c.api, 0) + 1
        return out

    def as_dict(self) -> dict[str, Any]:
        return {
            "http_attempts": self.http_attempts,
            "attempts_by_api": self.attempts_by_api(),
            "cache_hits_by_api": self.cache_hits_by_api(),
            "estimated_credits": self.estimated_credits,
            "provider_ms": round(self.provider_ms, 1),
            "cache_ms": round(self.cache_ms, 1),
            "calls": [asdict(c) for c in self.calls],
        }


class CallBudget:
    """Hard cap on HTTP attempts (successful or not) and a wall-clock deadline per trip."""

    def __init__(self, max_attempts: int = 3, deadline_s: float = 25.0, clock=time.monotonic):
        self.max_attempts = max_attempts
        self.attempts = 0
        self._clock = clock
        self._deadline = clock() + deadline_s

    def acquire(self, timeout_s: float) -> float:
        if self.attempts >= self.max_attempts:
            raise CallBudgetExceeded(
                f"External call budget of {self.max_attempts} HTTP attempts is exhausted."
            )
        remaining = self._deadline - self._clock()
        if remaining <= 0.5:
            raise ProviderTimeout("Trip deadline reached before the provider call could start.")
        self.attempts += 1
        return min(timeout_s, remaining)


@dataclass(frozen=True)
class ResolvedEndpoint:
    lat: float
    lon: float
    source: str
    label: str | None = None
    confidence: float | None = None
    result_type: str | None = None
    state_code: str | None = None


@dataclass(frozen=True)
class ProviderRoute:
    geometry: RouteGeometry
    distance_m: float
    duration_s: float
    mode: str
    legs: tuple[dict, ...]
    start_snap_m: float
    finish_snap_m: float
    reconciliation_warning: bool
    provider: str = PROVIDER
    source: str = "live"


def route_credits(waypoints: int, distance_m: float) -> int:
    """Published Geoapify pricing: (waypoints-1) + 1 per completed 500 km (when longer)."""
    extra = int(distance_m // LONG_ROUTE_SURCHARGE_M) if distance_m > LONG_ROUTE_SURCHARGE_M else 0
    return (waypoints - 1) + extra


def cache_key(kind: str, params: dict[str, Any]) -> str:
    digest = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()
    return f"fuelroute:{PROVIDER}:{kind}:{CACHE_VERSION}:{digest}"


def waypoint_param(start: LatLon, finish: LatLon) -> str:
    return f"{start.lat:.6f},{start.lon:.6f}|{finish.lat:.6f},{finish.lon:.6f}"


class GeoapifyClient:
    def __init__(
        self,
        api_key: str,
        *,
        http: httpx.Client | None = None,
        cache=None,
        mode: str = "truck",
        connect_timeout_s: float = 3.0,
        geocode_timeout_s: float = 6.0,
        route_timeout_s: float = 15.0,
        route_cache_ttl_s: int = 86_400,
        geocode_cache_ttl_s: int = 604_800,
        base_url: str = BASE_URL,
        source_label: str = "live",
    ) -> None:
        self._api_key = api_key
        self._http = http or httpx.Client()
        self._cache = cache
        self.mode = mode
        self._connect_timeout = connect_timeout_s
        self._geocode_timeout = geocode_timeout_s
        self._route_timeout = route_timeout_s
        self._route_ttl = route_cache_ttl_s
        self._geocode_ttl = geocode_cache_ttl_s
        self._base_url = base_url.rstrip("/")
        self.source_label = source_label

    def __repr__(self) -> str:
        return f"GeoapifyClient(mode={self.mode!r}, source={self.source_label!r})"

    def _cache_get(self, api: str, key: str, stats: CallStats):
        if self._cache is None:
            return None
        t0 = time.perf_counter()
        value = self._cache.get(key)
        stats.cache.append(CacheRecord(api, value is not None, (time.perf_counter() - t0) * 1000))
        return value

    def _cache_set(self, key: str, value, ttl: int) -> None:
        if self._cache is not None:
            self._cache.set(key, value, ttl)

    def _get(
        self,
        api: str,
        path: str,
        params: dict,
        timeout_s: float,
        credits: int,
        budget: CallBudget,
        stats: CallStats,
    ) -> httpx.Response:
        if not self._api_key:
            raise ProviderUnavailable("Routing provider API key is not configured.")
        timeout = budget.acquire(timeout_s)
        t0 = time.perf_counter()
        outcome = "error"
        try:
            response = self._http.get(
                f"{self._base_url}{path}",
                params={**params, "apiKey": self._api_key},
                timeout=httpx.Timeout(timeout, connect=min(self._connect_timeout, timeout)),
            )
            outcome = str(response.status_code)
            return response
        except httpx.TimeoutException:
            outcome = "timeout"
            raise ProviderTimeout(
                f"Geoapify {api} request timed out after {timeout:.1f} s."
            ) from None
        except httpx.HTTPError as exc:
            outcome = f"transport_error:{type(exc).__name__}"
            raise ProviderUnavailable(
                f"Geoapify {api} request failed ({type(exc).__name__})."
            ) from None
        finally:
            latency = (time.perf_counter() - t0) * 1000
            stats.calls.append(CallRecord(api, outcome, latency, credits))
            logger.info("provider_call api=%s outcome=%s latency_ms=%.0f", api, outcome, latency)

    def _check_status(self, api: str, response: httpx.Response) -> None:
        status = response.status_code
        if status == 200:
            return
        if status in (401, 403):
            raise ProviderUnavailable(f"Geoapify rejected the configured credentials for {api}.")
        if status == 429:
            raise ProviderQuotaExceeded(f"Geoapify {api} quota or rate limit exceeded.")
        if status >= 500:
            raise ProviderUnavailable(f"Geoapify {api} service error (HTTP {status}).")
        if api == "route" and status in (400, 404, 422):
            raise NoRouteFound(
                "The provider could not compute a route between these endpoints.",
                details={"provider_status": status, "provider_message": self._message(response)},
            )
        raise MalformedProviderResponse(f"Geoapify {api} returned unexpected HTTP {status}.")

    def _message(self, response: httpx.Response) -> str | None:
        try:
            body = response.json()
        except ValueError:
            return None
        message = body.get("message") if isinstance(body, dict) else None
        if not isinstance(message, str):
            return None
        return redact(message, self._api_key)[:200]

    def geocode(self, text: str, budget: CallBudget, stats: CallStats) -> ResolvedEndpoint:
        params = {
            "text": text.casefold(),
            "format": "json",
            "limit": GEOCODE_LIMIT,
            "bias": "countrycode:us",
        }
        key = cache_key("geocode", params)
        results = self._cache_get("geocode", key, stats)
        if results is None:
            response = self._get(
                "geocode", GEOCODE_PATH, params, self._geocode_timeout, 1, budget, stats
            )
            self._check_status("geocode", response)
            results = _parse_geocode_results(response)
            self._cache_set(key, results, self._geocode_ttl)
        return select_geocode_result(text, results)

    def route(
        self, start: LatLon, finish: LatLon, budget: CallBudget, stats: CallStats
    ) -> ProviderRoute:
        params = {
            "waypoints": waypoint_param(start, finish),
            "mode": self.mode,
            "format": "geojson",
        }
        key = cache_key("route", params)
        cached = self._cache_get("route", key, stats)
        if cached is not None:
            return cached
        _, _, straight = GEOD.inv(start.lon, start.lat, finish.lon, finish.lat)
        estimate = route_credits(2, straight * 1.3)
        response = self._get(
            "route", ROUTE_PATH, params, self._route_timeout, estimate, budget, stats
        )
        self._check_status("route", response)
        try:
            payload = response.json()
        except ValueError:
            raise MalformedProviderResponse("Geoapify route response is not valid JSON.") from None
        if isinstance(payload, dict) and payload.get("features") == []:
            raise NoRouteFound("The provider returned no route between these endpoints.")
        geometry, meta = normalize_route(payload)
        stats.calls[-1].estimated_credits = route_credits(2, meta["distance_m"])
        route = build_provider_route(geometry, meta, start, finish, self.source_label)
        self._cache_set(key, route, self._route_ttl)
        return route


def build_provider_route(
    geometry: RouteGeometry, meta: dict, start: LatLon, finish: LatLon, source: str
) -> ProviderRoute:
    _, _, start_snap = GEOD.inv(start.lon, start.lat, geometry.lon[0], geometry.lat[0])
    _, _, finish_snap = GEOD.inv(finish.lon, finish.lat, geometry.lon[-1], geometry.lat[-1])
    if max(start_snap, finish_snap) > ENDPOINT_SNAP_FAIL_M:
        raise MalformedProviderResponse(
            "Provider route geometry does not start and end near the requested endpoints."
        )
    return ProviderRoute(
        geometry=geometry,
        distance_m=meta["distance_m"],
        duration_s=meta["duration_s"],
        mode=meta["mode"] or "",
        legs=tuple(meta["legs"]),
        start_snap_m=float(start_snap),
        finish_snap_m=float(finish_snap),
        reconciliation_warning=meta["reconciliation_warning"],
        source=source,
    )


def _parse_geocode_results(response: httpx.Response) -> list[dict]:
    try:
        body = response.json()
    except ValueError:
        raise MalformedProviderResponse("Geoapify geocode response is not valid JSON.") from None
    raw = body.get("results") if isinstance(body, dict) else None
    if not isinstance(raw, list):
        raise MalformedProviderResponse("Geoapify geocode response has no results list.")
    out = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        lat, lon = item.get("lat"), item.get("lon")
        rank = item.get("rank") if isinstance(item.get("rank"), dict) else {}
        conf = rank.get("confidence")
        if not all(isinstance(v, int | float) and math.isfinite(v) for v in (lat, lon, conf)):
            continue
        out.append(
            {
                "lat": float(lat),
                "lon": float(lon),
                "confidence": float(conf),
                "country_code": str(item.get("country_code") or "").lower(),
                "state_code": item.get("state_code"),
                "result_type": item.get("result_type"),
                "formatted": item.get("formatted"),
            }
        )
    return out


def _summary(r: dict) -> dict:
    return {
        k: r[k] for k in ("formatted", "lat", "lon", "confidence", "result_type", "country_code")
    }


def select_geocode_result(text: str, results: list[dict]) -> ResolvedEndpoint:
    """Accept a single clear US match; otherwise raise rather than guess."""
    if not results:
        raise LocationNotFound("No location matched the given address.", details={"query": text})
    ranked = sorted(results, key=lambda r: -r["confidence"])
    top = ranked[0]
    if top["result_type"] in GEOCODE_COARSE_TYPES:
        raise AmbiguousLocation(
            "The address resolves only to a whole state or country; give a city or street.",
            details={"query": text, "candidates": [_summary(top)]},
        )
    rivals = [
        r
        for r in ranked[1:]
        if r["confidence"] >= top["confidence"] - GEOCODE_CONFIDENCE_MARGIN
        and r["result_type"] not in GEOCODE_COARSE_TYPES
        and GEOD.inv(top["lon"], top["lat"], r["lon"], r["lat"])[2] > GEOCODE_DISTINCT_PLACE_M
    ]
    if rivals:
        raise AmbiguousLocation(
            "The address matches several distinct places; add a state or send coordinates.",
            details={"query": text, "candidates": [_summary(r) for r in [top, *rivals]]},
        )
    if top["country_code"] != "us":
        raise UnsupportedLocation(
            "The address resolves outside the United States.",
            details={"query": text, "candidates": [_summary(top)]},
        )
    if top["confidence"] < GEOCODE_MIN_CONFIDENCE:
        raise AmbiguousLocation(
            "The best address match has low confidence; refine the address or send coordinates.",
            details={"query": text, "candidates": [_summary(top)]},
        )
    region = us_region(top["lat"], top["lon"])
    if region in ("AK", "HI"):
        raise UnsupportedLocation(
            "Alaska and Hawaii are not supported; endpoints must be in the contiguous US.",
            details={"query": text, "region": region},
        )
    if region != "CONUS":
        raise UnsupportedLocation(
            "The geocoded point is outside the contiguous US boundary.",
            details={"query": text, "candidates": [_summary(top)]},
        )
    return ResolvedEndpoint(
        lat=top["lat"],
        lon=top["lon"],
        source="geoapify_geocode",
        label=top["formatted"],
        confidence=top["confidence"],
        result_type=top["result_type"],
        state_code=top["state_code"],
    )
