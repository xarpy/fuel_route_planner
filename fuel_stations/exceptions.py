"""Errors that prevent a complete fuel catalog import."""


class ImportFailure(ValueError):
    """The source data cannot produce an eligible catalog."""
