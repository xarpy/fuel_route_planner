"""Root URL configuration, shared API documentation, and app routes."""

from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from trip_planning import urls as trip_planning_urls

urlpatterns = [
    path("api/<str:version>/schema/", SpectacularAPIView.as_view(), name="openapi-schema"),
    path(
        "api/<str:version>/docs/",
        SpectacularSwaggerView.as_view(url_name="openapi-schema"),
        name="swagger-ui",
    ),
    path("api/<str:version>/", include(trip_planning_urls)),
    path("", include(trip_planning_urls.page_urlpatterns)),
]
