from __future__ import annotations

import json

from django.core.management.base import BaseCommand
from django.db.models import Count

from stations.constants import EXPECTED_SOURCE_SHA256
from stations.models import FuelStation, PriceObservation, StationLocationProvenance


class Command(BaseCommand):
    help = "Summarize imported station counts, price ambiguity and coordinate coverage."

    def handle(self, *args, **options):
        obs = PriceObservation.objects.aggregate(
            rows=Count("id"),
            distinct_stations=Count("station", distinct=True),
        )
        by_status = {
            row["status"]: row["n"]
            for row in StationLocationProvenance.objects.values("status")
            .annotate(n=Count("id"))
            .order_by("status")
        }
        eligible = FuelStation.objects.filter(optimization_eligible=True).count()
        ambiguous_prices = FuelStation.objects.filter(price_ambiguous=True).count()
        report = {
            "source_sha256_expected": EXPECTED_SOURCE_SHA256,
            "price_observations": obs["rows"],
            "stations_with_prices": obs["distinct_stations"],
            "location_status_counts": by_status,
            "optimization_eligible": eligible,
            "stations_price_ambiguous": ambiguous_prices,
        }
        self.stdout.write(json.dumps(report, indent=2))