from argparse import ArgumentParser
from pathlib import Path
from typing import cast

from django.core.management.base import BaseCommand, CommandError
from shapely.errors import ShapelyError

from trip_planning.services.boundary import USBoundaryBuilder


class Command(BaseCommand):
    help = "Build the offline US boundary from a Census TIGER/Line state archive."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("archive", type=Path)
        parser.add_argument("output", type=Path)

    def handle(self, *args: object, **options: object) -> None:
        archive, output = cast(Path, options["archive"]), cast(Path, options["output"])
        try:
            USBoundaryBuilder(archive).write(output)
        except (OSError, ValueError, ShapelyError) as exc:
            raise CommandError(f"Could not prepare the US boundary: {exc}") from exc
        self.stdout.write(self.style.SUCCESS(f"US boundary written to {output}"))
