"""Phase 0 spike: offline station matching against All The Places brand extracts.

Not production code. Phase 1 should port this logic into a `stations` management command.
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import math
import os
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone

import shapefile
from shapely.geometry import Point, shape
from shapely.prepared import prep

MATCHER_VERSION = "phase0-atp-0.1"
CLUSTER_RADIUS_M = 150.0
LOCAL_RADIUS_KM = 15.0
US_STATES = set(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM "
    "NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split()
)

BRAND_FAMILIES: dict[str, tuple[str, ...]] = {
    "PILOT": ("PILOT",),
    "FLYINGJ": ("FLYINGJ",),
    "ONE9": ("ONE9", "SHELLONE9", "SHELLDBAONE9"),
    "LOVES": ("LOVES",),
    "TA": ("TA", "TAEXPRESS", "TATRAVEL"),
    "PETRO": ("PETROSTOPPING", "PETRO"),
    "SPEEDWAY": ("SPEEDWAY",),
    "CIRCLEK": ("CIRCLEK",),
    "KWIKTRIP": ("KWIKTRIP", "KWIKSTAR"),
    "CASEYS": ("CASEYS",),
    "QUIKTRIP": ("QUIKTRIP",),
    "7ELEVEN": ("7ELEVEN",),
    "ALLSUPS": ("ALLSUPS",),
    "YESWAY": ("YESWAY",),
    "MAVERIK": ("MAVERIK",),
    "ROADRANGER": ("ROADRANGER",),
    "SHEETZ": ("SHEETZ",),
    "RUTTERS": ("RUTTERS",),
    "THORNTONS": ("THORNTONS",),
    "CENEX": ("CENEX",),
    "STRIPES": ("STRIPES",),
    "MURPHY": ("MURPHYUSA", "MURPHYEXPRESS"),
    "WAWA": ("WAWA",),
    "STEWARTS": ("STEWARTSSHOPS",),
    "HUCKS": ("HUCKS",),
    "KWIKFILL": ("KWIKFILL",),
    "ROYALFARMS": ("ROYALFARMS",),
    "REFUEL": ("REFUEL",),
    "ALLTOWN": ("ALLTOWN",),
    "GOOD2GO": ("GOOD2GO",),
    "AMPM": ("AMPM",),
    "BUCEES": ("BUCEES",),
    "QUICKCHEK": ("QUICKCHEK",),
    "MAPCO": ("MAPCO",),
    "JIFFYMART": ("JIFFYMART",),
    "WEIGELS": ("WEIGELS",),
}
FAMILY_EXCLUDES = {"PETRO": ("PETROCARD", "PETROSERVE", "PETROMART")}

# Which ATP field carries the operator's store number, per spider. Default: digits in name/branch.
REF_IS_STORE_NUMBER = {
    "pilot_flying_j", "loves_us", "travelcenters_of_america_us", "circle_k", "kwik_trip",
    "caseys_general_store_us", "maverik", "sheetz", "murphy_usa_us", "stewarts_shops_us",
    "thorntons_us", "seven_eleven_ca_us", "allsups_yesway_us", "jiffy_mart_us", "speedway_us",
    "hucks_us", "kwik_fill_us", "royal_farms", "mapco_us", "wawa",
}
# Fuel-brand spiders whose `brand` is the fuel supplier, not the retailer named in OPIS.
SUPPLIER_SPIDERS = {
    "exxon_mobil", "phillips_66_conoco_76", "valero", "sunoco_us", "shell", "bp", "chevron_us",
    "sinclair_us", "cenex",
}
GENERIC_WORDS = {
    "TRAVEL", "CENTER", "CENTERS", "PLAZA", "STOP", "STOPS", "FOOD", "STORE", "STORES", "MART",
    "MARKET", "FUEL", "FUELS", "GAS", "STATION", "SERVICE", "THE", "AND", "INC", "LLC", "CO",
    "CONVENIENCE", "TRUCK", "TRUCKSTOP", "SHELL", "CHEVRON", "EXXON", "MOBIL", "BP", "SUNOCO",
    "VALERO", "CITGO", "TEXACO", "MARATHON", "PHILLIPS", "CONOCO", "SINCLAIR", "COUNTRY", "GENERAL",
}


def compact(s: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def norm_city(s: str | None) -> str:
    s = re.sub(r"[^A-Z0-9 ]", " ", (s or "").upper())
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"^ST ", "SAINT ", s)
    s = re.sub(r"^MT ", "MOUNT ", s)
    s = re.sub(r"^FT ", "FORT ", s)
    return s


def strip_zeros(n: str) -> str:
    return n.lstrip("0") or "0"


def csv_store_number(name: str) -> str | None:
    m = re.search(r"#\s*0*(\d+)", name)
    return strip_zeros(m.group(1)) if m else None


def csv_brand_text(name: str) -> str:
    return re.sub(r"#\s*\S+", "", name).strip()


def family_of(text: str | None) -> str | None:
    c = compact(text)
    if not c:
        return None
    best: tuple[int, str] | None = None
    for fam, prefixes in BRAND_FAMILIES.items():
        if any(c.startswith(x) for x in FAMILY_EXCLUDES.get(fam, ())):
            continue
        for p in prefixes:
            if c.startswith(p) and (best is None or len(p) > best[0]):
                best = (len(p), fam)
    if best and best[1] == "TA" and not re.match(r"^\s*TA\b", (text or "").upper()):
        return None
    return best[1] if best else None


def retailer_key(name: str) -> str:
    words = re.sub(r"[^A-Z0-9 ]", " ", csv_brand_text(name).upper()).split()
    return "".join(w for w in words if w not in GENERIC_WORDS and not w.isdigit())


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


@dataclass
class Feature:
    spider: str
    ref: str
    brand: str
    name: str
    branch: str
    street: str
    city: str
    state: str
    lat: float | None
    lon: float | None
    numbers: set[str] = field(default_factory=set)
    families: set[str] = field(default_factory=set)
    name_compact: str = ""
    in_state: bool = False


def parse_full(full: str | None) -> tuple[str, str]:
    if not full:
        return "", ""
    parts = [p.strip() for p in full.split(",")]
    city = parts[1] if len(parts) >= 3 else ""
    state = ""
    for p in parts[2:]:
        m = re.match(r"^([A-Z]{2})\b", p.strip())
        if m:
            state = m.group(1)
            break
    return city, state


def load_atp(atp_dir: str) -> list[Feature]:
    out: list[Feature] = []
    for fn in sorted(glob.glob(os.path.join(atp_dir, "*.geojson"))):
        spider = os.path.basename(fn)[: -len(".geojson")]
        for f in json.load(open(fn, encoding="utf-8"))["features"]:
            p = f["properties"]
            if (p.get("addr:country") or "US") != "US":
                continue
            fc, fs = parse_full(p.get("addr:full"))
            g = f.get("geometry") or {}
            lon, lat = (g.get("coordinates") or (None, None))[:2] if g.get("type") == "Point" else (None, None)
            ref = str(p.get("ref") or "")
            feat = Feature(
                spider=spider, ref=ref, brand=p.get("brand") or "", name=p.get("name") or "",
                branch=p.get("branch") or "", street=p.get("addr:street_address") or p.get("addr:full") or "",
                city=norm_city(p.get("addr:city") or fc), state=(p.get("addr:state") or fs or "").upper(),
                lat=lat, lon=lon,
            )
            if spider in REF_IS_STORE_NUMBER:
                m = re.match(r"^0*(\d+)(?:[_-][A-Za-z]+)?$", ref)
                if m:
                    feat.numbers.add(strip_zeros(m.group(1)))
            if spider not in REF_IS_STORE_NUMBER or spider == "travelcenters_of_america_us":
                for n in re.findall(r"\d{2,}", f"{feat.name} {feat.branch}"):
                    feat.numbers.add(strip_zeros(n))
            for t in (feat.brand, feat.name):
                fam = family_of(t)
                if fam:
                    feat.families.add(fam)
            feat.name_compact = compact(feat.name)
            out.append(feat)
    return out


class Validator:
    def __init__(self, census_dir: str):
        sf = shapefile.Reader(os.path.join(census_dir, "states", "cb_2024_us_state_500k.shp"))
        self.states = {r.record["STUSPS"]: prep(shape(r.shape.__geo_interface__)) for r in sf.shapeRecords()}
        self.places: dict[tuple[str, str], list[tuple[float, float]]] = defaultdict(list)
        with open(os.path.join(census_dir, "2024_Gaz_place_national.txt"), encoding="utf-8") as fh:
            rd = csv.reader(fh, delimiter="\t")
            next(rd)
            for row in rd:
                st, name, lat, lon = row[0], row[3], float(row[10]), float(row[11].strip())
                base = re.sub(r"\s+(city|town|village|CDP|borough|municipality|city and borough|"
                              r"unified government|consolidated government|metro government|"
                              r"metropolitan government|urban county|corporation|plantation)"
                              r"(\s*\(.*\))?$", "", name, flags=re.I)
                base = re.sub(r"\s*\(.*\)$", "", base)
                self.places[(st, norm_city(base))].append((lat, lon))

    def in_state(self, state: str, lat: float, lon: float) -> bool:
        poly = self.states.get(state)
        return bool(poly and poly.contains(Point(lon, lat)))

    def place_distance_km(self, state: str, city: str, lat: float, lon: float) -> float | None:
        pts = self.places.get((state, norm_city(city)))
        if not pts:
            return None
        return min(haversine_km(lat, lon, a, b) for a, b in pts)


def cluster(features: list[Feature]) -> list[list[Feature]]:
    groups: list[list[Feature]] = []
    for f in features:
        for g in groups:
            if haversine_km(f.lat, f.lon, g[0].lat, g[0].lon) * 1000 <= CLUSTER_RADIUS_M:
                g.append(f)
                break
        else:
            groups.append([f])
    return groups


@dataclass
class Station:
    opis_id: str
    name: str
    address: str
    city: str
    state: str


@dataclass
class MatchResult:
    status: str
    method: str
    reason: str
    candidates: int
    feature: Feature | None = None
    place_km: float | None = None


def single_reason(clusters: list[list[Feature]]) -> str:
    if len(clusters) > 1:
        return "multiple_brand_locations_store_number_not_found"
    if any(f.numbers for f in clusters[0]):
        return "single_brand_location_store_number_conflict"
    return "single_brand_location_store_number_unavailable"


def brand_ok(st: Station, f: Feature, fam: str | None, rkey: str) -> bool:
    if fam:
        return fam in f.families
    return f.spider in SUPPLIER_SPIDERS and len(rkey) >= 4 and rkey in f.name_compact


def is_local(st: Station, f: Feature, v: Validator) -> tuple[bool, float | None]:
    d = v.place_distance_km(st.state, st.city, f.lat, f.lon)
    if f.city == norm_city(st.city):
        return (d is None or d <= LOCAL_RADIUS_KM * 2), d
    return (d is not None and d <= LOCAL_RADIUS_KM), d


def match_station(st: Station, by_state: dict[str, list[Feature]], v: Validator) -> MatchResult:
    if st.state not in US_STATES:
        return MatchResult("rejected", "none", "non_us_state", 0)
    fam = family_of(csv_brand_text(st.name))
    rkey = retailer_key(st.name)
    num = csv_store_number(st.name)
    if not fam and not (num and len(rkey) >= 4):
        return MatchResult("unmatched", "none", "no_supported_brand_or_retailer_number", 0)
    pool = [f for f in by_state.get(st.state, []) if brand_ok(st, f, fam, rkey)]
    local = [(f, d) for f in pool for ok, d in [is_local(st, f, v)] if ok]
    local_clusters = cluster([f for f, _ in local])
    dist = {id(f): d for f, d in local}

    if num:
        exact = [f for f in pool if num in f.numbers]
        exact_clusters = cluster(exact)
        if len(exact_clusters) == 1:
            f = exact_clusters[0][0]
            ok, d = is_local(st, f, v)
            if ok:
                method = "brand_store_number_city" if fam else "retailer_name_store_number_city"
                return MatchResult("accepted", method, "unique_exact_store_number_in_locality", 1, f, d)
            return MatchResult("ambiguous", "store_number", "store_number_found_outside_locality", 1, f, d)
        if len(exact_clusters) > 1:
            loc = [g for g in exact_clusters if is_local(st, g[0], v)[0]]
            if len(loc) == 1:
                f = loc[0][0]
                return MatchResult("accepted", "brand_store_number_city", "exact_store_number_unique_in_locality",
                                   len(exact_clusters), f, is_local(st, f, v)[1])
            return MatchResult("ambiguous", "store_number", "multiple_locations_share_store_number", len(exact_clusters))
        if local_clusters:
            return MatchResult("ambiguous", "brand_city", single_reason(local_clusters), len(local_clusters))
        return MatchResult("unmatched", "none", "no_brand_location_in_locality", 0)

    if not fam:
        return MatchResult("unmatched", "none", "no_store_number_for_retailer_name_match", 0)
    if len(local_clusters) == 1:
        f = local_clusters[0][0]
        return MatchResult("probable", "brand_city_unique", "single_brand_location_in_locality_no_store_number",
                           1, f, dist.get(id(f)))
    if len(local_clusters) > 1:
        return MatchResult("ambiguous", "brand_city", "multiple_brand_locations_in_locality", len(local_clusters))
    return MatchResult("unmatched", "none", "no_brand_location_in_locality", 0)


OVERTURE_CATEGORIES = ("gas_station", "truck_gas_station", "fueling_station", "truck_stop", "convenience_store")


def load_overture(overture_glob: str) -> dict[str, list[Feature]]:
    import duckdb

    cats = ", ".join(f"'{c}'" for c in OVERTURE_CATEGORIES)
    rows = duckdb.connect().sql(
        f"SELECT DISTINCT id, name, brand, street, locality, region, lat, lon FROM '{overture_glob}' "
        f"WHERE tax_primary IN ({cats}) AND coalesce(operating_status, '') <> 'permanently_closed'"
    ).fetchall()
    by_state: dict[str, list[Feature]] = defaultdict(list)
    for oid, name, brand, street, locality, region, lat, lon in rows:
        state = re.sub(r"^US-", "", (region or "").upper())
        f = Feature(spider="overture", ref=oid, brand=brand or "", name=name or "", branch="",
                    street=street or "", city=norm_city(locality), state=state, lat=lat, lon=lon)
        f.numbers = {strip_zeros(n) for n in re.findall(r"\d{2,}", f.name)}
        f.name_compact = compact(f"{f.name} {f.brand}")
        f.families = {fam for fam, prefixes in BRAND_FAMILIES.items()
                      if any(p in f.name_compact for p in prefixes if len(p) >= 4)}
        by_state[state].append(f)
    return by_state


def match_overture(st: Station, by_state: dict[str, list[Feature]], v: Validator) -> MatchResult:
    fam = family_of(csv_brand_text(st.name))
    rkey = retailer_key(st.name)
    num = csv_store_number(st.name)
    keys = [k for k in {rkey} if len(k) >= 4]
    pool = [f for f in by_state.get(st.state, [])
            if (fam and fam in f.families) or any(k in f.name_compact for k in keys)]
    local = [f for f in pool if is_local(st, f, v)[0]]
    clusters = cluster(local)
    if num:
        exact = cluster([f for f in local if num in f.numbers])
        if len(exact) == 1:
            f = exact[0][0]
            return MatchResult("accepted", "overture_name_store_number_city", "unique_exact_store_number_in_locality",
                               1, f, is_local(st, f, v)[1])
        if clusters:
            return MatchResult("ambiguous", "overture_name_city", single_reason(clusters), len(clusters))
        return MatchResult("unmatched", "none", "no_overture_name_match_in_locality", 0)
    if len(clusters) == 1:
        f = clusters[0][0]
        return MatchResult("probable", "overture_name_city_unique", "single_name_match_in_locality_no_store_number",
                           1, f, is_local(st, f, v)[1])
    if clusters:
        return MatchResult("ambiguous", "overture_name_city", "multiple_name_matches_in_locality", len(clusters))
    return MatchResult("unmatched", "none", "no_overture_name_match_in_locality", 0)


GEOAPIFY_CATEGORIES = ("service.vehicle.fuel", "commercial.convenience")


def features_from_geoapify(body: dict | None) -> dict[str, list[Feature]]:
    by_state: dict[str, list[Feature]] = defaultdict(list)
    for res in (body or {}).get("results", []):
        cats = res.get("category") or ""
        if res.get("result_type") != "amenity" or res.get("country_code") != "us":
            continue
        if not any(cats.startswith(c) for c in GEOAPIFY_CATEGORIES):
            continue
        state = (res.get("state_code") or "").upper()
        f = Feature(spider="geoapify", ref=str(res.get("place_id") or ""), brand=res.get("brand") or "",
                    name=res.get("name") or "", branch="", street=res.get("address_line2") or "",
                    city=norm_city(res.get("city")), state=state, lat=res.get("lat"), lon=res.get("lon"))
        f.numbers = {strip_zeros(n) for n in re.findall(r"\d{2,}", f.name)}
        f.name_compact = compact(f"{f.name} {f.brand}")
        f.families = {fam for fam, prefixes in BRAND_FAMILIES.items()
                      if any(p in f.name_compact for p in prefixes if len(p) >= 4)}
        by_state[state].append(f)
    return by_state


def combine(atp: MatchResult, ov: MatchResult) -> MatchResult:
    if atp.status == "accepted":
        return atp
    if atp.status == "probable":
        if ov.status == "ambiguous" or (ov.feature and haversine_km(
                atp.feature.lat, atp.feature.lon, ov.feature.lat, ov.feature.lon) * 1000 > CLUSTER_RADIUS_M):
            return MatchResult("ambiguous", "cross_source", "overture_shows_conflicting_candidates", ov.candidates + 1)
        if ov.feature:
            atp.reason += ";corroborated_by_overture"
        return atp
    if ov.status in ("accepted", "probable"):
        return ov
    if atp.status == "ambiguous" or ov.status == "ambiguous":
        return atp if atp.status == "ambiguous" else ov
    return atp


def resolve_shared_features(results: list[tuple[Station, MatchResult]]) -> None:
    claims: dict[int, list[MatchResult]] = defaultdict(list)
    for _, r in results:
        if r.feature is not None and r.status in ("accepted", "probable"):
            claims[id(r.feature)].append(r)
    for rs in claims.values():
        if len(rs) < 2:
            continue
        for r in rs:
            if r.status == "probable":
                r.status, r.reason = "ambiguous", "source_feature_claimed_by_multiple_ids"
                r.feature = None
            else:
                r.reason += ";source_feature_shared_with_other_id"


def read_stations(path: str) -> list[Station]:
    seen: dict[str, Station] = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            oid = row["OPIS Truckstop ID"].strip()
            if oid in seen:
                continue
            seen[oid] = Station(oid, row["Truckstop Name"].strip(), row["Address"].strip(),
                                row["City"].strip(), row["State"].strip().upper())
    return list(seen.values())


def run(input_path: str, atp_dir: str, census_dir: str, output: str,
        overture_glob: str | None = None, overture_release: str = "2026-11-18.0") -> dict[str, int]:
    v = Validator(census_dir)
    feats = load_atp(atp_dir)
    by_state: dict[str, list[Feature]] = defaultdict(list)
    invalid = 0
    for f in feats:
        if f.lat is None or f.state not in US_STATES:
            continue
        if not v.in_state(f.state, f.lat, f.lon):
            invalid += 1
            continue
        f.in_state = True
        by_state[f.state].append(f)
    run_id = os.path.basename(os.path.normpath(atp_dir))
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    counts: dict[str, int] = defaultdict(int)
    counts["atp_features_failing_state_polygon"] = invalid
    os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
    cols = ["opis_id", "name", "address", "city", "state", "status", "method", "reason", "candidates",
            "source", "source_ref", "source_name", "source_address", "source_city", "lat", "lon",
            "place_distance_km", "matcher_version", "matched_at"]
    with open(output, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        results = [(st, match_station(st, by_state, v)) for st in read_stations(input_path) if st.state in US_STATES]
        if overture_glob:
            ov_by_state = load_overture(overture_glob)
            results = [(st, combine(r, match_overture(st, ov_by_state, v))) for st, r in results]
        resolve_shared_features(results)
        for st, r in results:
            counts[r.status] += 1
            f = r.feature
            source = ""
            if f:
                source = (f"overture:{overture_release}" if f.spider == "overture" else f"atp:{run_id}:{f.spider}")
            w.writerow({
                "opis_id": st.opis_id, "name": st.name, "address": st.address, "city": st.city,
                "state": st.state, "status": r.status, "method": r.method, "reason": r.reason,
                "candidates": r.candidates,
                "source": source, "source_ref": f.ref if f else "",
                "source_name": f.name if f else "", "source_address": f.street if f else "",
                "source_city": f.city if f else "",
                "lat": f"{f.lat:.6f}" if f and r.status in ("accepted", "probable") else "",
                "lon": f"{f.lon:.6f}" if f and r.status in ("accepted", "probable") else "",
                "place_distance_km": f"{r.place_km:.2f}" if r.place_km is not None else "",
                "matcher_version": MATCHER_VERSION, "matched_at": now,
            })
    return dict(counts)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", required=True)
    ap.add_argument("--atp-dir", required=True)
    ap.add_argument("--census-dir", default="data/processed/census")
    ap.add_argument("--output", required=True)
    ap.add_argument("--overture-glob", help="local Overture extract parquet glob (optional second stage)")
    a = ap.parse_args()
    print(json.dumps(run(a.input, a.atp_dir, a.census_dir, a.output, a.overture_glob), indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
