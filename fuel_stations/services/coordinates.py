"""Match price rows to All the Places exports without guessing from city centers."""

import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import ClassVar, cast

from fuel_stations.constants import US_STATE_CODES
from fuel_stations.exceptions import ImportFailure
from fuel_stations.schemas import CoordinateMatch
from fuel_stations.utils import csv_rows

type CoordinateIndex = dict[tuple[str, str, str, str], set[tuple[float, float]]]


class StationCoordinatePreparer:
    """Match OPIS rows to unambiguous station points and export the coordinate sidecar."""

    _BRANDS: ClassVar[dict[str, str]] = {
        "loves_us": r"^love'?s\b",
        "pilot_flying_j": r"^(pilot|flying\s*j|one\s*9|mr\.?\s*fuel)\b",
        "travelcenters_of_america_us": r"^(t\.?a\.?\b|travel\s*centers? of america|petro(?!\s+serve)\b)",
        "kwik_trip": r"^kwik\s*(trip|star)\b",
        "sheetz": r"^sheetz\b",
        "maverik": r"^maverik\b",
        "road_ranger_us": r"^road\s*ranger\b",
        "speedway_us": r"^speedway\b",
        "circle_k": r"^circle\s*k\b",
        "caseys_general_store_us": r"^casey'?s\b",
        "quiktrip_us": r"^quik\s*trip\b",
        "murphy_usa_us": r"^murphy\s*(usa|express)\b",
        "wawa": r"^wawa\b",
        "sinclair_us": r"^sinclair\b",
        "seven_eleven_ca_us": r"^7[ -]?eleven\b",
        "marathon_petroleum_us": r"^marathon\b",
        "petro_serve_usa": r"^petro\s*serve\b",
    }
    _STREET_EQUIVALENTS: ClassVar[dict[str, str]] = {
        "avenue": "ave",
        "boulevard": "blvd",
        "drive": "dr",
        "highway": "hwy",
        "lane": "ln",
        "road": "rd",
        "street": "st",
        "north": "n",
        "south": "s",
        "east": "e",
        "west": "w",
    }

    def __init__(self, exports: list[Path]) -> None:
        self.exports = exports

    def write(self, prices: Path, output: Path) -> tuple[int, int, dict[str, int]]:
        """Write the sidecar and return matched, ambiguous and per-source counts."""
        result, ambiguous = self.match(prices)
        if not result:
            raise ImportFailure("No unambiguous station coordinates were matched.")
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(("opis_id", "latitude", "longitude", "source"))
            writer.writerows(result)
        by_spider = Counter(row[3].split("/")[1] for row in result)
        return len(result), ambiguous, dict(sorted(by_spider.items()))

    def match(self, prices: Path) -> tuple[list[CoordinateMatch], int]:
        """Return unique source points; city centroids are never candidates."""
        return self._match_coordinates(prices, *self._build_indexes())

    def _build_indexes(self) -> tuple[CoordinateIndex, CoordinateIndex]:
        """Index real US locations by network, locality and store number or street."""
        by_ref = defaultdict(set)
        by_street = defaultdict(set)
        for path in self.exports:
            with path.open(encoding="utf-8") as stream:
                features = json.load(stream)["features"]
            for feature in features:
                geometry = feature.get("geometry") or {}
                if geometry.get("type") != "Point":
                    continue
                data = feature["properties"]
                spider = data.get("@spider")
                state = data.get("addr:state")
                if (
                    spider not in self._BRANDS
                    or state not in US_STATE_CODES
                    or data.get("addr:country") != "US"
                ):
                    continue
                if data.get("fuel:gasoline") == "no" or str(data.get("ref", "")).lower().endswith(
                    "_shop"
                ):
                    continue
                lon, lat = geometry["coordinates"][:2]
                point = (round(lat, 6), round(lon, 6))
                city = self._normalized(data.get("addr:city") or "")
                ref = self._store_number(str(data.get("ref") or ""))
                street = self._street_key(data.get("addr:street_address") or "")
                if city and ref:
                    by_ref[spider, state, city, ref].add(point)
                if city and street:
                    by_street[spider, state, city, street].add(point)
        return by_ref, by_street

    def _match_coordinates(
        self, prices: Path, by_ref: CoordinateIndex, by_street: CoordinateIndex
    ) -> tuple[list[CoordinateMatch], int]:
        matched: dict[str, set[tuple[float, float]]] = defaultdict(set)
        source: dict[tuple[str, tuple[float, float]], str] = {}
        columns = ("OPIS Truckstop ID", "State", "City", "Truckstop Name", "Address")
        for row in csv_rows(prices, columns):
            if row.error:
                continue
            opis_id, state, city, name, street = cast(tuple[str, str, str, str, str], row.values)
            opis_id = opis_id.strip()
            state = state.strip().upper()
            city = self._normalized(city)
            name = name.strip()
            street = self._street_key(street)
            found_ref = re.search(r"#\s*(\d+)\b", name)
            ref = self._store_number(found_ref[1]) if found_ref else ""
            for spider, pattern in self._BRANDS.items():
                if state not in US_STATE_CODES or not re.search(pattern, name, re.IGNORECASE):
                    continue
                for method, points in (
                    ("store-number", by_ref.get((spider, state, city, ref), set())),
                    ("street-address", by_street.get((spider, state, city, street), set())),
                ):
                    for point in points:
                        matched[opis_id].add(point)
                        source.setdefault((opis_id, point), f"All the Places/{spider}/{method}")
        result = []
        for opis_id, points in sorted(matched.items()):
            if len(points) == 1:
                point = next(iter(points))
                result.append((opis_id, *point, source[opis_id, point]))
        return result, len(matched) - len(result)

    @staticmethod
    def _normalized(value: str) -> str:
        return re.sub(r"[^a-z0-9]", "", value.casefold())

    def _street_key(self, value: str) -> str:
        if not re.match(r"^\s*\d+\s", value):
            return ""
        words = re.findall(r"[a-z0-9]+", value.casefold())
        return " ".join(self._STREET_EQUIVALENTS.get(word, word) for word in words)

    @staticmethod
    def _store_number(value: str) -> str:
        match = re.fullmatch(r"0*(\d+)(?:_fuel)?", value, re.IGNORECASE)
        return str(int(match[1])) if match else ""
