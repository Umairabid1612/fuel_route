"""Phase 4 benchmark: full cached optimize API latency (no live provider credits).

Run inside the web container after imports:

    python benchmarks/api.py --iterations 30
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402

if "testserver" not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS = [*settings.ALLOWED_HOSTS, "testserver"]

import numpy as np  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.urls import reverse  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from routing.services.recorded import load_recorded, recorded_client, recorded_params  # noqa: E402


def pct(values: list[float]) -> dict[str, float]:
    arr = np.asarray(values)
    return {
        "n": int(arr.size),
        "p50": round(float(np.percentile(arr, 50)), 2),
        "p95": round(float(np.percentile(arr, 95)), 2),
        "max": round(float(arr.max()), 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=30)
    parser.add_argument("--route", default="dallas_austin")
    parser.add_argument("--out", default="var/benchmarks/api.json")
    args = parser.parse_args()

    recorded = load_recorded()
    if args.route not in recorded:
        raise SystemExit(f"unknown route {args.route!r}")
    payload = recorded[args.route]
    a, b = recorded_params(payload)["waypoints"].split("|")
    lat_a, lon_a = map(float, a.split(","))
    lat_b, lon_b = map(float, b.split(","))
    body = {"start": {"lat": lat_a, "lon": lon_a}, "finish": {"lat": lat_b, "lon": lon_b}}

    import routing.views as views  # noqa: E402

    views._provider_client = lambda: recorded_client(recorded, cache=cache)

    client = APIClient()
    url = reverse("optimize-route")

    warm = client.post(url, body, format="json")
    if warm.status_code != 200:
        raise SystemExit(
            f"warmup failed HTTP {warm.status_code}: "
            f"{warm.content[:300]!r}. Import station data and run inside web container."
        )

    samples: list[float] = []
    last = warm.json()
    for _ in range(args.iterations):
        t0 = time.perf_counter()
        resp = client.post(url, body, format="json")
        samples.append((time.perf_counter() - t0) * 1000)
        if resp.status_code == 200:
            last = resp.json()

    out = {
        "route": args.route,
        "iterations": args.iterations,
        "cached_api_ms": pct(samples),
        "last_http_attempts": last["metadata"]["external_calls"]["http_attempts"] if last else None,
    }
    path = Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()