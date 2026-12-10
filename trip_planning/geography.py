"""Project stations onto a calculated route and estimate detour distances."""

from collections.abc import Iterable, Sequence
from itertools import accumulate
from math import asin, cos, radians, sin, sqrt
from typing import ClassVar

from shapely import STRtree
from shapely.geometry import LineString, Point

from trip_planning.schemas import Candidate, Coordinates, Station

METERS_PER_MILE = 1609.344


class RouteCorridor:
    """Find catalog stations near a base route using local geometry."""

    _EARTH_RADIUS_MILES: ClassVar[float] = 3958.76
    _MILES_PER_LATITUDE_DEGREE: ClassVar[float] = 69.09

    def __init__(self, corridor_miles: float) -> None:
        self.corridor_miles = corridor_miles

    def find_stations(
        self,
        coordinates: Sequence[Coordinates],
        distance_miles: float,
        stations: Iterable[Station],
    ) -> list[Candidate]:
        """Approximate station access by the closest point on the route geometry."""
        lat_scale = self._MILES_PER_LATITUDE_DEGREE
        lon_scale = lat_scale * cos(radians(sum(p[1] for p in coordinates) / len(coordinates)))
        projected = [(lon * lon_scale, lat * lat_scale) for lon, lat in coordinates]
        line = LineString(projected)
        if not line.length:
            return []
        segments = [LineString((a, b)) for a, b in zip(projected, projected[1:], strict=False)]
        index_tree = STRtree(segments)
        road_offsets = list(
            accumulate(
                (
                    self._great_circle_miles(a, b)
                    for a, b in zip(coordinates, coordinates[1:], strict=False)
                ),
                initial=0.0,
            )
        )
        min_x, min_y, max_x, max_y = line.bounds
        result = []
        for station in stations:
            x, y = station.longitude * lon_scale, station.latitude * lat_scale
            search_radius = self.corridor_miles * max(
                1, lon_scale / (lat_scale * cos(radians(station.latitude)))
            )
            if not (min_x - search_radius <= x <= max_x + search_radius):
                continue
            if not (min_y - search_radius <= y <= max_y + search_radius):
                continue
            point = Point(x, y)
            nearest = index_tree.query_nearest(point, max_distance=search_radius)
            if not nearest.size:
                continue
            index = int(min(nearest))
            segment = segments[index]
            offset = segment.project(point)
            fraction = offset / segment.length if segment.length else 0
            route_mile = road_offsets[index] + fraction * (
                road_offsets[index + 1] - road_offsets[index]
            )
            route_mile *= distance_miles / road_offsets[-1]
            snapped = segment.interpolate(offset)
            detour = self._great_circle_miles(
                (station.longitude, station.latitude),
                (snapped.x / lon_scale, snapped.y / lat_scale),
            )
            if detour <= self.corridor_miles:
                result.append(Candidate(station, min(route_mile, distance_miles), detour))
        return sorted(result, key=lambda c: (c.route_mile, c.station.opis_id))

    def _great_circle_miles(self, a: Coordinates, b: Coordinates) -> float:
        lon1, lat1, lon2, lat2 = map(radians, (*a, *b))
        value = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
        return 2 * self._EARTH_RADIUS_MILES * asin(sqrt(min(1, value)))
