"""Trip planning resource routes and unversioned app pages."""

from django.urls import path
from rest_framework.routers import DefaultRouter

from trip_planning.views import HealthView, ReadinessView, TripMapView, TripPlanViewSet

app_name = "trip_planning_api"

router = DefaultRouter(trailing_slash=False)
router.include_format_suffixes = False
router.register("route-plans", TripPlanViewSet, basename="route-plan")

urlpatterns = router.urls

page_urlpatterns = [
    path("healthz", HealthView.as_view(), name="health"),
    path("readyz", ReadinessView.as_view(), name="readiness"),
    path("maps/<uuid:plan_id>", TripMapView.as_view(), name="trip-map"),
]
