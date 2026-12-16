from __future__ import annotations

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from stations.constants import EXPECTED_ACCEPTED_STATION_COUNT, EXPECTED_PHYSICAL_LOCATION_COUNT
from stations.models import FuelStation, PhysicalLocation, StationLocationProvenance
from stations.services.import_pipeline import import_station_coordinates_csv


class Command(BaseCommand):
    help = "Import Phase 0 coordinate matches; mark accepted stations optimization-eligible."

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            required=True,
            help="Path to atp-match-full.csv (or equivalent)",
        )

    def handle(self, *args, **options):
        path = Path(options["file"])
        if not path.is_file():
            raise CommandError(f"File not found: {path}")
        stats = import_station_coordinates_csv(path)
        accepted = StationLocationProvenance.objects.filter(
            status=StationLocationProvenance.MatchStatus.ACCEPTED
        ).count()
        eligible = FuelStation.objects.filter(optimization_eligible=True).count()
        physical = PhysicalLocation.objects.count()
        payload = {
            **stats.__dict__,
            "accepted_rows": accepted,
            "optimization_eligible": eligible,
            "physical_location_count": physical,
            "expected_accepted": EXPECTED_ACCEPTED_STATION_COUNT,
            "expected_physical_locations": EXPECTED_PHYSICAL_LOCATION_COUNT,
        }
        self.stdout.write(json.dumps(payload, indent=2))