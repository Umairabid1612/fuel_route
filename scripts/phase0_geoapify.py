"""Phase 0 spike: Geoapify HTTP client with a local credit ledger and a hard reserve.

Credits are estimated from Geoapify's published pricing; the account dashboard is the authority.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone

import requests

DAILY_CREDITS = 3000
RESERVE_CREDITS = 300
LEDGER = "data/processed/geoapify/ledger.jsonl"
TIMEOUT_S = 30


class QuotaExceeded(RuntimeError):
    pass


def load_key(env_path: str = ".env") -> str:
    key = os.environ.get("GEOAPIFY_API_KEY")
    if not key and os.path.exists(env_path):
        for line in open(env_path, encoding="utf-8"):
            name, _, value = line.strip().partition("=")
            if name.strip() == "GEOAPIFY_API_KEY":
                key = value.strip().strip("'\"")
    if not key:
        raise SystemExit("GEOAPIFY_API_KEY not found in environment or .env")
    return key


def route_credits(waypoints: int, distance_m: float) -> int:
    extra = int(distance_m // 500_000) if distance_m > 500_000 else 0
    return (waypoints - 1) + extra


class Client:
    def __init__(self, ledger: str = LEDGER):
        self._key = load_key()
        self.ledger = ledger
        self.session = requests.Session()
        os.makedirs(os.path.dirname(ledger), exist_ok=True)

    def used_last_24h(self) -> float:
        if not os.path.exists(self.ledger):
            return 0.0
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        total = 0.0
        for line in open(self.ledger, encoding="utf-8"):
            e = json.loads(line)
            if datetime.fromisoformat(e["ts"]) >= cutoff:
                total += e["credits"]
        return total

    def check(self, credits: float, use_reserve: bool) -> None:
        cap = DAILY_CREDITS if use_reserve else DAILY_CREDITS - RESERVE_CREDITS
        used = self.used_last_24h()
        if used + credits > cap:
            raise QuotaExceeded(f"would use {used + credits:.1f} of cap {cap} credits (24h window)")

    def _record(self, api: str, credits: float, status: int | str, latency_ms: float, note: str = "") -> None:
        with open(self.ledger, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "api": api,
                                 "credits": credits, "status": status, "latency_ms": round(latency_ms),
                                 "note": note}) + "\n")

    def adjust(self, api: str, delta: float, note: str) -> None:
        self._record(api, delta, "adjustment", 0, note)

    def request(self, method: str, url: str, api: str, credits: float, *, params: dict | None = None,
                body: object | None = None, use_reserve: bool = False, note: str = "") -> requests.Response | None:
        self.check(credits, use_reserve)
        t = time.perf_counter()
        try:
            resp = self.session.request(method, url, params={**(params or {}), "apiKey": self._key},
                                        json=body, timeout=TIMEOUT_S)
        except requests.RequestException as exc:
            self._record(api, credits, f"error:{type(exc).__name__}", (time.perf_counter() - t) * 1000, note)
            return None
        self._record(api, credits, resp.status_code, (time.perf_counter() - t) * 1000, note)
        return resp
