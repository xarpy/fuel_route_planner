"""Shared geographic validation for trip planning and catalog import."""

import gzip
import json
from functools import lru_cache
from pathlib import Path

from shapely import prepare
from shapely.geometry import Point, shape
from shapely.geometry.base import BaseGeometry

from trip_planning.schemas import Coordinates


@lru_cache(maxsize=4)
def load_boundary(path: Path) -> BaseGeometry:
    """Load and cache the prepared US boundary used for local coverage checks."""
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as stream:
        boundary = shape(json.load(stream))
    prepare(boundary)
    return boundary


def contains_point(boundary: BaseGeometry, coordinates: Coordinates) -> bool:
    return bool(boundary.covers(Point(coordinates)))


def validate_coordinates(lon: object, lat: object) -> Coordinates:
    """Accept only numeric coordinates within their geographic ranges."""
    if (
        not isinstance(lon, (int, float))
        or not isinstance(lat, (int, float))
        or isinstance(lon, bool)
        or isinstance(lat, bool)
    ):
        raise ValueError("Coordinates must be numbers.")
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("Coordinates must be within valid longitude and latitude ranges.")
    return float(lon), float(lat)
