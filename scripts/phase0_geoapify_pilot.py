"""Phase 0 spike: Geoapify forward-geocoding pilot for stations not accepted by ATP/Overture.

Dry run by default (no network). Live mode needs --execute and stays under --max-requests and the ledger cap.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import phase0_enrichment as m  # noqa: E402

ENDPOINT = "https://api.geoapify.com/v1/geocode/search"
SYNC_CREDITS_PER_REQUEST = 1


def build_query(name: str, address: str, city: str, state: str) -> str:
    parts = [m.csv_brand_text(name)]
    if not re.search(r"\bEXIT\b|^\s*(I|US|SR|CR|FM)-", address, flags=re.I):
        parts.append(address)
    return ", ".join(parts + [city, state, "United States"])


def build_params(name: str, address: str, city: str, state: str, v: m.Validator) -> dict:
    params = {"text": build_query(name, address, city, state), "type": "amenity", "filter": "countrycode:us",
              "limit": 5, "format": "json"}
    pts = v.places.get((state, m.norm_city(city)))
    if pts:
        params["bias"] = f"proximity:{pts[0][1]},{pts[0][0]}"
    return params


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--matches", default="data/processed/phase0-pilot-matches.csv")
    ap.add_argument("--census-dir", default="data/processed/census")
    ap.add_argument("--out", default="data/processed/geoapify/pilot")
    ap.add_argument("--max-requests", type=int, default=30)
    ap.add_argument("--execute", action="store_true")
    a = ap.parse_args()

    v = m.Validator(a.census_dir)
    rows = pd.read_csv(a.matches, dtype=str).fillna("")
    rows = rows[rows.status != "accepted"]
    plan = [(r.opis_id, build_params(r.name, r.address, r.city, r.state, v)) for r in rows.itertuples()]
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "planned_queries.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["opis_id", "text", "bias"])
        for oid, p in plan:
            w.writerow([oid, p["text"], p.get("bias", "")])
    n = min(len(plan), a.max_requests)
    print(f"planned requests: {len(plan)}; capped at {n}; estimated credits (sync): {n * SYNC_CREDITS_PER_REQUEST}")
    if not a.execute:
        print("dry run: no network requests made")
        return
    from phase0_geoapify import Client

    client = Client()
    raw_path = os.path.join(a.out, "raw_responses.jsonl")
    done = set()
    if os.path.exists(raw_path):
        done = {json.loads(line)["opis_id"] for line in open(raw_path, encoding="utf-8")}
    attempts = 0
    with open(raw_path, "a", encoding="utf-8") as fh:
        for oid, params in plan[:n]:
            if oid in done:
                continue
            attempts += 1
            t = time.perf_counter()
            resp = client.request("GET", ENDPOINT, "geocode", SYNC_CREDITS_PER_REQUEST, params=params, note=oid)
            ms = round((time.perf_counter() - t) * 1000)
            status = resp.status_code if resp is not None else "error"
            body = None
            if resp is not None and resp.headers.get("content-type", "").startswith("application/json"):
                body = resp.json()
            fh.write(json.dumps({"opis_id": oid, "query": params, "status": status, "latency_ms": ms,
                                 "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                 "body": body}) + "\n")
            if status in (401, 403, 429, "error"):
                print(f"stopping on {status}")
                break
            time.sleep(0.3)
    print(f"HTTP attempts this run: {attempts}; ledger 24h credits: {client.used_last_24h()}")


if __name__ == "__main__":
    main()
