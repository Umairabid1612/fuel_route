from __future__ import annotations

from decimal import Decimal

from django.contrib.gis.db import models as gis_models
from django.db import models


class DataImportBatch(models.Model):
    kind = models.CharField(max_length=64)
    source_path = models.TextField()
    source_sha256 = models.CharField(max_length=64)
    completed_at = models.DateTimeField(auto_now_add=True)
    row_count = models.PositiveIntegerField(default=0)
    notes = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["kind", "source_sha256"], name="uniq_import_kind_sha"),
        ]


class PhysicalLocation(models.Model):
    location_key = models.CharField(max_length=64, unique=True)
    coordinates = gis_models.PointField(geography=True, srid=4326, spatial_index=True)
    member_count = models.PositiveSmallIntegerField(default=1)
    representative_opis_id = models.CharField(max_length=32)

    class Meta:
        indexes = [
            models.Index(fields=["location_key"]),
        ]


class FuelStation(models.Model):
    opis_id = models.CharField(max_length=32, primary_key=True)
    name = models.CharField(max_length=255)
    address = models.TextField()
    city = models.CharField(max_length=128)
    state = models.CharField(max_length=2)

    optimization_eligible = models.BooleanField(default=False)
    physical_location = models.ForeignKey(
        PhysicalLocation,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="stations",
    )
    colocated_rank = models.PositiveSmallIntegerField(null=True, blank=True)

    median_price = models.DecimalField(max_digits=12, decimal_places=8, null=True, blank=True)
    min_price = models.DecimalField(max_digits=12, decimal_places=8, null=True, blank=True)
    max_price = models.DecimalField(max_digits=12, decimal_places=8, null=True, blank=True)
    price_observation_count = models.PositiveSmallIntegerField(default=0)
    distinct_price_count = models.PositiveSmallIntegerField(default=0)
    price_ambiguous = models.BooleanField(default=False)

    shares_source_feature = models.BooleanField(default=False)
    source_feature_shared = models.BooleanField(default=False)

    class Meta:
        indexes = [
            models.Index(fields=["state"]),
            models.Index(fields=["optimization_eligible"]),
        ]


class PriceObservation(models.Model):
    source_sha256 = models.CharField(max_length=64)
    source_line = models.PositiveIntegerField()
    station = models.ForeignKey(
        FuelStation,
        on_delete=models.CASCADE,
        related_name="price_observations",
    )
    rack_id = models.CharField(max_length=64, blank=True)
    retail_price = models.DecimalField(max_digits=12, decimal_places=8)
    is_exact_duplicate_row = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source_sha256", "source_line"],
                name="uniq_price_observation_source_line",
            ),
        ]
        indexes = [
            models.Index(fields=["source_sha256"]),
            models.Index(fields=["station"]),
        ]


class StationLocationProvenance(models.Model):
    class MatchStatus(models.TextChoices):
        ACCEPTED = "accepted", "Accepted"
        PROBABLE = "probable", "Probable"
        AMBIGUOUS = "ambiguous", "Ambiguous"
        UNMATCHED = "unmatched", "Unmatched"

    station = models.OneToOneField(
        FuelStation,
        on_delete=models.CASCADE,
        related_name="location_provenance",
    )
    status = models.CharField(max_length=16, choices=MatchStatus.choices)
    method = models.CharField(max_length=64, blank=True)
    reason = models.TextField(blank=True)
    candidate_count = models.PositiveSmallIntegerField(default=0)
    source = models.CharField(max_length=255, blank=True)
    source_ref = models.CharField(max_length=255, blank=True)
    source_name = models.CharField(max_length=255, blank=True)
    source_address = models.TextField(blank=True)
    source_city = models.CharField(max_length=128, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    place_distance_km = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    matcher_version = models.CharField(max_length=64, blank=True)
    matched_at = models.DateTimeField(null=True, blank=True)


class RejectedStationAudit(models.Model):
    """Non-accepted match rows retained for audit; not optimization-eligible."""

    station = models.OneToOneField(
        FuelStation,
        on_delete=models.CASCADE,
        related_name="rejected_audit",
    )
    status = models.CharField(max_length=16)
    reason = models.TextField(blank=True)
    matcher_version = models.CharField(max_length=64, blank=True)
    recorded_at = models.DateTimeField(auto_now_add=True)


def parse_price(raw: str) -> Decimal:
    return Decimal(raw.strip())