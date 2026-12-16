from __future__ import annotations

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from stations.services.import_pipeline import import_fuel_stations_csv


class Command(BaseCommand):
    help = (
        "Import US fuel stations and raw price observations "
        "from the assessment CSV (idempotent)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True, help="Path to fuel-prices CSV")

    def handle(self, *args, **options):
        path = Path(options["file"])
        if not path.is_file():
            raise CommandError(f"File not found: {path}")
        stats = import_fuel_stations_csv(path)
        self.stdout.write(json.dumps(stats.__dict__, indent=2))