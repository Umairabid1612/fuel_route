"""Assessment CSV and coordinate import pipeline (idempotent, transactional).

Fuel CSV import (``import_fuel_stations_csv``):
    One ``PriceObservation`` per US source line; station identity is OPIS ID.
    Whitespace-normalized city/state; exact duplicate rows dropped; non-US rows skipped.
    Per-ID median of *distinct* observed retail prices becomes the optimizer estimate
    (min/max and observation counts preserved on ``FuelStation``).

Coordinate import (``import_station_coordinates_csv``):
    Joins provenance rows; accepted matches create/update ``PhysicalLocation`` (geography
    SRID 4326); colocated OPIS IDs share one physical key via ATP ``source_ref`` only.

Each file is keyed by SHA-256 in ``DataImportBatch``; a repeat import is a no-op for rows.
Publication happens inside ``transaction.atomic()`` so a failed batch does not leave
half-applied station state.
"""

from __future__ import annotations

import csv
import hashlib
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from django.contrib.gis.geos import Point
from django.db import transaction
from django.utils import timezone

from stations.constants import US_STATES
from stations.models import (
    DataImportBatch,
    FuelStation,
    PhysicalLocation,
    PriceObservation,
    RejectedStationAudit,
    StationLocationProvenance,
)
from stations.services.physical_locations import (
    StationGeo,
    assign_physical_location_keys,
    colocated_selection_order,
)
from stations.services.pricing import summarize_prices


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass
class ImportStats:
    stations_created: int = 0
    observations_created: int = 0
    provenance_rows: int = 0
    accepted_with_coords: int = 0
    rejected_audit_rows: int = 0
    physical_locations: int = 0


def _first_row_per_opis(path: Path) -> dict[str, dict[str, str]]:
    seen: dict[str, dict[str, str]] = {}
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            oid = row["OPIS Truckstop ID"].strip()
            state = row["State"].strip().upper()
            if state not in US_STATES:
                continue
            if oid not in seen:
                seen[oid] = {
                    "name": row["Truckstop Name"].strip(),
                    "address": row["Address"].strip(),
                    "city": row["City"].strip(),
                    "state": state,
                }
    return seen


@transaction.atomic
def import_fuel_stations_csv(path: Path) -> ImportStats:
    sha = file_sha256(path)
    if DataImportBatch.objects.filter(kind="fuel_csv", source_sha256=sha).exists():
        return ImportStats()

    stations_meta = _first_row_per_opis(path)
    existing = set(
        FuelStation.objects.filter(opis_id__in=stations_meta).values_list("opis_id", flat=True)
    )
    to_create = [
        FuelStation(
            opis_id=oid,
            name=meta["name"],
            address=meta["address"],
            city=meta["city"].strip(),
            state=meta["state"],
        )
        for oid, meta in stations_meta.items()
        if oid not in existing
    ]
    FuelStation.objects.bulk_create(to_create, batch_size=500)

    seen_rows: set[tuple[str, ...]] = set()
    observations: list[PriceObservation] = []
    obs_existing = set(
        PriceObservation.objects.filter(source_sha256=sha).values_list("source_line", flat=True)
    )
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for line_no, row in enumerate(reader, start=2):
            if line_no in obs_existing:
                continue
            state = row["State"].strip().upper()
            is_us = state in US_STATES
            if not is_us:
                continue
            tup = tuple(row[c] for c in reader.fieldnames or [])
            is_dup = tup in seen_rows
            seen_rows.add(tup)
            oid = row["OPIS Truckstop ID"].strip()
            observations.append(
                PriceObservation(
                    source_sha256=sha,
                    source_line=line_no,
                    station_id=oid,
                    rack_id=row["Rack ID"].strip(),
                    retail_price=Decimal(row["Retail Price"].strip()),
                    is_exact_duplicate_row=is_dup,
                )
            )

    PriceObservation.objects.bulk_create(observations, batch_size=1000, ignore_conflicts=True)
    DataImportBatch.objects.create(
        kind="fuel_csv",
        source_path=str(path),
        source_sha256=sha,
        row_count=len(observations),
        notes=f"stations={len(stations_meta)}",
    )
    _refresh_price_summaries()
    return ImportStats(
        stations_created=len(to_create),
        observations_created=len(observations),
    )


def _refresh_price_summaries() -> None:
    by_station: dict[str, list[Decimal]] = defaultdict(list)
    for oid, price in PriceObservation.objects.values_list("station_id", "retail_price"):
        by_station[oid].append(price)

    updates: list[FuelStation] = []
    for st in FuelStation.objects.all().iterator():
        prices = by_station.get(st.opis_id, [])
        if not prices:
            continue
        summary = summarize_prices(prices)
        st.median_price = summary["median_price"]
        st.min_price = summary["min_price"]
        st.max_price = summary["max_price"]
        st.price_observation_count = summary["observation_count"]
        st.distinct_price_count = summary["distinct_price_count"]
        st.price_ambiguous = summary["price_ambiguous"]
        updates.append(st)
    FuelStation.objects.bulk_update(
        updates,
        [
            "median_price",
            "min_price",
            "max_price",
            "price_observation_count",
            "distinct_price_count",
            "price_ambiguous",
        ],
        batch_size=500,
    )


@transaction.atomic
def import_station_coordinates_csv(path: Path) -> ImportStats:
    sha = file_sha256(path)
    if DataImportBatch.objects.filter(kind="location_csv", source_sha256=sha).exists():
        rebuilt = _rebuild_physical_locations()
        return ImportStats(physical_locations=rebuilt)

    stats = ImportStats()
    provenance_rows: list[StationLocationProvenance] = []
    rejected: list[RejectedStationAudit] = []

    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            oid = row["opis_id"].strip()
            if not FuelStation.objects.filter(pk=oid).exists():
                continue
            status = row["status"].strip().lower()
            stats.provenance_rows += 1
            matched_at = None
            if row.get("matched_at"):
                try:
                    matched_at = datetime.fromisoformat(row["matched_at"].replace("Z", "+00:00"))
                    if timezone.is_naive(matched_at):
                        matched_at = timezone.make_aware(matched_at)
                except ValueError:
                    matched_at = None

            prov = StationLocationProvenance(
                station_id=oid,
                status=status,
                method=row.get("method") or "",
                reason=row.get("reason") or "",
                candidate_count=int(row["candidates"] or 0),
                source=row.get("source") or "",
                source_ref=row.get("source_ref") or "",
                source_name=row.get("source_name") or "",
                source_address=row.get("source_address") or "",
                source_city=row.get("source_city") or "",
                latitude=Decimal(row["lat"]) if row.get("lat") else None,
                longitude=Decimal(row["lon"]) if row.get("lon") else None,
                place_distance_km=(
                    Decimal(row["place_distance_km"]) if row.get("place_distance_km") else None
                ),
                matcher_version=row.get("matcher_version") or "",
                matched_at=matched_at,
            )
            provenance_rows.append(prov)

            if status != StationLocationProvenance.MatchStatus.ACCEPTED:
                rejected.append(
                    RejectedStationAudit(
                        station_id=oid,
                        status=status,
                        reason=row.get("reason") or "",
                        matcher_version=row.get("matcher_version") or "",
                    )
                )

    StationLocationProvenance.objects.all().delete()
    RejectedStationAudit.objects.all().delete()
    StationLocationProvenance.objects.bulk_create(provenance_rows, batch_size=500)
    RejectedStationAudit.objects.bulk_create(rejected, batch_size=500)

    accepted_qs = StationLocationProvenance.objects.filter(
        status=StationLocationProvenance.MatchStatus.ACCEPTED,
        latitude__isnull=False,
        longitude__isnull=False,
    )
    stats.accepted_with_coords = accepted_qs.count()
    stats.rejected_audit_rows = len(rejected)

    FuelStation.objects.update(
        optimization_eligible=False,
        physical_location=None,
        colocated_rank=None,
    )
    shared = "source_feature_shared_with_other_id"
    for prov in accepted_qs.select_related("station"):
        st = prov.station
        st.optimization_eligible = True
        st.shares_source_feature = bool(prov.source and prov.source_ref)
        st.source_feature_shared = shared in (prov.reason or "")
        st.save(
            update_fields=[
                "optimization_eligible",
                "shares_source_feature",
                "source_feature_shared",
            ]
        )

    DataImportBatch.objects.create(
        kind="location_csv",
        source_path=str(path),
        source_sha256=sha,
        row_count=stats.provenance_rows,
        notes=f"accepted={stats.accepted_with_coords}",
    )
    stats.physical_locations = _rebuild_physical_locations()
    return stats


def _rebuild_physical_locations() -> int:
    PhysicalLocation.objects.all().delete()
    accepted = list(
        StationLocationProvenance.objects.filter(
            status=StationLocationProvenance.MatchStatus.ACCEPTED,
            latitude__isnull=False,
            longitude__isnull=False,
        ).select_related("station")
    )
    if not accepted:
        return 0

    geos: list[StationGeo] = []
    median_by_id = {
        oid: med
        for oid, med in FuelStation.objects.filter(optimization_eligible=True).values_list(
            "opis_id", "median_price"
        )
    }
    for prov in accepted:
        geos.append(
            StationGeo(
                opis_id=prov.station_id,
                name=prov.station.name,
                lat=float(prov.latitude),
                lon=float(prov.longitude),
                source=prov.source,
                source_ref=prov.source_ref,
                shares_source_feature=bool(prov.source and prov.source_ref),
            )
        )

    keys = assign_physical_location_keys(geos)
    by_key: dict[str, list[StationGeo]] = defaultdict(list)
    for st in geos:
        by_key[keys[st.opis_id]].append(st)

    loc_objs: list[PhysicalLocation] = []
    station_updates: list[FuelStation] = []
    for key, members in by_key.items():
        rep = sorted(members, key=lambda m: m.opis_id)[0]
        loc_objs.append(
            PhysicalLocation(
                location_key=key,
                coordinates=Point(rep.lon, rep.lat, srid=4326),
                member_count=len(members),
                representative_opis_id=rep.opis_id,
            )
        )

    PhysicalLocation.objects.bulk_create(loc_objs, batch_size=200)
    loc_by_key = {loc.location_key: loc for loc in PhysicalLocation.objects.all()}

    for key, members in by_key.items():
        ordering = colocated_selection_order([m.opis_id for m in members], median_by_id)
        loc = loc_by_key[key]
        for rank, oid in enumerate(ordering, start=1):
            station_updates.append(
                FuelStation(
                    opis_id=oid,
                    physical_location=loc,
                    colocated_rank=rank,
                )
            )

    for su in station_updates:
        FuelStation.objects.filter(pk=su.opis_id).update(
            physical_location_id=loc_by_key[keys[su.opis_id]].pk,
            colocated_rank=su.colocated_rank,
        )

    return len(loc_objs)