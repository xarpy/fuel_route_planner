"""Persistence for already calculated trip plans."""

import uuid

from django.db import models


class TripPlan(models.Model):
    """Saved planning snapshot used to reopen a map without rerouting."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    result = models.JSONField()
