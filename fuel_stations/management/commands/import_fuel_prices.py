import csv
import logging
from argparse import ArgumentParser
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import cast
from uuid import uuid4

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError
from shapely.errors import ShapelyError

from fuel_stations.services.importer import CatalogImporter, logger
from trip_planning.utils import load_boundary


class Command(BaseCommand):
    help = "Replace the fuel catalog with eligible US stations from a price CSV and coordinate CSV."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("prices", type=Path)
        parser.add_argument(
            "--coordinates", type=Path, default=settings.DATA_DIR / "station-coordinates.csv"
        )

    def handle(self, *args: object, **options: object) -> None:
        """Run the import with console logging and optional file logging."""
        run_id = uuid4().hex
        handler = self._attach_file_log(run_id)
        try:
            importer = CatalogImporter(load_boundary(settings.US_BOUNDARY_FILE))
            importer.run(cast(Path, options["prices"]), cast(Path, options["coordinates"]), run_id)
        except (OSError, csv.Error, DatabaseError, ValueError, ShapelyError) as exc:
            logger.error("Import %s failed: %s", run_id, exc)
            raise CommandError(f"Fuel import failed (run {run_id}).") from exc
        finally:
            if handler is not None:
                logger.removeHandler(handler)
                handler.close()

    @staticmethod
    def _attach_file_log(run_id: str) -> RotatingFileHandler | None:
        try:
            settings.IMPORT_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(
                settings.IMPORT_LOG_FILE, maxBytes=5_000_000, backupCount=3, encoding="utf-8"
            )
        except OSError as exc:
            logger.warning(
                "Import %s: file logging is unavailable; %s. Using console logging.", run_id, exc
            )
            return None
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
        return handler
