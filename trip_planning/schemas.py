"""Domain data structures for locations, routes and fuel plans."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol, TypedDict

# Keep the same longitude, latitude order as GeoJSON and HeiGIT.
type Coordinates = tuple[float, float]
type Location = str | Coordinates
type ResolvedLocation = tuple[Coordinates, str | None]
type Route = tuple[list[Coordinates], float]
# Resolved origin, resolved destination, base route geometry, and driving miles.
type ResolvedTrip = tuple[ResolvedLocation, ResolvedLocation, list[Coordinates], float]


class TripRequest(TypedDict):
    """Validated and normalized inputs for the planning service."""

    start: Location
    finish: Location


class Station(Protocol):
    """Station fields required by route projection and fuel optimization."""

    opis_id: str
    name: str
    address: str
    city: str
    state: str
    latitude: float
    longitude: float
    price_per_gallon: Decimal


@dataclass(frozen=True)
class Candidate:
    """A station projected onto the base route with an estimated one-way detour."""

    station: Station
    route_mile: float
    one_way_miles: float


@dataclass(frozen=True)
class Label:
    """Best known fuel-purchase sequence for a state in the optimizer."""

    cost: int
    detour_ticks: int
    purchases: tuple[tuple[Candidate, int], ...] = ()

    @property
    def rank(self) -> tuple[int, int, int]:
        """Sort by purchase cost, then detour distance, then number of stops."""
        return self.cost, self.detour_ticks, len(self.purchases)
