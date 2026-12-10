"""HTTP views for public trip planning, health checks, and the saved map."""

from typing import cast

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import RequestDataTooBig
from django.db import DatabaseError
from django.urls import reverse
from django.views.generic import DetailView
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from redis.exceptions import RedisError
from rest_framework.exceptions import ParseError, Throttled
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import BaseThrottle
from rest_framework.views import APIView
from rest_framework.viewsets import GenericViewSet

from fuel_stations.models import FuelStation
from trip_planning.exceptions import PlanningError
from trip_planning.models import TripPlan
from trip_planning.schemas import TripRequest
from trip_planning.serializers import (
    ErrorResponseSerializer,
    HealthSerializer,
    PlanRequestSerializer,
    PlanResponseSerializer,
)
from trip_planning.services.planner import TripPlanner


class HealthView(APIView):
    """Report API liveness without querying the database or routing provider."""

    authentication_classes = []
    permission_classes = [AllowAny]
    renderer_classes = [JSONRenderer]

    @extend_schema(responses=HealthSerializer, tags=["Health"])
    def get(self, request: Request) -> Response:
        return Response(HealthSerializer({"status": "ok"}).data)


class ReadinessView(HealthView):
    """Check that plans can be served from the database and shared cache."""

    @extend_schema(exclude=True)
    def get(self, request: Request) -> Response:
        try:
            if not FuelStation.objects.exists():
                return Response({"status": "unavailable"}, status=503)
            TripPlan.objects.exists()
            cache.set("health:readiness", True, timeout=10)
            if cache.get("health:readiness") is not True:
                return Response({"status": "unavailable"}, status=503)
        except (DatabaseError, RedisError, OSError):
            return Response({"status": "unavailable"}, status=503)
        return Response({"status": "ok"})


class TripPlanViewSet(GenericViewSet):
    """Accept a public JSON planning request and return a stored trip plan."""

    authentication_classes = []
    permission_classes = [AllowAny]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]
    serializer_class = PlanRequestSerializer
    throttle_scope = "route_plans"

    def get_throttles(self) -> list[BaseThrottle]:
        """Only planning requests consume the scope's budget."""
        return super().get_throttles() if self.action == "create" else []

    def handle_exception(self, exc: Exception) -> Response:
        """Preserve DRF's Retry-After header and use the public error envelope."""
        response = super().handle_exception(exc)
        if isinstance(exc, Throttled):
            response.data = {"error": {"code": "RATE_LIMIT_EXCEEDED", "message": str(exc.detail)}}
        return response

    @staticmethod
    def _error_response(code: str, message: str, status: int) -> Response:
        return Response({"error": {"code": code, "message": message}}, status=status)

    @extend_schema(
        operation_id="create_route_plan",
        summary="Plan a US trip and estimate fuel purchases",
        tags=["Route plans"],
        request=PlanRequestSerializer,
        parameters=[
            OpenApiParameter(
                name="Retry-After",
                type=OpenApiTypes.INT,
                location=OpenApiParameter.HEADER,
                response=[429],
                description="Seconds to wait before retrying a throttled request.",
            ),
        ],
        responses={
            201: PlanResponseSerializer,
            400: OpenApiResponse(ErrorResponseSerializer, "Invalid JSON or trip endpoints."),
            413: OpenApiResponse(ErrorResponseSerializer, "Request body is too large."),
            415: OpenApiResponse(ErrorResponseSerializer, "Expected application/json."),
            422: OpenApiResponse(
                ErrorResponseSerializer,
                "Unsupported route, international location, or insufficient station coverage.",
            ),
            429: OpenApiResponse(
                ErrorResponseSerializer, "The client's request rate exceeded the limit."
            ),
            502: OpenApiResponse(ErrorResponseSerializer, "Invalid routing provider response."),
            503: OpenApiResponse(
                ErrorResponseSerializer, "Routing or geographic data unavailable."
            ),
            504: OpenApiResponse(ErrorResponseSerializer, "Routing provider timed out."),
        },
        examples=[
            OpenApiExample(
                "Address and coordinates",
                value={
                    "start": {"address": "Atlanta, GA"},
                    "finish": {"latitude": 35.0844, "longitude": -106.6504},
                },
                request_only=True,
            ),
            OpenApiExample(
                "Cross-border route",
                value={
                    "error": {
                        "code": "CROSS_BORDER_ROUTE_UNSUPPORTED",
                        "message": "Cross-border route planning is not available yet.",
                    }
                },
                response_only=True,
                status_codes=["422"],
            ),
        ],
    )
    def create(self, request: Request, version: str) -> Response:
        """Validate the endpoints and return the saved routing and cost estimates."""
        if request.content_type.partition(";")[0].strip().lower() != "application/json":
            return self._error_response("UNSUPPORTED_CONTENT_TYPE", "Use application/json.", 415)
        try:
            # Reading HttpRequest.body enforces Django's body-size limit before DRF parses it.
            if not request.body:
                return self._error_response("INVALID_JSON", "Send a valid JSON object.", 400)
            serializer = self.get_serializer(data=request.data)
        except RequestDataTooBig:
            return self._error_response("REQUEST_TOO_LARGE", "The payload is too large.", 413)
        except (ParseError, RecursionError):
            return self._error_response("INVALID_JSON", "Send a valid JSON object.", 400)

        if not serializer.is_valid():
            for field in ("start", "finish"):
                if errors := serializer.errors.get(field):
                    return self._error_response("INVALID_LOCATION", str(errors[0]), 400)
            return self._error_response(
                "INVALID_PAYLOAD", "The request requires start and finish.", 400
            )

        locations = cast(TripRequest, serializer.validated_data)
        planner = TripPlanner(
            settings.US_BOUNDARY_FILE, settings.ORS_API_KEY, settings.STATION_CORRIDOR_MILES
        )
        try:
            saved = planner.plan(locations["start"], locations["finish"])
        except PlanningError as exc:
            return self._error_response(exc.code, str(exc), exc.status)
        payload = {
            **saved.result,
            "id": saved.pk,
            "map_url": request.build_absolute_uri(reverse("trip-map", args=[saved.pk])),
        }
        return Response(PlanResponseSerializer(payload).data, status=201)


class TripMapView(DetailView):
    """Render the saved trip without any routing calls."""

    model = TripPlan
    pk_url_kwarg = "plan_id"
    context_object_name = "trip"
    template_name = "trip_planning/map.html"
