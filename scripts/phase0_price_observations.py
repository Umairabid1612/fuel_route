"""Phase 0 spike: preserve every raw price observation (no aggregation, prices kept as source text)."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
from collections import defaultdict
from decimal import Decimal

sys.path.insert(0, os.path.dirname(__file__))
import phase0_enrichment as m  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", default="data/input/fuel-prices-for-be-assessment.csv")
    ap.add_argument("--output", default="data/processed/price-observations.csv")
    a = ap.parse_args()
    sha = hashlib.sha256(open(a.input, "rb").read()).hexdigest()
    seen: set[tuple[str, ...]] = set()
    per_id: dict[str, list[Decimal]] = defaultdict(list)
    counts = defaultdict(int)
    with open(a.input, newline="", encoding="utf-8") as src, open(a.output, "w", newline="", encoding="utf-8") as dst:
        rd = csv.reader(src)
        header = next(rd)
        w = csv.writer(dst)
        w.writerow(["source_sha256", "source_line", "opis_id", "rack_id", "retail_price_raw", "state", "is_us",
                    "is_exact_duplicate_row"])
        for line_no, row in enumerate(rd, start=2):
            rec = dict(zip(header, row))
            state = rec["State"].strip().upper()
            is_us = state in m.US_STATES
            dup = tuple(row) in seen
            seen.add(tuple(row))
            w.writerow([sha, line_no, rec["OPIS Truckstop ID"].strip(), rec["Rack ID"].strip(),
                        rec["Retail Price"].strip(), state, int(is_us), int(dup)])
            counts["rows"] += 1
            counts["us_rows"] += is_us
            counts["exact_duplicate_rows"] += dup
            if is_us:
                per_id[rec["OPIS Truckstop ID"].strip()].append(Decimal(rec["Retail Price"].strip()))
    counts["us_ids"] = len(per_id)
    counts["us_ids_multiple_distinct_prices"] = sum(len(set(v)) > 1 for v in per_id.values())
    counts["us_ids_multiple_rows"] = sum(len(v) > 1 for v in per_id.values())
    counts["max_rows_per_us_id"] = max(len(v) for v in per_id.values())
    print(json.dumps({"source_sha256": sha, **counts}, indent=1))


if __name__ == "__main__":
    main()
