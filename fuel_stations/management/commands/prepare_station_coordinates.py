import csv
from argparse import ArgumentParser
from pathlib import Path
from typing import cast

from django.core.management.base import BaseCommand, CommandError

from fuel_stations.services.coordinates import StationCoordinatePreparer


class Command(BaseCommand):
    help = "Match assessment station IDs to coordinates from All the Places GeoJSON exports."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("prices", type=Path)
        parser.add_argument("output", type=Path)
        parser.add_argument("exports", type=Path, nargs="+")

    def handle(self, *args: object, **options: object) -> None:
        try:
            preparer = StationCoordinatePreparer(cast(list[Path], options["exports"]))
            matched, ambiguous, by_spider = preparer.write(
                cast(Path, options["prices"]), cast(Path, options["output"])
            )
        except (OSError, csv.Error, KeyError, ValueError) as exc:
            raise CommandError(f"Could not prepare station coordinates: {exc}") from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Matched {matched} stations; excluded {ambiguous} ambiguous matches."
            )
        )
        self.stdout.write(str(by_spider))
