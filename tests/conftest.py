"""Fixtures shared by the API and readiness tests."""

from collections.abc import Callable
from decimal import Decimal

import pytest
from django.core.cache import cache

from fuel_stations.models import FuelStation


@pytest.fixture
def isolated_cache(settings):
    """Use an empty in-memory cache even when the developer configured Redis."""
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "spotter-tests",
        }
    }
    cache.clear()


@pytest.fixture
def station_factory() -> Callable[..., FuelStation]:
    """Supply default catalog metadata while keeping prices and locations explicit."""

    def create(
        opis_id: str, *, latitude: float, longitude: float, price: str, state: str
    ) -> FuelStation:
        return FuelStation.objects.create(
            opis_id=opis_id,
            name=f"Fuel {opis_id}",
            address="Address",
            city="City",
            state=state,
            rack_id="1",
            price_per_gallon=Decimal(price),
            latitude=latitude,
            longitude=longitude,
            coordinate_source="test",
        )

    return create
