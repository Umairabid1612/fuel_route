"""Validation of trip endpoints: free-text US addresses or explicit WGS84 coordinates."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import shapely
from shapely.geometry import shape

from routing.services.errors import InvalidLocation, UnsupportedLocation

BOUNDARY_PATH = Path(__file__).resolve().parent.parent / "data" / "us_boundary.geojson"
MAX_ADDRESS_LENGTH = 200
_COORDINATE_TEXT = re.compile(r"^\s*[-+]?\d+(\.\d+)?\s*[,;\s]\s*[-+]?\d+(\.\d+)?\s*$")


@dataclass(frozen=True)
class LatLon:
    lat: float
    lon: float


@lru_cache(maxsize=1)
def _regions() -> dict[str, shapely.Geometry]:
    with BOUNDARY_PATH.open(encoding="utf-8") as fh:
        doc = json.load(fh)
    regions = {}
    for feature in doc["features"]:
        geom = shape(feature["geometry"])
        shapely.prepare(geom)
        regions[feature["properties"]["region"]] = geom
    return regions


def us_region(lat: float, lon: float) -> str | None:
    """Return ``CONUS``, ``AK``, ``HI`` or ``None`` (outside the US / territories)."""
    for name, geom in _regions().items():
        if shapely.contains_xy(geom, lon, lat):
            return name
    return None


def conus_mask(lats, lons):
    """Vectorized CONUS membership for arrays of coordinates."""
    return shapely.contains_xy(_regions()["CONUS"], lons, lats)


def _number(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InvalidLocation(f"{name} must be a JSON number.")
    out = float(value)
    if not math.isfinite(out):
        raise InvalidLocation(f"{name} must be a finite number.")
    return out


def validate_coordinates(lat_value: object, lon_value: object) -> LatLon:
    """Validate a lat/lon pair and require it to lie in the contiguous US. Never swaps silently."""
    lat = _number(lat_value, "lat")
    lon = _number(lon_value, "lon")
    in_range = -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0
    region = us_region(lat, lon) if in_range else None
    if region == "CONUS":
        return LatLon(lat, lon)
    swapped_ok = -90.0 <= lon <= 90.0 and -180.0 <= lat <= 180.0 and us_region(lon, lat) == "CONUS"
    if swapped_ok:
        raise InvalidLocation(
            "Coordinates look swapped: the point is in the US only if lat and lon are exchanged. "
            'Send {"lat": <latitude>, "lon": <longitude>}.',
            details={"lat": lat, "lon": lon},
        )
    if not in_range:
        raise InvalidLocation("lat must be within [-90, 90] and lon within [-180, 180].")
    if region in ("AK", "HI"):
        raise UnsupportedLocation(
            "Alaska and Hawaii are not supported; endpoints must be in the contiguous US.",
            details={"region": region},
        )
    raise UnsupportedLocation("The coordinates are outside the United States.")


def parse_location(value: object) -> str | LatLon:
    """Normalize a request endpoint into address text or validated coordinates."""
    if isinstance(value, str):
        text = " ".join(value.split())
        if not text:
            raise InvalidLocation("Location text must not be empty.")
        if len(text) > MAX_ADDRESS_LENGTH:
            raise InvalidLocation(f"Location text must be at most {MAX_ADDRESS_LENGTH} characters.")
        if _COORDINATE_TEXT.match(text):
            raise InvalidLocation(
                "Coordinate pairs in text are ambiguous about order; "
                'send {"lat": <latitude>, "lon": <longitude>} instead.'
            )
        return text
    if isinstance(value, Mapping):
        if "lat" not in value or "lon" not in value:
            raise InvalidLocation("Coordinate objects require both 'lat' and 'lon'.")
        return validate_coordinates(value["lat"], value["lon"])
    raise InvalidLocation("Location must be an address string or a {lat, lon} object.")
