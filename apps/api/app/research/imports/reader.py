"""Read an uploaded CSV or XLSX table into headers and rows.

CSV files must be UTF-8 (a BOM is accepted). For XLSX the first worksheet is
read in streaming (read-only) mode, its first row is the header and later rows
are values. Fully blank rows are skipped but keep their place: every row carries
its original 1-based file row number so errors point at the real line. Values
keep their spreadsheet types (strings for CSV; strings, numbers, dates and so on
for XLSX) so the caller can validate and record the original row.

Both formats enforce ``max_rows`` while iterating, and XLSX archives are checked
for their decompressed size before parsing so a compressed upload cannot expand
without bound.
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from app.core.problems import ProblemError

CSV_SUFFIX = ".csv"
XLSX_SUFFIX = ".xlsx"
ACCEPTED_SUFFIXES = (CSV_SUFFIX, XLSX_SUFFIX)

# A 5 MB XLSX can decompress to gigabytes; bound the archive's declared size.
MAX_XLSX_DECOMPRESSED_BYTES = 50 * 1024 * 1024


@dataclass(frozen=True)
class TableRow:
    """One non-blank data row with its original 1-based file row number."""

    row_number: int
    values: dict[str, Any]


@dataclass(frozen=True)
class UploadedTable:
    """Headers and data rows read from an upload."""

    headers: list[str]
    rows: list[TableRow]


def _invalid_file(detail: str, slug: str = "invalid-file") -> ProblemError:
    return ProblemError(slug, "Unprocessable Entity", 422, detail=detail)


def _too_many_rows(max_rows: int) -> ProblemError:
    return ProblemError(
        "too-many-rows",
        "Unprocessable Entity",
        422,
        detail=f"The file has more data rows than the {max_rows}-row limit.",
        extensions={"max_rows": max_rows},
    )


def _is_blank(values: Mapping[str, Any]) -> bool:
    for value in values.values():
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        return False
    return True


def read_table(*, filename: str, content: bytes, max_rows: int | None = None) -> UploadedTable:
    """Parse an upload by its extension; reject anything but .csv and .xlsx."""
    suffix = Path(filename).suffix.lower()
    if suffix == CSV_SUFFIX:
        return _read_csv(content, max_rows=max_rows)
    if suffix == XLSX_SUFFIX:
        return _read_xlsx(content, max_rows=max_rows)
    raise _invalid_file(
        f"Unsupported file type '{suffix or filename}'. Upload a .csv or .xlsx file.",
        slug="unsupported-file-type",
    )


def _read_csv(content: bytes, *, max_rows: int | None) -> UploadedTable:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _invalid_file("The CSV file must be UTF-8 encoded.") from exc
    reader = csv.DictReader(io.StringIO(text))
    headers = [header.strip() for header in (reader.fieldnames or []) if header is not None]
    rows: list[TableRow] = []
    for raw in reader:
        row: dict[str, Any] = {}
        for header, value in raw.items():
            if header is None:
                continue
            row[str(header).strip()] = value
        if _is_blank(row):
            continue
        if max_rows is not None and len(rows) >= max_rows:
            raise _too_many_rows(max_rows)
        # ``line_num`` is the 1-based file line of this record, so blank lines
        # (which DictReader skips internally) do not shift later row numbers.
        rows.append(TableRow(row_number=reader.line_num, values=row))
    return UploadedTable(headers=headers, rows=rows)


def _check_decompressed_size(content: bytes) -> None:
    """Reject an XLSX whose archive declares an oversized decompressed payload."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            total = sum(entry.file_size for entry in archive.infolist())
    except zipfile.BadZipFile as exc:
        raise _invalid_file("The XLSX file could not be read.") from exc
    if total > MAX_XLSX_DECOMPRESSED_BYTES:
        raise _invalid_file("The XLSX file is too large when decompressed; simplify the workbook.")


def _read_xlsx(content: bytes, *, max_rows: int | None) -> UploadedTable:
    _check_decompressed_size(content)
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises several unrelated types for bad input
        raise _invalid_file("The XLSX file could not be read.") from exc
    try:
        try:
            if not workbook.worksheets:
                return UploadedTable(headers=[], rows=[])
            iterator = workbook.worksheets[0].iter_rows(values_only=True)
            header_row = next(iterator, None)
            if header_row is None:
                return UploadedTable(headers=[], rows=[])
            headers = [str(value).strip() if value is not None else "" for value in header_row]
            rows: list[TableRow] = []
            for row_number, values in enumerate(iterator, start=2):
                row: dict[str, Any] = {}
                for header, value in zip(headers, values, strict=False):
                    if header:
                        row[header] = value
                if _is_blank(row):
                    continue
                if max_rows is not None and len(rows) >= max_rows:
                    raise _too_many_rows(max_rows)
                rows.append(TableRow(row_number=row_number, values=row))
            return UploadedTable(headers=[header for header in headers if header], rows=rows)
        except ProblemError:
            raise
        except Exception as exc:  # openpyxl raises several unrelated types mid-stream
            raise _invalid_file("The XLSX file could not be read.") from exc
    finally:
        workbook.close()
