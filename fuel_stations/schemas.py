"""Data structures used by fuel catalog preparation and import."""

from dataclasses import dataclass
from decimal import Decimal

# OPIS ID, name, street address, city, postal state, and rack ID.
type PriceFields = tuple[str, str, str, str, str, str]
# Latitude, longitude, and the station coordinate source.
type StationCoordinates = tuple[float, float, str]
# Export record for the coordinate sidecar, with OPIS ID followed by coordinates and source.
type CoordinateMatch = tuple[str, float, float, str]


@dataclass(frozen=True)
class CsvRow:
    """A projected CSV record or a recoverable parsing error at its source line."""

    line: int
    values: tuple[str | None, ...]
    error: str | None = None


@dataclass(frozen=True)
class PriceRow:
    """A normalized price observation with its source line number."""

    line: int
    fields: PriceFields
    price: Decimal
