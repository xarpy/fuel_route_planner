"""Dependency health checks are separate from the public liveness probe."""

import pytest
from django.db import DatabaseError
from redis.exceptions import RedisError

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("isolated_cache")]


def test_api_is_live_but_not_ready_until_catalog_exists(client):
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 503


@pytest.mark.parametrize(
    ("target", "error_type"),
    (
        ("trip_planning.views.cache.get", RedisError),
        ("trip_planning.views.TripPlan.objects.exists", DatabaseError),
    ),
    ids=["cache-unavailable", "database-unavailable"],
)
def test_readiness_checks_database_and_cache(
    client, station_factory, monkeypatch, target, error_type
):
    station_factory("test", latitude=30.0, longitude=-97.0, price="3.00", state="TX")
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

    def unavailable(*args, **kwargs):
        raise error_type("unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(target, unavailable)
        response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
