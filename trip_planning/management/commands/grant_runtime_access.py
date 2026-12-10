"""Grant the production API role only the table access needed at runtime."""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction


class Command(BaseCommand):
    help = "Grant the provisioned spotter_api PostgreSQL role access to the catalog and plans."

    def handle(self, *args: object, **options: object) -> None:
        if connection.vendor != "postgresql":
            raise CommandError("Runtime grants are only available for PostgreSQL.")
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("GRANT SELECT ON fuel_stations_fuelstation TO spotter_api")
            cursor.execute("GRANT SELECT, INSERT ON trip_planning_tripplan TO spotter_api")
