import logging

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from fuel_stations.models import FuelStation
from fuel_stations.services import importer

pytestmark = pytest.mark.django_db

HEADER = "OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price\n"


@pytest.fixture
def import_files(tmp_path, settings):
    prices = tmp_path / "prices.csv"
    coordinates = tmp_path / "coordinates.csv"
    log_file = tmp_path / "import.log"
    settings.IMPORT_LOG_FILE = log_file
    return prices, coordinates, log_file


def test_deduplicates_filters_and_keeps_lowest_price_on_reimport(import_files):
    prices, coordinates, log_file = import_files
    prices.write_text(
        HEADER
        + 4 * "4885,LOVES,Exit 45,Greenville, il ,540,3.689\n"
        + 2 * "4885,LOVES,Exit 45,Greenville,IL,540,3.749\n"
        + "9,Canadian,Road,Toronto,ON,1,1.99\n"
        + "8,Unknown,Road,City,ZZ,1,1.99\n"
        + "7,One,First Road,Greenville,IL,1,1.99\n"
        + "7,Two,Second Road,Greenville,IL,1,2.99\n"
        + "6,Missing,Road,Greenville,IL,1,2.99\n"
        + "5,Outside,Road,Greenville,IL,1,2.99\n",
        encoding="utf-8",
    )
    coordinates.write_text(
        "opis_id,latitude,longitude,source\n4885,38.88,-89.41,test\n5,43.65,-79.38,test\n",
        encoding="utf-8",
    )
    for _ in range(2):
        call_command("import_fuel_prices", str(prices), coordinates=coordinates)
    prices.write_text("broken\n", encoding="utf-8")
    with pytest.raises(CommandError):
        call_command("import_fuel_prices", str(prices), coordinates=coordinates)

    station = FuelStation.objects.get()
    assert station.opis_id == "4885"
    assert str(station.price_per_gallon) == "3.68900000"
    audit = log_file.read_text(encoding="utf-8")
    for reason in (
        "exact_duplicate",
        "consolidated_price",
        "non_us_state",
        "invalid_state",
        "conflicting_location",
        "missing_coordinates",
        "coordinates_outside_us",
        "failed:",
    ):
        assert reason in audit
    assert audit.count("stations imported.") == 2
    assert "action=exclude" not in audit
    assert audit.count("exact_duplicate=4") == 2
    assert "unknown postal code in the price file" in audit


def test_recoverable_record_errors_do_not_block_later_valid_rows(import_files):
    prices, coordinates, log_file = import_files
    prices.write_text(
        HEADER
        + '2,"Broken"x,Road,Greenville,IL,1,3.35\n'
        + "3,Bad Price,Road,Greenville,IL,1,invalid\n"
        + "4,Good,Road,Greenville,IL,1,3.35\n",
        encoding="utf-8",
    )
    coordinates.write_text(
        "opis_id,latitude,longitude,source\n3,unknown,-89.41,test\n4,38.88,-89.41,test\n",
        encoding="utf-8",
    )
    call_command("import_fuel_prices", str(prices), coordinates=coordinates)

    # An unterminated record can swallow later stations; keep the current snapshot.
    prices.write_text(HEADER + '5,"Unclosed\n', encoding="utf-8")
    with pytest.raises(CommandError):
        call_command("import_fuel_prices", str(prices), coordinates=coordinates)

    assert FuelStation.objects.get().opis_id == "4"
    audit = log_file.read_text(encoding="utf-8")
    assert "skipped line 2 (OPIS None): malformed price row" in audit
    assert "skipped line 3 (OPIS '3'): retail price" in audit
    assert "skipped line 2 (OPIS '3'): coordinate row" in audit
    assert "unexpected end of data" in audit


def test_import_continues_without_the_log_file(import_files, settings, caplog, monkeypatch):
    prices, coordinates, _ = import_files
    prices.write_text(HEADER + "4,Good,Road,Greenville,IL,1,3.35\n", encoding="utf-8")
    coordinates.write_text(
        "opis_id,latitude,longitude,source\n4,38.88,-89.41,test\n", encoding="utf-8"
    )
    settings.IMPORT_LOG_FILE = prices / "cannot-create.log"
    monkeypatch.setattr(importer.logger, "propagate", True)
    with caplog.at_level(logging.WARNING, logger=importer.logger.name):
        call_command("import_fuel_prices", str(prices), coordinates=coordinates)

    assert FuelStation.objects.get().opis_id == "4"
    assert "Using console logging" in caplog.text
