import re
from collections import defaultdict

import pytest

import phase0_enrichment as m


class FakeValidator:
    def __init__(self, places):
        self.places = places

    def place_distance_km(self, state, city, lat, lon):
        pts = self.places.get((state, m.norm_city(city)))
        if not pts:
            return None
        return min(m.haversine_km(lat, lon, a, b) for a, b in pts)


def feat(spider, ref, brand, name, city, state, lat, lon):
    f = m.Feature(spider=spider, ref=ref, brand=brand, name=name, branch="", street="", city=m.norm_city(city),
                  state=state, lat=lat, lon=lon)
    if spider in m.REF_IS_STORE_NUMBER:
        f.numbers.add(m.strip_zeros(ref.split("_")[0]))
    if spider not in m.REF_IS_STORE_NUMBER:
        f.numbers.update(m.strip_zeros(n) for n in re.findall(r"\d{2,}", name))
    f.families = {x for x in (m.family_of(brand), m.family_of(name)) if x}
    f.name_compact = m.compact(name)
    return f


def index(*features):
    d = defaultdict(list)
    for f in features:
        d[f.state].append(f)
    return d


V = FakeValidator({("MO", "COLLINS"): [(37.89, -93.63)], ("TX", "NEW DEAL"): [(33.73, -101.84)],
                   ("MI", "FLINT"): [(43.02, -83.69)], ("NH", "WALPOLE"): [(43.08, -72.42)]})


@pytest.mark.parametrize("name,expected", [
    ("PILOT TRAVEL CENTERS #385", "385"), ("FLYING J #01096", "1096"), ("CENEX C STORE", None),
    ("Flyers #3227", "3227"),
])
def test_csv_store_number(name, expected):
    assert m.csv_store_number(name) == expected


@pytest.mark.parametrize("text,family", [
    ("PILOT TRAVEL CENTERS #385", "PILOT"), ("FLYING J TRAVEL PLAZA", "FLYINGJ"), ("SHELL/ONE9 #1304", "ONE9"),
    ("KWIK STAR #704", "KWIKTRIP"), ("KWIK FILL #227", "KWIKFILL"), ("QUIKTRIP #7172", "QUIKTRIP"),
    ("PETRO-CARD 24", None), ("TA SEYMOUR TRAVEL CENTER", "TA"), ("TACO VILLA", None),
    ("7-ELEVEN #41219", "7ELEVEN"), ("Love's Travel Stop", "LOVES"),
])
def test_family_of_keeps_distinct_brands(text, family):
    assert m.family_of(text) == family


def test_norm_city():
    assert m.norm_city("  St. Louis ") == "SAINT LOUIS"
    assert m.norm_city("Ft Worth") == "FORT WORTH"


def test_accepts_unique_store_number_in_locality():
    st = m.Station("1", "PILOT TRAVEL CENTERS #385", "US-54 & SR-13", "Collins", "MO")
    r = m.match_station(st, index(feat("pilot_flying_j", "385", "Pilot", "Pilot Travel Center", "Collins", "MO",
                                       37.874751, -93.621501)), V)
    assert (r.status, r.method) == ("accepted", "brand_store_number_city")


def test_same_number_different_brand_is_not_accepted():
    st = m.Station("1", "PILOT #88", "", "Collins", "MO")
    r = m.match_station(st, index(feat("pilot_flying_j", "88", "ONE9", "ONE9 Travel Center", "Collins", "MO",
                                       37.875, -93.62)), V)
    assert r.status == "unmatched"


def test_store_number_outside_locality_is_ambiguous():
    st = m.Station("1", "PILOT #385", "", "Collins", "MO")
    r = m.match_station(st, index(feat("pilot_flying_j", "385", "Pilot", "Pilot", "Joplin", "MO", 37.08, -94.51)), V)
    assert r.status == "ambiguous" and r.feature is not None


def test_brand_present_but_number_missing_is_ambiguous():
    st = m.Station("1", "SPEEDWAY #8749", "I-75, EXIT 116", "Flint", "MI")
    r = m.match_station(st, index(feat("speedway_us", "44481", "Speedway", "Speedway", "Flint", "MI", 42.973, -83.719)), V)
    assert r.status == "ambiguous" and r.feature is None


def test_retailer_name_match_requires_locality():
    st = m.Station("1", "HOP-IN #430469", "I-27 & FM-1729", "New Deal", "TX")
    wrong_coords = feat("phillips_66_conoco_76", "0000902802", "Phillips 66", "HOP IN 430469", "New Deal", "TX",
                        32.153686, -94.799233)
    assert m.match_station(st, index(wrong_coords), V).status == "ambiguous"


def test_no_number_unique_brand_is_only_probable():
    st = m.Station("1", "JIFFY MART", "SR-123/SR-12", "Walpole", "NH")
    r = m.match_station(st, index(feat("jiffy_mart_us", "200459", "Jiffy Mart", "Jiffy Mart", "Walpole", "NH",
                                       43.1129, -72.4292)), V)
    assert r.status == "probable"


def test_colocated_duplicates_collapse_to_one_location():
    st = m.Station("1", "JIFFY MART", "", "Walpole", "NH")
    a = feat("jiffy_mart_us", "200459", "Jiffy Mart", "Jiffy Mart", "Walpole", "NH", 43.1129, -72.4292)
    b = feat("jiffy_mart_us", "200460", "Jiffy Mart", "Jiffy Mart", "Walpole", "NH", 43.1135, -72.4290)
    assert m.match_station(st, index(a, b), V).status == "probable"


def test_two_brand_locations_without_number_is_ambiguous():
    st = m.Station("1", "JIFFY MART", "", "Walpole", "NH")
    a = feat("jiffy_mart_us", "200459", "Jiffy Mart", "Jiffy Mart", "Walpole", "NH", 43.1129, -72.4292)
    b = feat("jiffy_mart_us", "200470", "Jiffy Mart", "Jiffy Mart", "Walpole", "NH", 43.05, -72.43)
    assert m.match_station(st, index(a, b), V).status == "ambiguous"


def test_unbranded_without_number_is_unmatched_not_guessed():
    st = m.Station("1", "SHELL SERVICE STATION", "SR-302", "Byhalia", "MS")
    assert m.match_station(st, index(), V).reason == "no_supported_brand_or_retailer_number"


def test_shared_feature_demotes_probable_and_flags_accepted():
    f = feat("travelcenters_of_america_us", "0269", "TA", "TA Knoxville", "Knoxville", "TN", 35.9, -84.1)
    east = (m.Station("1", "TA KNOXVILLE EAST", "", "Knoxville", "TN"), m.MatchResult("probable", "brand_city_unique", "x", 1, f))
    west = (m.Station("2", "TA KNOXVILLE WEST", "", "Knoxville", "TN"), m.MatchResult("probable", "brand_city_unique", "x", 1, f))
    g = feat("kwik_trip", "748", "Kwik Trip", "Kwik Trip", "Barron", "WI", 45.4, -91.8)
    k1 = (m.Station("3", "KWIK TRIP #748", "", "Barron", "WI"), m.MatchResult("accepted", "brand_store_number_city", "x", 1, g))
    k2 = (m.Station("4", "Kwik Trip #748", "", "Barron", "WI"), m.MatchResult("accepted", "brand_store_number_city", "x", 1, g))
    m.resolve_shared_features([east, west, k1, k2])
    assert east[1].status == west[1].status == "ambiguous" and east[1].feature is None
    assert k1[1].status == "accepted" and k1[1].reason.endswith("source_feature_shared_with_other_id")


def test_non_us_state_rejected():
    st = m.Station("1", "PILOT #1", "", "Calgary", "AB")
    assert m.match_station(st, index(), V).status == "rejected"
