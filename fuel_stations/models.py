"""Database models for the imported fuel catalog."""

from django.db import models


class FuelStation(models.Model):
    """One US station per OPIS ID, with an observed USD-per-gallon price and sourced point."""

    opis_id = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=128)
    state = models.CharField(max_length=2)
    rack_id = models.CharField(max_length=32)
    price_per_gallon = models.DecimalField(max_digits=12, decimal_places=8)
    latitude = models.FloatField()
    longitude = models.FloatField()
    coordinate_source = models.CharField(max_length=255)
