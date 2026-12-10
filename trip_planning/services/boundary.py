"""Build the offline US coverage geometry from the Census TIGER/Line state archive."""

import gzip
import json
from pathlib import Path

from shapely import union_all
from shapely.geometry import mapping, shape
from shapely.geometry.base import BaseGeometry

from fuel_stations.constants import US_STATE_CODES


class USBoundaryBuilder:
    """Build the offline US coverage boundary from a TIGER/Line archive."""

    def __init__(self, archive: Path) -> None:
        self.archive = archive

    def write(self, output: Path) -> None:
        """Write a reproducible compressed GeoJSON boundary for the 50 states and DC."""
        geometry = self._read_geometry()
        payload = json.dumps(mapping(geometry), separators=(",", ":"), allow_nan=False).encode()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(gzip.compress(payload, mtime=0))

    def _read_geometry(self) -> BaseGeometry:
        try:
            import shapefile
        except ModuleNotFoundError as exc:
            raise ValueError("Boundary preparation requires pyshp. Run uv sync --locked.") from exc

        with shapefile.Reader(str(self.archive)) as reader:
            states = [
                shape(record.shape.__geo_interface__)
                for record in reader.iterShapeRecords(fields=["STUSPS"])
                if record.record["STUSPS"] in US_STATE_CODES
            ]
        if len(states) != len(US_STATE_CODES):
            raise ValueError("The archive must contain all 50 states and DC.")
        return union_all(states).simplify(0.00005, preserve_topology=True)
