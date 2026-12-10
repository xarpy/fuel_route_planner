from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from math import ceil
from typing import ClassVar

from trip_planning.schemas import Candidate, Label

TANK_GALLONS = 50
MILES_PER_GALLON = 10


class FuelOptimizer:
    """Optimize fuel purchases on a fixed route with ordered station candidates."""

    _TICKS_PER_GALLON: ClassVar[int] = 10
    _CAPACITY: ClassVar[int] = TANK_GALLONS * _TICKS_PER_GALLON
    _CENT: ClassVar[Decimal] = Decimal("0.01")

    def __init__(self, distance_miles: float, candidates: Sequence[Candidate]) -> None:
        self.distance_miles = distance_miles
        self.candidates = candidates

    def _distance_ticks(self, miles: float) -> int:
        return ceil(miles * self._TICKS_PER_GALLON / MILES_PER_GALLON)

    def optimize(self) -> Label | None:
        """Return the least-cost feasible plan over the supplied route candidates."""
        label = self._optimize_ticks(purchase_ceiling=self._CAPACITY)
        if label is None or self._replay(label) is not None:
            return label
        # A full tank on the rounded grid can represent slightly over 500 actual miles.
        conservative = self._optimize_ticks(purchase_ceiling=self._CAPACITY - 1)
        if conservative is not None and self._replay(conservative) is not None:
            return conservative
        return None

    def _optimize_ticks(self, purchase_ceiling: int) -> Label | None:
        """Minimize the price of fuel in 0.1-gallon steps along the fixed route.

        Each station adds an optional out-and-back edge from its projection. For
        every fuel level, retain the cheapest plan reaching the current route mile.
        A prefix minimum prices all positive purchase sizes in one tank-level scan.
        """
        destination = self._distance_ticks(self.distance_miles)
        if destination <= self._CAPACITY:
            return Label(0, 0)

        states: list[Label | None] = [None] * self._CAPACITY + [Label(0, 0)]
        previous = 0
        for candidate in self.candidates:
            position = min(self._distance_ticks(candidate.route_mile), destination)
            if position >= destination:
                break
            consumed = position - previous
            if consumed > self._CAPACITY or not any(states[consumed:]):
                return None
            arriving = states[consumed:] + [None] * consumed
            detour = self._distance_ticks(candidate.one_way_miles)
            states = arriving.copy()
            price_units = int(candidate.station.price_per_gallon * 10**8)
            best = None
            for full_level in range(1, purchase_ceiling + 1):
                before_purchase = full_level - 1
                before_detour = before_purchase + detour
                if (
                    before_detour <= self._CAPACITY
                    and (label := arriving[before_detour]) is not None
                ):
                    rank = (
                        label.cost - price_units * before_purchase,
                        label.detour_ticks,
                        len(label.purchases),
                    )
                    if best is None or rank < best[0]:
                        best = rank, before_purchase, label
                if best is None or full_level < detour:
                    continue
                _, before_purchase, label = best
                bought = full_level - before_purchase
                departure = full_level - detour
                option = Label(
                    label.cost + price_units * bought,
                    label.detour_ticks + 2 * detour,
                    (*label.purchases, (candidate, bought)),
                )
                if states[departure] is None or option.rank < states[departure].rank:
                    states[departure] = option
            previous = position

        return min(
            (label for label in states[destination - previous :] if label is not None),
            key=lambda label: label.rank,
            default=None,
        )

    def _replay(self, label: Label) -> tuple[list[tuple[Candidate, float]], float] | None:
        """Check the plan against the unrounded estimated distances and enforce the tank cap."""
        fuel = float(TANK_GALLONS)
        previous = 0.0
        purchases = []
        for candidate, bought in label.purchases:
            fuel -= (candidate.route_mile - previous + candidate.one_way_miles) / MILES_PER_GALLON
            if fuel < -1e-8:
                return None
            gallons = min(bought / self._TICKS_PER_GALLON, TANK_GALLONS - fuel)
            purchases.append((candidate, gallons))
            fuel += gallons - candidate.one_way_miles / MILES_PER_GALLON
            if fuel < -1e-8:
                return None
            previous = candidate.route_mile
        fuel -= (self.distance_miles - previous) / MILES_PER_GALLON
        if fuel < -1e-8:
            return None
        return purchases, max(fuel, 0)

    def summarize(self, label: Label) -> dict[str, object]:
        """Create the persisted cost breakdown from a feasible optimizer result."""
        stops = []
        total = Decimal()
        detour_miles = 0.0
        simulated = self._replay(label)
        if simulated is None:
            raise ValueError("Cannot summarize an infeasible fuel plan.")
        purchases, remaining = simulated
        for candidate, bought in purchases:
            station = candidate.station
            gallons = Decimal(str(round(bought, 6)))
            subtotal = (gallons * station.price_per_gallon).quantize(
                self._CENT, rounding=ROUND_HALF_UP
            )
            total += subtotal
            detour_miles += 2 * candidate.one_way_miles
            stops.append(
                {
                    "opis_id": station.opis_id,
                    "name": station.name,
                    "address": station.address,
                    "city": station.city,
                    "state": station.state,
                    "latitude": station.latitude,
                    "longitude": station.longitude,
                    "route_mile": round(candidate.route_mile, 2),
                    "estimated_round_trip_detour_miles": round(2 * candidate.one_way_miles, 2),
                    "price_per_gallon_usd": str(station.price_per_gallon.normalize()),
                    "gallons_purchased": float(gallons),
                    "subtotal_usd": str(subtotal),
                }
            )
        return {
            "distance_miles": round(self.distance_miles, 2),
            "estimated_detour_miles": round(detour_miles, 2),
            "estimated_gallons_consumed": round(
                (self.distance_miles + detour_miles) / MILES_PER_GALLON, 2
            ),
            "total_gallons_purchased": round(sum(bought for _, bought in purchases), 6),
            "estimated_arrival_fuel_gallons": round(remaining, 6),
            "total_fuel_spend_usd": str(total.quantize(self._CENT)),
            "fuel_stops": stops,
        }
