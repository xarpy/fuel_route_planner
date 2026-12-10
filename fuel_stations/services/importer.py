"""Validate and atomically replace the fuel station catalog."""

import logging
from collections import Counter, defaultdict
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from math import isfinite
from pathlib import Path
from typing import ClassVar, cast

from django.db import transaction
from shapely.geometry.base import BaseGeometry

from fuel_stations.constants import CANADA_PROVINCE_CODES, US_STATE_CODES
from fuel_stations.exceptions import ImportFailure
from fuel_stations.models import FuelStation
from fuel_stations.schemas import PriceRow, StationCoordinates
from fuel_stations.utils import csv_rows
from trip_planning.utils import contains_point

logger = logging.getLogger(__name__)


type Report = Callable[[str, int, str | None, str], None]


class CatalogImporter:
    """Coordinate the filtering, auditing and atomic replacement of a fuel catalog."""

    _PRICE_COLUMNS: ClassVar[tuple[str, ...]] = (
        "OPIS Truckstop ID",
        "Truckstop Name",
        "Address",
        "City",
        "State",
        "Rack ID",
        "Retail Price",
    )
    _COORDINATE_COLUMNS: ClassVar[tuple[str, ...]] = ("opis_id", "latitude", "longitude", "source")
    _ROW_WARNINGS: ClassVar[dict[str, str]] = {
        "malformed_price_row": "malformed price row",
        "invalid_state": "unknown postal code in the price file",
        "invalid_price": "retail price must be positive, below 10000, and have at most 8 decimal places",
        "invalid_station_fields": "required station fields are blank or too long",
        "conflicting_location": "records for this OPIS ID disagree on address, city, or state",
        "invalid_coordinates": "coordinate row has an invalid ID, source, or position",
        "coordinates_outside_us": "station position is outside the US boundary",
        "conflicting_coordinates": "coordinate records for this OPIS ID disagree",
    }

    def __init__(self, boundary: BaseGeometry) -> None:
        self.boundary = boundary

    def run(self, price_path: Path, coordinate_path: Path, run_id: str) -> Counter[str]:
        """Import one snapshot and return counts by decision reason."""
        counts: Counter[str] = Counter()

        def report(reason: str, line: int, opis_id: str | None, details: str) -> None:
            counts[reason] += 1
            if message := self._ROW_WARNINGS.get(reason):
                logger.warning(
                    "Import %s: skipped line %d (OPIS %r): %s%s",
                    run_id,
                    line,
                    opis_id,
                    message,
                    f" ({details})" if details else "",
                )

        prices = self._clean_prices(price_path, report)
        locations = self._read_coordinates(coordinate_path, report)
        stations = []
        for opis_id, row in prices.items():
            if (point := locations.get(opis_id)) is None:
                report("missing_coordinates", row.line, opis_id, "")
                continue
            _, name, address, city, state, rack_id = row.fields
            latitude, longitude, source = point
            stations.append(
                FuelStation(
                    opis_id=opis_id,
                    name=name,
                    address=address,
                    city=city,
                    state=state,
                    rack_id=rack_id,
                    price_per_gallon=row.price,
                    latitude=latitude,
                    longitude=longitude,
                    coordinate_source=source,
                )
            )
        if not stations:
            raise ImportFailure(
                "No eligible US stations with coordinates; the previous catalog was preserved."
            )
        self._replace_catalog(stations)
        summary = ", ".join(f"{reason}={count}" for reason, count in sorted(counts.items()))
        counts["imported"] = len(stations)
        logger.info(
            "Import %s: %d stations imported. Exclusions: %s.",
            run_id,
            len(stations),
            summary or "none",
        )
        return counts

    def _clean_prices(self, path: Path, report: Report) -> dict[str, PriceRow]:
        """Validate US price rows and retain the lowest observation per confirmed station."""
        seen = set()
        grouped: defaultdict[str, list[PriceRow]] = defaultdict(list)
        for row in csv_rows(path, self._PRICE_COLUMNS):
            line, values = row.line, row.values
            if row.error:
                report("malformed_price_row", line, values[0], row.error)
                continue
            opis_id, name, address, city, state, rack_id, price_text = (
                value.strip() for value in cast(tuple[str, ...], values)
            )
            state = state.upper()
            if state not in US_STATE_CODES:
                reason = "non_us_state" if state in CANADA_PROVINCE_CODES else "invalid_state"
                report(reason, line, opis_id, f"state={values[4]!r}")
                continue
            try:
                price = Decimal(price_text)
                if (
                    not price.is_finite()
                    or not 0 < price < 10000
                    or price != price.quantize(Decimal("0.00000001"))
                ):
                    raise InvalidOperation
            except InvalidOperation:
                report("invalid_price", line, opis_id, f"price={price_text!r}")
                continue
            fields = (opis_id, name, address, city, state, rack_id)
            if any(
                not value or len(value) > limit
                for value, limit in zip(fields, (32, 255, 255, 128, 2, 32), strict=True)
            ):
                report("invalid_station_fields", line, opis_id, "")
                continue
            key = (*fields, price)
            if key in seen:
                report("exact_duplicate", line, opis_id, "")
                continue
            seen.add(key)
            grouped[opis_id].append(PriceRow(line, fields, price))

        return self._select_lowest_prices(grouped, report)

    @staticmethod
    def _select_lowest_prices(
        grouped: dict[str, list[PriceRow]], report: Report
    ) -> dict[str, PriceRow]:
        """Select the cheapest observation for each station with consistent address data."""
        result = {}
        for opis_id, choices in grouped.items():
            locations = {
                tuple(" ".join(value.casefold().split()) for value in row.fields[2:5])
                for row in choices
            }
            if len(locations) != 1:
                for row in choices:
                    report(
                        "conflicting_location", row.line, opis_id, f"location={row.fields[2:5]!r}"
                    )
                continue
            selected = min(choices, key=lambda row: (row.price, row.fields))
            for row in choices:
                if row is not selected:
                    report("consolidated_price", row.line, opis_id, "")
            result[opis_id] = selected
        return result

    def _read_coordinates(self, path: Path, report: Report) -> dict[str, StationCoordinates]:
        """Load coordinates and exclude stations with conflicting or out-of-country points."""
        coordinates: dict[str, StationCoordinates] = {}
        conflicts: set[str] = set()
        for row in csv_rows(path, self._COORDINATE_COLUMNS):
            line, values = row.line, row.values
            if row.error:
                report("invalid_coordinates", line, values[0], row.error)
                continue
            opis_id, lat_text, lon_text, source = (
                value.strip() if value else "" for value in values
            )
            try:
                lat, lon = float(lat_text), float(lon_text)
                if not opis_id or not source or len(source) > 255:
                    raise ValueError
                if not (
                    isfinite(lat) and isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180
                ):
                    raise ValueError
            except ValueError:
                report(
                    "invalid_coordinates",
                    line,
                    opis_id,
                    f"latitude={lat_text!r}, longitude={lon_text!r}",
                )
                continue
            if not contains_point(self.boundary, (lon, lat)):
                report("coordinates_outside_us", line, opis_id, "")
                continue
            if opis_id in coordinates and coordinates[opis_id][:2] != (lat, lon):
                conflicts.add(opis_id)
                report("conflicting_coordinates", line, opis_id, "")
            coordinates[opis_id] = (lat, lon, source)
        return {key: value for key, value in coordinates.items() if key not in conflicts}

    @staticmethod
    def _replace_catalog(stations: list[FuelStation]) -> None:
        """Atomically refresh the catalog while preserving matching station IDs."""
        with transaction.atomic():
            FuelStation.objects.bulk_create(
                stations,
                batch_size=500,
                update_conflicts=True,
                unique_fields=["opis_id"],
                update_fields=[
                    "name",
                    "address",
                    "city",
                    "state",
                    "rack_id",
                    "price_per_gallon",
                    "latitude",
                    "longitude",
                    "coordinate_source",
                ],
            )
            FuelStation.objects.exclude(
                opis_id__in=[station.opis_id for station in stations]
            ).delete()
