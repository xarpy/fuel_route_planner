"""Public JSON contract for the route planning API."""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from trip_planning.schemas import Location, TripRequest
from trip_planning.utils import validate_coordinates


@extend_schema_field(
    {
        "oneOf": [
            {
                "type": "object",
                "properties": {"address": {"type": "string", "minLength": 1, "maxLength": 300}},
                "required": ["address"],
                "additionalProperties": False,
            },
            {
                "type": "object",
                "properties": {
                    "latitude": {"type": "number", "minimum": -90, "maximum": 90},
                    "longitude": {"type": "number", "minimum": -180, "maximum": 180},
                },
                "required": ["latitude", "longitude"],
                "additionalProperties": False,
            },
        ],
    }
)
class LocationField(serializers.Field):
    """Validate an address or a named coordinate pair and return a domain location."""

    def to_internal_value(self, data: object) -> Location:
        if isinstance(data, dict):
            if set(data) == {"address"} and isinstance(data["address"], str):
                address = data["address"].strip()
                if 0 < len(address) <= 300:
                    return address
            if set(data) == {"latitude", "longitude"}:
                try:
                    return validate_coordinates(data["longitude"], data["latitude"])
                except ValueError as exc:
                    raise serializers.ValidationError(str(exc), code="INVALID_LOCATION") from exc
        raise serializers.ValidationError(
            "Provide address or latitude and longitude for each endpoint.", code="INVALID_LOCATION"
        )


class PlanRequestSerializer(serializers.Serializer):
    """Accept exactly a start and finish, each with an address or coordinate pair."""

    start = LocationField()
    finish = LocationField()

    def to_internal_value(self, data: object) -> TripRequest:
        if not isinstance(data, dict) or set(data) != {"start", "finish"}:
            raise serializers.ValidationError(
                {"non_field_errors": ["The request requires start and finish."]},
                code="INVALID_PAYLOAD",
            )
        return super().to_internal_value(data)


class CoordinatePairField(serializers.ListField):
    """GeoJSON position in longitude, latitude order."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(child=serializers.FloatField(), min_length=2, max_length=2, **kwargs)


class ResolvedLocationSerializer(serializers.Serializer):
    """Resolved longitude and latitude, with an optional geocoder label."""

    coordinates = CoordinatePairField()
    label = serializers.CharField(allow_null=True)


class RouteGeometrySerializer(serializers.Serializer):
    """GeoJSON LineString for the baseline driving route."""

    type = serializers.ChoiceField(choices=["LineString"])
    coordinates = serializers.ListField(child=CoordinatePairField(), min_length=2)


class FuelStopSerializer(serializers.Serializer):
    """One planned purchase, including station details and the estimated access detour."""

    opis_id = serializers.CharField()
    name = serializers.CharField()
    address = serializers.CharField()
    city = serializers.CharField()
    state = serializers.CharField()
    latitude = serializers.FloatField()
    longitude = serializers.FloatField()
    route_mile = serializers.FloatField()
    estimated_round_trip_detour_miles = serializers.FloatField()
    price_per_gallon_usd = serializers.CharField(help_text="USD per gallon as a decimal string.")
    gallons_purchased = serializers.FloatField()
    subtotal_usd = serializers.CharField(help_text="USD as a decimal string.")


class VehicleSerializer(serializers.Serializer):
    """Fuel capacity, starting amount, consumption rate, and arrival reserve."""

    tank_capacity_gallons = serializers.IntegerField()
    initial_fuel_gallons = serializers.IntegerField()
    miles_per_gallon = serializers.IntegerField()
    minimum_arrival_reserve_gallons = serializers.IntegerField()


class AssumptionsSerializer(serializers.Serializer):
    """Pricing and detour assumptions used in the plan."""

    initial_tank_cost_included = serializers.BooleanField()
    stop_detours_estimated = serializers.BooleanField()
    price_basis = serializers.CharField()


class PlanResponseSerializer(serializers.Serializer):
    """Saved route, fuel purchase estimates, and a map URL."""

    id = serializers.UUIDField()
    start = ResolvedLocationSerializer()
    finish = ResolvedLocationSerializer()
    distance_miles = serializers.FloatField()
    estimated_detour_miles = serializers.FloatField()
    estimated_gallons_consumed = serializers.FloatField()
    total_gallons_purchased = serializers.FloatField()
    estimated_arrival_fuel_gallons = serializers.FloatField()
    total_fuel_spend_usd = serializers.CharField(help_text="USD as a decimal string.")
    fuel_stops = FuelStopSerializer(many=True)
    route_geojson = RouteGeometrySerializer()
    vehicle = VehicleSerializer()
    assumptions = AssumptionsSerializer()
    map_url = serializers.URLField()


class ErrorDetailsSerializer(serializers.Serializer):
    """Stable machine-readable code and human-readable explanation."""

    code = serializers.CharField()
    message = serializers.CharField()


class ErrorResponseSerializer(serializers.Serializer):
    """Public error envelope for unsuccessful planning requests."""

    error = ErrorDetailsSerializer()


class HealthSerializer(serializers.Serializer):
    """Lightweight HTTP liveness response."""

    status = serializers.CharField()
