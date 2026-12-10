from threading import Lock

import httpx
import pytest
from django.test import Client
from django.urls import reverse
from rest_framework.throttling import ScopedRateThrottle

from trip_planning.geography import METERS_PER_MILE
from trip_planning.models import TripPlan
from trip_planning.services.routing import RouteProvider


@pytest.fixture
def api_client(client, settings, isolated_cache):
    settings.ORS_API_KEY = "test-key"
    return client


@pytest.fixture
def stub_directions(monkeypatch):
    def stub(points, miles):
        calls = []

        def request(_provider, method, endpoint, **kwargs):
            calls.append(endpoint)
            return directions(points, miles)

        monkeypatch.setattr(RouteProvider, "_request", request)
        return calls

    return stub


def directions(points, miles):
    return {
        "features": [
            {
                "geometry": {"type": "LineString", "coordinates": points},
                "properties": {"summary": {"distance": miles * METERS_PER_MILE}},
            }
        ]
    }


def location(lon, lat):
    return {"longitude": lon, "latitude": lat}


def post_plan(client, start, finish):
    return client.post(
        "/api/v1/route-plans",
        {"start": start, "finish": finish},
        content_type="application/json",
    )


@pytest.mark.django_db
def test_two_addresses_use_at_most_three_calls_and_map_reuses_result(
    api_client, station_factory, monkeypatch
):
    points = [[-116, 40], [-92, 40]]
    for opis_id, longitude, price in [
        ("a", -109.5, "3.00"),
        ("b", -102.5, "2.00"),
        ("c", -96, "4.00"),
    ]:
        station_factory(opis_id, latitude=40, longitude=longitude, price=price, state="CO")
    calls = []
    lock = Lock()

    def reply(request):
        assert request.url.host == "api.heigit.org"
        with lock:
            calls.append(request.url.path)
        if request.url.path == "/pelias/v1/search":
            name = request.url.params["text"]
            return httpx.Response(
                200,
                json={
                    "features": [
                        {
                            "geometry": {"coordinates": points[0 if name == "West" else 1]},
                            "properties": {"country_a": "USA", "label": name},
                        }
                    ]
                },
            )
        return httpx.Response(200, json=directions(points, 1200))

    client_type = httpx.Client

    def mock_client(**kwargs):
        return client_type(transport=httpx.MockTransport(reply), **kwargs)

    monkeypatch.setattr(httpx, "Client", mock_client)
    response = post_plan(api_client, {"address": "West"}, {"address": "East"})
    assert response.status_code == 201, response.content
    plan = response.json()
    assert calls.count("/pelias/v1/search") == 2
    assert "/openrouteservice/v2/directions/driving-car/geojson" in calls
    assert len(calls) == 3
    assert len(plan["fuel_stops"]) >= 2
    assert api_client.get(plan["map_url"]).status_code == 200
    repeated = post_plan(api_client, {"address": "West"}, {"address": "East"})
    assert len(calls) == 3
    assert repeated.status_code == 201
    assert repeated.json()["total_fuel_spend_usd"] == plan["total_fuel_spend_usd"]


def test_foreign_coordinates_are_rejected_without_a_provider_call(api_client, monkeypatch):
    def unexpected_request(*args, **kwargs):
        pytest.fail("unexpected routing request")

    monkeypatch.setattr(RouteProvider, "_request", unexpected_request)
    response = post_plan(api_client, location(-79.38, 43.65), location(-83.05, 42.33))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "LOCATION_OUTSIDE_US"


def test_rejects_a_route_that_uses_canada_between_us_endpoints(api_client, stub_directions):
    points = [[-83.05, 42.33], [-79.38, 43.65], [-78.88, 42.89]]
    stub_directions(points, 260)
    response = post_plan(api_client, location(*points[0]), location(*points[-1]))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CROSS_BORDER_ROUTE_UNSUPPORTED"


@pytest.mark.django_db
def test_coordinates_use_one_call_and_short_routes_order_no_fuel(api_client, stub_directions):
    points = [[-97.7, 30.3], [-97.2, 30.6]]
    calls = stub_directions(points, 60)
    response = post_plan(api_client, location(*points[0]), location(*points[1]))
    assert response.status_code == 201, response.content
    assert len(calls) == 1
    assert response.json()["fuel_stops"] == []
    assert response.json()["total_fuel_spend_usd"] == "0.00"


@pytest.mark.parametrize(
    ("body", "content_type", "status", "code"),
    (
        ("{", "application/json", 400, "INVALID_JSON"),
        ("[]", "application/json", 400, "INVALID_PAYLOAD"),
        (
            '{"start":{"address":"Austin","latitude":0,"longitude":0},"finish":{"address":"Dallas"}}',
            "application/json",
            400,
            "INVALID_LOCATION",
        ),
        ("{}", "text/plain", 415, "UNSUPPORTED_CONTENT_TYPE"),
        (" " * 16_385, "application/json", 413, "REQUEST_TOO_LARGE"),
    ),
    ids=["malformed", "non-object", "mixed-location", "non-json", "oversized"],
)
def test_json_validation_preserves_error_contract(api_client, body, content_type, status, code):
    response = api_client.post("/api/v1/route-plans", body, content_type=content_type)
    assert response.status_code == status, response.content
    assert response.json()["error"]["code"] == code


def test_v1_schema_documents_input_variants_and_swagger_is_reachable(client):
    options = {"version": "v1"}
    schema_url = reverse("openapi-schema", kwargs=options)
    docs_url = reverse("swagger-ui", kwargs=options)
    assert (schema_url, docs_url) == ("/api/v1/schema/", "/api/v1/docs/")
    response = client.get(schema_url, HTTP_ACCEPT="application/vnd.oai.openapi+json")
    assert response.status_code == 200
    schema = response.json()
    assert schema["openapi"] == "3.0.3"
    assert {tag["name"] for tag in schema["tags"]} == {"Route plans", "Health"}
    operation = schema["paths"]["/api/v1/route-plans"]["post"]
    assert set(operation["responses"]) == {
        "201",
        "400",
        "413",
        "415",
        "422",
        "429",
        "502",
        "503",
        "504",
    }
    assert operation["responses"]["429"]["headers"]["Retry-After"]["schema"]["type"] == "integer"
    definition = schema["components"]["schemas"]["PlanRequest"]
    for field in ("start", "finish"):
        variants = definition["properties"][field]["oneOf"]
        assert [variant["required"] for variant in variants] == [
            ["address"],
            ["latitude", "longitude"],
        ]
    swagger = client.get(docs_url)
    assert swagger.status_code == 200
    assert schema_url.encode() in swagger.content
    assert b"displayOperationId" in swagger.content


def test_router_resolves_v1(client):
    url = reverse("trip_planning_api:route-plan-list", kwargs={"version": "v1"})
    assert url == "/api/v1/route-plans"
    assert client.get(url).status_code == 405
    api_root = client.get("/api/v1/", HTTP_ACCEPT="application/json")
    assert api_root.json()["route-plans"] == f"http://testserver{url}"
    assert client.get("/api/v1/", HTTP_ACCEPT="text/html").status_code == 406


@pytest.mark.parametrize("suffix", ["", "route-plans", "schema/", "docs/"])
def test_router_rejects_unavailable_versions(client, suffix):
    assert client.get(f"/api/v2/{suffix}").status_code == 404


@pytest.mark.django_db
def test_saved_map_remains_a_read_only_html_view(client):
    trip = TripPlan.objects.create(result={"distance_miles": 123, "total_fuel_spend_usd": "0.00"})
    url = reverse("trip-map", kwargs={"plan_id": trip.pk})
    response = client.get(url)
    assert response.status_code == 200
    assert b"123 mi" in response.content
    assert b'referrerPolicy: "strict-origin-when-cross-origin"' in response.content
    assert client.head(url).status_code == 200
    assert client.post(url).status_code == 405
    missing_map = reverse("trip-map", kwargs={"plan_id": "00000000-0000-0000-0000-000000000000"})
    assert client.get(missing_map).status_code == 404


def test_public_json_endpoint_with_csrf_middleware_enabled(settings, isolated_cache):
    settings.ORS_API_KEY = "test-key"
    client = Client(enforce_csrf_checks=True)
    response = client.post(
        "/api/v1/route-plans",
        {"start": location(-79.38, 43.65), "finish": location(-83.05, 42.33)},
        content_type="application/json",
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "LOCATION_OUTSIDE_US"


@pytest.mark.django_db
def test_rate_limit_is_per_ip_and_returns_retry_after_before_planning(
    api_client, settings, monkeypatch, stub_directions
):
    url = reverse("trip_planning_api:route-plan-list", kwargs={"version": "v1"})
    points = [[-97.7, 30.3], [-97.2, 30.6]]
    data = {"start": location(*points[0]), "finish": location(*points[-1])}
    first_ip = "192.0.2.10"
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "NUM_PROXIES": 0}
    monkeypatch.setattr(ScopedRateThrottle, "THROTTLE_RATES", {"route_plans": "1/min"})
    calls = stub_directions(points, 60)

    assert api_client.options(url, REMOTE_ADDR=first_ip).status_code == 200
    response = api_client.post(url, data, content_type="application/json", REMOTE_ADDR=first_ip)
    assert response.status_code == 201
    blocked = api_client.post(
        url,
        {"start": location(-97.8, 30.2), "finish": data["finish"]},
        content_type="application/json",
        REMOTE_ADDR=first_ip,
        HTTP_X_FORWARDED_FOR="192.0.2.99",
    )
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
    assert int(blocked.headers["Retry-After"]) > 0
    assert len(calls) == 1
    assert TripPlan.objects.count() == 1
    assert api_client.get("/healthz", REMOTE_ADDR=first_ip).status_code == 200
    assert api_client.get(response.json()["map_url"], REMOTE_ADDR=first_ip).status_code == 200
    other = api_client.post(url, data, content_type="application/json", REMOTE_ADDR="192.0.2.11")
    assert other.status_code == 201
    assert TripPlan.objects.count() == 2
