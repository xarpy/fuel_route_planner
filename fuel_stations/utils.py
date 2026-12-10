"""Shared CSV source handling for station import and coordinate matching."""

import csv
from collections.abc import Iterator, Sequence
from pathlib import Path

from fuel_stations.exceptions import ImportFailure
from fuel_stations.schemas import CsvRow


def csv_rows(path: Path, columns: Sequence[str]) -> Iterator[CsvRow]:
    """Read selected columns and surface recoverable record errors to the caller."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        header = next(reader, [])
        indexes = {name: index for index, name in enumerate(header)}
        if not set(columns).issubset(indexes):
            raise ImportFailure(f"{path.name}: missing required columns: {', '.join(columns)}")
        while True:
            previous_line = reader.line_num
            try:
                record = next(reader)
            except StopIteration:
                return
            except csv.Error as exc:
                # An unclosed quote can consume the remainder of the file as one record.
                if reader.line_num <= previous_line or str(exc) == "unexpected end of data":
                    raise ImportFailure(f"{path.name}:{reader.line_num}: {exc}") from exc
                yield CsvRow(reader.line_num, (None,) * len(columns), str(exc))
                continue
            if not record:
                continue
            cells = tuple(
                record[indexes[name]] if indexes[name] < len(record) else None for name in columns
            )
            error = None
            if len(record) != len(header):
                error = f"expected {len(header)} fields, found {len(record)}"
            yield CsvRow(reader.line_num, cells, error)
