"""Safe, bounded CSV/XLSX preview and deterministic normalization."""

import base64
import binascii
import csv
import hashlib
import io
import json
import re
from collections import Counter
from datetime import date, datetime
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile

from engine import FIELDS, parse
from reconciliation import EXTRA_FIELDS, SCHEMAS, parse_source

MAX_ROWS = 100_000
MAX_COLS = 128
MAX_EXPANDED = 32_000_000
DATE_FIELDS = {"start", "end", "date", "due_date", "service_start", "service_end"}
DATE_FORMATS = {"iso": "%Y-%m-%d", "dmy": "%d/%m/%Y", "mdy": "%m/%d/%Y"}
SYMBOLS = {"$": {"USD", "CAD", "AUD", "NZD", "SGD"}, "€": {"EUR"}, "£": {"GBP"}, "₹": {"INR"}}


def decode(document):
    try:
        raw = base64.b64decode(document["content"], validate=True)
    except (binascii.Error, TypeError) as exc:
        raise ValueError("File contents must use base64.") from exc
    if not raw or len(raw) > 12_000_000:
        raise ValueError("File must be between 1 byte and 12 MB.")
    name = document["name"]
    if not isinstance(name, str) or not name or len(name) > 255 or re.search(r"[\\/\x00-\x1f]", name):
        raise ValueError("Invalid source filename.")
    return name, raw


def workbook(raw):
    try:
        with ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            names = [item.filename.casefold() for item in entries]
            if (len(entries) > 2000 or len(set(names)) != len(names) or
                    sum(item.file_size for item in entries) > MAX_EXPANDED or
                    any(item.flag_bits & 1 for item in entries)):
                raise ValueError("Workbook exceeds safe archive limits.")
            if any("vbaproject" in name or "externallinks/" in name or "embeddings/" in name or
                   PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts for name in names):
                raise ValueError("Workbook contains unsupported embedded or external content.")
            for item in entries:
                if item.filename.casefold().endswith((".xml", ".rels")):
                    data = archive.read(item)
                    if b"\x00" in data or re.search(rb"<!\s*(DOCTYPE|ENTITY)", data, re.I):
                        raise ValueError("Workbook contains unsupported XML.")
        from openpyxl import load_workbook

        return load_workbook(io.BytesIO(raw), read_only=True, data_only=False, keep_links=False)
    except ImportError as exc:
        raise ValueError("Install openpyxl to read XLSX workbooks.") from exc
    except (BadZipFile, OSError, KeyError, SyntaxError, TypeError, IndexError, RuntimeError) as exc:
        raise ValueError("Malformed XLSX workbook.") from exc


def source_rows(name, raw, selected=None):
    if name.lower().endswith(".csv"):
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        for row in reader:
            yield row, reader.line_num
        return
    if not name.lower().endswith(".xlsx"):
        raise ValueError("Only CSV and XLSX files are supported.")
    book = workbook(raw)
    try:
        if selected not in book.sheetnames:
            raise ValueError("Select an existing worksheet.")
        sheet = book[selected]
        sheet.reset_dimensions()
        for line, cells in enumerate(sheet.iter_rows(), 1):
            row = list(cells)
            if len(row) > MAX_COLS:
                raise ValueError("Worksheet exceeds the supported column limit.")
            while row and row[-1].value is None:
                row.pop()
            yield row, line
    finally:
        book.close()


def inspect(document):
    name, raw = decode(document)
    if name.lower().endswith(".xlsx"):
        book = workbook(raw)
        try:
            worksheets = list(book.sheetnames)
        finally:
            book.close()
    else:
        worksheets = [None]
    headers = {}
    for sheet in worksheets:
        rows = source_rows(name, raw, sheet)
        try:
            row, _ = next(rows, ([], 0))
            headers[sheet or "CSV"] = [str(getattr(cell, "value", cell) or "") for cell in row]
        finally:
            rows.close()
    return dict(worksheets=worksheets, headers=headers)


def text_value(cell, field, settings, currency):
    value = getattr(cell, "value", cell)
    if getattr(cell, "data_type", "") in {"e", "f"}:
        raise ValueError("Formula and error cells must be converted to values.")
    if value is None or value == "":
        return ""
    if field in DATE_FIELDS:
        if isinstance(value, date):
            return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
        return datetime.strptime(str(value).strip(), DATE_FORMATS[settings["date_format"]]).date().isoformat()
    value = str(value).strip()
    if field not in {"amount", "fee"}:
        return value
    negative = value.startswith("(") and value.endswith(")")
    value = value[1:-1].strip() if negative else value
    if value.startswith("-"):
        negative, value = True, value[1:].strip()
    if value and value[0] in SYMBOLS:
        if currency not in SYMBOLS[value[0]]:
            raise ValueError("Currency symbol conflicts with the currency column.")
        value = value[1:].strip()
    decimal, grouping = (",", ".") if settings["number_format"] == "comma" else (".", ",")
    if getattr(cell, "data_type", "") == "n":
        decimal, grouping = ".", ","
    separator = re.escape(grouping)
    if not re.fullmatch(rf"(?:[0-9]+|[0-9]{{1,3}}(?:{separator}[0-9]{{3}})+)(?:{re.escape(decimal)}[0-9]{{1,2}})?", value):
        raise ValueError("Invalid number for the selected format.")
    if negative and not (settings["negative_magnitudes"] and field == "amount"):
        raise ValueError("Negative values require the explicit magnitude option for debit-style sources.")
    return value.replace(grouping, "").replace(decimal, ".")


def normalize(kind, document):
    if kind != "subscriptions" and kind not in SCHEMAS:
        raise ValueError("Unknown source type.")
    name, raw = decode(document)
    required = FIELDS if kind == "subscriptions" else tuple(SCHEMAS[kind].split())
    fields = required + EXTRA_FIELDS.get(kind, ())
    mapping = document.get("mapping", {})
    if not isinstance(mapping, dict) or not mapping.keys() <= set(fields) or any(
        not isinstance(column, str) or not column for column in mapping.values()
    ):
        raise ValueError("Invalid mapping.")
    settings = dict(date_format=document.get("date_format", "iso"), number_format=document.get("number_format", "dot"),
                    negative_magnitudes=document.get("negative_magnitudes") is True and
                    kind in {"adjustments", "credit_notes", "refunds"})
    if settings["date_format"] not in DATE_FORMATS or settings["number_format"] not in {"dot", "comma"}:
        raise ValueError("Unsupported date or numeric format.")
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(fields)
    origins = {}
    sheet = document.get("worksheet")
    rows = source_rows(name, raw, sheet)
    try:
        header, _ = next(rows, ([], 0))
        columns = [str(getattr(cell, "value", cell) or "").strip() for cell in header]
        if not columns or len(columns) > MAX_COLS or len(columns) != len(set(columns)) or "" in columns:
            raise ValueError("Expected a single row of distinct, nonempty column headers.")
        selected = {field: columns.index(mapping.get(field, field)) for field in fields
                    if mapping.get(field, field) in columns}
        if not set(required) <= selected.keys() or len(set(selected.values())) != len(selected) or not mapping.keys() <= selected.keys():
            raise ValueError("Map each required field to a distinct source column.")
        for row, source_line in rows:
            if source_line > MAX_ROWS + 1:
                raise ValueError("Source exceeds 100,000 data rows.")
            if not any(getattr(cell, "value", cell) not in (None, "") for cell in row):
                continue
            if len(row) > len(columns) or not sheet and len(row) != len(columns):
                raise ValueError(f"Wrong column count on source row {source_line}.")
            source = {field: row[index] if index < len(row) else None for field, index in selected.items()}
            currency_cell = source.get("currency")
            currency = str(getattr(currency_cell, "value", currency_cell) or "").strip().upper()
            try:
                values = [text_value(source.get(field), field, settings, currency) for field in fields]
            except ValueError as exc:
                raise ValueError(f"Source row {source_line}: {exc}") from exc
            writer.writerow(values)
            cells = {}
            if sheet:
                from openpyxl.utils import get_column_letter

                cells = {field: f"{get_column_letter(index + 1)}{source_line}" for field, index in selected.items()}
            origins[len(origins)] = dict(worksheet=sheet, row=source_line, cells=cells)
    finally:
        rows.close()
    canonical = output.getvalue()
    canonical_bytes = canonical.encode("utf-8")
    try:
        records = parse(canonical_bytes) if kind == "subscriptions" else parse_source(kind, canonical_bytes, name)["rows"]
    except ValueError as exc:
        match = re.search(r"line (\d+)", str(exc), re.I)
        if match:
            position = int(match[1])
            indices = csv.reader(io.StringIO(canonical, newline=""), strict=True)
            next(indices)
            origin = next((origins[index] for index, _ in enumerate(indices) if indices.line_num == position), None)
            if origin:
                raise ValueError(f"{sheet or name}, source row {origin['row']}: {exc}") from exc
        raise
    by_line = {row["line"]: origins[index] for index, row in enumerate(records)}
    counts = Counter(row["id"] for row in records)
    content_hash = hashlib.sha256(raw).hexdigest()
    digest = hashlib.sha256(json.dumps([kind, name, content_hash, sheet, mapping, settings],
                                      sort_keys=True).encode()).hexdigest()
    preview = dict(rows=len(records), duplicate_ids=sum(count > 1 for count in counts.values()), digest=digest,
                   sample=[dict(row, original=by_line[row["line"]]) for row in records[:5]])
    return dict(name=name, csv=canonical, raw=raw, sha256=content_hash, origins=by_line,
                worksheet=sheet, preview=preview)
