"""End-to-end optimize latency through Nginx → Gunicorn (not Django APIClient).

Warm the Django route cache first via one in-container APIClient run, then time HTTP POSTs to
the published frontend port so proxy headers and body limits match production.

Example (host, frontend on 8088):

    docker compose exec web python benchmarks/http_stack.py \\
        --base-url http://frontend:8080 --iterations 25
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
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
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument(
        "--host-header",
        default=None,
        help="Host header sent to Nginx (must be in Django ALLOWED_HOSTS). "
        "Defaults to the host:port from --base-url.",
    )
    parser.add_argument("--iterations", type=int, default=25)
    parser.add_argument("--warmup", type=int, default=3)
    parser.add_argument("--route", default="dallas_austin")
    parser.add_argument("--out", default="var/benchmarks/http_stack.json")
    args = parser.parse_args()

    recorded = load_recorded()
    if args.route not in recorded:
        raise SystemExit(f"unknown route {args.route!r}")
    payload = recorded[args.route]
    a, b = recorded_params(payload)["waypoints"].split("|")
    lat_a, lon_a = map(float, a.split(","))
    lat_b, lon_b = map(float, b.split(","))
    body = json.dumps(
        {"start": {"lat": lat_a, "lon": lon_a}, "finish": {"lat": lat_b, "lon": lon_b}}
    ).encode()

    import routing.views as views  # noqa: E402

    views._provider_client = lambda: recorded_client(recorded, cache=cache)
    client = APIClient()
    url_path = reverse("optimize-route")
    warm = client.post(url_path, json.loads(body), format="json")
    if warm.status_code != 200:
        raise SystemExit(f"in-container warmup failed HTTP {warm.status_code}")

    from urllib.parse import urlparse

    parsed = urlparse(args.base_url)
    host_header = args.host_header or parsed.netloc or "127.0.0.1:8080"
    http_url = args.base_url.rstrip("/") + "/api/v1/routes/optimize/"
    req = urllib.request.Request(
        http_url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Host": host_header,
        },
        method="POST",
    )

    for _ in range(args.warmup):
        with urllib.request.urlopen(req, timeout=60) as resp:
            if resp.status != 200:
                raise SystemExit(f"HTTP warmup failed status {resp.status}")

    samples: list[float] = []
    last_http_attempts = None
    for _ in range(args.iterations):
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                payload_out = json.loads(resp.read())
                last_http_attempts = payload_out["metadata"]["external_calls"]["http_attempts"]
        except urllib.error.HTTPError as exc:
            raise SystemExit(f"HTTP {exc.code}: {exc.read()[:300]!r}") from exc
        samples.append((time.perf_counter() - t0) * 1000)

    out = {
        "route": args.route,
        "base_url": args.base_url,
        "warmup_http_requests": args.warmup,
        "iterations": args.iterations,
        "http_stack_ms": pct(samples),
        "last_http_attempts": last_http_attempts,
        "note": "Includes Nginx proxy, Gunicorn, Django, PostGIS corridor, optimizer, JSON encode.",
    }
    path = Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()