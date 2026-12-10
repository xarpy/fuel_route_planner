"""Read deployment secrets without placing their values in environment variables."""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


def read_secret_file(name: str) -> str | None:
    """Return the secret mounted at the configured `<NAME>_FILE` path."""
    path = os.getenv(f"{name}_FILE")
    if not path:
        return None
    try:
        value = Path(path).read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ImproperlyConfigured(f"Could not read {name}_FILE.") from exc
    if not value:
        raise ImproperlyConfigured(f"{name}_FILE is empty.")
    return value


def required_secret(name: str) -> str:
    """Fail startup if the file for a required production credential is not mounted."""
    if (value := read_secret_file(name)) is None:
        raise ImproperlyConfigured(f"{name}_FILE is required in production.")
    return value
