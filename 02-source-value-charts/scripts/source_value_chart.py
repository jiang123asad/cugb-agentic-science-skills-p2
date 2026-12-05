#!/usr/bin/env python3
"""Deterministic, source-traceable line/scatter/bar SVG generation.

Standard library only.  This program checks data-to-mark mechanics; it does not
certify scientific or statistical correctness.
"""
from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import importlib.util
import io
import json
import math
import os
import platform
import posixpath
import re
import shutil
import struct
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
import zlib
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape, quoteattr

VERSION = "1.1.0"
ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")
COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
CELL_RE = re.compile(r"^([A-Za-z]+)([1-9][0-9]*)$")
MISSING = object()


class ChartError(Exception):
    code = 2
    kind = "invalid_input"


class MissingSource(ChartError):
    code = 3
    kind = "missing_source"


class ExportIncomplete(ChartError):
    code = 4
    kind = "export_incomplete"


def fail(message: str) -> None:
    raise ChartError(message)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def load_json_bytes(data: bytes, label: str) -> Any:
    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        for key, value in pairs:
            if key in obj:
                fail(f"{label}: duplicate JSON object key {key!r} is ambiguous")
            obj[key] = value
        return obj
    try:
        # Numeric lexemes become strings so source precision and exponents survive.
        return json.loads(data.decode("utf-8-sig"), parse_float=str, parse_int=str,
                          object_pairs_hook=unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        fail(f"{label}: invalid UTF-8 JSON: {exc}")


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def dec(value: Any, where: str, *, positive: bool = False, nonnegative: bool = False) -> Decimal:
    if isinstance(value, bool) or value is None:
        fail(f"{where}: expected a finite number, got {value!r}")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        fail(f"{where}: expected a finite number, got {value!r}")
    if not result.is_finite():
        fail(f"{where}: NaN and infinity are not supported")
    if positive and result <= 0:
        fail(f"{where}: expected a number > 0")
    if nonnegative and result < 0:
        fail(f"{where}: expected a number >= 0")
    return result


def integer(value: Any, where: str, minimum: int = 1) -> int:
    number = dec(value, where)
    if number != number.to_integral_value() or number < minimum:
        fail(f"{where}: expected an integer >= {minimum}")
    return int(number)


def boolean(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        fail(f"{where}: expected true or false")
    return value


def svgnum(value: Decimal) -> str:
    if value == 0:
        return "0"
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def canonical_number(value: Decimal) -> str:
    if value == 0:
        return "-0" if value.is_signed() else "0"
    return format(value.normalize(), "f")


def tick_text(value: Decimal) -> str:
    if value == 0:
        return "0"
    return format(value, ".6g")


def pt(value: Decimal) -> Decimal:
    return value * Decimal(96) / Decimal(72)


def length_to_px(value: Any, units: str, where: str) -> Decimal:
    number = dec(value, where, positive=True)
    factors = {
        "px": Decimal(1),
        "in": Decimal(96),
        "mm": Decimal(96) / Decimal("25.4"),
        "cm": Decimal(96) / Decimal("2.54"),
        "pt": Decimal(96) / Decimal(72),
    }
    if units not in factors:
        fail(f"{where}: units must be one of {', '.join(factors)}")
    return number * factors[units]


def color(value: Any, where: str) -> str:
    if not isinstance(value, str) or not COLOR_RE.fullmatch(value):
        fail(f"{where}: use an explicit #RRGGBB color; named/auto colors are not accepted")
    return value.upper()


def column_letter(index: int) -> str:
    if index < 1:
        fail("internal: column index must be >= 1")
    result = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        result = chr(65 + remainder) + result
    return result


def column_number(letters: str) -> int:
    if not re.fullmatch(r"[A-Za-z]+", letters):
        fail(f"data.origin.first_column: expected Excel-style letters, got {letters!r}")
    result = 0
    for char in letters.upper():
        result = result * 26 + ord(char) - 64
    return result


def pointer_escape(value: str) -> str:
    return value.replace("~", "~0").replace("/", "~1")


def resolve_pointer(document: Any, pointer: str) -> Any:
    if pointer == "":
        return document
    if not pointer.startswith("/"):
        fail("data.rows_pointer: expected an RFC 6901 JSON pointer")
    current = document
    for raw_part in pointer[1:].split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        try:
            if isinstance(current, list):
                current = current[int(part)]
            elif isinstance(current, dict):
                current = current[part]
            else:
                raise KeyError(part)
        except (KeyError, IndexError, ValueError):
            fail(f"data.rows_pointer: cannot resolve {pointer!r} at {part!r}")
    return current


def text_width(text: str, font_size: Decimal) -> Decimal:
    units = Decimal(0)
    for char in text:
        units += Decimal("1.0") if unicodedata.east_asian_width(char) in ("W", "F") else Decimal("0.56")
    return units * font_size


class Source:
    def __init__(self, config: dict[str, Any], spec_dir: Path, spec_path: Path):
        if not isinstance(config, dict):
            fail("panel.data: expected an object")
        raw_path = config.get("path")
        if not isinstance(raw_path, str) or not raw_path:
            fail("panel.data.path: expected a non-empty explicit file path")
        if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", raw_path):
            fail("panel.data.path: network URLs are not accepted; supply a local source file")
        candidate = Path(raw_path).expanduser()
        self.path = (spec_dir / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
        if not self.path.is_file():
            raise MissingSource(f"source data file is missing or not a regular file: {self.path}")
        self.raw_bytes = self.path.read_bytes()
        self.sha256 = sha256_bytes(self.raw_bytes)
        self.format = config.get("format")
        if self.format not in ("csv", "json"):
            fail(f"{self.path}: data.format must be 'csv' or 'json'")
        self.table = config.get("table")
        if not isinstance(self.table, str) or not self.table:
            fail(f"{self.path}: data.table must name the real sheet/table or a disclosed logical table")
        self.missing_tokens = config.get("missing_tokens", [])
        if not isinstance(self.missing_tokens, list) or not all(isinstance(v, str) for v in self.missing_tokens):
            fail(f"{self.path}: data.missing_tokens must be an array of exact strings")
        self.rows: list[dict[str, Any]] = []
        self.headers: list[str] = []
        self.pointer = config.get("rows_pointer", "/rows")
        self.delimiter = config.get("delimiter", ",")
        self.origin = config.get("origin")
        if self.origin is not None:
            self._validate_origin(spec_dir)
        if self.format == "csv":
            self._load_csv(config)
        else:
            self._load_json()
        if not self.rows:
            fail(f"{self.path}: table {self.table!r} has no data rows")

    def _validate_origin(self, spec_dir: Path) -> None:
        origin = self.origin
        if not isinstance(origin, dict):
            fail(f"{self.path}: data.origin must be an object")
        if self.format != "csv":
            fail(f"{self.path}: data.origin is supported only for position-preserving CSV extraction")
        raw_file = origin.get("file")
        sheet = origin.get("sheet")
        if not isinstance(raw_file, str) or not raw_file or not isinstance(sheet, str) or not sheet:
            fail(f"{self.path}: data.origin requires non-empty file and sheet strings")
        origin_path = Path(raw_file).expanduser()
        self.origin_path = (spec_dir / origin_path).resolve() if not origin_path.is_absolute() else origin_path.resolve()
        if not self.origin_path.is_file():
            raise MissingSource(f"declared original source is missing: {self.origin_path}")
        self.origin_header_row = integer(origin.get("header_row", 1), "data.origin.header_row", 1)
        self.origin_first_col = column_number(origin.get("first_column", "A"))
        self.origin_sheet = sheet

    def _load_csv(self, config: dict[str, Any]) -> None:
        if config.get("has_header", True) is not True:
            fail(f"{self.path}: only header-based CSV is supported; has_header must be true")
        if not isinstance(self.delimiter, str) or len(self.delimiter) != 1:
            fail(f"{self.path}: data.delimiter must be one character")
        encoding = config.get("encoding", "utf-8-sig")
        if not isinstance(encoding, str):
            fail(f"{self.path}: data.encoding must be a codec name")
        try:
            text = self.raw_bytes.decode(encoding)
        except (UnicodeDecodeError, LookupError) as exc:
            fail(f"{self.path}: CSV decode failed using {encoding}: {exc}")
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=self.delimiter)
        try:
            header = next(reader)
        except StopIteration:
            fail(f"{self.path}: CSV is empty")
        except csv.Error as exc:
            fail(f"{self.path}: CSV header parse error: {exc}")
        if not header or any(not isinstance(h, str) or h == "" for h in header):
            fail(f"{self.path}: CSV headers must be non-empty strings")
        if len(set(header)) != len(header):
            fail(f"{self.path}: duplicate CSV headers are ambiguous: {header}")
        self.headers = header
        try:
            for record_index, values in enumerate(reader, start=2):
                if len(values) != len(header):
                    fail(f"{self.path}: CSV record {record_index} has {len(values)} fields; expected {len(header)}")
                self.rows.append({
                    "values": dict(zip(header, values)),
                    "row": record_index,
                    "physical_line_end": reader.line_num,
                    "index": record_index - 2,
                })
        except csv.Error as exc:
            fail(f"{self.path}: CSV parse error near physical line {reader.line_num}: {exc}")

    def _load_json(self) -> None:
        document = load_json_bytes(self.raw_bytes, str(self.path))
        rows = resolve_pointer(document, self.pointer)
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            fail(f"{self.path}: data.rows_pointer must select an array of objects")
        headers: list[str] = []
        for row in rows:
            for key in row:
                if key not in headers:
                    headers.append(key)
        self.headers = headers
        for index, values in enumerate(rows):
            self.rows.append({"values": values, "row": index + 1, "index": index})

    def is_missing(self, raw: Any) -> bool:
        return raw is MISSING or raw is None or raw == "" or (isinstance(raw, str) and raw in self.missing_tokens)

    def raw(self, row: dict[str, Any], column: str) -> Any:
        return row["values"].get(column, MISSING)

    def require_columns(self, columns: list[str | None]) -> None:
        for name in columns:
            if name is not None and name not in self.headers:
                fail(f"{self.path}: table {self.table!r} lacks required column {name!r}; available: {self.headers}")

    def locator(self, row: dict[str, Any], column: str, role: str, numeric: bool = False) -> dict[str, Any]:
        raw = self.raw(row, column)
        missing = self.is_missing(raw)
        raw_value = None if raw is MISSING or raw is None else str(raw)
        result: dict[str, Any] = {
            "role": role,
            "file": str(self.path),
            "sheet": None,
            "table": self.table,
            "row": row["row"],
            "column": column,
            "raw": raw_value,
            "missing": missing,
        }
        if self.format == "csv":
            column_index = self.headers.index(column) + 1
            result["cell"] = f"{column_letter(column_index)}{row['row']}"
            result["physical_line_end"] = row["physical_line_end"]
            if self.origin is not None:
                result["file"] = str(self.origin_path)
                result["sheet"] = self.origin_sheet
                result["cell"] = f"{column_letter(self.origin_first_col + column_index - 1)}{self.origin_header_row + row['row'] - 1}"
                result["extracted_file"] = str(self.path)
                result["extracted_cell"] = f"{column_letter(column_index)}{row['row']}"
        else:
            base = self.pointer.rstrip("/")
            result["cell"] = f"{base}/{row['index']}/{pointer_escape(column)}"
        if numeric and not missing:
            value = numeric_value(raw_value, result)
            result["value"] = canonical_number(value)
        elif not missing:
            result["value"] = raw_value
        else:
            result["value"] = None
        return result


def numeric_value(raw: Any, locator: dict[str, Any]) -> Decimal:
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, ValueError):
        fail(f"non-numeric value at {locator['file']} {locator['cell']}: {raw!r}")
    if not value.is_finite():
        fail(f"non-finite value at {locator['file']} {locator['cell']}: {raw!r}")
    return value


def spec_locator(spec_path: Path, pointer: str, role: str, value: Any) -> dict[str, Any]:
    return {"role": role, "file": str(spec_path), "sheet": None, "table": "JSON spec",
            "row": None, "column": None, "cell": pointer, "raw": value, "value": value, "missing": False}


def text_element(element_id: str, x: Decimal, y: Decimal, content: str, font: str,
                 size: Decimal, fill: str = "#000000", anchor: str = "start",
                 extra: str = "") -> str:
    return (f'<text id={quoteattr(element_id)} x="{svgnum(x)}" y="{svgnum(y)}" '
            f'font-family={quoteattr(font)} font-size="{svgnum(size)}" fill="{fill}" '
            f'text-anchor="{anchor}" {extra}>{escape(content)}</text>')


def marker_svg(marker: str, mark_id: str, x: Decimal, y: Decimal, size: Decimal, fill_color: str) -> str:
    half = size / 2
    common = f'id="{mark_id}" fill="{fill_color}" stroke="{fill_color}"'
    if marker == "circle":
        return f'<circle {common} cx="{svgnum(x)}" cy="{svgnum(y)}" r="{svgnum(half)}"/>'
    if marker == "square":
        return f'<rect {common} x="{svgnum(x-half)}" y="{svgnum(y-half)}" width="{svgnum(size)}" height="{svgnum(size)}"/>'
    if marker == "diamond":
        points = f"{svgnum(x)},{svgnum(y-half)} {svgnum(x+half)},{svgnum(y)} {svgnum(x)},{svgnum(y+half)} {svgnum(x-half)},{svgnum(y)}"
        return f'<polygon {common} points="{points}"/>'
    if marker == "triangle":
        points = f"{svgnum(x)},{svgnum(y-half)} {svgnum(x+half)},{svgnum(y+half)} {svgnum(x-half)},{svgnum(y+half)}"
        return f'<polygon {common} points="{points}"/>'
    if marker in ("cross", "x"):
        if marker == "cross":
            d = f"M {svgnum(x-half)} {svgnum(y)} H {svgnum(x+half)} M {svgnum(x)} {svgnum(y-half)} V {svgnum(y+half)}"
        else:
            d = f"M {svgnum(x-half)} {svgnum(y-half)} L {svgnum(x+half)} {svgnum(y+half)} M {svgnum(x-half)} {svgnum(y+half)} L {svgnum(x+half)} {svgnum(y-half)}"
        return f'<path id="{mark_id}" d="{d}" fill="none" stroke="{fill_color}" stroke-width="{svgnum(max(Decimal(1), size/5))}"/>'
    fail(f"unsupported marker {marker!r}")


class Axis:
    def __init__(self, config: dict[str, Any], name: str, chart_type: str):
        if not isinstance(config, dict):
            fail(f"panel.{name}: expected an object")
        self.name = name
        self.column = config.get("column") if name == "x" else None
        if name == "x" and (not isinstance(self.column, str) or not self.column):
            fail("panel.x.column: required")
        default_type = "category" if chart_type == "bar" else "numeric"
        self.kind = config.get("type", default_type)
        if name == "y":
            self.kind = "numeric"
        if self.kind not in ("numeric", "category"):
            fail(f"panel.{name}.type: expected numeric or category")
        if name == "y" and self.kind != "numeric":
            fail("panel.y must be numeric")
        if chart_type == "bar" and name == "x" and self.kind != "category":
            fail("bar charts require a categorical x axis")
        if chart_type == "scatter" and name == "x" and self.kind != "numeric":
            fail("scatter charts require a numeric x axis")
        self.label = config.get("label", "")
        self.unit = config.get("unit")
        if name == "y" and config.get("type", "numeric") != "numeric":
            fail("panel.y.type: must be numeric")
        if not isinstance(self.label, str) or (self.unit is not None and not isinstance(self.unit, str)):
            fail(f"panel.{name}.label/unit: expected strings")
        self.scale = config.get("scale", "linear")
        if self.kind == "category":
            self.scale = "category"
        if self.scale not in ("linear", "log", "category"):
            fail(f"panel.{name}.scale: expected linear, log, or category")
        if chart_type == "bar" and name == "y" and self.scale != "linear":
            fail("bar charts support only a linear y scale; use line/scatter for log values")
        self.minimum = config.get("min")
        self.maximum = config.get("max")
        if (self.minimum is None) != (self.maximum is None):
            fail(f"panel.{name}: min and max must be supplied together")
        self.include_zero = config.get("include_zero", chart_type == "bar" and name == "y")
        if not isinstance(self.include_zero, bool):
            fail(f"panel.{name}.include_zero: expected true or false")
        self.padding = dec(config.get("padding", "0" if self.scale == "log" else "0.05"),
                           f"panel.{name}.padding", nonnegative=True)
        if self.scale == "log" and self.minimum is None and self.padding != 0:
            fail(f"panel.{name}: automatic log-axis padding is unsupported; set padding to 0 or explicit min/max")
        self.tick_config = config.get("ticks")
        self.tick_count = integer(config.get("tick_count", 5), f"panel.{name}.tick_count", 2)
        if self.tick_count > 12:
            fail(f"panel.{name}.tick_count: maximum is 12")
        self.order = config.get("order", "source")
        if self.order not in ("source", "ascending"):
            fail(f"panel.{name}.order: expected source or ascending")
        self.category_order = config.get("category_order")
        self.rotation = dec(config.get("tick_rotation", 0), f"panel.{name}.tick_rotation")
        self.domain: tuple[Decimal, Decimal] | None = None
        self.categories: list[str] = []
        self.ticks: list[dict[str, Any]] = []

    def display_label(self) -> str:
        if self.unit:
            return f"{self.label} ({self.unit})"
        return self.label

    def establish(self, values: list[Decimal], categories: list[str]) -> None:
        if self.kind == "category":
            if self.category_order is not None:
                if not isinstance(self.category_order, list) or not all(isinstance(v, str) for v in self.category_order):
                    fail(f"panel.{self.name}.category_order: expected an array of exact category strings")
                if len(set(self.category_order)) != len(self.category_order):
                    fail(f"panel.{self.name}.category_order contains duplicates")
                if set(self.category_order) != set(categories) or len(self.category_order) != len(categories):
                    fail(f"panel.{self.name}.category_order must contain every observed category exactly once; observed={categories}")
                self.categories = list(self.category_order)
            else:
                self.categories = categories
            if not self.categories:
                fail(f"panel.{self.name}: no non-missing categories")
            self._establish_ticks()
            return
        if not values:
            fail(f"panel.{self.name}: no numeric values available for the axis")
        if self.scale == "log" and any(v <= 0 for v in values):
            fail(f"panel.{self.name}: log scales require every value and error-bar endpoint to be > 0")
        if self.minimum is not None:
            low = dec(self.minimum, f"panel.{self.name}.min")
            high = dec(self.maximum, f"panel.{self.name}.max")
            if low >= high:
                fail(f"panel.{self.name}: min must be less than max")
            if self.scale == "log" and low <= 0:
                fail(f"panel.{self.name}: log-axis min must be > 0")
        else:
            low, high = min(values), max(values)
            if self.scale == "linear":
                if self.include_zero:
                    low, high = min(low, Decimal(0)), max(high, Decimal(0))
                if low == high:
                    delta = max(Decimal(1), abs(low) * Decimal("0.05"))
                    low, high = low - delta, high + delta
                    if self.include_zero:
                        low, high = min(low, Decimal(0)), max(high, Decimal(0))
                span = high - low
                low_pad = Decimal(0) if self.include_zero and low == 0 else span * self.padding
                high_pad = Decimal(0) if self.include_zero and high == 0 else span * self.padding
                low, high = low - low_pad, high + high_pad
            elif low == high:
                low, high = low / Decimal(10), high * Decimal(10)
        self.domain = (low, high)
        self._establish_ticks()

    def _establish_ticks(self) -> None:
        if self.kind == "category":
            configs: list[Any] = self.tick_config if self.tick_config is not None else list(self.categories)
            if not isinstance(configs, list):
                fail(f"panel.{self.name}.ticks: expected an array")
            seen: set[str] = set()
            for item in configs:
                if isinstance(item, dict):
                    value, label = item.get("value"), item.get("label")
                else:
                    value, label = item, item
                if not isinstance(value, str) or not isinstance(label, str) or value not in self.categories:
                    fail(f"panel.{self.name}.ticks: category tick {item!r} is unknown or lacks a string label")
                if value in seen:
                    fail(f"panel.{self.name}.ticks: duplicate category {value!r}")
                seen.add(value)
                self.ticks.append({"value": value, "label": label, "raw": value})
            return
        assert self.domain is not None
        low, high = self.domain
        if self.tick_config is not None:
            if not isinstance(self.tick_config, list) or not self.tick_config:
                fail(f"panel.{self.name}.ticks: expected a non-empty array")
            for item in self.tick_config:
                if isinstance(item, dict):
                    raw = item.get("value")
                    value = dec(raw, f"panel.{self.name}.ticks.value")
                    label = item.get("label", str(raw))
                    if not isinstance(label, str):
                        fail(f"panel.{self.name}.ticks.label: expected a string")
                else:
                    raw = item
                    value = dec(raw, f"panel.{self.name}.ticks")
                    label = str(raw)
                if value < low or value > high or (self.scale == "log" and value <= 0):
                    fail(f"panel.{self.name}.ticks: {value} lies outside the domain {low}..{high}")
                self.ticks.append({"value": canonical_number(value), "label": label, "raw": str(raw)})
        elif self.scale == "linear":
            for index in range(self.tick_count):
                value = low + (high - low) * Decimal(index) / Decimal(self.tick_count - 1)
                self.ticks.append({"value": canonical_number(value), "label": tick_text(value), "raw": None})
        else:
            first = math.floor(Decimal.to_float(low.log10()))
            last = math.ceil(Decimal.to_float(high.log10()))
            powers = list(range(first, last + 1))
            if len(powers) > 12:
                fail(f"panel.{self.name}: automatic log ticks span >12 decades; supply explicit ticks")
            for power in powers:
                value = Decimal(10) ** power
                if low <= value <= high:
                    self.ticks.append({"value": canonical_number(value), "label": f"10^{power}", "raw": None})
            if len(self.ticks) < 2:
                fail(f"panel.{self.name}: log domain needs at least two in-range decade ticks; supply explicit ticks")

    def position(self, value: Decimal | str, start: Decimal, length: Decimal) -> Decimal:
        if self.kind == "category":
            try:
                index = self.categories.index(str(value))
            except ValueError:
                fail(f"internal: unknown category {value!r}")
            return start + length * (Decimal(index) + Decimal("0.5")) / Decimal(len(self.categories))
        assert self.domain is not None
        number = value if isinstance(value, Decimal) else Decimal(str(value))
        low, high = self.domain
        if self.scale == "log":
            fraction = (number.ln() - low.ln()) / (high.ln() - low.ln())
        else:
            fraction = (number - low) / (high - low)
        return start + length * fraction

    def in_domain(self, value: Decimal | str) -> bool:
        if self.kind == "category":
            return str(value) in self.categories
        assert self.domain is not None
        number = value if isinstance(value, Decimal) else Decimal(str(value))
        return self.domain[0] <= number <= self.domain[1]


def build_panels(spec: dict[str, Any], spec_path: Path, sources: list[Source],
                 warnings: list[str]) -> list[dict[str, Any]]:
    panels = spec.get("panels")
    if not isinstance(panels, list) or not panels:
        fail("spec.panels: expected a non-empty array")
    if len(panels) > 12:
        fail("spec.panels: this minimal renderer supports at most 12 panels")
    multi = len(panels) > 1
    labels: set[str] = set()
    built: list[dict[str, Any]] = []
    for panel_index, panel in enumerate(panels):
        if not isinstance(panel, dict):
            fail(f"panels[{panel_index}]: expected an object")
        panel_id = f"panel-{panel_index+1:02d}"
        panel_label = panel.get("label")
        if multi:
            if not isinstance(panel_label, str) or not panel_label:
                fail(f"panels[{panel_index}].label: every multipanel figure needs a non-empty label")
            if panel_label in labels:
                fail(f"panels[{panel_index}].label: duplicate panel label {panel_label!r}")
            labels.add(panel_label)
        if panel_label is not None and not isinstance(panel_label, str):
            fail(f"panels[{panel_index}].label: expected a string")
        chart_type = panel.get("type")
        if chart_type not in ("line", "scatter", "bar"):
            fail(f"panels[{panel_index}].type: expected line, scatter, or bar")
        source = Source(panel.get("data"), spec_path.parent, spec_path)
        sources.append(source)
        x_axis = Axis(panel.get("x"), "x", chart_type)
        y_axis = Axis(panel.get("y"), "y", chart_type)
        filters = panel.get("filters", [])
        if not isinstance(filters, list):
            fail(f"panels[{panel_index}].filters: expected an array")
        filter_columns = []
        for item in filters:
            if not isinstance(item, dict) or not isinstance(item.get("column"), str) or not isinstance(item.get("equals"), str):
                fail(f"panels[{panel_index}].filters: each item requires exact string column and equals")
            filter_columns.append(item["column"])
        series_column = panel.get("series_column")
        if series_column is not None and not isinstance(series_column, str):
            fail(f"panels[{panel_index}].series_column: expected a string")
        series_configs = copy.deepcopy(panel.get("series"))
        if not isinstance(series_configs, list) or not series_configs:
            fail(f"panels[{panel_index}].series: expected a non-empty ordered array")
        series_ids: set[str] = set()
        all_columns = list(filter_columns) + [x_axis.column, series_column]
        for s in series_configs:
            if not isinstance(s, dict):
                fail(f"panels[{panel_index}].series: entries must be objects")
            all_columns.extend([s.get("x_column"), s.get("y_column"), s.get("significance_column", panel.get("significance_column"))])
            error = s.get("error", panel.get("error"))
            if isinstance(error, dict):
                all_columns.extend([error.get("column"), error.get("lower_column"), error.get("upper_column")])
            elif error is not None:
                fail(f"panels[{panel_index}]: series.error must be an object")
        source.require_columns(all_columns)
        filtered = []
        for row in source.rows:
            if all(not source.is_missing(source.raw(row, f["column"])) and source.raw(row, f["column"]) == f["equals"] for f in filters):
                filtered.append(row)
        if not filtered:
            fail(f"{source.path}: filters removed every row for {panel_id}")
        known_matches = []
        for s in series_configs:
            sid = s.get("id")
            if not isinstance(sid, str) or not ID_RE.fullmatch(sid):
                fail(f"panels[{panel_index}].series.id: must match {ID_RE.pattern}")
            if sid in series_ids:
                fail(f"panels[{panel_index}].series: duplicate id {sid!r}")
            series_ids.add(sid)
            if not isinstance(s.get("label"), str) or not s["label"]:
                fail(f"panels[{panel_index}].series[{sid}].label: required")
            s["_color"] = color(s.get("color"), f"series[{sid}].color")
            if "marker" not in s:
                fail(f"series[{sid}].marker: required explicitly to avoid silent marker substitution")
            marker = s["marker"]
            if marker not in ("circle", "square", "triangle", "diamond", "cross", "x", "none"):
                fail(f"series[{sid}].marker: unsupported {marker!r}")
            if chart_type == "scatter" and marker == "none":
                fail(f"series[{sid}].marker: scatter requires a visible marker")
            s["_marker"] = marker
            if series_column is not None:
                if not isinstance(s.get("match"), str):
                    fail(f"series[{sid}].match: required when series_column is used")
                known_matches.append(s["match"])
            if not isinstance(s.get("y_column"), str):
                fail(f"series[{sid}].y_column: required")
        if series_column is not None:
            if len(set(known_matches)) != len(known_matches):
                fail(f"panels[{panel_index}]: duplicate series match values")
            for row in filtered:
                value = source.raw(row, series_column)
                if source.is_missing(value) or value not in known_matches:
                    loc = source.locator(row, series_column, "series")
                    fail(f"unmapped series/category at {loc['file']} {loc['cell']}: {loc['raw']!r}; expected {known_matches}")
        panel_series = []
        all_x_values: list[Decimal] = []
        all_y_values: list[Decimal] = []
        category_candidates: list[tuple[int, int, str]] = []
        for series_index, s in enumerate(series_configs):
            rows = [r for r in filtered if source.raw(r, series_column) == s.get("match")] if series_column else list(filtered)
            if not rows:
                fail(f"series {s['id']!r} in {panel_id} has no rows")
            x_column = s.get("x_column", x_axis.column)
            source.require_columns([x_column])
            points = []
            seen_categories: set[str] = set()
            for row in rows:
                x_loc = source.locator(row, x_column, "x", numeric=x_axis.kind == "numeric")
                y_loc = source.locator(row, s["y_column"], "y", numeric=True)
                x_raw, y_raw = x_loc["raw"], y_loc["raw"]
                missing_fields = [role for role, loc in (("x", x_loc), ("y", y_loc)) if loc["missing"]]
                point: dict[str, Any] = {"row": row, "x_loc": x_loc, "y_loc": y_loc,
                                         "x_raw": x_raw, "y_raw": y_raw, "missing_fields": missing_fields,
                                         "series_id": s["id"], "source": source}
                if not x_loc["missing"]:
                    if x_axis.kind == "numeric":
                        point["x"] = numeric_value(x_raw, x_loc)
                    else:
                        point["x"] = str(x_raw)
                        category_candidates.append((row["index"], series_index, point["x"]))
                        if chart_type == "bar":
                            if point["x"] in seen_categories:
                                fail(f"series {s['id']!r}: duplicate bar category {point['x']!r} at {x_loc['file']} {x_loc['cell']}")
                            seen_categories.add(point["x"])
                if not y_loc["missing"]:
                    point["y"] = numeric_value(y_raw, y_loc)
                error = s.get("error", panel.get("error"))
                if error is not None and not missing_fields:
                    mode = error.get("mode", "magnitude")
                    if mode != "magnitude":
                        fail(f"series {s['id']}: only error.mode='magnitude' is supported; do not guess bounds")
                    if error.get("column") is not None:
                        lower_col = upper_col = error["column"]
                    else:
                        lower_col, upper_col = error.get("lower_column"), error.get("upper_column")
                    if not isinstance(lower_col, str) or not isinstance(upper_col, str):
                        fail(f"series {s['id']}: error requires column or lower_column plus upper_column")
                    lower_loc = source.locator(row, lower_col, "y_error_lower", numeric=True)
                    upper_loc = source.locator(row, upper_col, "y_error_upper", numeric=True)
                    point["error_locs"] = [lower_loc] if lower_col == upper_col else [lower_loc, upper_loc]
                    if lower_loc["missing"] or upper_loc["missing"]:
                        warnings.append(f"{panel_id}/{s['id']} row {row['row']}: missing error-bar magnitude; point retained, error bar omitted")
                    else:
                        lower = numeric_value(lower_loc["raw"], lower_loc)
                        upper = numeric_value(upper_loc["raw"], upper_loc)
                        if lower < 0 or upper < 0:
                            fail(f"negative error magnitude at {lower_loc['file']} row {row['row']}")
                        point["error_lower"], point["error_upper"] = lower, upper
                        point["y_low"], point["y_high"] = point["y"] - lower, point["y"] + upper
                        all_y_values.extend([point["y_low"], point["y_high"]])
                sig_col = s.get("significance_column", panel.get("significance_column"))
                if sig_col is not None and not missing_fields:
                    sig_loc = source.locator(row, sig_col, "significance")
                    point["significance_loc"] = sig_loc
                    if not sig_loc["missing"]:
                        point["significance"] = sig_loc["raw"]
                if not missing_fields:
                    # Domains are based on drawable pairs only, never on a value
                    # whose counterpart is missing.
                    if x_axis.kind == "numeric":
                        all_x_values.append(point["x"])
                    all_y_values.append(point["y"])
                points.append(point)
            if x_axis.kind == "numeric" and x_axis.order == "ascending":
                points.sort(key=lambda p: (p.get("x", Decimal(0)), p["row"]["index"]))
            s["_points"] = points
            panel_series.append(s)
        if x_axis.kind == "category":
            categories = []
            for _, _, value in sorted(category_candidates, key=lambda item: (item[0], item[1])):
                if value not in categories:
                    categories.append(value)
            x_axis.establish([], categories)
        else:
            x_axis.establish(all_x_values, [])
        y_axis.establish(all_y_values, [])
        if chart_type == "bar" and y_axis.domain and not (y_axis.domain[0] <= 0 <= y_axis.domain[1]):
            fail(f"{panel_id}: bar y-axis domain must include the zero baseline")
        built.append({"id": panel_id, "label": panel_label, "title": panel.get("title", ""),
                      "type": chart_type, "source": source, "x": x_axis, "y": y_axis,
                      "series": panel_series, "config": panel, "rows": filtered})
    return built


def render(spec_path: Path, spec: dict[str, Any], panels: list[dict[str, Any]],
           warnings: list[str]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    canvas = spec.get("canvas")
    if not isinstance(canvas, dict):
        fail("spec.canvas: expected an object")
    units = canvas.get("units", "mm")
    if not isinstance(units, str):
        fail("canvas.units: expected a string")
    width = length_to_px(canvas.get("width"), units, "canvas.width")
    height = length_to_px(canvas.get("height"), units, "canvas.height")
    if width < 100 or height < 100:
        fail("canvas: dimensions are too small for an auditable chart (minimum 100 x 100 viewBox units)")
    background = canvas.get("background", "#FFFFFF")
    transparent = background == "transparent"
    background_color = "#FFFFFF" if transparent else color(background, "canvas.background")
    dpi = integer(canvas.get("dpi", 300), "canvas.dpi", 72)
    if dpi > 2400:
        fail("canvas.dpi: maximum is 2400")
    color_mode = canvas.get("color_mode", "RGB")
    if color_mode != "RGB":
        fail("canvas.color_mode: this renderer emits RGB only; CMYK requires an external, separately verified workflow")
    style = spec.get("style", {})
    if not isinstance(style, dict):
        fail("spec.style: expected an object")
    font = style.get("font_family", "Arial")
    if not isinstance(font, str) or not font:
        fail("style.font_family: required non-empty string")
    base_size = pt(dec(style.get("font_size_pt", 9), "style.font_size_pt", positive=True))
    title_size = pt(dec(style.get("title_size_pt", 11), "style.title_size_pt", positive=True))
    tick_size = pt(dec(style.get("tick_size_pt", 8), "style.tick_size_pt", positive=True))
    line_width = pt(dec(style.get("line_width_pt", "1.2"), "style.line_width_pt", positive=True))
    axis_width = pt(dec(style.get("axis_width_pt", "0.8"), "style.axis_width_pt", positive=True))
    error_width = pt(dec(style.get("error_bar_width_pt", "0.8"), "style.error_bar_width_pt", positive=True))
    marker_size = pt(dec(style.get("marker_size_pt", 4), "style.marker_size_pt", positive=True))
    minimum_line = pt(dec(style.get("minimum_line_width_pt", "0.5"), "style.minimum_line_width_pt", positive=True))
    minimum_font = pt(dec(style.get("minimum_font_size_pt", 6), "style.minimum_font_size_pt", nonnegative=True))
    if min(line_width, axis_width, error_width) < minimum_line:
        fail("style: line/axis/error widths must meet style.minimum_line_width_pt")
    grid_color = color(style.get("grid_color", "#D9D9D9"), "style.grid_color")
    text_color = color(style.get("text_color", "#000000"), "style.text_color")
    layout = spec.get("layout", {})
    if not isinstance(layout, dict):
        fail("spec.layout: expected an object")
    columns = integer(layout.get("columns", 1), "layout.columns", 1)
    gap = pt(dec(layout.get("gap_pt", 16), "layout.gap_pt", nonnegative=True))
    margin = pt(dec(layout.get("margin_pt", 20), "layout.margin_pt", nonnegative=True))
    rows_count = (len(panels) + columns - 1) // columns
    global_title = spec.get("title", "")
    if not isinstance(global_title, str):
        fail("spec.title: expected a string")
    title_reserve = title_size + pt(Decimal(6)) if global_title else Decimal(0)
    grid_w = width - 2 * margin
    grid_h = height - 2 * margin - title_reserve
    cell_w = (grid_w - gap * (columns - 1)) / Decimal(columns)
    cell_h = (grid_h - gap * (rows_count - 1)) / Decimal(rows_count)
    if cell_w <= 50 or cell_h <= 50:
        fail("layout: panel cells are too small; increase canvas or reduce columns/margins")

    spec_hash = sha256_file(spec_path)
    svg: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{canvas.get("width")}{units}" height="{canvas.get("height")}{units}" '
        f'viewBox="0 0 {svgnum(width)} {svgnum(height)}" data-spec-sha256="{spec_hash}" '
        f'font-family={quoteattr(font)}>',
        f'<title>Editable source-value chart: {escape(global_title)}</title>',
        '<desc>Layered native SVG. Text remains text. Data marks have stable IDs mapped in mapping.json.</desc>',
        '<g id="layer-background">',
    ]
    if not transparent:
        svg.append(f'<rect id="canvas-background" x="0" y="0" width="{svgnum(width)}" height="{svgnum(height)}" fill="{background_color}"/>')
    svg.append('</g>')
    if global_title:
        svg.append('<g id="layer-title">')
        svg.append(text_element("figure-title", width/2, margin + title_size, global_title, font, title_size, text_color, "middle"))
        svg.append('</g>')

    ledger: dict[str, Any] = {
        "ledger_version": "1.0",
        "spec_file": str(spec_path),
        "spec_sha256": spec_hash,
        "coordinate_convention": "SVG viewBox coordinates; numeric values are strings to preserve source precision",
        "locator_convention": {
            "csv": "row is the 1-based logical CSV record including header row 1; cell is A1-style; physical_line_end handles multiline fields",
            "json": "row is the 1-based index in the selected rows array; cell is an RFC 6901 JSON pointer",
            "origin": "when verified data.origin is present, file/sheet/cell identify the original position-preserving source and extracted_file/extracted_cell identify the CSV"
        },
        "panels": [], "series": [], "marks": [], "omissions": [],
    }
    export_meta = {"width_px": width, "height_px": height, "dpi": dpi, "font": font,
                   "background": "transparent" if transparent else background_color,
                   "physical_width_in": width / Decimal(96), "physical_height_in": height / Decimal(96),
                   "minimum_line_width_px": minimum_line,
                   "minimum_font_size_px": minimum_font}

    for panel_index, panel in enumerate(panels):
        col, row_index = panel_index % columns, panel_index // columns
        cell_x = margin + col * (cell_w + gap)
        cell_y = margin + title_reserve + row_index * (cell_h + gap)
        config = panel["config"]
        padding = config.get("padding_pt", {})
        if not isinstance(padding, dict):
            fail(f"{panel['id']}.padding_pt: expected an object")
        left_pad = pt(dec(padding.get("left", 44), "padding_pt.left", nonnegative=True))
        right_pad = pt(dec(padding.get("right", 12), "padding_pt.right", nonnegative=True))
        top_pad = pt(dec(padding.get("top", 30), "padding_pt.top", nonnegative=True))
        bottom_pad = pt(dec(padding.get("bottom", 40), "padding_pt.bottom", nonnegative=True))
        plot_x = cell_x + left_pad
        plot_y = cell_y + top_pad
        plot_w = cell_w - left_pad - right_pad
        plot_h = cell_h - top_pad - bottom_pad
        if plot_w <= 30 or plot_h <= 30:
            fail(f"{panel['id']}: padding leaves no usable plot area")
        panel_title = panel["title"]
        if not isinstance(panel_title, str):
            fail(f"{panel['id']}.title: expected a string")
        svg.append(f'<g id="{panel["id"]}" data-panel-index="{panel_index}">')
        svg.append('<g class="layer-panel-label">')
        if panel["label"]:
            svg.append(text_element(f'{panel["id"]}-label', cell_x, cell_y + base_size, panel["label"], font, title_size, text_color))
        if panel_title:
            svg.append(text_element(f'{panel["id"]}-title', cell_x + cell_w/2, cell_y + base_size,
                                    panel_title, font, base_size, text_color, "middle"))
        svg.append('</g>')

        legend = config.get("legend", {})
        if not isinstance(legend, dict):
            fail(f"{panel['id']}.legend: expected an object")
        show_legend = legend.get("show", True)
        if not isinstance(show_legend, bool):
            fail(f"{panel['id']}.legend.show: expected true or false")
        for series_index, s in enumerate(panel["series"]):
            category_locs = []
            if config.get("series_column") is not None:
                for point in s["_points"]:
                    category_locs.append(panel["source"].locator(point["row"], config["series_column"], "series_category"))
            ledger["series"].append({
                "panel_id": panel["id"], "series_index": series_index, "series_id": s["id"],
                "label": s["label"], "match": s.get("match"), "color": s["_color"], "marker": s["_marker"],
                "mark_shape": "bar" if panel["type"] == "bar" else s["_marker"],
                "label_source": spec_locator(spec_path, f"/panels/{panel_index}/series/{series_index}/label", "series_label", s["label"]),
                "category_sources": category_locs,
            })
        if show_legend:
            entry_widths = [text_width(s["label"], tick_size) + marker_size * 3 for s in panel["series"]]
            max_per_row = max(1, int(plot_w // max(max(entry_widths), Decimal(1))))
            legend_rows = (len(panel["series"]) + max_per_row - 1) // max_per_row
            if legend_rows > 3:
                warnings.append(f"{panel['id']}: legend needs {legend_rows} rows; inspect for crowding")
            legend_y = cell_y + top_pad - pt(Decimal(8))
            svg.append(f'<g id="{panel["id"]}-legend" class="layer-legend">')
            for series_index, s in enumerate(panel["series"]):
                legend_row, legend_col = divmod(series_index, max_per_row)
                lx = plot_x + legend_col * (plot_w / Decimal(max_per_row))
                ly = legend_y + legend_row * (tick_size + pt(Decimal(3)))
                legend_mark_id = f'{panel["id"]}-legend-{s["id"]}'
                legend_marker = "square" if panel["type"] == "bar" else s["_marker"]
                if legend_marker != "none":
                    svg.append(marker_svg(legend_marker, legend_mark_id, lx + marker_size/2, ly - tick_size/3, marker_size, s["_color"]))
                else:
                    svg.append(f'<line id="{legend_mark_id}" x1="{svgnum(lx)}" y1="{svgnum(ly-tick_size/3)}" x2="{svgnum(lx+marker_size*2)}" y2="{svgnum(ly-tick_size/3)}" stroke="{s["_color"]}" stroke-width="{svgnum(line_width)}"/>')
                svg.append(text_element(f'{panel["id"]}-legend-label-{s["id"]}', lx + marker_size*Decimal("2.5"), ly,
                                        s["label"], font, tick_size, text_color))
            svg.append('</g>')
            legend_extra = legend_rows * (tick_size + pt(Decimal(3)))
            plot_y += legend_extra
            plot_h -= legend_extra
            if plot_h <= 30:
                fail(f"{panel['id']}: legend leaves no usable plot area")

        x_axis, y_axis = panel["x"], panel["y"]
        clip_id = f'{panel["id"]}-plot-clip'
        svg.append(f'<defs><clipPath id="{clip_id}"><rect x="{svgnum(plot_x)}" y="{svgnum(plot_y)}" width="{svgnum(plot_w)}" height="{svgnum(plot_h)}"/></clipPath></defs>')
        svg.append(f'<g id="{panel["id"]}-grid" class="layer-grid">')
        show_grid = config.get("show_grid", True)
        if not isinstance(show_grid, bool):
            fail(f"{panel['id']}.show_grid: expected true or false")
        if show_grid:
            for tick in y_axis.ticks:
                value = Decimal(tick["value"])
                py = plot_y + plot_h - (y_axis.position(value, Decimal(0), plot_h))
                svg.append(f'<line x1="{svgnum(plot_x)}" y1="{svgnum(py)}" x2="{svgnum(plot_x+plot_w)}" y2="{svgnum(py)}" stroke="{grid_color}" stroke-width="{svgnum(minimum_line)}"/>')
        svg.append('</g>')
        svg.append(f'<g id="{panel["id"]}-axes" class="layer-axes" fill="none" stroke="{text_color}" stroke-width="{svgnum(axis_width)}">')
        svg.append(f'<line x1="{svgnum(plot_x)}" y1="{svgnum(plot_y+plot_h)}" x2="{svgnum(plot_x+plot_w)}" y2="{svgnum(plot_y+plot_h)}"/>')
        svg.append(f'<line x1="{svgnum(plot_x)}" y1="{svgnum(plot_y)}" x2="{svgnum(plot_x)}" y2="{svgnum(plot_y+plot_h)}"/>')
        svg.append('</g>')
        svg.append(f'<g id="{panel["id"]}-tick-labels" class="layer-tick-labels">')
        for tick in x_axis.ticks:
            value = tick["value"]
            px = x_axis.position(value, plot_x, plot_w)
            py = plot_y + plot_h + tick_size + pt(Decimal(3))
            anchor = "end" if x_axis.rotation < 0 else "middle"
            extra = f'transform="rotate({svgnum(x_axis.rotation)} {svgnum(px)} {svgnum(py)})"' if x_axis.rotation else ""
            svg.append(text_element(f'{panel["id"]}-x-tick-{len(svg)}', px, py, tick["label"], font, tick_size, text_color, anchor, extra))
        for tick in y_axis.ticks:
            value = Decimal(tick["value"])
            py = plot_y + plot_h - y_axis.position(value, Decimal(0), plot_h)
            svg.append(text_element(f'{panel["id"]}-y-tick-{len(svg)}', plot_x-pt(Decimal(4)), py+tick_size/3,
                                    tick["label"], font, tick_size, text_color, "end"))
        svg.append('</g>')
        svg.append(f'<g id="{panel["id"]}-axis-labels" class="layer-axis-labels">')
        svg.append(text_element(f'{panel["id"]}-x-label', plot_x+plot_w/2, cell_y+cell_h-pt(Decimal(3)),
                                x_axis.display_label(), font, base_size, text_color, "middle"))
        y_label_x = cell_x + base_size
        y_label_y = plot_y + plot_h/2
        svg.append(text_element(f'{panel["id"]}-y-label', y_label_x, y_label_y, y_axis.display_label(), font,
                                base_size, text_color, "middle", f'transform="rotate(-90 {svgnum(y_label_x)} {svgnum(y_label_y)})"'))
        svg.append('</g>')

        ledger["panels"].append({
            "panel_id": panel["id"], "label": panel["label"], "type": panel["type"],
            "source_file": str(panel["source"].path), "table": panel["source"].table,
            "x": {"label": x_axis.label, "unit": x_axis.unit, "scale": x_axis.scale,
                  "type": x_axis.kind, "categories": x_axis.categories,
                  "domain": [canonical_number(v) for v in x_axis.domain] if x_axis.domain else None,
                  "ticks": x_axis.ticks},
            "y": {"label": y_axis.label, "unit": y_axis.unit, "scale": y_axis.scale,
                  "type": y_axis.kind, "domain": [canonical_number(v) for v in y_axis.domain],
                  "ticks": y_axis.ticks},
            "series_order": [s["id"] for s in panel["series"]],
        })

        for series_index, s in enumerate(panel["series"]):
            series_group = f'{panel["id"]}-series-{s["id"]}'
            svg.append(f'<g id="{series_group}" data-series-id="{s["id"]}" data-series-index="{series_index}">')
            svg.append(f'<g id="{series_group}-errors" class="layer-error-bars" clip-path="url(#{clip_id})">')
            for point in s["_points"]:
                if point.get("missing_fields") or "y_low" not in point:
                    continue
                px = x_axis.position(point["x"], plot_x, plot_w)
                low_px = plot_y + plot_h - y_axis.position(point["y_low"], Decimal(0), plot_h)
                high_px = plot_y + plot_h - y_axis.position(point["y_high"], Decimal(0), plot_h)
                cap = marker_size / 2
                mark_id = f'{series_group}-r{point["row"]["row"]:06d}-error'
                d = (f'M {svgnum(px)} {svgnum(low_px)} L {svgnum(px)} {svgnum(high_px)} '
                     f'M {svgnum(px-cap)} {svgnum(low_px)} H {svgnum(px+cap)} '
                     f'M {svgnum(px-cap)} {svgnum(high_px)} H {svgnum(px+cap)}')
                svg.append(f'<path id="{mark_id}" d="{d}" fill="none" stroke="{s["_color"]}" stroke-width="{svgnum(error_width)}"/>')
                ledger["marks"].append({"mark_id": mark_id, "panel_id": panel["id"], "series_id": s["id"],
                                        "mark_type": "y_error_bar", "status": "drawn",
                                        "sources": [point["x_loc"], point["y_loc"]] + point["error_locs"],
                                        "geometry": {"x": svgnum(px), "y_low": svgnum(low_px), "y_high": svgnum(high_px)}})
            svg.append('</g>')
            svg.append(f'<g id="{series_group}-marks" class="layer-data-marks" clip-path="url(#{clip_id})">')
            previous: dict[str, Any] | None = None
            previous_px: tuple[Decimal, Decimal] | None = None
            for point in s["_points"]:
                if point["missing_fields"]:
                    omission = {"panel_id": panel["id"], "series_id": s["id"], "status": "omitted_missing",
                                "missing_fields": point["missing_fields"], "sources": [point["x_loc"], point["y_loc"]],
                                "reason": "missing values are preserved and never converted to zero"}
                    ledger["omissions"].append(omission)
                    previous = previous_px = None
                    continue
                px = x_axis.position(point["x"], plot_x, plot_w)
                py = plot_y + plot_h - y_axis.position(point["y"], Decimal(0), plot_h)
                if not x_axis.in_domain(point["x"]) or not y_axis.in_domain(point["y"]):
                    warnings.append(f'{panel["id"]}/{s["id"]} row {point["row"]["row"]}: point outside explicit axis domain; clipped by SVG clipPath')
                if panel["type"] == "bar":
                    baseline = plot_y + plot_h - y_axis.position(Decimal(0), Decimal(0), plot_h)
                    categories = x_axis.categories
                    group_width = plot_w / Decimal(len(categories))
                    band = group_width * Decimal("0.8")
                    bar_width = band / Decimal(len(panel["series"]))
                    category_index = categories.index(point["x"])
                    center = plot_x + group_width * Decimal(category_index) + group_width/2
                    bx = center - band/2 + bar_width * Decimal(series_index)
                    by, bh = min(py, baseline), abs(baseline - py)
                    mark_id = f'{series_group}-r{point["row"]["row"]:06d}-bar'
                    svg.append(f'<rect id="{mark_id}" x="{svgnum(bx)}" y="{svgnum(by)}" width="{svgnum(bar_width)}" height="{svgnum(bh)}" fill="{s["_color"]}"/>')
                    ledger["marks"].append({"mark_id": mark_id, "panel_id": panel["id"], "series_id": s["id"],
                                            "mark_type": "bar", "status": "drawn", "sources": [point["x_loc"], point["y_loc"]],
                                            "geometry": {"x": svgnum(bx), "y": svgnum(by), "width": svgnum(bar_width), "height": svgnum(bh), "baseline": svgnum(baseline)}})
                    previous = previous_px = None
                else:
                    if panel["type"] == "line" and previous is not None and previous_px is not None:
                        mark_id = f'{series_group}-r{previous["row"]["row"]:06d}-r{point["row"]["row"]:06d}-line'
                        svg.append(f'<line id="{mark_id}" x1="{svgnum(previous_px[0])}" y1="{svgnum(previous_px[1])}" x2="{svgnum(px)}" y2="{svgnum(py)}" stroke="{s["_color"]}" stroke-width="{svgnum(line_width)}"/>')
                        ledger["marks"].append({"mark_id": mark_id, "panel_id": panel["id"], "series_id": s["id"],
                                                "mark_type": "line_segment", "status": "drawn",
                                                "sources": [previous["x_loc"], previous["y_loc"], point["x_loc"], point["y_loc"]],
                                                "geometry": {"x1": svgnum(previous_px[0]), "y1": svgnum(previous_px[1]), "x2": svgnum(px), "y2": svgnum(py)}})
                    if s["_marker"] != "none":
                        mark_id = f'{series_group}-r{point["row"]["row"]:06d}-point'
                        svg.append(marker_svg(s["_marker"], mark_id, px, py, marker_size, s["_color"]))
                        ledger["marks"].append({"mark_id": mark_id, "panel_id": panel["id"], "series_id": s["id"],
                                                "mark_type": "point", "status": "drawn", "sources": [point["x_loc"], point["y_loc"]],
                                                "geometry": {"x": svgnum(px), "y": svgnum(py), "marker": s["_marker"]}})
                    previous, previous_px = point, (px, py)
            svg.append('</g>')
            svg.append(f'<g id="{series_group}-annotations" class="layer-annotations">')
            for point in s["_points"]:
                if point.get("missing_fields") or "significance" not in point:
                    continue
                px = x_axis.position(point["x"], plot_x, plot_w)
                anchor_value = point.get("y_high", point["y"])
                py = plot_y + plot_h - y_axis.position(anchor_value, Decimal(0), plot_h)
                py = max(plot_y + tick_size, py - pt(Decimal(5)))
                mark_id = f'{series_group}-r{point["row"]["row"]:06d}-significance'
                svg.append(text_element(mark_id, px, py, point["significance"], font, tick_size, text_color, "middle"))
                ledger["marks"].append({"mark_id": mark_id, "panel_id": panel["id"], "series_id": s["id"],
                                        "mark_type": "supplied_significance_label", "status": "drawn",
                                        "sources": [point["x_loc"], point["y_loc"], point["significance_loc"]],
                                        "geometry": {"x": svgnum(px), "y": svgnum(py)},
                                        "interpretation": "not assessed; text reproduced exactly as supplied"})
            svg.append('</g></g>')
        # Conservative crowding warning, not a proof of no overlap.
        if x_axis.kind == "category":
            widest = max((text_width(t["label"], tick_size) for t in x_axis.ticks), default=Decimal(0))
            if x_axis.rotation == 0 and widest * Decimal(len(x_axis.ticks)) > plot_w:
                warnings.append(f'{panel["id"]}: category tick labels may overlap; inspect preview or set tick_rotation/ticks explicitly')
        svg.append('</g>')
    svg.append('</svg>')
    return "\n".join(svg) + "\n", ledger, export_meta


def validate_svg(svg_text: str, expected_width: Decimal, expected_height: Decimal) -> list[dict[str, Any]]:
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as exc:
        fail(f"internal SVG parse failure: {exc}")
    ns = "{http://www.w3.org/2000/svg}"
    if root.tag != ns + "svg":
        fail("internal SVG validation: root is not svg")
    view_box = [Decimal(v) for v in root.attrib.get("viewBox", "").split()]
    if len(view_box) != 4 or abs(view_box[2] - expected_width) > Decimal("0.01") or abs(view_box[3] - expected_height) > Decimal("0.01"):
        fail("internal SVG validation: viewBox dimensions differ from canvas")
    ids: list[str] = []
    text_count = 0
    image_count = 0
    bad_widths = []
    for element in root.iter():
        if "id" in element.attrib:
            ids.append(element.attrib["id"])
        if element.tag == ns + "text":
            text_count += 1
            if not element.attrib.get("font-family") or not element.attrib.get("font-size"):
                fail("internal SVG validation: editable text lacks explicit font properties")
        if element.tag == ns + "image":
            image_count += 1
        if "stroke-width" in element.attrib:
            try:
                if Decimal(element.attrib["stroke-width"]) <= 0:
                    bad_widths.append(element.attrib.get("id", element.tag))
            except InvalidOperation:
                bad_widths.append(element.attrib.get("id", element.tag))
    if len(ids) != len(set(ids)):
        fail("internal SVG validation: duplicate XML IDs")
    if image_count:
        fail("internal SVG validation: embedded raster images are forbidden")
    if bad_widths:
        fail(f"internal SVG validation: non-positive/invalid stroke widths: {bad_widths}")
    return [
        {"check": "native_svg_xml_ids_viewbox", "status": "pass", "unique_ids": len(ids)},
        {"check": "editable_text", "status": "pass", "text_elements": text_count, "raster_images": image_count},
        {"check": "positive_svg_line_widths", "status": "pass"},
    ]


def relative_luminance(hex_color: str) -> float:
    channels = [int(hex_color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast_ratio(first: str, second: str) -> float:
    high, low = sorted((relative_luminance(first), relative_luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def legibility_audit(svg_text: str, meta: dict[str, Any], ledger: dict[str, Any]) -> dict[str, Any]:
    """Conservative geometry/contrast screen; a warning is not a visual verdict.

    Restored from the public reference design audit and adapted to this SVG.
    Estimated text boxes use the same deterministic width model as the layout.
    """
    root = ET.fromstring(svg_text)
    ns = "{http://www.w3.org/2000/svg}"
    width, height = meta["width_px"], meta["height_px"]
    minimum_font = meta.get("minimum_font_size_px", Decimal(0))
    issues: list[dict[str, Any]] = []

    def add(code: str, message: str) -> None:
        issues.append({"code": code, "message": message})

    boxes: dict[str, list[dict[str, Any]]] = {}
    for element in root.iter(ns + "text"):
        content = "".join(element.itertext())
        if not content:
            continue
        element_id = element.attrib.get("id", "")
        try:
            x = Decimal(element.attrib.get("x", "0"))
            y = Decimal(element.attrib.get("y", "0"))
            size = Decimal(element.attrib.get("font-size", "0"))
        except InvalidOperation:
            add("invalid_text_geometry", f"{element_id}: non-numeric text geometry")
            continue
        if size < minimum_font:
            add("minimum_font", f"{element_id}: font {svgnum(size)}px is below the declared minimum {svgnum(minimum_font)}px; increase style sizes for final-size legibility")
        text_w = text_width(content, size)
        anchor = element.attrib.get("text-anchor", "start")
        left = x - text_w / 2 if anchor == "middle" else x - text_w if anchor == "end" else x
        transform = element.attrib.get("transform", "")
        rotated = "rotate(" in transform
        if rotated:
            # Rotated labels use a bounding box with swapped extents.
            left, right = x - size, x + size * Decimal("0.25")
            top, bottom = y - text_w / 2, y + text_w / 2
        else:
            right = left + text_w
            top, bottom = y - size, y + size * Decimal("0.25")
        if left < Decimal("-0.5") or top < Decimal("-0.5") or right > width + Decimal("0.5") or bottom > height + Decimal("0.5"):
            add("text_overflow", f"{element_id}: estimated box for {content!r} extends beyond the canvas; enlarge the canvas/margins or shorten the sourced label only with a logged edit")
        group = "other"
        panel_match = re.match(r"^(panel-\d+)", element_id)
        panel = panel_match.group(1) if panel_match else "figure"
        if "-x-tick-" in element_id:
            group = "x-tick"
        elif "-y-tick-" in element_id:
            group = "y-tick"
        elif "-legend-label-" in element_id:
            group = "legend"
        elif element_id.endswith(("-title", "-label")) and element_id.startswith("panel-"):
            group = "legend"  # Panel titles/labels share the legend band.
        if group != "other":
            boxes.setdefault(f"{panel}|{group}", []).append({
                "id": element_id, "left": left, "right": right, "top": top, "bottom": bottom,
                "content": content, "rotated": rotated})

    collisions = 0
    for group, items in sorted(boxes.items()):
        if group.endswith("|x-tick") and any(item["rotated"] for item in items):
            continue  # Rotated tick collision estimates are not reliable; inspect visually.
        ordered = sorted(items, key=lambda item: (item["left"], item["id"]))
        for index, first in enumerate(ordered):
            for second in ordered[index + 1:]:
                overlap_x = min(first["right"], second["right"]) - max(first["left"], second["left"])
                overlap_y = min(first["bottom"], second["bottom"]) - max(first["top"], second["top"])
                if overlap_x > Decimal("0.5") and overlap_y > Decimal("0.5"):
                    collisions += 1
                    if collisions <= 40:
                        add("text_collision", f"{group}: {first['content']!r} and {second['content']!r} estimated boxes overlap; adjust ticks, rotation, padding, or canvas")

    background = meta["background"] if meta["background"] != "transparent" else "#FFFFFF"
    if meta["background"] == "transparent":
        add("transparent_background_contrast", "Contrast was estimated against white because the background is transparent; verify on the actual destination background")
    for series in ledger.get("series", []):
        series_color = series.get("color")
        if isinstance(series_color, str) and COLOR_RE.fullmatch(series_color):
            ratio = contrast_ratio(series_color, background)
            if ratio < 3.0:
                add("series_contrast", f"{series.get('panel_id')}/{series.get('series_id')}: {series_color} on {background} has contrast {ratio:.2f}:1 (<3:1); choose a sourced/approved darker color or add non-color cues")
    return {
        "check": "legibility_geometry_and_contrast",
        "status": "warning" if issues else "pass",
        "issue_counts": {code: sum(1 for issue in issues if issue["code"] == code) for code in sorted({issue["code"] for issue in issues})},
        "issues": issues[:80],
        "issues_truncated": max(0, len(issues) - 80),
        "detail": ("Deterministic estimated text boxes, tick/legend collision screen, minimum font size, and "
                   "series/background contrast. Estimates are not renderer glyph metrics; open the previews "
                   "and inspect CJK/special glyphs, clipping, and actual overlap."),
    }


def validate_ledger(ledger: dict[str, Any]) -> dict[str, Any]:
    required = ("role", "file", "sheet", "table", "row", "column", "cell", "raw", "value", "missing")
    seen: set[str] = set()
    problems: list[str] = []
    for mark in ledger["marks"]:
        mark_id = mark.get("mark_id")
        if not isinstance(mark_id, str) or mark_id in seen:
            problems.append(f"missing or duplicate mark_id {mark_id!r}")
            continue
        seen.add(mark_id)
        if not mark.get("sources"):
            problems.append(f"{mark_id}: no sources")
        for locator in mark.get("sources", []):
            if any(field not in locator for field in required):
                problems.append(f"{mark_id}: incomplete locator")
    for omission in ledger["omissions"]:
        if not omission.get("sources") or omission.get("status") != "omitted_missing":
            problems.append("invalid omission record")
    return {"check": "ledger_locator_integrity", "status": "fail" if problems else "pass",
            "marks": len(ledger["marks"]), "problems": problems}


def detect_font(font: str) -> dict[str, Any]:
    executable = shutil.which("fc-match")
    if not executable:
        return {"requested": font, "status": "unknown", "detail": "fc-match not detected; SVG text references, but does not embed, the font"}
    try:
        proc = subprocess.run([executable, "-f", "%{family}\n", font], capture_output=True, text=True, timeout=15, check=False)
        matched = proc.stdout.strip().splitlines()[0] if proc.stdout.strip() else ""
        if proc.returncode != 0:
            return {"requested": font, "status": "unknown", "detail": proc.stderr.strip() or "fc-match failed"}
        exact = any(font.casefold() == item.strip().casefold() for item in matched.split(","))
        return {"requested": font, "matched": matched, "status": "available" if exact else "fallback",
                "tool": executable, "detail": "fontconfig match; inspect all rendered glyphs, especially CJK"}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"requested": font, "status": "unknown", "detail": str(exc)}


def pdf_font_check(path: Path) -> dict[str, Any]:
    executable = shutil.which("pdffonts")
    if not executable:
        return {"status": "unknown", "detail": "pdffonts not detected; embedding not certified"}
    try:
        proc = subprocess.run([executable, str(path)], capture_output=True, text=True, timeout=20, check=False)
        if proc.returncode != 0:
            return {"status": "fail", "detail": proc.stderr.strip() or "pdffonts failed", "tool": executable}
        lines = proc.stdout.splitlines()
        font_lines = lines[2:] if len(lines) >= 2 else []
        if not font_lines:
            return {"status": "not_detected", "detail": "pdffonts listed no fonts; PDF may use paths", "tool": executable}
        unembedded = [line for line in font_lines if re.search(r"\sno\s+(yes|no)\s+(yes|no)\s*$", line)]
        return {"status": "pass" if not unembedded else "fail", "fonts": font_lines,
                "unembedded": unembedded, "tool": executable}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "unknown", "detail": str(exc)}


def select_exporter(name: str) -> tuple[str | None, str | None]:
    if name == "none":
        return None, None
    candidates = ["inkscape", "rsvg-convert", "cairosvg"] if name == "auto" else ([] if name == "pymupdf" else [name])
    for candidate in candidates:
        executable = shutil.which(candidate)
        if executable:
            return candidate, executable
    if name in ("auto", "pymupdf"):
        for module in ("pymupdf", "fitz"):
            if importlib.util.find_spec(module) is not None:
                return f"pymupdf:{module}", sys.executable
    return None, None


def run_exporter(tool: str, executable: str, fmt: str, svg_path: Path, output: Path, dpi: int) -> list[str]:
    if tool == "inkscape":
        command = [executable, str(svg_path), f"--export-type={fmt}", f"--export-filename={output}"]
        if fmt == "png":
            command.append(f"--export-dpi={dpi}")
    elif tool == "rsvg-convert":
        command = [executable, f"--format={fmt}", f"--output={output}", str(svg_path)]
        if fmt == "png":
            command.extend([f"--dpi-x={dpi}", f"--dpi-y={dpi}"])
    elif tool == "cairosvg":
        command = [executable, f"--format={fmt}", f"--output={output}", f"--dpi={dpi}", str(svg_path)]
    elif tool.startswith("pymupdf:"):
        module = tool.split(":", 1)[1]
        code = ("import importlib,sys; m=importlib.import_module(sys.argv[5]); "
                "s=m.open('svg',open(sys.argv[1],'rb').read()); p=m.open('pdf',s.convert_to_pdf()); "
                "p.save(sys.argv[2]) if sys.argv[3]=='pdf' else p[0].get_pixmap(dpi=int(sys.argv[4]),alpha=True).save(sys.argv[2])")
        command = [executable, "-c", code, str(svg_path), str(output), fmt, str(dpi), module]
    else:
        fail(f"unsupported exporter {tool}")
    return command


def inspect_export(fmt: str, path: Path, meta: dict[str, Any]) -> dict[str, Any]:
    data = path.read_bytes()
    if fmt == "png":
        if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
            return {"status": "fail", "detail": "missing PNG signature/IHDR"}
        width, height = struct.unpack(">II", data[16:24])
        expected_w = int((meta["physical_width_in"] * meta["dpi"]).to_integral_value())
        expected_h = int((meta["physical_height_in"] * meta["dpi"]).to_integral_value())
        dimension_ok = abs(width - expected_w) <= 1 and abs(height - expected_h) <= 1
        dpi_check: dict[str, Any] = {"status": "unknown", "detail": "no pHYs metadata; pixel dimensions still checked"}
        structure_errors: list[str] = []
        chunks: list[bytes] = []
        offset = 8
        saw_end = False
        while offset < len(data):
            if offset + 12 > len(data):
                structure_errors.append("truncated PNG chunk header")
                break
            chunk_length = struct.unpack(">I", data[offset:offset+4])[0]
            chunk_type = data[offset+4:offset+8]
            end = offset + 12 + chunk_length
            if end > len(data):
                structure_errors.append(f"truncated PNG {chunk_type!r} chunk")
                break
            payload = data[offset+8:offset+8+chunk_length]
            expected_crc = struct.unpack(">I", data[offset+8+chunk_length:end])[0]
            actual_crc = zlib.crc32(chunk_type + payload) & 0xFFFFFFFF
            if expected_crc != actual_crc:
                structure_errors.append(f"PNG CRC mismatch in {chunk_type!r}")
            chunks.append(chunk_type)
            if chunk_type == b"pHYs" and chunk_length == 9:
                x_ppu, y_ppu, unit = struct.unpack(">IIB", payload)
                expected_ppu = int((Decimal(meta["dpi"]) / Decimal("0.0254")).to_integral_value())
                dpi_check = {"status": "pass" if unit == 1 and abs(x_ppu-expected_ppu) <= 2 and abs(y_ppu-expected_ppu) <= 2 else "fail",
                             "x_pixels_per_unit": x_ppu, "y_pixels_per_unit": y_ppu, "unit": unit,
                             "expected_pixels_per_metre": expected_ppu}
            offset = end
            if chunk_type == b"IEND":
                if chunk_length != 0 or end != len(data):
                    structure_errors.append("invalid PNG IEND or trailing bytes")
                saw_end = True
                break
        if not chunks or chunks[0] != b"IHDR":
            structure_errors.append("PNG IHDR must be first")
        if b"IDAT" not in chunks or not saw_end:
            structure_errors.append("PNG requires IDAT and a terminating IEND")
        return {"status": "pass" if dimension_ok and dpi_check["status"] != "fail" and not structure_errors else "fail",
                "width_px": width, "height_px": height,
                "expected_width_px": expected_w, "expected_height_px": expected_h,
                "dpi_metadata": dpi_check,
                "png_structure": {"status": "pass" if not structure_errors else "fail",
                                  "chunk_count": len(chunks), "crc": "pass" if not any("CRC" in item for item in structure_errors) else "fail",
                                  "errors": structure_errors},
                "detail": "PNG dimensions, chunk boundaries, CRCs, IDAT/IEND, and pHYs checked; appearance still requires inspection"}
    if fmt == "pdf":
        if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:
            return {"status": "fail", "detail": "missing PDF header or EOF"}
        expected_w = meta["physical_width_in"] * Decimal(72)
        expected_h = meta["physical_height_in"] * Decimal(72)
        boxes = re.findall(rb"/MediaBox\s*\[\s*([0-9.+-]+)\s+([0-9.+-]+)\s+([0-9.+-]+)\s+([0-9.+-]+)\s*\]", data)
        result: dict[str, Any] = {"status": "pass", "expected_width_pt": str(expected_w), "expected_height_pt": str(expected_h)}
        page_matches = re.findall(rb"/Type\s*/Page(?!s)\b", data)
        if page_matches:
            result["page_count_detected"] = len(page_matches)
            if len(page_matches) != 1:
                result["status"] = "fail"
        else:
            result["page_count_detected"] = "unknown"
        if boxes:
            box = boxes[-1]
            width = Decimal(box[2].decode()) - Decimal(box[0].decode())
            height = Decimal(box[3].decode()) - Decimal(box[1].decode())
            result.update({"width_pt": str(width), "height_pt": str(height),
                           "status": "pass" if abs(width-expected_w) <= 1 and abs(height-expected_h) <= 1 else "fail"})
        else:
            result.update({"status": "unknown", "detail": "PDF MediaBox not readable by the lightweight check"})
        result["fonts"] = pdf_font_check(path)
        if result["fonts"]["status"] == "fail":
            result["status"] = "fail"
        return result
    fail(f"unknown export format {fmt}")


def copy_reproduction_inputs(spec: dict[str, Any], panels: list[dict[str, Any]], output: Path,
                             spec_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    reproduction = json.loads(json.dumps(spec, ensure_ascii=False))
    snapshots: dict[Path, str] = {}
    origin_snapshots: dict[Path, str] = {}
    records_by_path: dict[Path, dict[str, Any]] = {}
    source_records: list[dict[str, Any]] = []
    for index, panel in enumerate(panels):
        source: Source = panel["source"]
        if source.path not in snapshots:
            suffix = ".csv" if source.format == "csv" else ".json"
            relative = f"data/source-{len(snapshots):02d}{suffix}"
            destination = output / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(source.raw_bytes)
            snapshots[source.path] = relative
            record = {"file": str(source.path), "sha256": source.sha256, "bytes": len(source.raw_bytes),
                      "snapshot": relative, "table": source.table, "tables": [source.table]}
            records_by_path[source.path] = record
            source_records.append(record)
        else:
            record = records_by_path[source.path]
            if source.table not in record["tables"]:
                record["tables"].append(source.table)
        reproduction["panels"][index]["data"]["path"] = snapshots[source.path]
        if source.origin is not None:
            if source.origin_path not in origin_snapshots:
                origin_bytes = source.origin_path.read_bytes()
                origin_suffix = source.origin_path.suffix or ".bin"
                origin_relative = f"data/original-{len(origin_snapshots):02d}{origin_suffix}"
                origin_destination = output / origin_relative
                origin_destination.write_bytes(origin_bytes)
                origin_snapshots[source.origin_path] = origin_relative
            origin_info = {"file": str(source.origin_path), "sha256": sha256_file(source.origin_path),
                           "snapshot": origin_snapshots[source.origin_path], "sheet": source.origin_sheet,
                           "header_row": source.origin_header_row,
                           "first_column": column_letter(source.origin_first_col)}
            record = records_by_path[source.path]
            record.setdefault("declared_origins", [])
            if origin_info not in record["declared_origins"]:
                record["declared_origins"].append(origin_info)
            record["declared_origin"] = origin_info
            # Keep the reproduction self-contained: both the parsed table and
            # its verified original source are exact local snapshots.
            reproduction["panels"][index]["data"]["origin"]["file"] = origin_snapshots[source.origin_path]
    reproduction["reproduction_note"] = "Synthetic or real input unchanged; paths in this snapshot are relative to this file, including any declared original source snapshots. Run with a new output directory."
    return reproduction, source_records


# ---------------------------------------------------------------------------
# Source rereading, bidirectional cell/mark indexes, and reverse lookup.
# These restore the proven source-audit behavior of the public reference
# implementation, adapted to this Skill's ledger and locator conventions.
# ---------------------------------------------------------------------------


def xml_localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def cell_parts(cell: Any) -> tuple[str, int] | None:
    if not isinstance(cell, str):
        return None
    match = CELL_RE.fullmatch(cell.strip())
    if not match:
        return None
    return match.group(1).upper(), int(match.group(2))


class CellRereader:
    """Reread raw literals from actual CSV/XLSX/JSON files, without plotting."""

    def __init__(self) -> None:
        self._csv: dict[Path, list[list[str]]] = {}
        self._json: dict[Path, Any] = {}
        self._xlsx: dict[tuple[Path, str | None], dict[str, str]] = {}

    def raw_at(self, path: Path, sheet: str | None, cell: Any) -> tuple[str, Any]:
        if not path.is_file():
            return "source_missing", None
        suffix = path.suffix.lower()
        try:
            if suffix == ".csv":
                return self._csv_raw(path, cell)
            if suffix == ".xlsx":
                return self._xlsx_raw(path, sheet, cell)
            if suffix == ".json":
                return self._json_raw(path, cell)
        except (OSError, UnicodeError, csv.Error, zipfile.BadZipFile, KeyError,
                ET.ParseError, ValueError) as exc:
            return "unreadable", str(exc)
        return "unsupported_format", f"cannot reread {suffix or 'extensionless'} sources; extract to CSV/JSON or declare a CSV/XLSX original"

    def _csv_raw(self, path: Path, cell: Any) -> tuple[str, Any]:
        parts = cell_parts(cell)
        if parts is None:
            return "invalid_locator", f"expected A1-style CSV cell, got {cell!r}"
        letters, row_number = parts
        if path not in self._csv:
            text = path.read_bytes().decode("utf-8-sig")
            self._csv[path] = list(csv.reader(io.StringIO(text, newline="")))
        records = self._csv[path]
        if row_number > len(records):
            return "not_found", f"CSV logical record {row_number} is absent ({len(records)} records)"
        record = records[row_number - 1]
        index = column_number(letters) - 1
        # A short record means a genuinely blank trailing cell, not a new value.
        return "found", record[index] if index < len(record) else ""

    def _json_raw(self, path: Path, cell: Any) -> tuple[str, Any]:
        if not isinstance(cell, str) or not cell.startswith("/"):
            return "invalid_locator", f"expected an RFC 6901 JSON pointer, got {cell!r}"
        if path not in self._json:
            self._json[path] = load_json_bytes(path.read_bytes(), str(path))
        try:
            value = resolve_pointer(self._json[path], cell)
        except ChartError as exc:
            return "not_found", str(exc)
        if isinstance(value, (dict, list)):
            return "unsupported_value", "JSON pointer selects a container, not a scalar cell"
        return "found", "" if value is None else str(value)

    def _xlsx_raw(self, path: Path, sheet: str | None, cell: Any) -> tuple[str, Any]:
        parts = cell_parts(cell)
        if parts is None:
            return "invalid_locator", f"expected A1-style XLSX cell, got {cell!r}"
        reference = f"{parts[0]}{parts[1]}"
        key = (path, sheet)
        if key not in self._xlsx:
            self._xlsx[key] = self._read_xlsx(path, sheet)
        # An absent cell address is an empty worksheet cell; comparing it with
        # the frozen raw literal still detects wrong origin row/column offsets.
        return "found", self._xlsx[key].get(reference, "")

    @staticmethod
    def _read_xlsx(path: Path, sheet: str | None) -> dict[str, str]:
        with zipfile.ZipFile(path) as archive:
            workbook = ET.fromstring(archive.read("xl/workbook.xml"))
            relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
            targets = {node.get("Id"): node.get("Target") for node in relationships
                       if xml_localname(node.tag) == "Relationship"}
            sheets = [node for node in workbook.iter() if xml_localname(node.tag) == "sheet"]
            if not sheets:
                raise ValueError("XLSX workbook has no sheets")
            if sheet:
                matches = [node for node in sheets if node.get("name") == sheet]
                if len(matches) != 1:
                    raise ValueError(f"XLSX sheet {sheet!r} is absent or duplicated")
                selected = matches[0]
            else:
                if len(sheets) != 1:
                    raise ValueError("multi-sheet XLSX requires an explicit sheet name in the locator")
                selected = sheets[0]
            rel_id = next((value for key, value in selected.attrib.items()
                           if key.rsplit("}", 1)[-1] == "id"), None)
            target = targets.get(rel_id)
            if not target:
                raise ValueError("XLSX sheet relationship is missing")
            member = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
            worksheet = ET.fromstring(archive.read(member))
            shared: list[str] = []
            try:
                shared_root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
                shared = ["".join(node.itertext()) for node in shared_root if xml_localname(node.tag) == "si"]
            except KeyError:
                pass
        cells: dict[str, str] = {}
        for node in worksheet.iter():
            if xml_localname(node.tag) != "c":
                continue
            reference = node.get("r", "")
            if not CELL_RE.fullmatch(reference):
                continue
            kind = node.get("t", "n")
            value_node = next((child for child in node if xml_localname(child.tag) == "v"), None)
            inline_node = next((child for child in node if xml_localname(child.tag) == "is"), None)
            if kind == "inlineStr":
                raw = "" if inline_node is None else "".join(inline_node.itertext())
            elif value_node is None or value_node.text is None:
                raw = ""
            elif kind == "s":
                raw = shared[int(value_node.text)]
            else:
                # Stored numeric/boolean/error/formula cached text only. Excel
                # display formats (dates, percent, decimals) are NOT guessed.
                raw = value_node.text
            cells[reference.upper()] = raw
        return cells


def locator_key(locator: dict[str, Any]) -> str:
    return f"{locator.get('file')}|{locator.get('sheet') or '-'}|{locator.get('cell')}"


def build_ledger_indexes(ledger: dict[str, Any]) -> None:
    """Generate both directions from the same locators; never curate by hand."""
    cell_to_marks: dict[str, list[str]] = {}
    mark_to_cells: dict[str, list[str]] = {}
    for mark in ledger["marks"]:
        keys = sorted({locator_key(loc) for loc in mark.get("sources", [])})
        mark_to_cells[mark["mark_id"]] = keys
        for key in keys:
            cell_to_marks.setdefault(key, []).append(mark["mark_id"])
    cell_to_omissions: dict[str, list[str]] = {}
    for index, omission in enumerate(ledger["omissions"], start=1):
        omission_id = f"omission-{index:04d}"
        omission["omission_id"] = omission_id
        for key in sorted({locator_key(loc) for loc in omission.get("sources", [])}):
            cell_to_omissions.setdefault(key, []).append(omission_id)
    ledger["cell_to_marks"] = {key: sorted(value) for key, value in sorted(cell_to_marks.items())}
    ledger["mark_to_cells"] = {key: value for key, value in sorted(mark_to_cells.items())}
    ledger["cell_to_omissions"] = {key: sorted(value) for key, value in sorted(cell_to_omissions.items())}
    ledger["index_convention"] = ("Keys are file|sheet-or--|cell. cell_to_marks and mark_to_cells are regenerated "
                                  "from mark sources; cell_to_omissions covers missing-value omissions. "
                                  "Use --command lookup --mark/--cell/--row for the reverse direction.")


def _decimal_or_none(raw: Any) -> Decimal | None:
    if not isinstance(raw, str) or raw.strip() == "":
        return None
    try:
        value = Decimal(raw.strip())
    except (InvalidOperation, ValueError):
        return None
    return value


def audit_ledger(ledger: dict[str, Any], mapping_path: Path) -> dict[str, Any]:
    """Reread every ledger locator from the real file and compare raw literals.

    This catches stale sources, wrong origin row/column offsets, transcription
    drift, and missing-vs-zero confusion. It never changes the source or ledger.
    """
    reader = CellRereader()
    issues: list[dict[str, Any]] = []
    truncated = 0
    counts = {name: 0 for name in ("cells_checked", "exact", "decimal_equivalent", "missing_blank",
                                   "missing_representation_differs", "mismatch", "not_found", "invalid_locator",
                                   "source_missing", "unreadable", "unsupported", "zero_values", "nonfinite_literals")}
    origin_stats = {"checked": 0, "bad": 0}

    def add(severity: str, code: str, message: str, **extra: Any) -> None:
        nonlocal truncated
        if len(issues) < 200:
            issues.append({"severity": severity, "code": code, "message": message, **extra})
        else:
            truncated += 1

    expected_hashes: dict[str, str] = {}
    for record in ledger.get("sources", []):
        if isinstance(record.get("file"), str) and isinstance(record.get("sha256"), str):
            expected_hashes[record["file"]] = record["sha256"]
        origins = list(record.get("declared_origins", []))
        if isinstance(record.get("declared_origin"), dict):
            origins.append(record["declared_origin"])
        for origin in origins:
            if isinstance(origin.get("file"), str) and isinstance(origin.get("sha256"), str):
                expected_hashes[origin["file"]] = origin["sha256"]

    locators: list[tuple[str, dict[str, Any]]] = []
    for mark in ledger.get("marks", []):
        for locator in mark.get("sources", []):
            locators.append((mark.get("mark_id", "<unknown>"), locator))
    for omission in ledger.get("omissions", []):
        for locator in omission.get("sources", []):
            locators.append((omission.get("omission_id", "omission"), locator))
    for series in ledger.get("series", []):
        for locator in series.get("category_sources", []):
            locators.append((series.get("series_id", "<series>"), locator))

    touched: dict[str, dict[str, Any]] = {}

    def verify(owner: str, locator: dict[str, Any], path_text: Any, cell: Any, sheet: Any, kind: str) -> None:
        if not isinstance(path_text, str) or not path_text:
            add("error", "invalid_locator", f"{owner}: locator has no file path")
            counts["invalid_locator"] += 1
            return
        path = Path(path_text)
        record = touched.setdefault(path_text, {"file": path_text, "state": "unchecked", "cells": 0})
        status, actual = reader.raw_at(path, sheet if isinstance(sheet, str) else None, cell)
        counts["cells_checked"] += 1
        is_origin = kind == "source" and bool(locator.get("extracted_file"))
        if is_origin:
            origin_stats["checked"] += 1
        record["cells"] += 1
        expected_raw = locator.get("raw")
        expected_text = "" if expected_raw is None else str(expected_raw)
        where = f"{owner}: {path_text} {sheet or ''} {cell}"
        if status != "found":
            counts[status if status in counts else "unsupported"] += 1
            if is_origin:
                origin_stats["bad"] += 1
            record["state"] = status
            severity = "error"
            add(severity, status, f"{where}: {actual}", expected_raw=expected_raw)
            return
        actual_text = "" if actual is None else str(actual)
        record["state"] = "read"
        actual_number = _decimal_or_none(actual_text)
        expected_number = _decimal_or_none(expected_text)
        if actual_number is not None:
            if not actual_number.is_finite():
                counts["nonfinite_literals"] += 1
                add("error", "nonfinite_source_literal", f"{where}: non-finite literal {actual_text!r} must not be plotted")
            elif actual_number == 0:
                counts["zero_values"] += 1
        if actual_text == expected_text:
            counts["exact"] += 1
            if expected_text == "" and locator.get("missing"):
                counts["missing_blank"] += 1
            return
        if expected_text == "" and actual_text == "":
            counts["exact"] += 1
            return
        if actual_number is not None and expected_number is not None and actual_number == expected_number:
            # Stored precision may legitimately differ between an XLSX original
            # and a position-preserving CSV extraction (1.5 vs 1.50). The typed
            # value is identical; the differing literal is disclosed, not hidden.
            counts["decimal_equivalent"] += 1
            return
        if locator.get("missing") and (expected_text == "" or actual_text == ""):
            counts["missing_representation_differs"] += 1
            add("warning", "missing_representation_differs",
                f"{where}: frozen missing token {expected_raw!r} differs from source literal {actual_text!r}; verify the missing convention")
            return
        counts["mismatch"] += 1
        if is_origin:
            origin_stats["bad"] += 1
        add("error", "raw_literal_mismatch",
            f"{where}: frozen raw {expected_raw!r} != actual source literal {actual_text!r}",
            frozen_raw=expected_raw, actual_raw=actual_text, role=locator.get("role"), kind=kind)

    for owner, locator in locators:
        if locator.get("table") == "JSON spec":
            continue  # Spec-authored labels are not table cells; review them in the spec.
        verify(owner, locator, locator.get("file"), locator.get("cell"), locator.get("sheet"), "source")
        if locator.get("extracted_file"):
            verify(owner, locator, locator.get("extracted_file"), locator.get("extracted_cell"), None, "extraction")

    for path_text, record in touched.items():
        path = Path(path_text)
        if record["state"] == "source_missing" or not path.is_file():
            record["hash_state"] = "unavailable"
            continue
        digest = sha256_file(path)
        record["actual_sha256"] = digest
        expected = expected_hashes.get(path_text)
        record["expected_sha256"] = expected
        if expected is None:
            record["hash_state"] = "not_recorded"
            add("warning", "source_hash_not_recorded", f"{path_text}: no frozen SHA-256 in ledger sources")
        elif expected != digest:
            record["hash_state"] = "changed"
            add("error", "source_hash_changed", f"{path_text}: actual SHA-256 differs from the frozen ledger record; regenerate instead of reusing a stale mapping")
        else:
            record["hash_state"] = "match"

    if origin_stats["checked"] >= 4 and origin_stats["bad"] * 2 > origin_stats["checked"]:
        add("error", "origin_offset_suspected",
            "Most reread original-source cells disagree with the ledger. Verify data.origin header_row/first_column/sheet and row order; remove origin if the extraction is not position-preserving.")
    errors = sum(1 for issue in issues if issue["severity"] == "error")
    warnings_count = sum(1 for issue in issues if issue["severity"] == "warning")
    return {
        "audit_schema": "source-value-chart-source-audit-1.0",
        "tool_version": VERSION,
        "mapping_file": str(mapping_path),
        "mapping_sha256": sha256_file(mapping_path),
        "status": "fail" if errors else "pass_with_warnings" if warnings_count else "pass",
        "counts": counts,
        "declared_origin_cells": origin_stats,
        "issue_counts": {"error": errors, "warning": warnings_count, "truncated": truncated},
        "issues": issues,
        "sources": [touched[key] for key in sorted(touched)],
        "limits": ("Exact reread of stored CSV/XLSX/JSON literals plus frozen hashes. XLSX display number formats, "
                   "dates, formulas without cached values, and scientific/statistical meaning are not inferred; "
                   "visual and scientific review remain required."),
    }


def lookup_ledger(ledger: dict[str, Any], mark: str | None = None, cell: str | None = None,
                  row: str | None = None, source_file: str | None = None) -> dict[str, Any]:
    """Trace a mark, cell, or source row back to exact locators and raw values."""
    if not ledger.get("cell_to_marks") and not ledger.get("mark_to_cells"):
        build_ledger_indexes(ledger)
    entries: dict[str, dict[str, Any]] = {}
    for item in ledger.get("marks", []):
        entries[item["mark_id"]] = item
    for item in ledger.get("omissions", []):
        entries[item.get("omission_id", "omission")] = item

    def include(entry_id: str) -> bool:
        if entry_id not in entries:
            return False
        if source_file and not any(loc.get("file") == source_file for loc in entries[entry_id].get("sources", [])):
            return False
        return True

    selected: set[str] = set()
    if mark is not None:
        selected = {mark} if include(mark) else set()
    elif cell is not None:
        wanted = cell.strip()
        for key, ids in ledger.get("cell_to_marks", {}).items():
            key_cell = key.rsplit("|", 1)[-1]
            if key == wanted or key_cell.upper() == wanted.upper():
                selected.update(item for item in ids if include(item))
        for key, ids in ledger.get("cell_to_omissions", {}).items():
            key_cell = key.rsplit("|", 1)[-1]
            if key == wanted or key_cell.upper() == wanted.upper():
                selected.update(item for item in ids if include(item))
    elif row is not None:
        try:
            wanted_row = int(row)
        except (TypeError, ValueError):
            fail(f"--row must be a one-based integer source row, got {row!r}")
        for entry_id, entry in entries.items():
            # load_json_bytes preserves numeric lexemes as strings, so compare
            # both the typed row and its canonical text form.
            if any(loc.get("row") == wanted_row or str(loc.get("row")) == str(wanted_row)
                   for loc in entry.get("sources", [])) and include(entry_id):
                selected.add(entry_id)
    else:
        fail("lookup requires exactly one of --mark, --cell, or --row")
    results = []
    for entry_id in sorted(selected):
        entry = entries[entry_id]
        results.append({
            "entry_id": entry_id,
            "status": entry.get("status"),
            "mark_type": entry.get("mark_type", "omission"),
            "panel_id": entry.get("panel_id"),
            "series_id": entry.get("series_id"),
            "geometry": entry.get("geometry"),
            "sources": entry.get("sources", []),
        })
    return {
        "lookup_schema": "source-value-chart-reverse-lookup-1.0",
        "tool_version": VERSION,
        "status": "pass" if results else "not_found",
        "query": {"mark": mark, "cell": cell, "row": row, "file": source_file},
        "matches": results,
        "note": "Reverse links come from the same ledger locators as the forward indexes; verify source hashes before scientific use.",
    }


def generate(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    spec_path = Path(args.spec).expanduser().resolve()
    output = Path(args.output).expanduser().resolve()
    if output.exists() and not output.is_dir():
        fail(f"output path exists and is not a directory: {output}")
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        fail(f"output directory must be new or empty to preserve versions: {output}")
    if not spec_path.is_file():
        raise MissingSource(f"JSON spec is missing: {spec_path}")
    spec = load_json_bytes(spec_path.read_bytes(), str(spec_path))
    if not isinstance(spec, dict):
        fail("spec root must be an object")
    if spec.get("spec_version") != "1.0":
        fail("spec.spec_version must be '1.0'")
    warnings: list[str] = []
    sources: list[Source] = []
    panels = build_panels(spec, spec_path, sources, warnings)
    svg_text, ledger, meta = render(spec_path, spec, panels, warnings)
    checks = validate_svg(svg_text, meta["width_px"], meta["height_px"])
    # Re-render the same immutable inputs independently and compare bytes and
    # mark geometry. A mismatch is an internal defect, never a silent output.
    repeat_svg, repeat_ledger, _ = render(spec_path, spec, panels, [])
    repeat_geometry = [(mark["mark_id"], mark["geometry"]) for mark in repeat_ledger["marks"]]
    first_geometry = [(mark["mark_id"], mark["geometry"]) for mark in ledger["marks"]]
    deterministic = repeat_svg == svg_text and repeat_geometry == first_geometry
    checks.append({"check": "deterministic_rerender", "status": "pass" if deterministic else "fail",
                   "detail": "Second independent render of the same spec/sources compared byte-for-byte, including every mark ID and geometry"})
    if not deterministic:
        fail("internal determinism check failed: repeated render differs; do not deliver this output")
    ledger_check = validate_ledger(ledger)
    if ledger_check["status"] != "pass":
        fail(f"internal mapping validation failed: {ledger_check['problems']}")
    checks.append(ledger_check)
    legibility = legibility_audit(svg_text, meta, ledger)
    checks.append(legibility)
    for issue in legibility["issues"][:40]:
        warnings.append(f"legibility/{issue['code']}: {issue['message']}")
    if legibility["issues_truncated"]:
        warnings.append(f"legibility: {legibility['issues_truncated']} further estimated-layout issue(s) recorded in run.json checks")
    svg_path = output / "chart.svg"
    svg_path.write_text(svg_text, encoding="utf-8", newline="\n")
    reproduction, source_records = copy_reproduction_inputs(spec, panels, output, spec_path)
    write_json(output / "reproduce.json", reproduction)
    ledger["sources"] = source_records
    ledger["warnings"] = warnings
    build_ledger_indexes(ledger)
    write_json(output / "mapping.json", ledger)
    source_audit = None
    if args.self_audit:
        source_audit = audit_ledger(ledger, output / "mapping.json")
        write_json(output / "source_audit.json", source_audit)

    requested = args.export
    tool, executable = select_exporter(args.exporter)
    exports = []
    if requested and args.exporter != "none":
        if executable is None:
            for fmt in requested:
                exports.append({"format": fmt, "status": "unavailable", "requested": True,
                                "tool": args.exporter, "detail": "no requested/supported exporter detected; SVG and mapping remain valid"})
        else:
            for fmt in requested:
                target = output / f"chart.{fmt}"
                command = run_exporter(tool or "", executable, fmt, svg_path, target, meta["dpi"])
                record: dict[str, Any] = {"format": fmt, "status": "failed", "requested": True,
                                          "tool": tool, "executable": executable, "command": command,
                                          "path": str(target)}
                try:
                    proc = subprocess.run(command, capture_output=True, text=True, timeout=args.export_timeout, check=False)
                    record["returncode"] = proc.returncode
                    record["stderr"] = proc.stderr.strip()
                    if proc.returncode != 0 or not target.is_file() or target.stat().st_size == 0:
                        record["detail"] = "exporter returned failure or produced no non-empty file"
                    else:
                        record["sha256"] = sha256_file(target)
                        record["bytes"] = target.stat().st_size
                        record["checks"] = inspect_export(fmt, target, meta)
                        record["status"] = "exported" if record["checks"]["status"] == "pass" else "check_failed"
                except (OSError, subprocess.TimeoutExpired) as exc:
                    record["detail"] = str(exc)
                exports.append(record)
    artifacts = [{"path": str(svg_path), "kind": "editable_vector_svg", "status": "written",
                  "sha256": sha256_file(svg_path), "bytes": svg_path.stat().st_size}]
    for name, kind in (("mapping.json", "value_mapping_ledger"), ("reproduce.json", "reproducible_spec")):
        path = output / name
        artifacts.append({"path": str(path), "kind": kind, "status": "written",
                          "sha256": sha256_file(path), "bytes": path.stat().st_size})
    if source_audit is not None:
        audit_path = output / "source_audit.json"
        artifacts.append({"path": str(audit_path), "kind": "source_reread_audit", "status": "written",
                          "sha256": sha256_file(audit_path), "bytes": audit_path.stat().st_size})
        checks.append({"check": "source_reread_audit", "status": source_audit["status"],
                       "counts": source_audit["counts"], "issue_counts": source_audit["issue_counts"],
                       "report": str(audit_path),
                       "detail": "Independent reread of ledger locators from actual CSV/XLSX/JSON files; fail blocks complete status"})
        if source_audit["status"] == "fail":
            warnings.append("source_reread_audit failed; inspect source_audit.json, correct provenance, and regenerate a new version")
    for export in exports:
        if export["status"] == "exported":
            artifacts.append({"path": export["path"], "kind": f'{export["format"]}_preview', "status": "written",
                              "sha256": export["sha256"], "bytes": export["bytes"]})
    font_check = detect_font(meta["font"])
    export_incomplete = any(e["status"] != "exported" for e in exports)
    audit_failed = bool(source_audit and source_audit["status"] == "fail")
    status = "partial" if export_incomplete or audit_failed else "complete"
    checks.extend([
        {"check": "all_drawn_marks_have_source_locators", "status": "pass",
         "drawn_marks": len(ledger["marks"]), "omissions": len(ledger["omissions"])},
        {"check": "series_order_and_explicit_colors_markers", "status": "pass",
         "detail": "mechanical equality to the supplied spec; semantic correctness requires source review"},
        {"check": "scientific_or_statistical_correctness", "status": "not_assessed",
         "detail": "No statistical method, error-bar meaning, or significance interpretation is selected or certified."},
        {"check": "font_availability", "status": font_check["status"], "detail": font_check},
        {"check": "rgb_hex_palette_and_background", "status": "pass",
         "detail": "SVG fill/stroke colors are explicit RGB hexadecimal; semantic color assignment requires source review."},
        {"check": "export_color_space", "status": "unknown",
         "detail": "Export color management/color space was not independently verified; use a qualified viewer/proofer for publication."},
        {"check": "visual_overlap_and_glyph_review", "status": "required",
         "detail": "Agent must inspect rendered SVG/PNG/PDF previews and source mapping; automated checks cannot prove legibility or scientific correctness."},
    ])
    run = {
        "run_schema": "source-value-chart-run-1.0", "skill_version": VERSION, "status": status,
        "spec": {"file": str(spec_path), "sha256": sha256_file(spec_path)},
        "script": {"file": str(Path(__file__).resolve()), "sha256": sha256_file(Path(__file__).resolve())},
        "runtime": {"python": platform.python_version(), "platform": platform.platform()},
        "sources": source_records, "artifacts": artifacts, "exports": exports,
        "checks": checks, "warnings": warnings,
        "uncertainty": ["Scientific/statistical correctness and visual legibility are not certified by this script.",
                        "SVG text is editable and font-referenced, not font-embedded; inspect substitution and glyph coverage."],
        "changes": [{"operation": "create", "spec_sha256": sha256_file(spec_path),
                     "source_sha256": [s["sha256"] for s in source_records],
                     "detail": "Generated a new version without modifying source files or prior chart versions."}],
        "limitations": [] if requested else ["PNG/PDF previews were not requested; only native SVG and reproducible source mapping were generated."],
        "source_audit": ({"report": str(output / "source_audit.json"), "status": source_audit["status"],
                          "counts": source_audit["counts"], "issue_counts": source_audit["issue_counts"]}
                         if source_audit is not None else
                         {"status": "not_requested", "detail": "Run --command audit --mapping <mapping.json> or regenerate with --self-audit for an independent source reread"}),
    }
    if audit_failed:
        run["uncertainty"].append("Independent source reread reported errors; see source_audit.json. This version remains partial.")
    write_json(output / "run.json", run)
    return run, 5 if audit_failed else 4 if export_incomplete else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--command", choices=("generate", "audit", "lookup"), default="generate",
                        help="generate a chart version (default), independently reread a mapping ledger, or reverse-lookup cells/marks")
    parser.add_argument("--spec", help="Explicit path to chart JSON spec (generate)")
    parser.add_argument("--output", help="New or empty versioned output directory (generate)")
    parser.add_argument("--mapping", help="Existing mapping.json (audit/lookup)")
    parser.add_argument("--report", help="Write the audit/lookup JSON report to this new path")
    parser.add_argument("--mark", help="lookup: exact mark_id or omission_id")
    parser.add_argument("--cell", help="lookup: A1 cell (for example C9) or full file|sheet|cell index key; JSON pointers also accepted")
    parser.add_argument("--row", help="lookup: one-based source row number")
    parser.add_argument("--file", help="lookup: restrict matches to this exact source file path")
    parser.add_argument("--self-audit", action="store_true",
                        help="generate: independently reread all ledger cells, write source_audit.json, and exit 5 on source errors")
    parser.add_argument("--export", nargs="+", choices=("png", "pdf"), default=["png", "pdf"],
                        help="Previews to request (default: png pdf); use --exporter none to opt out")
    parser.add_argument("--exporter", choices=("auto", "inkscape", "rsvg-convert", "cairosvg", "pymupdf", "none"), default="auto")
    parser.add_argument("--export-timeout", type=int, default=60, help="Per-export timeout in seconds")
    args = parser.parse_args()

    if args.command in ("audit", "lookup"):
        try:
            if not args.mapping:
                fail(f"--command {args.command} requires --mapping <mapping.json>")
            mapping_path = Path(args.mapping).expanduser().resolve()
            if not mapping_path.is_file():
                raise MissingSource(f"mapping ledger is missing: {mapping_path}")
            ledger = load_json_bytes(mapping_path.read_bytes(), str(mapping_path))
            if not isinstance(ledger, dict) or "marks" not in ledger:
                fail("mapping ledger root must be an object with marks")
            if args.command == "audit":
                report = audit_ledger(ledger, mapping_path)
                code = 0
                if report["status"] == "fail":
                    codes = {issue["code"] for issue in report["issues"] if issue["severity"] == "error"}
                    code = 3 if codes & {"source_missing", "unreadable"} else 2
            else:
                selected = [name for name in ("mark", "cell", "row") if getattr(args, name) is not None]
                if len(selected) != 1:
                    fail("lookup requires exactly one of --mark, --cell, or --row")
                report = lookup_ledger(ledger, mark=args.mark, cell=args.cell, row=args.row, source_file=args.file)
                code = 0 if report["status"] == "pass" else 2
            if args.report:
                report_path = Path(args.report).expanduser().resolve()
                if report_path.exists():
                    fail(f"refusing to overwrite an existing report; choose a new path: {report_path}")
                write_json(report_path, report)
            print(json.dumps(report, ensure_ascii=False))
            return code
        except ChartError as exc:
            print(f"ERROR [{exc.kind}]: {exc}", file=sys.stderr)
            return exc.code
        except (OSError, ValueError) as exc:
            print(f"ERROR [invalid_input]: {exc}", file=sys.stderr)
            return 2

    if not args.spec or not args.output:
        print("ERROR [invalid_input]: generate requires --spec and --output", file=sys.stderr)
        return 2
    if args.exporter == "none":
        args.export = []
    output = Path(args.output).expanduser().resolve()
    try:
        output_preexisting_entries = (not output.is_dir() and output.exists()) or (output.is_dir() and any(output.iterdir()))
    except OSError:
        output_preexisting_entries = True
    try:
        run, code = generate(args)
        print(json.dumps({"status": run["status"], "output": str(output), "exports": run["exports"]}, ensure_ascii=False))
        return code
    except ChartError as exc:
        try:
            output.mkdir(parents=True, exist_ok=True)
            if not output_preexisting_entries and not (output / "run.json").exists():
                write_json(output / "failure.json", {"status": "failed", "failure_kind": exc.kind,
                                                     "message": str(exc), "spec": str(Path(args.spec).expanduser().resolve())})
        except OSError:
            pass
        print(f"ERROR [{exc.kind}]: {exc}", file=sys.stderr)
        return exc.code
    except Exception as exc:  # Keep a machine-readable failure for unexpected defects.
        try:
            output.mkdir(parents=True, exist_ok=True)
            if not output_preexisting_entries and not (output / "run.json").exists():
                write_json(output / "failure.json", {"status": "failed", "failure_kind": "internal_error",
                                                     "message": repr(exc), "spec": str(Path(args.spec).expanduser().resolve())})
        except OSError:
            pass
        print(f"ERROR [internal_error]: {exc!r}", file=sys.stderr)
        return 10


if __name__ == "__main__":
    with localcontext() as context:
        context.prec = 40
        sys.exit(main())
