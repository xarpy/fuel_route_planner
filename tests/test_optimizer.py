from decimal import Decimal
from types import SimpleNamespace

from trip_planning.schemas import Candidate
from trip_planning.services.optimizer import FuelOptimizer


def station(opis_id: str, mile: float, price: str, detour: float = 0) -> Candidate:
    return Candidate(
        SimpleNamespace(
            opis_id=opis_id,
            name=opis_id,
            address="Road",
            city="City",
            state="TX",
            latitude=31.0,
            longitude=-99.0,
            price_per_gallon=Decimal(price),
        ),
        mile,
        detour,
    )


def test_range_boundary_and_infeasible_gap() -> None:
    assert FuelOptimizer(500, []).optimize().purchases == ()
    assert FuelOptimizer(501, []).optimize() is None
    assert FuelOptimizer(810, [station("cheap", 505, "1")]).optimize() is None


def test_rounding_cannot_make_a_leg_longer_than_the_tank_range_feasible() -> None:
    assert FuelOptimizer(1000, [station("only", 499.1, "3")]).optimize() is None


def test_optimizes_partial_purchases_across_multiple_stops() -> None:
    stops = [station("a", 400, "3"), station("b", 750, "2"), station("c", 900, "4")]
    optimizer = FuelOptimizer(1200, stops)
    report = optimizer.summarize(optimizer.optimize())
    assert [(row["opis_id"], row["gallons_purchased"]) for row in report["fuel_stops"]] == [
        ("a", 25),
        ("b", 45),
    ]
    assert report["total_fuel_spend_usd"] == "165.00"


def test_detour_counts_before_the_vehicle_reaches_the_pump() -> None:
    cheap = station("cheap", 498, "2", detour=3)
    feasible = station("feasible", 490, "4", detour=1)
    assert FuelOptimizer(600, [cheap]).optimize() is None
    optimizer = FuelOptimizer(600, [feasible, cheap])
    report = optimizer.summarize(optimizer.optimize())
    assert report["fuel_stops"][0]["opis_id"] == "feasible"
    assert report["total_gallons_purchased"] == 10.8
    assert report["total_fuel_spend_usd"] == "22.20"
