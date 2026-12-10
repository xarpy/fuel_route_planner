"""Orchestrate US route lookup, station selection and plan persistence."""

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from shapely.errors import ShapelyError
from shapely.geometry import LineString
from shapely.geometry.base import BaseGeometry

from fuel_stations.models import FuelStation
from trip_planning.exceptions import PlanningError
from trip_planning.geography import RouteCorridor
from trip_planning.models import TripPlan
from trip_planning.schemas import Candidate, Location, ResolvedLocation, ResolvedTrip
from trip_planning.services.optimizer import MILES_PER_GALLON, TANK_GALLONS, FuelOptimizer
from trip_planning.services.routing import RouteProvider
from trip_planning.utils import contains_point, load_boundary

logger = logging.getLogger(__name__)


class TripPlanner:
    """Plan a trip on a fixed driving route using the local station catalog."""

    def __init__(self, boundary_file: Path, api_key: str, corridor_miles: float) -> None:
        self.boundary_file = boundary_file
        self.api_key = api_key
        self.corridor_miles = corridor_miles

    def plan(self, start: Location, finish: Location) -> TripPlan:
        """Resolve valid locations, optimize fuel purchases and persist the result."""
        origin, destination, points, mileage = self._resolve_route(start, finish)
        candidates: list[Candidate] = []
        if mileage > TANK_GALLONS * MILES_PER_GALLON:
            candidates = RouteCorridor(self.corridor_miles).find_stations(
                points, mileage, FuelStation.objects.order_by("opis_id")
            )
        optimizer = FuelOptimizer(mileage, candidates)
        plan = optimizer.optimize()
        if plan is None:
            raise PlanningError(
                "NO_FEASIBLE_FUEL_PLAN",
                "No sequence of catalog stations fits the vehicle range on this route.",
                422,
            )
        result = {
            **optimizer.summarize(plan),
            "start": {"coordinates": origin[0], "label": origin[1]},
            "finish": {"coordinates": destination[0], "label": destination[1]},
            "route_geojson": {"type": "LineString", "coordinates": points},
            "vehicle": {
                "tank_capacity_gallons": TANK_GALLONS,
                "initial_fuel_gallons": TANK_GALLONS,
                "miles_per_gallon": MILES_PER_GALLON,
                "minimum_arrival_reserve_gallons": 0,
            },
            "assumptions": {
                "initial_tank_cost_included": False,
                "stop_detours_estimated": True,
                "price_basis": "lowest valid observed price per station in the supplied CSV",
            },
        }
        return TripPlan.objects.create(result=result)

    def _resolve_route(self, start: Location, finish: Location) -> ResolvedTrip:
        try:
            boundary = load_boundary(self.boundary_file)
            with httpx.Client(timeout=httpx.Timeout(12.0, connect=3.0)) as client:
                provider = RouteProvider(client, self.api_key)
                origin, destination = self._resolve_endpoints(provider, boundary, start, finish)
                if origin[0] == destination[0]:
                    return origin, destination, [origin[0], destination[0]], 0.0
                points, mileage = provider.route(origin[0], destination[0])
            if not boundary.covers(LineString(points)):
                raise PlanningError(
                    "CROSS_BORDER_ROUTE_UNSUPPORTED",
                    "Cross-border route planning is not available yet.",
                    422,
                )
            return origin, destination, points, mileage
        except (OSError, ShapelyError, json.JSONDecodeError) as exc:
            logger.exception("Could not load or apply the geographic boundary.")
            raise PlanningError(
                "GEOGRAPHY_UNAVAILABLE", "Geographic validation is unavailable.", 503
            ) from exc

    def _resolve_endpoints(
        self, provider: RouteProvider, boundary: BaseGeometry, start: Location, finish: Location
    ) -> tuple[ResolvedLocation, ResolvedLocation]:
        if (
            isinstance(start, str)
            and isinstance(finish, str)
            and start.casefold() != finish.casefold()
        ):
            with ThreadPoolExecutor(max_workers=2) as executor:
                origin = executor.submit(self._resolve_point, provider, boundary, start)
                destination = executor.submit(self._resolve_point, provider, boundary, finish)
                return origin.result(), destination.result()
        return (
            self._resolve_point(provider, boundary, start),
            self._resolve_point(provider, boundary, finish),
        )

    @staticmethod
    def _resolve_point(
        provider: RouteProvider, boundary: BaseGeometry, location: Location
    ) -> ResolvedLocation:
        point, label = provider.geocode(location) if isinstance(location, str) else (location, None)
        if not contains_point(boundary, point):
            raise PlanningError(
                "LOCATION_OUTSIDE_US", "Only locations within the United States are supported.", 422
            )
        return point, label
