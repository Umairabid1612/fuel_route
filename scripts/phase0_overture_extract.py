"""Phase 0 spike: extract Overture Places POIs in small boxes around given US localities."""

from __future__ import annotations

import argparse
import os
import sys
import time

import duckdb
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import phase0_enrichment as m  # noqa: E402

RELEASE = "2026-11-18.0"
SRC = f"s3://overturemaps-us-west-2/release/{RELEASE}/theme=places/type=place/*"
HALF_LON, HALF_LAT = 0.12, 0.10

QUERY = """
COPY (
  SELECT id, names.primary AS name, brand.names.primary AS brand, basic_category,
         taxonomy.primary AS tax_primary, array_to_string(taxonomy.hierarchy, '>') AS tax_hier,
         operating_status, confidence,
         addresses[1].freeform AS street, addresses[1].locality AS locality,
         addresses[1].region AS region, addresses[1].country AS country,
         ST_X(geometry) AS lon, ST_Y(geometry) AS lat,
         list_distinct(list_transform(sources, lambda s: s.dataset)) AS datasets,
         list_distinct(list_transform(sources, lambda s: s.license)) AS licenses
  FROM read_parquet('{src}', hive_partitioning = 1)
  WHERE bbox.xmin BETWEEN {x0} AND {x1} AND bbox.ymin BETWEEN {y0} AND {y1}
) TO '{out}' (FORMAT parquet)
"""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--matches", required=True, help="ATP match CSV; non-accepted rows are extracted")
    ap.add_argument("--census-dir", default="data/processed/census")
    ap.add_argument("--out-dir", default=f"data/processed/overture/{RELEASE}/boxes")
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--include-accepted", action="store_true", help="also extract boxes for corroboration")
    a = ap.parse_args()

    v = m.Validator(a.census_dir)
    rows = pd.read_csv(a.matches, dtype=str)
    if not a.include_accepted:
        rows = rows[rows.status != "accepted"]
    rows = rows.head(a.limit)
    os.makedirs(a.out_dir, exist_ok=True)
    con = duckdb.connect()
    con.sql("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial; SET s3_region='us-west-2';")
    done: set[tuple[str, str]] = set()
    for r in rows.itertuples():
        key = (r.state, m.norm_city(r.city))
        out = os.path.join(a.out_dir, f"{key[0]}_{key[1].replace(' ', '_')}.parquet")
        if key in done or os.path.exists(out):
            done.add(key)
            continue
        pts = v.places.get(key)
        if not pts:
            print(f"skip {key}: no Census place point", flush=True)
            continue
        lat, lon = pts[0]
        t = time.time()
        con.sql(QUERY.format(src=SRC, x0=lon - HALF_LON, x1=lon + HALF_LON, y0=lat - HALF_LAT,
                             y1=lat + HALF_LAT, out=out + ".tmp"))
        os.replace(out + ".tmp", out)
        n = con.sql(f"SELECT count(*) FROM '{out}'").fetchall()[0][0]
        print(f"{key}: {n} rows in {time.time() - t:.1f}s", flush=True)
        done.add(key)


if __name__ == "__main__":
    main()
