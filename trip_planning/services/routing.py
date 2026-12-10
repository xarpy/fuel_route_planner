"""HeiGIT geocoding and direction requests for the route planner."""

from hashlib import sha256
from math import isfinite
from typing import Any, ClassVar

import httpx
from django.core.cache import cache

from trip_planning.exceptions import PlanningError
from trip_planning.geography import METERS_PER_MILE
from trip_planning.schemas import Coordinates, ResolvedLocation, Route
from trip_planning.utils import validate_coordinates


class RouteProvider:
    """Thin HeiGIT adapter with bounded requests, error translation and caching."""

    _BASE_URL: ClassVar[str] = "https://api.heigit.org"
    _GEOCODE_PATH: ClassVar[str] = "/pelias/v1/search"
    _DIRECTIONS_PATH: ClassVar[str] = "/openrouteservice/v2/directions/driving-car/geojson"
    _CACHE_SECONDS: ClassVar[int] = 3600

    def __init__(self, client: httpx.Client, api_key: str) -> None:
        self.client = client
        self.api_key = api_key

    def _request(
        self,
        method: str,
        endpoint: str,
        *,
        params: dict[str, str | int] | None = None,
        body: dict[str, object] | None = None,
    ) -> dict[str, Any]:
        if not self.api_key:
            raise PlanningError(
                "ROUTING_UNAVAILABLE", "Routing credentials are not configured.", 503
            )
        try:
            response = self.client.request(
                method,
                self._BASE_URL + endpoint,
                headers={"Authorization": self.api_key},
                params=params,
                json=body,
            )
        except httpx.TimeoutException as exc:
            raise PlanningError("ROUTING_TIMEOUT", "The routing provider timed out.", 504) from exc
        except httpx.RequestError as exc:
            raise PlanningError(
                "ROUTING_UNAVAILABLE", "The routing provider could not be reached.", 503
            ) from exc
        if response.status_code in {401, 403, 429} or response.status_code >= 500:
            raise PlanningError(
                "ROUTING_UNAVAILABLE", "The routing provider is currently unavailable.", 503
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise PlanningError(
                "INVALID_PROVIDER_RESPONSE", "The routing provider returned invalid data.", 502
            ) from exc
        if response.is_error:
            error = data.get("error", {}) if isinstance(data, dict) else {}
            if isinstance(error, dict) and error.get("code") in {2004, 2009, 2010}:
                raise PlanningError(
                    "ROUTE_UNAVAILABLE", "No supported driving route was found.", 422
                )
            raise PlanningError(
                "INVALID_PROVIDER_RESPONSE", "The routing provider rejected the request.", 502
            )
        if not isinstance(data, dict):
            raise PlanningError(
                "INVALID_PROVIDER_RESPONSE", "The routing provider returned invalid data.", 502
            )
        return data

    def geocode(self, address: str) -> ResolvedLocation:
        """Resolve one address, using the cached response when available."""
        key = "ors:geocode:v1:" + sha256(address.casefold().encode()).hexdigest()
        if (value := cache.get(key)) is not None:
            return value
        data = self._request("GET", self._GEOCODE_PATH, params={"text": address, "size": 3})
        try:
            features = data["features"]
            if not features:
                raise PlanningError("ADDRESS_NOT_FOUND", "An address could not be resolved.", 422)
            best = features[0]
            properties = best["properties"]
            country = properties.get("country_a")
            point = validate_coordinates(*best["geometry"]["coordinates"])
            label = properties.get("label", address)
        except (TypeError, KeyError, ValueError, IndexError) as exc:
            raise PlanningError(
                "INVALID_PROVIDER_RESPONSE", "The geocoder returned invalid data.", 502
            ) from exc
        if country and country not in {"US", "USA"}:
            raise PlanningError(
                "LOCATION_OUTSIDE_US", "Only locations within the United States are supported.", 422
            )
        value = (point, label)
        cache.set(key, value, self._CACHE_SECONDS)
        return value

    def route(self, start: Coordinates, finish: Coordinates) -> Route:
        """Return the route geometry and driving mileage from one routing call."""
        key = "ors:route:v1:" + sha256(repr((start, finish)).encode()).hexdigest()
        if (value := cache.get(key)) is not None:
            return value
        data = self._request(
            "POST",
            self._DIRECTIONS_PATH,
            body={
                "coordinates": [start, finish],
                "instructions": False,
            },
        )
        try:
            feature = data["features"][0]
            geometry = feature["geometry"]
            if geometry["type"] != "LineString":
                raise ValueError("Expected a LineString.")
            points = [validate_coordinates(*point[:2]) for point in geometry["coordinates"]]
            distance = float(feature["properties"]["summary"]["distance"]) / METERS_PER_MILE
            if len(points) < 2 or not isfinite(distance) or distance <= 0:
                raise ValueError("Invalid route geometry or distance.")
        except (TypeError, KeyError, ValueError, IndexError) as exc:
            raise PlanningError(
                "INVALID_PROVIDER_RESPONSE", "The router returned invalid data.", 502
            ) from exc
        value = points, distance
        cache.set(key, value, self._CACHE_SECONDS)
        return value
