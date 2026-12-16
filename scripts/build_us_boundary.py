"""Build routing/data/us_boundary.geojson from the Census cartographic state boundaries.

Source: cb_2024_us_state_500k (US Census Bureau, public domain). Output features:
``CONUS`` (48 states + DC, supported), ``AK`` and ``HI`` (US, unsupported for routing).
Territories are excluded. Simplification tolerance is in degrees.
"""

from __future__ import annotations

import argparse
import json
import os

import shapefile
import shapely
from shapely.geometry import mapping, shape

EXCLUDED = {"PR", "VI", "GU", "AS", "MP"}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--shp", default="data/processed/census/states/cb_2024_us_state_500k.shp")
    ap.add_argument("--output", default="routing/data/us_boundary.geojson")
    ap.add_argument("--tolerance", type=float, default=0.002)
    ap.add_argument("--unsupported-tolerance", type=float, default=0.02)
    a = ap.parse_args()

    reader = shapefile.Reader(a.shp)
    fields = [f[0] for f in reader.fields[1:]]
    groups: dict[str, list] = {"CONUS": [], "AK": [], "HI": []}
    for rec, shp in zip(reader.records(), reader.shapes(), strict=True):
        code = dict(zip(fields, rec, strict=True))["STUSPS"]
        if code in EXCLUDED:
            continue
        groups[code if code in ("AK", "HI") else "CONUS"].append(shape(shp.__geo_interface__))

    features = []
    for name, geoms in groups.items():
        merged = shapely.union_all(geoms)
        tol = a.tolerance if name == "CONUS" else a.unsupported_tolerance
        simple = shapely.set_precision(merged.simplify(tol, preserve_topology=True), 1e-4)
        features.append(
            {"type": "Feature", "properties": {"region": name}, "geometry": mapping(simple)}
        )
    doc = {
        "type": "FeatureCollection",
        "properties": {
            "source": "US Census Bureau cb_2024_us_state_500k (public domain)",
            "simplify_tolerance_deg": {"CONUS": a.tolerance, "AK_HI": a.unsupported_tolerance},
            "precision_deg": 1e-4,
        },
        "features": features,
    }
    os.makedirs(os.path.dirname(a.output), exist_ok=True)
    with open(a.output, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, separators=(",", ":"))
    print(a.output, os.path.getsize(a.output), "bytes")


if __name__ == "__main__":
    main()
