#!/usr/bin/env python3
"""Deterministic source-bound single-page graphical abstract tools.

Subcommands:
  init-result   Save an early partial result without dropping contract fields.
  validate      Validate schema, evidence, narrative, encoding, and layout.
  render        Render a layered native SVG with stable IDs and editable text.
  verify        Re-render the exact spec and prove byte-identical reproduction.
  check-result  Verify final contract fields, artifacts, and review attestations.

Standard library only. Technical success never certifies scientific correctness.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

TOOL_VERSION = "1.1"
SKILL_NAME = "graphical-abstract-studio"
SKILL_DIR = Path(__file__).resolve().parents[1]
SCHEMA_PATH = SKILL_DIR / "schema" / "graphical_abstract.schema.json"
SVG_NS = "http://www.w3.org/2000/svg"
INKSCAPE_NS = "http://www.inkscape.org/namespaces/inkscape"
ET.register_namespace("", SVG_NS)
ET.register_namespace("inkscape", INKSCAPE_NS)
TEXT_SUFFIXES = {
    ".md", ".txt", ".csv", ".tsv", ".json", ".svg", ".xml",
    ".html", ".htm", ".tex", ".yaml", ".yml", ".py"
}
TENTATIVE_CLAIMS = {"interpretation", "proposed_mechanism"}
SECTION_COLORS = {
    "problem": "#875A9B",
    "method": "#0072B2",
    "result": "#D55E00",
    "conclusion": "#008B72"
}
SECTION_FILLS = {
    "problem": "#FAF6FC",
    "method": "#F2F8FC",
    "result": "#FEF7F2",
    "conclusion": "#F1FAF7"
}
RELATION_STYLES = {
    "sequence": {"color": "#4B5563", "width": 2.4, "marker": "arrow", "label": "Sequence / next step"},
    "causal": {"color": "#0072B2", "width": 2.8, "marker": "arrow", "label": "Causal relation"},
    "inhibition": {"color": "#D55E00", "width": 2.8, "marker": "bar", "label": "Inhibition"},
    "association": {"color": "#606A78", "width": 2.2, "marker": "none", "label": "Association; no direction"}
}
TRACE_STYLE = {"color": "#64748B", "width": 1.5, "dash": "3 4"}
ENCODING_TRACK = "#E2E8F0"
NUMERIC_VALUE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")


class CommandError(Exception):
    def __init__(self, message: str, code: int = 2, kind: str = "specification",
                 error_code: str = "COMMAND_FAILURE"):
        super().__init__(message)
        self.code = code
        self.kind = kind
        self.error_code = error_code


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def reject_json_constant(value: str) -> None:
    raise ValueError("non-finite JSON number is not allowed: " + value)


def unique_object(pairs: Sequence[Tuple[str, Any]]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key: " + key)
        result[key] = value
    return result


def read_json(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise CommandError("JSON input does not exist: " + str(path), 2, "missing_source", "JSON_MISSING")
    except (OSError, UnicodeError) as exc:
        raise CommandError("Cannot read UTF-8 JSON " + str(path) + ": " + str(exc), 3, "tool_failure", "JSON_UNREADABLE")
    try:
        return json.loads(text, object_pairs_hook=unique_object, parse_constant=reject_json_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise CommandError("Invalid JSON " + str(path) + ": " + str(exc), 2, "specification", "JSON_INVALID")


def fmt(value: float) -> str:
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return ("%.4f" % value).rstrip("0").rstrip(".")


def qname(local: str) -> str:
    return "{%s}%s" % (SVG_NS, local)


def sub(parent: ET.Element, tag: str, **attributes: Any) -> ET.Element:
    clean: Dict[str, str] = {}
    for key, value in attributes.items():
        if value is None:
            continue
        name = key.rstrip("_").replace("__", ":").replace("_", "-")
        if name.startswith("inkscape:"):
            name = "{%s}%s" % (INKSCAPE_NS, name.split(":", 1)[1])
        clean[name] = str(value)
    return ET.SubElement(parent, qname(tag), clean)


# The local validator covers every keyword used by the bundled schema. It never
# downloads $schema/$ref and deliberately rejects non-local references.
def type_matches(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return False


def resolve_local_ref(root: Dict[str, Any], reference: str) -> Dict[str, Any]:
    if not reference.startswith("#/"):
        raise ValueError("Only local JSON Schema references are supported: " + reference)
    target: Any = root
    for token in reference[2:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        target = target[token]
    if not isinstance(target, dict):
        raise ValueError("Schema reference does not identify an object: " + reference)
    return target


def schema_errors(instance: Any, schema: Dict[str, Any], root: Dict[str, Any],
                  path: str = "$", depth: int = 0) -> List[Dict[str, str]]:
    if depth > 80:
        return [{"code": "SCHEMA_DEPTH", "path": path, "message": "Schema nesting exceeds 80 levels.", "kind": "specification"}]
    errors: List[Dict[str, str]] = []
    if "$ref" in schema:
        try:
            target = resolve_local_ref(root, schema["$ref"])
        except (KeyError, ValueError, TypeError) as exc:
            return [{"code": "SCHEMA_RESOURCE", "path": path, "message": str(exc), "kind": "tool_failure"}]
        return schema_errors(instance, target, root, path, depth + 1)
    if "type" in schema:
        expected = schema["type"]
        expected_types = expected if isinstance(expected, list) else [expected]
        if not any(type_matches(instance, item) for item in expected_types):
            return [{"code": "SCHEMA_TYPE", "path": path,
                     "message": "Expected " + ", ".join(expected_types) + ".", "kind": "specification"}]
    if "const" in schema and instance != schema["const"]:
        errors.append({"code": "SCHEMA_CONST", "path": path,
                       "message": "Expected constant " + repr(schema["const"]) + ".", "kind": "specification"})
    if "enum" in schema and instance not in schema["enum"]:
        errors.append({"code": "SCHEMA_ENUM", "path": path,
                       "message": "Allowed values: " + ", ".join(map(str, schema["enum"])) + ".", "kind": "specification"})
    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                errors.append({"code": "SCHEMA_REQUIRED", "path": path,
                               "message": "Missing required property: " + key, "kind": "specification"})
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for key in instance:
                if key not in properties:
                    errors.append({"code": "SCHEMA_ADDITIONAL_PROPERTY", "path": path + "." + str(key),
                                   "message": "Unknown property; use only declared fields.", "kind": "specification"})
        for key, child in instance.items():
            if key in properties:
                errors.extend(schema_errors(child, properties[key], root, path + "." + str(key), depth + 1))
    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append({"code": "SCHEMA_MIN_ITEMS", "path": path,
                           "message": "Need at least %d items." % schema["minItems"], "kind": "specification"})
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append({"code": "SCHEMA_MAX_ITEMS", "path": path,
                           "message": "Allow at most %d items." % schema["maxItems"], "kind": "specification"})
        if "items" in schema:
            for index, child in enumerate(instance):
                errors.extend(schema_errors(child, schema["items"], root, "%s[%d]" % (path, index), depth + 1))
    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append({"code": "SCHEMA_MIN_LENGTH", "path": path,
                           "message": "Text is shorter than %d characters." % schema["minLength"], "kind": "specification"})
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            errors.append({"code": "SCHEMA_MAX_LENGTH", "path": path,
                           "message": "Text exceeds %d characters; preserve the finding in concise sourced wording." % schema["maxLength"], "kind": "specification"})
        if "pattern" in schema and re.search(schema["pattern"], instance) is None:
            errors.append({"code": "SCHEMA_PATTERN", "path": path,
                           "message": "Text does not match " + schema["pattern"] + ".", "kind": "specification"})
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append({"code": "SCHEMA_MINIMUM", "path": path,
                           "message": "Number is below %s." % schema["minimum"], "kind": "specification"})
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append({"code": "SCHEMA_MAXIMUM", "path": path,
                           "message": "Number is above %s." % schema["maximum"], "kind": "specification"})
        if "exclusiveMinimum" in schema and instance <= schema["exclusiveMinimum"]:
            errors.append({"code": "SCHEMA_EXCLUSIVE_MINIMUM", "path": path,
                           "message": "Number must be greater than %s." % schema["exclusiveMinimum"], "kind": "specification"})
    return errors


def error(code: str, path: str, message: str, kind: str = "specification") -> Dict[str, str]:
    return {"code": code, "path": path, "message": message, "kind": kind}


def locator_text(evidence: Dict[str, Any]) -> str:
    parts = ["source_id=" + evidence["source_id"]]
    for key in ("page", "section", "lines", "paragraph", "figure", "panel", "table", "cell", "svg_id"):
        if key in evidence:
            parts.append(key + "=" + str(evidence[key]))
    return "; ".join(parts)


def collect_ledger(spec: Dict[str, Any]) -> List[Dict[str, Any]]:
    ledger: List[Dict[str, Any]] = []

    def add(element_id: str, kind: str, claim_type: Optional[str], evidence: Dict[str, Any], role: str) -> None:
        ledger.append({"element_id": element_id, "element_kind": kind, "claim_type": claim_type,
                       "role": role, "source_id": evidence["source_id"],
                       "locator": locator_text(evidence), "evidence": copy.deepcopy(evidence)})

    message = spec["central_message"]
    add(message["id"], "central_message", message["claim_type"], message["evidence"], "central_message")
    add(spec["figure"]["id"] + ".scope", "scope_and_qualifiers", None, spec["scope"]["evidence"], "scope")
    for section in spec["sections"]:
        add(section["id"] + ".summary", "section_summary", section["kind"], section["evidence"], "narrative_section")
    for link in spec.get("conclusion_links", []):
        add(link["id"], "conclusion_link", None, link["evidence"], "conclusion_evidence_chain_" + link["kind"])
    for encoding in spec.get("encodings", []):
        add(encoding["id"], "data_encoding", None, encoding["evidence"], "encoding_title_and_section")
        add(encoding["id"] + ".scale", "encoding_scale", None, encoding["scale"]["evidence"], "axis_minimum_maximum_unit")
        for item in encoding["items"]:
            add(item["id"], "encoded_value", None, item["evidence"], "exact_value_unit_to_bar_length")
    for entity in spec["entities"]:
        add(entity["id"], "entity", entity["claim_type"], entity["evidence"], "entity_label_and_qualifier")
    for relation in spec["relations"]:
        add(relation["id"], "relation", relation["claim_type"], relation["evidence"], "direction_semantics_and_label")
    for callout in spec["callouts"]:
        add(callout["id"], "quantitative_callout", callout["claim_type"], callout["evidence"], "value_unit_comparison")
    for scale in spec.get("scale_bars", []):
        add(scale["id"], "scale_bar", None, scale["evidence"], "scale_label")
    return ledger


def normalized_text(value: str) -> str:
    return " ".join(value.split())


def parse_line_range(value: str) -> Optional[Tuple[int, int]]:
    match = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+))?\s*", value or "")
    if not match:
        return None
    start = int(match.group(1))
    end = int(match.group(2)) if match.group(2) else start
    if start < 1 or end < start:
        return None
    return start, end


def check_line_locators(ledger: List[Dict[str, Any]], resolved_files: Dict[str, Path],
                        text_cache: Dict[str, str]
                        ) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]]]:
    """Verify that a declared line range actually contains the quote (text sources)."""
    records: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []
    lines_cache: Dict[str, Optional[List[str]]] = {}
    for entry in ledger:
        evidence = entry["evidence"]
        source_id = evidence["source_id"]
        raw_lines = evidence.get("lines")
        if not isinstance(raw_lines, str):
            continue
        resolved = resolved_files.get(source_id)
        if resolved is None:
            records.append({"element_id": entry["element_id"], "lines": raw_lines,
                            "line_check": "not_run_source_unavailable"})
            continue
        if resolved.suffix.lower() not in TEXT_SUFFIXES:
            records.append({"element_id": entry["element_id"], "lines": raw_lines,
                            "line_check": "not_run_nontext_source"})
            continue
        if source_id not in lines_cache:
            cached = text_cache.get(source_id)
            if cached is None:
                lines_cache[source_id] = None  # unreadable was already reported
                continue
            try:
                lines_cache[source_id] = cached.splitlines()
            except (OSError, UnicodeError) as exc:
                lines_cache[source_id] = None
                errors.append(error("SOURCE_UNREADABLE", source_id, str(exc), "tool_failure"))
        file_lines = lines_cache[source_id]
        if file_lines is None:
            continue
        window = parse_line_range(raw_lines)
        if window is None:
            errors.append(error("LINES_FORMAT_INVALID", entry["element_id"],
                                "lines must be positive 1-based 'N' or ascending 'N-M' line numbers, got " + repr(raw_lines)))
            continue
        start, end = window
        if start > len(file_lines) or end > len(file_lines):
            errors.append(error("LINES_OUT_OF_RANGE", entry["element_id"],
                                "lines %s is outside the 1..%d range of %s." % (raw_lines, len(file_lines), resolved.name)))
            continue
        quote = normalized_text(evidence["quote"])
        window_text = normalized_text(" ".join(file_lines[start - 1:end]))
        full_text = normalized_text(" ".join(file_lines))
        if quote and quote in window_text:
            records.append({"element_id": entry["element_id"], "lines": raw_lines, "line_check": "passed"})
        elif quote and quote in full_text:
            records.append({"element_id": entry["element_id"], "lines": raw_lines, "line_check": "failed"})
            errors.append(error("LINE_LOCATOR_MISMATCH", entry["element_id"],
                                "The quote exists in %s but not at declared lines %s; correct the locator so reviewers can find it." % (resolved.name, raw_lines),
                                "source_mismatch"))
        else:
            records.append({"element_id": entry["element_id"], "lines": raw_lines,
                            "line_check": "not_run_quote_mismatch"})
    return records, errors


def check_sources(spec: Dict[str, Any], ledger: List[Dict[str, Any]], source_root: Path
                  ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, str]]]:
    records: List[Dict[str, Any]] = []
    quote_checks: Dict[Tuple[str, str], Dict[str, Any]] = {}
    errors: List[Dict[str, str]] = []
    source_map: Dict[str, Dict[str, Any]] = {}
    resolved_files: Dict[str, Path] = {}
    text_cache: Dict[str, str] = {}
    for source in spec["sources"]:
        source_id = source["id"]
        if source_id in source_map:
            continue
        source_map[source_id] = source
        record: Dict[str, Any] = {"source_id": source_id, "file": source["file"],
                                  "declared_sha256": source["sha256"],
                                  "version": source.get("version"), "kind": source.get("kind", "other")}
        records.append(record)
        if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", source["file"]):
            record.update(exists=False, status="failed")
            errors.append(error("EXTERNAL_SOURCE_PROHIBITED", source_id,
                                "Use the actual local source file; network retrieval is prohibited.", "missing_evidence"))
            continue
        candidate = Path(source["file"])
        resolved = candidate if candidate.is_absolute() else source_root / candidate
        try:
            resolved = resolved.resolve()
        except OSError as exc:
            record.update(exists=False, status="failed")
            errors.append(error("SOURCE_PATH_FAILURE", source_id, str(exc), "tool_failure"))
            continue
        record["resolved_file"] = str(resolved)
        if not resolved.is_file():
            record.update(exists=False, status="failed")
            errors.append(error("SOURCE_MISSING", source_id,
                                "Declared evidence source is missing: " + str(resolved), "missing_evidence"))
            continue
        record["exists"] = True
        resolved_files[source_id] = resolved
        try:
            actual = sha256_file(resolved)
            record["actual_sha256"] = actual
            if actual != source["sha256"]:
                record["status"] = "failed"
                errors.append(error("SOURCE_VERSION_MISMATCH", source_id,
                                    "Declared SHA-256 does not match the actual source version; re-read and re-hash the real file.",
                                    "source_mismatch"))
            else:
                record["status"] = "hash_verified"
            if resolved.suffix.lower() in TEXT_SUFFIXES:
                text_cache[source_id] = resolved.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            record["status"] = "failed"
            errors.append(error("SOURCE_UNREADABLE", source_id, str(exc), "tool_failure"))
    for entry in ledger:
        evidence = entry["evidence"]
        source_id = evidence["source_id"]
        key = (source_id, evidence["quote"])
        if key in quote_checks or source_id not in source_map:
            continue
        record: Dict[str, Any] = {"source_id": source_id, "quote": evidence["quote"],
                                  "example_locator": entry["locator"]}
        quote_checks[key] = record
        resolved = resolved_files.get(source_id)
        if resolved is None:
            record["quote_check"] = "not_run_source_unavailable"
            continue
        if resolved.suffix.lower() not in TEXT_SUFFIXES:
            record["quote_check"] = "not_run_nontext_source"
            record["verification_note"] = "Existence/hash checked only; agent must inspect the actual PDF page, figure, or data region."
            continue
        content = text_cache.get(source_id)
        if content is None:
            record["quote_check"] = "not_run_source_unreadable"
            continue
        if normalized_text(evidence["quote"]) in normalized_text(content):
            record["quote_check"] = "passed"
        else:
            record["quote_check"] = "failed"
            errors.append(error("SOURCE_QUOTE_MISMATCH", entry["element_id"],
                                "Exact supporting quote was not found after whitespace normalization; correct the quote or omit the unsupported claim.",
                                "source_mismatch"))
    line_records, line_errors = check_line_locators(ledger, resolved_files, text_cache)
    by_element = {record["element_id"]: record["line_check"] for record in line_records}
    for entry in ledger:
        if entry["element_id"] in by_element:
            entry["line_check"] = by_element[entry["element_id"]]
    errors.extend(line_errors)
    return records, list(quote_checks.values()), errors


def display_width(text: str, font_size: float) -> float:
    units = 0.0
    for char in text:
        if char == "\t":
            units += 2.2
        elif unicodedata.east_asian_width(char) in ("W", "F"):
            units += 1.0
        else:
            units += 0.56
    return units * font_size


def wrap_text(text: str, max_width: float, font_size: float) -> List[str]:
    if max_width <= 0:
        return [text]
    lines: List[str] = []
    for paragraph in text.split("\n"):
        remaining = paragraph.strip()
        if not remaining:
            lines.append("")
            continue
        while remaining:
            if display_width(remaining, font_size) <= max_width:
                lines.append(remaining)
                break
            cut = 0
            last_space = -1
            for index, char in enumerate(remaining):
                if char.isspace():
                    last_space = index
                if display_width(remaining[:index + 1], font_size) > max_width:
                    cut = last_space if last_space > 0 else max(1, index)
                    break
            if cut <= 0:
                cut = 1
            lines.append(remaining[:cut].strip())
            remaining = remaining[cut:].strip()
    return lines


def all_evidence_objects(spec: Dict[str, Any]) -> Iterable[Tuple[str, Dict[str, Any]]]:
    yield spec["central_message"]["id"], spec["central_message"]["evidence"]
    yield spec["figure"]["id"] + ".scope", spec["scope"]["evidence"]
    for section in spec["sections"]:
        yield section["id"] + ".summary", section["evidence"]
    for link in spec.get("conclusion_links", []):
        yield link["id"], link["evidence"]
    for encoding in spec.get("encodings", []):
        yield encoding["id"], encoding["evidence"]
        yield encoding["id"] + ".scale", encoding["scale"]["evidence"]
        for item in encoding["items"]:
            yield item["id"], item["evidence"]
    for collection in ("entities", "relations", "callouts", "scale_bars"):
        for item in spec.get(collection, []):
            yield item["id"], item["evidence"]


def card_text_metrics(item: Dict[str, Any], kind: str, section_kind: str, card_width: float,
                      base: float) -> Dict[str, Any]:
    small = base * 0.78
    primary = item.get("primary") is True
    tentative = item["claim_type"] in TENTATIVE_CLAIMS
    shape = item.get("shape", "rounded") if kind == "entity" else "rounded"
    usable = card_width - 24
    if shape == "ellipse":
        usable = card_width * 0.78 - 20
    metrics: Dict[str, Any] = {"kind": kind, "shape": shape, "primary": primary,
                               "tentative": tentative, "small_font": small,
                               "section_kind": section_kind}
    height = 12.0
    if primary:
        height += small * 1.35
    if tentative:
        height += small * 1.35
    if kind == "entity":
        # A primary entity gets a real type-size hierarchy, not only a colored
        # border. This remains deterministic and is included in overflow checks.
        label_size = base * (1.12 if primary else 0.95)
        label_lines = wrap_text(item["label"], usable, label_size)
        qualifier_lines = wrap_text(item.get("qualifier", ""), usable, small) if item.get("qualifier") else []
        metrics.update(label_font=label_size, label_lines=label_lines, qualifier_lines=qualifier_lines)
        height += len(label_lines) * label_size * 1.16
        if qualifier_lines:
            height += 4 + len(qualifier_lines) * small * 1.16
    else:
        label_lines = wrap_text(item["label"], usable, base * 0.82)
        value_text = item["value"] + ((" " + item["unit"]) if "unit" in item else "")
        value_font = base * (1.5 if primary else 1.35)
        comparison_lines = wrap_text(item.get("comparison", ""), usable, small) if item.get("comparison") else []
        qualifier_lines = wrap_text(item.get("qualifier", ""), usable, small) if item.get("qualifier") else []
        metrics.update(label_font=base * 0.82, label_lines=label_lines, value_text=value_text,
                       value_font=value_font, comparison_lines=comparison_lines,
                       qualifier_lines=qualifier_lines)
        height += len(label_lines) * base * 0.82 * 1.14 + value_font * 1.18
        if comparison_lines:
            height += 3 + len(comparison_lines) * small * 1.14
        if qualifier_lines:
            height += 3 + len(qualifier_lines) * small * 1.14
    metrics["height"] = max(74.0, height + 12)
    return metrics


def analyze(spec: Dict[str, Any]) -> Tuple[List[Dict[str, str]], List[Dict[str, str]], Dict[str, Any]]:
    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []
    figure = spec["figure"]
    base = figure.get("base_font_size", 22)
    source_ids = [source["id"] for source in spec["sources"]]
    sections = spec["sections"]
    entities = spec["entities"]
    relations = spec["relations"]
    callouts = spec["callouts"]
    scales = spec.get("scale_bars", [])
    traces = spec.get("conclusion_links", [])
    encodings = spec.get("encodings", [])
    input_ids = ([figure["id"], spec["central_message"]["id"]] + source_ids +
                 [item["id"] for item in sections + entities + relations + callouts + scales] +
                 [item["id"] for item in traces] +
                 [item["id"] for encoding in encodings for item in [encoding] + encoding["items"]])
    duplicates = sorted({item for item in input_ids if input_ids.count(item) > 1})
    for identifier in duplicates:
        errors.append(error("DUPLICATE_ID", identifier, "IDs must be globally unique and stable across revisions."))
    source_map = {source["id"]: source for source in spec["sources"]}
    for element_id, evidence in all_evidence_objects(spec):
        if evidence["source_id"] not in source_map:
            errors.append(error("UNKNOWN_SOURCE_ID", element_id,
                                "Evidence references undeclared source ID: " + evidence["source_id"], "missing_evidence"))
        locators = [key for key in ("page", "section", "lines", "paragraph", "figure", "panel", "table", "cell", "svg_id")
                    if key in evidence]
        if not locators:
            errors.append(error("LOCATOR_REQUIRED", element_id,
                                "Evidence needs at least one precise page/section/line/figure/panel/table/cell/SVG locator.",
                                "missing_evidence"))
        if "table" in evidence and "cell" not in evidence:
            errors.append(error("CELL_REQUIRED", element_id, "A table locator must include a precise cell.", "missing_evidence"))
    section_map = {section["id"]: section for section in sections}
    kinds = [section["kind"] for section in sections]
    orders = [section["order"] for section in sections]
    if set(kinds) != {"problem", "method", "result", "conclusion"} or len(set(kinds)) != 4:
        errors.append(error("NARRATIVE_SECTIONS_INVALID", "$.sections",
                            "Declare exactly one problem, method, result, and conclusion section."))
    if sorted(orders) != [1, 2, 3, 4]:
        errors.append(error("SECTION_ORDER_INVALID", "$.sections", "Section orders must be exactly 1, 2, 3, 4 without duplication."))
    expected_order = ["problem", "method", "result", "conclusion"]
    ordered_sections = sorted(sections, key=lambda item: item["order"])
    if [section["kind"] for section in ordered_sections] != expected_order:
        errors.append(error("NARRATIVE_SEQUENCE_INVALID", "$.sections",
                            "The visual sequence must be problem → method → result → conclusion."))
    for entity in entities:
        if entity["section_id"] not in section_map:
            errors.append(error("UNKNOWN_SECTION", entity["id"], "Entity section_id is not declared: " + entity["section_id"]))
    for callout in callouts:
        if callout["section_id"] not in section_map:
            errors.append(error("UNKNOWN_SECTION", callout["id"], "Callout section_id is not declared: " + callout["section_id"]))
        if not callout["value"].strip():
            errors.append(error("CALLOUT_VALUE_EMPTY", callout["id"], "Quantitative value cannot be whitespace."))
        if "unit" in callout and callout.get("unitless") is True:
            errors.append(error("UNIT_CONTRADICTION", callout["id"], "Do not set unitless=true when a unit is displayed."))
        if "unit" not in callout and callout.get("unitless") is not True:
            errors.append(error("UNIT_REQUIRED", callout["id"],
                                "Supply the exact source unit, or explicitly set unitless=true for a genuinely unitless value.",
                                "missing_evidence"))
    for scale in scales:
        if scale["section_id"] not in section_map:
            errors.append(error("UNKNOWN_SECTION", scale["id"], "Scale-bar section_id is not declared."))
    primary = [item for item in entities + callouts if item.get("primary") is True]
    if len(primary) != 1:
        errors.append(error("PRIMARY_FINDING_COUNT", "$",
                            "Exactly one entity or quantitative callout must be marked primary; found %d." % len(primary)))
    else:
        main = primary[0]
        section = section_map.get(main["section_id"])
        if not section or section["kind"] != "result":
            errors.append(error("PRIMARY_FINDING_SECTION", main["id"], "The single primary finding must be in the result section."))
        if main["claim_type"] not in ("observed_result", "interpretation", "proposed_mechanism"):
            errors.append(error("PRIMARY_FINDING_CLAIM", main["id"],
                                "Primary finding must be an observed result, interpretation, or proposed mechanism, not context/method/conclusion."))
    message = spec["central_message"]
    if message["claim_type"] in ("context", "method"):
        errors.append(error("CENTRAL_MESSAGE_CLAIM", message["id"],
                            "Central message must communicate a result/interpretation/proposal/conclusion, not merely context or method."))
    if primary and message["claim_type"] == "observed_result" and primary[0]["claim_type"] in TENTATIVE_CLAIMS:
        warnings.append(error("CENTRAL_PRIMARY_STATUS_DIFFERS", message["id"],
                              "Central message is marked observed while the primary finding is proposed/inferred; verify that this is intentional."))
    entity_map = {entity["id"]: entity for entity in entities}
    seen_relations: Dict[Tuple[str, str, str, str], str] = {}
    for relation in relations:
        if relation["from"] not in entity_map or relation["to"] not in entity_map:
            errors.append(error("UNKNOWN_RELATION_ENDPOINT", relation["id"],
                                "Both from/to must be declared entity IDs; callouts, sections, and scale bars are not relation endpoints."))
            continue
        if relation["from"] == relation["to"]:
            errors.append(error("SELF_LOOP_UNSUPPORTED", relation["id"],
                                "Self-loops are not supported; use an explicit sourced intermediary or revise the claim."))
        if relation["semantics"] in ("causal", "inhibition") and relation["claim_type"] in ("context", "method", "conclusion"):
            errors.append(error("RELATION_CLAIM_MISMATCH", relation["id"],
                                "Causal/inhibition marks require observed_result, interpretation, or proposed_mechanism status; use sequence for a method step."))
        for point in relation.get("waypoints", []):
            if point["x"] > figure["width"] or point["y"] > figure["height"]:
                errors.append(error("WAYPOINT_OUTSIDE_CANVAS", relation["id"], "Every relation waypoint must lie inside the canvas."))
        key = (relation["from"], relation["to"], relation["semantics"], relation["claim_type"])
        if key in seen_relations:
            warnings.append(error("DUPLICATE_RELATION_OVERLAP", relation["id"],
                                  "This duplicates the route and encoding of " + seen_relations[key] + "; remove it or provide distinct sourced routing."))
        seen_relations[key] = relation["id"]

    # Conclusion-to-evidence links are a review chain, not a fifth scientific
    # relation type. They never add arrows or upgrade a proposed mechanism.
    narrative_items = {item["id"]: item for item in entities + callouts}
    traced_conclusions = set()
    seen_traces = set()
    for link in traces:
        source = narrative_items.get(link["from"])
        target = narrative_items.get(link["to"])
        if source is None or target is None:
            errors.append(error("CONCLUSION_LINK_ENDPOINT_UNKNOWN", link["id"],
                                "Both from/to must be declared entity or callout IDs."))
            continue
        source_section = section_map.get(source["section_id"], {})
        target_section = section_map.get(target["section_id"], {})
        if target_section.get("kind") != "conclusion":
            errors.append(error("CONCLUSION_LINK_TARGET_SECTION", link["id"],
                                "The to endpoint must belong to the conclusion section."))
        if source_section.get("kind") == "conclusion":
            errors.append(error("CONCLUSION_LINK_SOURCE_SECTION", link["id"],
                                "Evidence must come from problem/method/result, not another conclusion card."))
        if link["from"] == link["to"]:
            errors.append(error("CONCLUSION_LINK_SELF", link["id"], "A conclusion cannot support itself."))
        traced_conclusions.add(link["to"])
        key = (link["from"], link["to"], link["kind"])
        if key in seen_traces:
            warnings.append(error("DUPLICATE_CONCLUSION_LINK", link["id"], "Duplicate evidence-chain route; remove it."))
        seen_traces.add(key)
    for item in entities + callouts:
        if section_map.get(item["section_id"], {}).get("kind") == "conclusion" and item["id"] not in traced_conclusions:
            warnings.append(error("CONCLUSION_EVIDENCE_UNMAPPED", item["id"],
                                  "Conclusion card has no conclusion_links evidence chain; add supports/qualifies/limits links or justify the omission in review."))

    # Numeric bars map only declared values onto a declared, sourced axis. The
    # original strings remain visible; the float is used solely for SVG length.
    encoding_values: Dict[str, List[Dict[str, Any]]] = {}
    for encoding in encodings:
        if encoding["section_id"] not in section_map:
            errors.append(error("UNKNOWN_SECTION", encoding["id"], "Encoding section_id is not declared."))
        scale = encoding["scale"]
        if not NUMERIC_VALUE.fullmatch(scale["min"].strip()) or not NUMERIC_VALUE.fullmatch(scale["max"].strip()):
            errors.append(error("ENCODING_SCALE_NOT_NUMERIC", encoding["id"], "Axis min/max must be exact finite decimal strings."))
            continue
        axis_min, axis_max = float(scale["min"]), float(scale["max"])
        if not math.isfinite(axis_min) or not math.isfinite(axis_max) or axis_min >= axis_max:
            errors.append(error("ENCODING_SCALE_INVALID", encoding["id"], "Axis min/max must be finite and min < max."))
            continue
        parsed_items: List[Dict[str, Any]] = []
        for item in encoding["items"]:
            if item["unit"] != scale["unit"]:
                errors.append(error("ENCODING_UNIT_MISMATCH", item["id"],
                                    "Every bar and its axis must use the exact same unit; convert in the reviewed source model, never silently."))
            if not NUMERIC_VALUE.fullmatch(item["value"].strip()):
                errors.append(error("ENCODING_VALUE_NOT_NUMERIC", item["id"],
                                    "A proportional bar needs one exact decimal value; use a callout for ranges or non-numeric results."))
                continue
            number = float(item["value"])
            if not math.isfinite(number) or number < axis_min or number > axis_max:
                errors.append(error("ENCODING_VALUE_OUTSIDE_AXIS", item["id"],
                                    "Declared value must lie inside the declared axis; correct the sourced scale, never clamp or fabricate."))
                continue
            fraction = (number - axis_min) / (axis_max - axis_min)
            parsed_items.append({"id": item["id"], "value": number, "fraction": fraction})
        encoding_values[encoding["id"]] = parsed_items
    for section in sections:
        count = sum(item["section_id"] == section["id"] for item in entities + callouts)
        if count > 6:
            errors.append(error("SECTION_DENSITY", section["id"],
                                "Section has %d cards; at most 6 are allowed. Move detail to the caption/source ledger rather than shrinking text." % count))
    if errors:
        return errors, warnings, {}

    # Legend rows are generated from exactly the used relation/claim encodings.
    used_relation_keys: List[Tuple[str, bool]] = []
    for relation in relations:
        key = (relation["semantics"], relation["claim_type"] in TENTATIVE_CLAIMS)
        if key not in used_relation_keys:
            used_relation_keys.append(key)
    tentative_used = any(item["claim_type"] in TENTATIVE_CLAIMS
                         for item in [message] + entities + relations + callouts)
    right_rows = ["Numbered panels: reading order", "Solid: source-reported content"]
    if tentative_used:
        right_rows.append("Dashed: interpretation / proposed mechanism")
    if traces:
        right_rows.append("Thin grey dash: conclusion evidence trace")
    if encodings:
        right_rows.append("Bars: exact values on the labelled axis")
    legend_row_count = max(1, len(used_relation_keys), len(right_rows))
    legend_row_height = base * 1.18
    legend_height = 44 + legend_row_count * legend_row_height
    width, height = figure["width"], figure["height"]
    margin = max(24.0, width * 0.02)
    gap = max(14.0, width * 0.012)
    central_size = base * 1.32
    scope_size = base * 0.78
    central_lines = wrap_text(message["text"], width - 2 * margin - 32, central_size)
    scope_display = "Scope: " + spec["scope"]["text"]
    scope_lines = wrap_text(scope_display, width - 2 * margin - 32, scope_size)
    if len(central_lines) > 3:
        errors.append(error("CENTRAL_MESSAGE_OVERFLOW", message["id"],
                            "Central message needs %d lines; shorten to at most 3 without deleting scope qualifiers." % len(central_lines)))
    if len(scope_lines) > 4:
        errors.append(error("SCOPE_OVERFLOW", figure["id"] + ".scope",
                            "Scope/qualifiers need %d lines; use concise exact scope, not a second abstract." % len(scope_lines)))
    header_height = (base * 2.2 + len(central_lines) * central_size * 1.14 +
                     base * 0.35 + len(scope_lines) * scope_size * 1.18 + base * 0.65)
    section_top = margin + header_height + 16
    section_bottom = height - margin - legend_height - 16
    available_height = section_bottom - section_top
    if available_height < 250:
        errors.append(error("CANVAS_TOO_SHORT", figure["id"],
                            "Only %s user units remain for narrative sections; enlarge height instead of shrinking fonts." % fmt(available_height)))
        return errors, warnings, {}
    direction = figure["reading_direction"]
    section_boxes: Dict[str, Dict[str, Any]] = {}
    if direction == "left_to_right":
        # The result is the visual destination, so it receives a modest fixed
        # space preference. The numbered reading sequence remains unchanged.
        weights = [1.12 if section["kind"] == "result" else 1.0 for section in ordered_sections]
        unit_width = (width - 2 * margin - 3 * gap) / sum(weights)
        cursor_x = margin
        for index, section in enumerate(ordered_sections):
            section_width = unit_width * weights[index]
            if section_width < 150:
                errors.append(error("CANVAS_TOO_NARROW", section["id"], "Every reading column needs at least 150 user units; enlarge the canvas."))
            section_boxes[section["id"]] = {
                "x": cursor_x, "y": section_top,
                "width": section_width, "height": available_height,
                "columns": 1, "kind": section["kind"], "order": section["order"],
                "space_weight": weights[index]
            }
            cursor_x += section_width + gap
    else:
        weights = [1.08 if section["kind"] == "result" else 1.0 for section in ordered_sections]
        unit_height = (available_height - 3 * gap) / sum(weights)
        cursor_y_section = section_top
        for index, section in enumerate(ordered_sections):
            section_height = unit_height * weights[index]
            if section_height < 190:
                errors.append(error("CANVAS_TOO_SHORT", section["id"], "Every reading row needs at least 190 user units; enlarge the canvas."))
            section_boxes[section["id"]] = {
                "x": margin, "y": cursor_y_section,
                "width": width - 2 * margin, "height": section_height,
                "columns": 2, "kind": section["kind"], "order": section["order"],
                "space_weight": weights[index]
            }
            cursor_y_section += section_height + gap
    cards: Dict[str, Dict[str, Any]] = {}
    section_layouts: List[Dict[str, Any]] = []
    encoding_layouts: List[Dict[str, Any]] = []
    for section in ordered_sections:
        box = section_boxes[section["id"]]
        title_size = base * 1.05
        if len(wrap_text(section["title"], box["width"] - 24, title_size)) != 1:
            errors.append(error("SECTION_TITLE_OVERFLOW", section["id"], "Section title must fit one line."))
        summary_size = base * 0.82
        summary_lines = wrap_text(section["summary"], box["width"] - 24, summary_size)
        if len(summary_lines) > 4:
            errors.append(error("SECTION_SUMMARY_OVERFLOW", section["id"],
                                "Summary needs %d lines; retain only the sourced panel point and move detail to provenance." % len(summary_lines)))
        content_top = box["y"] + base * 2.15 + len(summary_lines) * summary_size * 1.18 + 12
        section_items = [item for item in entities + callouts if item["section_id"] == section["id"]]
        section_items.sort(key=lambda item: 0 if item.get("primary") is True else 1)  # stable; primary appears first
        columns = box["columns"]
        card_gap = 12.0
        card_width = (box["width"] - 24 - (columns - 1) * card_gap) / columns
        laid_out: List[Dict[str, Any]] = []
        for item in section_items:
            # Identity, not dict equality: entity and callout models are disjoint,
            # and stable IDs make the owning collection unambiguous.
            kind = "entity" if any(item is candidate for candidate in entities) else "callout"
            metrics = card_text_metrics(item, kind, section["kind"], card_width, base)
            if len(metrics["label_lines"]) > (5 if kind == "entity" else 3):
                errors.append(error("CARD_TEXT_TOO_LONG", item["id"], "Label wraps excessively; shorten while preserving exact scientific meaning."))
            if len(metrics["qualifier_lines"]) > 3:
                errors.append(error("QUALIFIER_TOO_LONG", item["id"], "Qualifier needs more than 3 lines; do not delete it—revise layout/wording."))
            if kind == "callout":
                if display_width(metrics["value_text"], metrics["value_font"]) > card_width - 24:
                    errors.append(error("CALLOUT_VALUE_OVERFLOW", item["id"], "Value plus unit must fit one line; enlarge the canvas/card."))
                if len(metrics["comparison_lines"]) > 3:
                    errors.append(error("COMPARISON_TOO_LONG", item["id"], "Comparison text exceeds 3 lines."))
            laid_out.append({"item": item, "metrics": metrics})
        cursor_y = content_top
        row: List[Dict[str, Any]] = []
        row_height = 0.0
        for index, card in enumerate(laid_out):
            column = index % columns
            if column == 0 and row:
                cursor_y += row_height + card_gap
                row = []
                row_height = 0.0
            x = box["x"] + 12 + column * (card_width + card_gap)
            card_box = {"id": card["item"]["id"], "x": x, "y": cursor_y,
                        "width": card_width, "height": card["metrics"]["height"], **card["metrics"]}
            cards[card["item"]["id"]] = card_box
            row.append(card_box)
            row_height = max(row_height, card_box["height"])
        if row:
            cursor_y += row_height
        for encoding in [item for item in encodings if item["section_id"] == section["id"]]:
            small = base * 0.78
            block_x = box["x"] + 12
            block_width = box["width"] - 24
            block_y = cursor_y + 10
            title_lines = wrap_text(encoding["title"], block_width, base * 0.82)
            if len(title_lines) > 2:
                errors.append(error("ENCODING_TITLE_OVERFLOW", encoding["id"], "Encoding title needs more than two lines; shorten the sourced label."))
            label_width = block_width * 0.40
            value_texts = [item["value"] + " " + item["unit"] for item in encoding["items"]]
            value_width = max(display_width(text, small) for text in value_texts) + 10
            track_left = block_x + label_width
            track_right = block_x + block_width - value_width
            track_width = track_right - track_left
            if track_width < 40:
                errors.append(error("ENCODING_TRACK_TOO_NARROW", encoding["id"], "No room remains for honest proportional bars; enlarge the section or shorten labels."))
            title_height = len(title_lines) * base * 0.82 * 1.16
            rows_start = block_y + title_height + 8
            row_step = base * 1.08
            rows = []
            for index, (item, parsed, value_text) in enumerate(zip(encoding["items"], encoding_values[encoding["id"]], value_texts)):
                if display_width(item["label"], small) > label_width - 6:
                    errors.append(error("ENCODING_LABEL_OVERFLOW", item["id"], "Bar label exceeds its column; shorten it without changing the entity identity."))
                row_y = rows_start + index * row_step
                bar_width = max(0.0, parsed["fraction"] * track_width)
                rows.append({"id": item["id"], "label": item["label"], "value_text": value_text,
                             "y": row_y, "fraction": parsed["fraction"], "bar_width": bar_width})
            axis_y = rows_start + len(rows) * row_step + 2
            min_label = encoding["scale"]["min"] + " " + encoding["scale"]["unit"]
            max_label = encoding["scale"]["max"] + " " + encoding["scale"]["unit"]
            if display_width(min_label, small) + display_width(max_label, small) + 12 > track_width:
                errors.append(error("ENCODING_AXIS_LABEL_OVERLAP", encoding["id"], "Axis endpoint labels overlap; enlarge the track or use concise exact decimal strings."))
            block_height = axis_y + small * 1.55 - block_y + 8
            encoding_layouts.append({"id": encoding["id"], "section_id": section["id"],
                                     "box": {"x": block_x, "y": block_y, "width": block_width, "height": block_height},
                                     "title_lines": title_lines, "title_font": base * 0.82, "small_font": small,
                                     "rows": rows, "track_left": track_left, "track_right": track_right,
                                     "track_width": track_width, "axis_y": axis_y,
                                     "min_label": min_label, "max_label": max_label,
                                     "min": encoding["scale"]["min"], "max": encoding["scale"]["max"],
                                     "unit": encoding["scale"]["unit"]})
            cursor_y = block_y + block_height
        for scale in [item for item in scales if item["section_id"] == section["id"]]:
            scale_height = base * 1.35 + 12
            cursor_y += 10
            if scale["length"] > box["width"] - 48:
                errors.append(error("SCALE_BAR_TOO_LONG", scale["id"], "Scale-bar presentation length exceeds the section width."))
            if display_width(scale["label"], base * 0.78) > box["width"] - 48:
                errors.append(error("SCALE_LABEL_OVERFLOW", scale["id"], "Scale label does not fit its section."))
            scale_box = {"id": scale["id"], "x": box["x"] + 24, "y": cursor_y,
                         "length": scale["length"], "height": scale_height}
            cards[scale["id"]] = scale_box
            cursor_y += scale_height
        available_for_cards = box["y"] + box["height"] - content_top - 10
        used = cursor_y - content_top
        if used > available_for_cards + 1e-6:
            errors.append(error("SECTION_CONTENT_OVERFLOW", section["id"],
                                "Content needs about %s user units but %s remain; enlarge canvas or reduce sourced content, never truncate or shrink below the declared font." %
                                (fmt(used), fmt(available_for_cards))))
        elif used > 0 and available_for_cards > 0 and used / available_for_cards < 0.28:
            warnings.append(error("LAYOUT_SPARSE_SECTION", section["id"],
                                  "Only %s%% of the panel's content height is used; consider a smaller canvas or better balanced content, without inventing detail." %
                                  fmt(100 * used / available_for_cards)))
        section_layouts.append({"section_id": section["id"], "box": box, "summary_lines": summary_lines,
                                "summary_font": summary_size, "title_font": title_size,
                                "content_top": content_top, "content_used": used,
                                "content_fill_ratio": used / available_for_cards if available_for_cards > 0 else None,
                                "encoding_ids": [item["id"] for item in encoding_layouts if item["section_id"] == section["id"]]})
    if errors:
        return errors, warnings, {}

    # Route relations only after all card and encoding geometry is known.
    obstacle_boxes = {item_id: item for item_id, item in cards.items() if "width" in item}
    obstacle_boxes.update({item["id"]: item["box"] for item in encoding_layouts})
    relation_layouts: Dict[str, Dict[str, Any]] = {}
    for relation in relations:
        source_card = cards[relation["from"]]
        target_card = cards[relation["to"]]
        waypoints = [(point["x"], point["y"]) for point in relation.get("waypoints", [])]
        source_center = (source_card["x"] + source_card["width"] / 2, source_card["y"] + source_card["height"] / 2)
        target_center = (target_card["x"] + target_card["width"] / 2, target_card["y"] + target_card["height"] / 2)
        try:
            start = boundary(source_card, waypoints[0] if waypoints else target_center)
            end = boundary(target_card, waypoints[-1] if waypoints else source_center)
        except CommandError as exc:
            errors.append(error("AMBIGUOUS_RELATION_GEOMETRY", relation["id"], str(exc), "ambiguous_layout"))
            continue
        points = [start] + waypoints + [end]
        midpoint = polyline_midpoint(points)
        label_size = base * 0.78
        label_box = None
        if "label" in relation:
            label_width = display_width(relation["label"], label_size) + 12
            label_box = {"x": midpoint[0] - label_width / 2, "y": midpoint[1] - label_size,
                         "width": label_width, "height": label_size * 1.35}
            for card_id, card in obstacle_boxes.items():
                if card_id in (relation["from"], relation["to"]):
                    continue
                if boxes_overlap(label_box, card):
                    warnings.append(error("RELATION_LABEL_OVERLAP", relation["id"],
                                          "Label may overlap " + card_id + "; add sourced waypoints or revise layout."))
        relation_layouts[relation["id"]] = {"points": points, "midpoint": midpoint,
                                            "label_box": label_box, "label_font": label_size}
        for first, second in zip(points, points[1:]):
            for card_id, card in obstacle_boxes.items():
                if card_id in (relation["from"], relation["to"]):
                    continue
                if segment_intersects_rect(first, second, card):
                    warnings.append(error("RELATION_CROSSES_CARD", relation["id"],
                                          "Route may cross " + card_id + "; add explicit waypoints and inspect the real preview."))
    for index, first in enumerate(relations):
        if first["id"] not in relation_layouts:
            continue
        for second in relations[index + 1:]:
            if second["id"] not in relation_layouts:
                continue
            if polylines_intersect(relation_layouts[first["id"]]["points"], relation_layouts[second["id"]]["points"]):
                warnings.append(error("RELATION_CROSSING", first["id"] + " / " + second["id"],
                                      "Relation routes cross; inspect whether this obscures direction or scientific grouping."))
    trace_layouts: Dict[str, Dict[str, Any]] = {}
    for link in traces:
        if link["from"] not in cards or link["to"] not in cards:
            continue
        source_card, target_card = cards[link["from"]], cards[link["to"]]
        source_center = (source_card["x"] + source_card["width"] / 2, source_card["y"] + source_card["height"] / 2)
        target_center = (target_card["x"] + target_card["width"] / 2, target_card["y"] + target_card["height"] / 2)
        try:
            start = boundary(source_card, target_center)
            end = boundary(target_card, source_center)
        except CommandError as exc:
            errors.append(error("AMBIGUOUS_TRACE_GEOMETRY", link["id"], str(exc), "ambiguous_layout"))
            continue
        points = [start, end]
        trace_layouts[link["id"]] = {"points": points}
        for card_id, card in obstacle_boxes.items():
            if card_id in (link["from"], link["to"]):
                continue
            if segment_intersects_rect(start, end, card):
                warnings.append(error("CONCLUSION_TRACE_CROSSES_CONTENT", link["id"],
                                      "Evidence trace may cross " + card_id + "; inspect and simplify the conclusion mapping if it obscures content."))

    generated_ids = {"metadata.provenance", "defs.markers", "layer.header", "layer.guides", "layer.sections",
                     "layer.relations", "layer.traces", "layer.cards", "layer.encodings", "layer.scales", "layer.legend", "legend.background", "legend.title"}
    generated_ids.update(figure["id"] + suffix for suffix in (".canvas", ".accessible-title", ".accessible-description", ".kicker", ".scope"))
    generated_ids.add(message["id"] + ".text")
    generated_ids.add(message["id"] + ".badge")
    generated_ids.update(message["id"] + ".text.line.%d" % (i + 1) for i in range(len(central_lines)))
    generated_ids.update(figure["id"] + ".scope.line.%d" % (i + 1) for i in range(len(scope_lines)))
    for section in sections:
        generated_ids.update([section["id"] + ".panel", section["id"] + ".title", section["id"] + ".summary"])
    for card_id, card in cards.items():
        if "width" not in card:
            continue
        generated_ids.update([card_id + ".card", card_id + ".label", card_id + ".qualifier"])
        generated_ids.update(card_id + ".label.line.%d" % (i + 1) for i in range(len(card["label_lines"])))
        generated_ids.update(card_id + ".qualifier.line.%d" % (i + 1) for i in range(len(card["qualifier_lines"])))
        if card["primary"]:
            generated_ids.update([card_id + ".badge.primary", card_id + ".halo"])
        if card["tentative"]:
            generated_ids.add(card_id + ".badge.claim")
        if card["kind"] == "callout":
            generated_ids.add(card_id + ".value")
            generated_ids.add(card_id + ".comparison")
            generated_ids.update(card_id + ".comparison.line.%d" % (i + 1) for i in range(len(card["comparison_lines"])))
    for relation in relations:
        generated_ids.update([relation["id"] + ".path", relation["id"] + ".label", relation["id"] + ".label.background"])
    for scale in scales:
        generated_ids.update([scale["id"] + ".line", scale["id"] + ".label"])
    for link in traces:
        generated_ids.add(link["id"] + ".path")
    for encoding in encodings:
        generated_ids.update([encoding["id"] + ".block", encoding["id"] + ".title", encoding["id"] + ".scale",
                              encoding["id"] + ".axis", encoding["id"] + ".axis.min", encoding["id"] + ".axis.max"])
        generated_ids.update(encoding["id"] + ".title.line.%d" % (index + 1)
                             for index in range(len(next(item["title_lines"] for item in encoding_layouts if item["id"] == encoding["id"]))))
        for index, item in enumerate(encoding["items"]):
            generated_ids.update([item["id"] + ".label", item["id"] + ".track", item["id"] + ".bar", item["id"] + ".value"])
    for semantics, _ in used_relation_keys:
        if RELATION_STYLES[semantics]["marker"] != "none":
            generated_ids.add("marker." + semantics)
    for index in range(3):
        generated_ids.add("guide.%d" % (index + 1))
    for index in range(legend_row_count):
        generated_ids.add("legend.claim.%d" % (index + 1))
    for index in range(max(1, len(used_relation_keys))):
        row_id = "legend.relation.%d" % (index + 1)
        generated_ids.update([row_id, row_id + ".sample", row_id + ".label"])
    collisions = sorted((set(input_ids) - {figure["id"]}) & generated_ids)
    for identifier in collisions:
        errors.append(error("RESERVED_ID_COLLISION", identifier, "Input ID collides with a generated native-SVG ID; choose another stable ID."))
    primary_item = primary[0]
    primary_text = primary_item["label"]
    if "value" in primary_item:
        primary_text += ": " + primary_item["value"] + ((" " + primary_item["unit"]) if "unit" in primary_item else "")
    layout = {"figure": figure, "base": base, "margin": margin, "gap": gap,
              "central_lines": central_lines, "central_font": central_size,
              "scope_lines": scope_lines, "scope_font": scope_size, "scope_display": scope_display,
              "header_height": header_height, "legend_height": legend_height,
              "legend_row_height": legend_row_height, "legend_row_count": legend_row_count,
              "used_relation_keys": used_relation_keys, "legend_right_rows": right_rows,
              "sections": section_layouts, "section_boxes": section_boxes, "cards": cards,
              "relations": relation_layouts, "traces": trace_layouts, "encodings": encoding_layouts,
              "ordered_sections": ordered_sections,
              "primary_id": primary[0]["id"], "primary_text": primary_text, "tentative_used": tentative_used}
    return errors, warnings, layout


def boxes_overlap(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    return (a["x"] < b["x"] + b["width"] and a["x"] + a["width"] > b["x"] and
            a["y"] < b["y"] + b["height"] and a["y"] + a["height"] > b["y"])


def boundary(card: Dict[str, Any], toward: Tuple[float, float]) -> Tuple[float, float]:
    cx = card["x"] + card["width"] / 2
    cy = card["y"] + card["height"] / 2
    dx, dy = toward[0] - cx, toward[1] - cy
    if abs(dx) < 1e-12 and abs(dy) < 1e-12:
        raise CommandError("Cannot route a relation through coincident card centers.", 2, "ambiguous_layout")
    if card.get("shape") == "ellipse":
        rx, ry = card["width"] / 2, card["height"] / 2
        scale = 1.0 / math.sqrt((dx * dx) / (rx * rx) + (dy * dy) / (ry * ry))
    else:
        candidates = []
        if abs(dx) > 1e-12:
            candidates.append((card["width"] / 2) / abs(dx))
        if abs(dy) > 1e-12:
            candidates.append((card["height"] / 2) / abs(dy))
        scale = min(candidates)
    return cx + dx * scale, cy + dy * scale


def polyline_midpoint(points: List[Tuple[float, float]]) -> Tuple[float, float]:
    lengths = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(points, points[1:])]
    halfway = sum(lengths) / 2
    traversed = 0.0
    for (a, b), length in zip(zip(points, points[1:]), lengths):
        if traversed + length >= halfway and length > 0:
            ratio = (halfway - traversed) / length
            return a[0] + ratio * (b[0] - a[0]), a[1] + ratio * (b[1] - a[1])
        traversed += length
    return points[len(points) // 2]


def orientation(a: Tuple[float, float], b: Tuple[float, float], c: Tuple[float, float]) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def segments_intersect(a: Tuple[float, float], b: Tuple[float, float],
                       c: Tuple[float, float], d: Tuple[float, float]) -> bool:
    o1, o2, o3, o4 = orientation(a, b, c), orientation(a, b, d), orientation(c, d, a), orientation(c, d, b)
    if ((o1 > 1e-9 and o2 < -1e-9) or (o1 < -1e-9 and o2 > 1e-9)) and ((o3 > 1e-9 and o4 < -1e-9) or (o3 < -1e-9 and o4 > 1e-9)):
        return True
    # Endpoint-touch intersections are not considered crossings here; shared
    # relation endpoints are expected and are inspected visually instead.
    return False


def segment_intersects_rect(a: Tuple[float, float], b: Tuple[float, float], rect: Dict[str, Any]) -> bool:
    x0, y0, x1, y1 = rect["x"], rect["y"], rect["x"] + rect["width"], rect["y"] + rect["height"]
    for point in (a, b):
        if x0 < point[0] < x1 and y0 < point[1] < y1:
            return True
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return any(segments_intersect(a, b, corners[i], corners[(i + 1) % 4]) for i in range(4))


def polylines_intersect(first: List[Tuple[float, float]], second: List[Tuple[float, float]]) -> bool:
    return any(segments_intersect(a, b, c, d)
               for a, b in zip(first, first[1:]) for c, d in zip(second, second[1:]))


def evidence_attributes(evidence: Dict[str, Any], sources: Dict[str, Dict[str, Any]]) -> Dict[str, str]:
    source = sources[evidence["source_id"]]
    return {"data-source-id": evidence["source_id"], "data-source-file": source["file"],
            "data-source-sha256": source["sha256"], "data-source-locator": locator_text(evidence)}


def add_text(parent: ET.Element, element_id: str, text: str, x: float, y: float,
             font_size: float, color: str, anchor: str = "start", weight: Optional[str] = None,
             lines: Optional[List[str]] = None) -> ET.Element:
    attributes = {"id": element_id, "x": fmt(x), "y": fmt(y), "text-anchor": anchor,
                  "font-size": fmt(font_size), "fill": color, "data-full-label": text}
    if weight:
        attributes["font-weight"] = weight
    element = sub(parent, "text", **attributes)
    wrapped = [text] if lines is None else lines
    if len(wrapped) == 1:
        element.text = wrapped[0]
    else:
        for index, line in enumerate(wrapped):
            tspan = sub(element, "tspan", id=element_id + ".line.%d" % (index + 1),
                        x=fmt(x), y=fmt(y + index * font_size * 1.18))
            tspan.text = line
    return element


def build_svg(spec: Dict[str, Any], layout: Dict[str, Any], ledger: List[Dict[str, Any]],
              spec_digest: str, schema_digest: str) -> bytes:
    figure = spec["figure"]
    base = layout["base"]
    source_map = {source["id"]: source for source in spec["sources"]}
    message = spec["central_message"]
    root = ET.Element(qname("svg"), {
        "id": figure["id"], "width": fmt(figure["width"]) + "px", "height": fmt(figure["height"]) + "px",
        "viewBox": "0 0 %s %s" % (fmt(figure["width"]), fmt(figure["height"])),
        "version": "1.1", "font-family": figure.get("font_family", "Arial, Helvetica, sans-serif"),
        "color-interpolation": "sRGB", "role": "img",
        "aria-labelledby": figure["id"] + ".accessible-title " + figure["id"] + ".accessible-description"
    })
    title = sub(root, "title", id=figure["id"] + ".accessible-title")
    title.text = message["text"]
    desc = sub(root, "desc", id=figure["id"] + ".accessible-description")
    desc.text = ("Single-page graphical abstract, version %s, reading %s through problem, method, result, conclusion. "
                 "Primary finding: %s. Source-reported and proposed/inferred content use distinct line styles. "
                 "Technical rendering does not certify scientific accuracy." %
                 (figure["version"], figure["reading_direction"], layout["primary_text"]))
    metadata = sub(root, "metadata", id="metadata.provenance")
    metadata.text = json.dumps({
        "generator": SKILL_NAME + "/render.py", "generator_version": TOOL_VERSION,
        "schema_version": spec["schema_version"], "figure_version": figure["version"],
        "spec_sha256": spec_digest, "schema_sha256": schema_digest,
        "synthetic_example": spec.get("synthetic_example", False),
        "reading_direction": figure["reading_direction"], "primary_finding_id": layout["primary_id"],
        "scientific_accuracy": "not_certified_by_renderer", "visual_review": "not_performed_by_renderer",
        "journal_compliance": "not_assessed_without_explicit_task_requirements",
        "reproduction": {
            "deterministic_for_identical_spec_schema_and_tool": True,
            "verify_command": "python scripts/render.py verify --spec abstract.json --svg abstract.svg --audit reproduction-audit.json",
            "note": "Source hashes, schema hash, tool version, and the complete input specification are embedded. Font rendering can differ by exporter/platform even when SVG bytes reproduce."
        },
        "sources": spec["sources"], "ledger": ledger, "specification": spec
    }, ensure_ascii=False, sort_keys=True)
    defs = sub(root, "defs", id="defs.markers")
    used_semantics = sorted({semantics for semantics, _ in layout["used_relation_keys"]})
    for semantics in used_semantics:
        style = RELATION_STYLES[semantics]
        if style["marker"] == "none":
            continue
        marker = sub(defs, "marker", id="marker." + semantics, viewBox="0 0 12 12",
                     refX="11", refY="6", markerWidth="12", markerHeight="12",
                     markerUnits="userSpaceOnUse", orient="auto")
        if style["marker"] == "bar":
            sub(marker, "path", d="M 11 1 L 11 11", fill="none", stroke=style["color"],
                stroke_width=fmt(style["width"]), stroke_linecap="square")
        else:
            sub(marker, "path", d="M 1 1 L 11 6 L 1 11 Z", fill=style["color"], stroke="none")
    sub(root, "rect", id=figure["id"] + ".canvas", x="0", y="0", width=fmt(figure["width"]),
        height=fmt(figure["height"]), fill=figure.get("background", "#FFFFFF"), stroke="none")

    header = sub(root, "g", id="layer.header", **{"inkscape:groupmode": "layer", "inkscape:label": "Central message and scope"})
    add_text(header, figure["id"] + ".kicker", "GRAPHICAL ABSTRACT  |  " + figure["version"],
             layout["margin"], layout["margin"] + base * 0.78, base * 0.78, "#4B5563", weight="bold")
    message_group = sub(header, "g", id=message["id"], **{"data-kind": "central-message",
                        "data-claim-type": message["claim_type"], **evidence_attributes(message["evidence"], source_map)})
    central_y = layout["margin"] + base * 2.2
    add_text(message_group, message["id"] + ".text", message["text"], layout["margin"], central_y,
             layout["central_font"], "#17212B", weight="bold", lines=layout["central_lines"])
    scope_y = central_y + len(layout["central_lines"]) * layout["central_font"] * 1.14 + base * 0.35
    add_text(header, figure["id"] + ".scope", layout["scope_display"], layout["margin"], scope_y,
             layout["scope_font"], "#465360", lines=layout["scope_lines"])
    if message["claim_type"] in TENTATIVE_CLAIMS:
        add_text(message_group, message["id"] + ".badge", "PROPOSED / INFERRED MESSAGE",
                 figure["width"] - layout["margin"], layout["margin"] + base * 0.78,
                 base * 0.78, "#7E22CE", anchor="end", weight="bold")

    guides = sub(root, "g", id="layer.guides", **{"inkscape:groupmode": "layer", "inkscape:label": "Non-scientific reading guides"})
    ordered = layout["ordered_sections"]
    for index in range(3):
        first = layout["section_boxes"][ordered[index]["id"]]
        second = layout["section_boxes"][ordered[index + 1]["id"]]
        if figure["reading_direction"] == "left_to_right":
            x = (first["x"] + first["width"] + second["x"]) / 2
            y = first["y"] + base * 0.9
            data = "M %s %s L %s %s L %s %s" % (fmt(x - 4), fmt(y - 7), fmt(x + 3), fmt(y), fmt(x - 4), fmt(y + 7))
        else:
            x = first["x"] + base
            y = (first["y"] + first["height"] + second["y"]) / 2
            data = "M %s %s L %s %s L %s %s" % (fmt(x - 7), fmt(y - 4), fmt(x), fmt(y + 3), fmt(x + 7), fmt(y - 4))
        sub(guides, "path", id="guide.%d" % (index + 1), d=data, fill="none", stroke="#AEB8C2",
            stroke_width="3", stroke_linecap="round", stroke_linejoin="round",
            **{"data-kind": "reading-guide", "aria-hidden": "true"})

    sections_layer = sub(root, "g", id="layer.sections", **{"inkscape:groupmode": "layer", "inkscape:label": "Problem method result conclusion"})
    for section_layout in layout["sections"]:
        section = next(item for item in ordered if item["id"] == section_layout["section_id"])
        box = section_layout["box"]
        group = sub(sections_layer, "g", id=section["id"], **{"data-kind": "narrative-section",
                    "data-section-kind": section["kind"], "data-order": section["order"],
                    **evidence_attributes(section["evidence"], source_map)})
        sub(group, "rect", id=section["id"] + ".panel", x=fmt(box["x"]), y=fmt(box["y"]),
            width=fmt(box["width"]), height=fmt(box["height"]), rx="12",
            fill=SECTION_FILLS[section["kind"]], stroke=SECTION_COLORS[section["kind"]], stroke_width="1.5")
        add_text(group, section["id"] + ".title", section["title"], box["x"] + 12, box["y"] + base * 1.35,
                 section_layout["title_font"], SECTION_COLORS[section["kind"]], weight="bold")
        add_text(group, section["id"] + ".summary", section["summary"], box["x"] + 12, box["y"] + base * 2.15,
                 section_layout["summary_font"], "#33404C", lines=section_layout["summary_lines"])

    relations_layer = sub(root, "g", id="layer.relations", **{"inkscape:groupmode": "layer", "inkscape:label": "Source-bound scientific relations"})
    for relation in spec["relations"]:
        routed = layout["relations"][relation["id"]]
        style = RELATION_STYLES[relation["semantics"]]
        tentative = relation["claim_type"] in TENTATIVE_CLAIMS
        group = sub(relations_layer, "g", id=relation["id"], **{"data-kind": "relation",
                    "data-from": relation["from"], "data-to": relation["to"],
                    "data-semantics": relation["semantics"], "data-claim-type": relation["claim_type"],
                    **evidence_attributes(relation["evidence"], source_map)})
        points = routed["points"]
        data = "M " + " L ".join(fmt(x) + " " + fmt(y) for x, y in points)
        marker = "url(#marker." + relation["semantics"] + ")" if style["marker"] != "none" else None
        sub(group, "path", id=relation["id"] + ".path", d=data, fill="none", stroke=style["color"],
            stroke_width=fmt(style["width"]), stroke_dasharray="7 5" if tentative else None,
            stroke_linecap="round", stroke_linejoin="round", marker_end=marker)
        if "label" in relation:
            label_box = routed["label_box"]
            sub(group, "rect", id=relation["id"] + ".label.background", x=fmt(label_box["x"]), y=fmt(label_box["y"]),
                width=fmt(label_box["width"]), height=fmt(label_box["height"]), rx="3",
                fill=figure.get("background", "#FFFFFF"), stroke="none")
            add_text(group, relation["id"] + ".label", relation["label"], routed["midpoint"][0],
                     routed["midpoint"][1] + routed["label_font"] * 0.25,
                     routed["label_font"], "#7E22CE" if tentative else style["color"], anchor="middle")

    traces_layer = sub(root, "g", id="layer.traces", **{"inkscape:groupmode": "layer", "inkscape:label": "Conclusion evidence traces"})
    for link in spec.get("conclusion_links", []):
        routed = layout["traces"][link["id"]]
        group = sub(traces_layer, "g", id=link["id"], **{"data-kind": "conclusion-evidence-trace",
                    "data-from": link["from"], "data-to": link["to"], "data-trace-kind": link["kind"],
                    **evidence_attributes(link["evidence"], source_map)})
        data = "M " + " L ".join(fmt(x) + " " + fmt(y) for x, y in routed["points"])
        sub(group, "path", id=link["id"] + ".path", d=data, fill="none", stroke=TRACE_STYLE["color"],
            stroke_width=fmt(TRACE_STYLE["width"]), stroke_dasharray=TRACE_STYLE["dash"],
            stroke_linecap="round", marker_end=None)

    cards_layer = sub(root, "g", id="layer.cards", **{"inkscape:groupmode": "layer", "inkscape:label": "Entities and quantitative callouts"})
    for collection, kind in ((spec["entities"], "entity"), (spec["callouts"], "callout")):
        for item in collection:
            card = layout["cards"][item["id"]]
            section = section_for(spec, item["section_id"])
            group = sub(cards_layer, "g", id=item["id"], **{"data-kind": kind,
                        "data-section-id": item["section_id"], "data-claim-type": item["claim_type"],
                        "data-primary": str(card["primary"]).lower(),
                        **evidence_attributes(item["evidence"], source_map)})
            if kind == "callout":
                group.set("data-value", item["value"])
                group.set("data-unit", item.get("unit", ""))
                group.set("data-unitless", str(item.get("unitless", False)).lower())
            stroke = SECTION_COLORS[section["kind"]]
            stroke_width = "4" if card["primary"] else "1.6"
            fill = "#FFF7ED" if card["primary"] else "#FFFFFF"
            if card["primary"]:
                if card["shape"] == "ellipse":
                    sub(group, "ellipse", id=item["id"] + ".halo", cx=fmt(card["x"] + card["width"] / 2),
                        cy=fmt(card["y"] + card["height"] / 2), rx=fmt(card["width"] / 2 + 4),
                        ry=fmt(card["height"] / 2 + 4), fill="none", stroke="#F0B35A", stroke_width="2",
                        **{"aria-hidden": "true"})
                else:
                    sub(group, "rect", id=item["id"] + ".halo", x=fmt(card["x"] - 4), y=fmt(card["y"] - 4),
                        width=fmt(card["width"] + 8), height=fmt(card["height"] + 8), rx="13",
                        fill="none", stroke="#F0B35A", stroke_width="2", **{"aria-hidden": "true"})
            if card["shape"] == "ellipse":
                sub(group, "ellipse", id=item["id"] + ".card", cx=fmt(card["x"] + card["width"] / 2),
                    cy=fmt(card["y"] + card["height"] / 2), rx=fmt(card["width"] / 2), ry=fmt(card["height"] / 2),
                    fill=fill, stroke=stroke, stroke_width=stroke_width,
                    stroke_dasharray="7 5" if card["tentative"] else None)
            else:
                sub(group, "rect", id=item["id"] + ".card", x=fmt(card["x"]), y=fmt(card["y"]),
                    width=fmt(card["width"]), height=fmt(card["height"]),
                    rx="10" if card["shape"] == "rounded" else "0", fill=fill, stroke=stroke,
                    stroke_width=stroke_width, stroke_dasharray="7 5" if card["tentative"] else None)
            x = card["x"] + 12
            y = card["y"] + 12 + card["small_font"]
            if card["primary"]:
                add_text(group, item["id"] + ".badge.primary", "PRIMARY FINDING", x, y,
                         card["small_font"], "#B54708", weight="bold")
                y += card["small_font"] * 1.35
            if card["tentative"]:
                badge = "PROPOSED MECHANISM" if item["claim_type"] == "proposed_mechanism" else "INTERPRETATION"
                add_text(group, item["id"] + ".badge.claim", badge, x, y,
                         card["small_font"], "#7E22CE", weight="bold")
                y += card["small_font"] * 1.35
            add_text(group, item["id"] + ".label", item["label"], x, y, card["label_font"],
                     "#17212B", weight="bold" if kind == "entity" else None, lines=card["label_lines"])
            y += len(card["label_lines"]) * card["label_font"] * 1.16
            if kind == "callout":
                add_text(group, item["id"] + ".value", card["value_text"], x, y + card["value_font"] * 0.25,
                         card["value_font"], "#B54708" if card["primary"] else SECTION_COLORS[section["kind"]], weight="bold")
                y += card["value_font"] * 1.18 + 3
                if card["comparison_lines"]:
                    add_text(group, item["id"] + ".comparison", item["comparison"], x, y,
                             card["small_font"], "#465360", lines=card["comparison_lines"])
                    y += len(card["comparison_lines"]) * card["small_font"] * 1.14 + 3
            if card["qualifier_lines"]:
                add_text(group, item["id"] + ".qualifier", item["qualifier"], x, y,
                         card["small_font"], "#465360", lines=card["qualifier_lines"])

    encodings_layer = sub(root, "g", id="layer.encodings", **{"inkscape:groupmode": "layer", "inkscape:label": "Declared quantitative data encodings"})
    encoding_specs = {item["id"]: item for item in spec.get("encodings", [])}
    for encoded in layout["encodings"]:
        encoding = encoding_specs[encoded["id"]]
        box = encoded["box"]
        section = section_for(spec, encoding["section_id"])
        group = sub(encodings_layer, "g", id=encoding["id"], **{"data-kind": "data-encoding",
                    "data-section-id": encoding["section_id"], "data-axis-min": encoded["min"],
                    "data-axis-max": encoded["max"], "data-unit": encoded["unit"],
                    **evidence_attributes(encoding["evidence"], source_map)})
        sub(group, "rect", id=encoding["id"] + ".block", x=fmt(box["x"]), y=fmt(box["y"]),
            width=fmt(box["width"]), height=fmt(box["height"]), rx="8", fill="#FFFFFF",
            stroke="#CBD5E1", stroke_width="1.2")
        add_text(group, encoding["id"] + ".title", encoding["title"], box["x"] + 8,
                 box["y"] + encoded["title_font"], encoded["title_font"], "#273440",
                 weight="bold", lines=encoded["title_lines"])
        for row, item in zip(encoded["rows"], encoding["items"]):
            item_group = sub(group, "g", id=item["id"], **{"data-kind": "encoded-value",
                             "data-value": item["value"], "data-unit": item["unit"],
                             "data-axis-fraction": fmt(row["fraction"]),
                             "data-bar-length-user-units": fmt(row["bar_width"]),
                             **evidence_attributes(item["evidence"], source_map)})
            y = row["y"]
            add_text(item_group, item["id"] + ".label", item["label"], box["x"] + 4,
                     y + encoded["small_font"], encoded["small_font"], "#33404C")
            track_y = y + encoded["small_font"] * 0.28
            track_height = encoded["small_font"] * 0.52
            sub(item_group, "rect", id=item["id"] + ".track", x=fmt(encoded["track_left"]), y=fmt(track_y),
                width=fmt(encoded["track_width"]), height=fmt(track_height), rx=fmt(track_height / 2),
                fill=ENCODING_TRACK, stroke="none")
            sub(item_group, "rect", id=item["id"] + ".bar", x=fmt(encoded["track_left"]), y=fmt(track_y),
                width=fmt(row["bar_width"]), height=fmt(track_height), rx=fmt(track_height / 2),
                fill=SECTION_COLORS[section["kind"]], stroke="none")
            add_text(item_group, item["id"] + ".value", row["value_text"], encoded["track_right"] + 6,
                     y + encoded["small_font"], encoded["small_font"], "#17212B", weight="bold")
        axis_y = encoded["axis_y"]
        axis_data = "M %s %s L %s %s M %s %s L %s %s M %s %s L %s %s" % (
            fmt(encoded["track_left"]), fmt(axis_y), fmt(encoded["track_right"]), fmt(axis_y),
            fmt(encoded["track_left"]), fmt(axis_y - 3), fmt(encoded["track_left"]), fmt(axis_y + 3),
            fmt(encoded["track_right"]), fmt(axis_y - 3), fmt(encoded["track_right"]), fmt(axis_y + 3))
        scale_group = sub(group, "g", id=encoding["id"] + ".scale", **{"data-kind": "encoding-axis",
                          **evidence_attributes(encoding["scale"]["evidence"], source_map)})
        sub(scale_group, "path", id=encoding["id"] + ".axis", d=axis_data, fill="none", stroke="#64748B", stroke_width="1.2")
        add_text(scale_group, encoding["id"] + ".axis.min", encoded["min_label"], encoded["track_left"],
                 axis_y + encoded["small_font"] * 1.25, encoded["small_font"] * 0.88, "#465360")
        add_text(scale_group, encoding["id"] + ".axis.max", encoded["max_label"], encoded["track_right"],
                 axis_y + encoded["small_font"] * 1.25, encoded["small_font"] * 0.88, "#465360", anchor="end")

    scales_layer = sub(root, "g", id="layer.scales", **{"inkscape:groupmode": "layer", "inkscape:label": "Source-bound scale bars"})
    for scale in spec.get("scale_bars", []):
        box = layout["cards"][scale["id"]]
        group = sub(scales_layer, "g", id=scale["id"], **{"data-kind": "scale-bar",
                    "data-section-id": scale["section_id"], **evidence_attributes(scale["evidence"], source_map)})
        x, y = box["x"], box["y"] + 8
        data = "M %s %s L %s %s M %s %s L %s %s M %s %s L %s %s" % (
            fmt(x), fmt(y - 4), fmt(x), fmt(y + 4), fmt(x), fmt(y), fmt(x + scale["length"]), fmt(y),
            fmt(x + scale["length"]), fmt(y - 4), fmt(x + scale["length"]), fmt(y + 4))
        sub(group, "path", id=scale["id"] + ".line", d=data, fill="none", stroke="#17212B", stroke_width="2")
        add_text(group, scale["id"] + ".label", scale["label"], x, y + base * 0.95,
                 base * 0.78, "#17212B")

    legend_y = figure["height"] - layout["margin"] - layout["legend_height"]
    legend = sub(root, "g", id="layer.legend", **{"inkscape:groupmode": "layer", "inkscape:label": "Exact visual encoding key"})
    sub(legend, "rect", id="legend.background", x=fmt(layout["margin"]), y=fmt(legend_y),
        width=fmt(figure["width"] - 2 * layout["margin"]), height=fmt(layout["legend_height"]),
        rx="8", fill="#FFFFFF", stroke="#CBD5E1", stroke_width="1")
    add_text(legend, "legend.title", "Visual key", layout["margin"] + 12, legend_y + base * 1.15,
             base * 0.82, "#17212B", weight="bold")
    left_x = layout["margin"] + 16
    right_x = layout["margin"] + (figure["width"] - 2 * layout["margin"]) / 2 + 8
    sample_width = min(58.0, (figure["width"] - 2 * layout["margin"]) * 0.08)
    for index, (semantics, tentative) in enumerate(layout["used_relation_keys"]):
        style = RELATION_STYLES[semantics]
        y = legend_y + 42 + index * layout["legend_row_height"]
        row_id = "legend.relation.%d" % (index + 1)
        group = sub(legend, "g", id=row_id, **{"data-semantics": semantics, "data-tentative": str(tentative).lower()})
        marker = "url(#marker." + semantics + ")" if style["marker"] != "none" else None
        sub(group, "path", id=row_id + ".sample", d="M %s %s L %s %s" %
            (fmt(left_x), fmt(y), fmt(left_x + sample_width), fmt(y)), fill="none", stroke=style["color"],
            stroke_width=fmt(style["width"]), stroke_dasharray="7 5" if tentative else None,
            stroke_linecap="round", marker_end=marker)
        label = style["label"] + (" — proposed/inferred" if tentative else " — reported")
        add_text(group, row_id + ".label", label, left_x + sample_width + 10, y + base * 0.28,
                 base * 0.78, "#273440")
    for index, label in enumerate(layout["legend_right_rows"]):
        y = legend_y + 42 + index * layout["legend_row_height"]
        add_text(legend, "legend.claim.%d" % (index + 1), label, right_x, y + base * 0.28,
                 base * 0.78, "#273440")
    tree = ET.ElementTree(root)
    try:
        ET.indent(tree, space="  ")
    except AttributeError:
        pass
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8", xml_declaration=False) + b"\n"


def section_for(spec: Dict[str, Any], section_id: str) -> Dict[str, Any]:
    return next(section for section in spec["sections"] if section["id"] == section_id)


def audit_layout(layout: Dict[str, Any]) -> Dict[str, Any]:
    primary = layout["cards"][layout["primary_id"]]
    primary_font = primary.get("value_font", primary.get("label_font"))
    return {
        "reading_direction": layout["figure"]["reading_direction"],
        "section_order": [section["id"] for section in layout["ordered_sections"]],
        "primary_finding_id": layout["primary_id"],
        "primary_finding_text": layout["primary_text"],
        "header_height": layout["header_height"],
        "legend_height": layout["legend_height"],
        "sections": [{"section_id": item["section_id"], "box": item["box"],
                      "content_used": item["content_used"],
                      "content_fill_ratio": item["content_fill_ratio"],
                      "encoding_ids": item["encoding_ids"]} for item in layout["sections"]],
        "cards": layout["cards"],
        "encodings": layout["encodings"],
        "visual_hierarchy": {
            "central_message_font_user_units": layout["central_font"],
            "primary_finding_max_font_user_units": primary_font,
            "supporting_label_font_user_units": layout["base"] * 0.95,
            "small_text_font_user_units": layout["base"] * 0.78,
            "primary_emphasis": ["larger value/entity typography", "primary badge", "4-unit stroke", "outer halo"],
            "section_space_weights": {item["id"]: layout["section_boxes"][item["id"]]["space_weight"]
                                      for item in layout["ordered_sections"]},
            "distinct_card_left_edges": sorted({round(card["x"], 4) for card in layout["cards"].values() if "width" in card}),
            "scope": "Deterministic geometry and type-scale evidence only; actual visual hierarchy still requires preview inspection."
        },
        "note": "Approximate text metrics and geometry are preflight observations, not visual or scientific certification."
    }


def validation_core(spec_path: Path, source_root: Path, audit: Dict[str, Any]
                    ) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any], List[Dict[str, Any]], str, str]:
    spec = read_json(spec_path)
    schema = read_json(SCHEMA_PATH)
    if not isinstance(spec, dict) or not isinstance(schema, dict):
        raise CommandError("Specification and bundled schema must be JSON objects.", 2, "specification", "SCHEMA_RESOURCE")
    spec_digest = sha256_file(spec_path)
    schema_digest = sha256_file(SCHEMA_PATH)
    audit.update(spec_sha256=spec_digest, schema_sha256=schema_digest, schema=str(SCHEMA_PATH),
                 validation_engine="bundled standard-library validator covering every keyword in the local schema")
    audit["errors"].extend(schema_errors(spec, schema, schema))
    if audit["errors"]:
        return None, {}, [], spec_digest, schema_digest
    ledger = collect_ledger(spec)
    audit["ledger"] = ledger
    semantic_errors, warnings, layout = analyze(spec)
    audit["errors"].extend(semantic_errors)
    audit["warnings"].extend(warnings)
    source_records, quote_checks, source_errors = check_sources(spec, ledger, source_root)
    audit["sources"] = source_records
    audit["quote_checks"] = quote_checks
    audit["errors"].extend(source_errors)
    if layout:
        audit["layout"] = audit_layout(layout)
        audit["relation_mapping"] = [
            {"relation_id": relation["id"], "semantics": relation["semantics"],
             "claim_type": relation["claim_type"],
             "stroke": RELATION_STYLES[relation["semantics"]]["color"],
             "dash": "7 5" if relation["claim_type"] in TENTATIVE_CLAIMS else None,
             "marker": RELATION_STYLES[relation["semantics"]]["marker"]}
            for relation in spec["relations"]
        ]
        audit["legend_mapping"] = [
            {"row_id": "legend.relation.%d" % (index + 1), "semantics": semantics,
             "tentative": tentative}
            for index, (semantics, tentative) in enumerate(layout["used_relation_keys"])
        ]
        audit["conclusion_trace_map"] = [
            {"link_id": link["id"], "from": link["from"], "to": link["to"], "kind": link["kind"],
             "source_id": link["evidence"]["source_id"], "locator": locator_text(link["evidence"])}
            for link in spec.get("conclusion_links", [])
        ]
        audit["encoding_mapping"] = [
            {"encoding_id": encoded["id"], "axis": {"min": encoded["min"], "max": encoded["max"], "unit": encoded["unit"]},
             "items": [{"id": row["id"], "axis_fraction": row["fraction"],
                        "bar_length_user_units": row["bar_width"], "exact_label": row["value_text"]}
                       for row in encoded["rows"]],
             "scope": "Only declared values are mapped to declared axis lengths; no statistic, conversion, rounding, or imputation is performed."}
            for encoded in layout["encodings"]
        ]
    audit["counts"] = {"sections": len(spec["sections"]), "entities": len(spec["entities"]),
                       "relations": len(spec["relations"]), "callouts": len(spec["callouts"]),
                       "scale_bars": len(spec.get("scale_bars", [])),
                       "conclusion_links": len(spec.get("conclusion_links", [])),
                       "encodings": len(spec.get("encodings", [])),
                       "encoded_values": sum(len(item["items"]) for item in spec.get("encodings", [])),
                       "ledger_entries": len(ledger)}
    return spec, layout, ledger, spec_digest, schema_digest


def validation_command(args: argparse.Namespace, render_output: bool) -> int:
    spec_path = Path(args.spec).resolve()
    source_root = Path(args.source_root).resolve() if args.source_root else spec_path.parent
    audit_path = Path(args.audit).resolve()
    output_path = Path(args.output).resolve() if render_output else None
    audit: Dict[str, Any] = {
        "status": "failed", "tool": "render.py", "tool_version": TOOL_VERSION,
        "mode": "render" if render_output else "validate",
        "technical_checks_only": True, "scientific_accuracy": "not_assessed", "visual_review": "not_performed",
        "journal_compliance": "not_assessed_without_explicit_task_requirements",
        "spec": str(spec_path), "output": str(output_path) if output_path else None,
        "source_root": str(source_root), "errors": [], "warnings": [], "sources": [], "quote_checks": [], "ledger": []
    }

    def finish(code: int) -> int:
        atomic_write(audit_path, json_bytes(audit))
        for item in audit["errors"]:
            print("%s %s %s: %s" % (item.get("kind", "specification"), item["code"], item.get("path", ""), item["message"]), file=sys.stderr)
        for item in audit["warnings"]:
            print("WARNING %s %s: %s" % (item["code"], item.get("path", ""), item["message"]), file=sys.stderr)
        if code == 0:
            print(("Rendered native editable SVG: " + str(output_path)) if render_output else "Validation passed; scientific and visual review are still required.")
        print("Audit: " + str(audit_path), file=sys.stderr if code else sys.stdout)
        return code

    try:
        spec, layout, ledger, spec_digest, schema_digest = validation_core(spec_path, source_root, audit)
        if audit["errors"] or spec is None:
            kinds = {item.get("kind") for item in audit["errors"]}
            # A purely machine-level fault is a tool failure (3); a scientific,
            # evidentiary, or layout specification problem stays 2.
            return finish(3 if kinds and kinds <= {"tool_failure"} else 2)
        if render_output:
            if not layout:
                raise CommandError("Internal layout was not produced despite validation success.", 3, "tool_failure", "LAYOUT_FAILURE")
            svg = build_svg(spec, layout, ledger, spec_digest, schema_digest)
            svg_root = ET.fromstring(svg)
            produced_ids = [element.get("id") for element in svg_root.iter() if element.get("id")]
            if len(produced_ids) != len(set(produced_ids)):
                raise CommandError("Generated SVG contains duplicate IDs.", 3, "tool_failure", "SVG_ID_INVARIANT_FAILURE")
            text_count = sum(element.tag.endswith("text") for element in svg_root.iter())
            raster_count = sum(element.tag.endswith("image") for element in svg_root.iter())
            if text_count == 0 or raster_count:
                raise CommandError("Generated SVG lost editable native text or gained raster content.", 3, "tool_failure", "SVG_EDITABILITY_INVARIANT_FAILURE")
            provenance_nodes = [element for element in svg_root.iter() if element.get("id") == "metadata.provenance"]
            provenance = json.loads(provenance_nodes[0].text) if len(provenance_nodes) == 1 and provenance_nodes[0].text else {}
            if provenance.get("spec_sha256") != spec_digest or not provenance.get("ledger"):
                raise CommandError("Generated SVG provenance is incomplete or stale.", 3, "tool_failure", "SVG_PROVENANCE_INVARIANT_FAILURE")
            atomic_write(output_path, svg)
            audit["output_sha256"] = sha256_bytes(svg)
            audit["editable_features"] = {
                "native_svg": True, "text_elements_remain_text": True, "stable_ids": True,
                "semantic_groups": True, "named_inkscape_layers": True,
                "verified_unique_id_count": len(produced_ids), "verified_native_text_element_count": text_count,
                "raster_image_element_count": raster_count,
                "embedded_provenance_ledger_entries": len(provenance["ledger"]),
                "complete_specification_embedded": provenance.get("specification") == spec,
                "layers": ["header", "guides", "sections", "relations", "traces", "cards", "encodings", "scales", "legend"],
                "markers": "sequence/causal=arrow at to; inhibition=bar at to; association=no marker"
            }
        audit["status"] = "passed"
        return finish(0)
    except CommandError as exc:
        audit["errors"].append(error(exc.error_code, "", str(exc), exc.kind))
        return finish(exc.code)
    except (OSError, ET.ParseError, ValueError, StopIteration) as exc:
        audit["errors"].append(error("TOOL_FAILURE", "", str(exc), "tool_failure"))
        return finish(3)
    except Exception as exc:  # never leave a durable audit unwritten after an unexpected fault
        audit["errors"].append(error("UNEXPECTED_TOOL_FAILURE", "", "%s: %s" % (type(exc).__name__, exc), "tool_failure"))
        return finish(3)


def verify_command(args: argparse.Namespace) -> int:
    """Re-render in memory twice and compare with the actual delivered SVG bytes."""
    spec_path = Path(args.spec).resolve()
    svg_path = Path(args.svg).resolve()
    source_root = Path(args.source_root).resolve() if args.source_root else spec_path.parent
    audit_path = Path(args.audit).resolve()
    audit: Dict[str, Any] = {
        "status": "failed", "tool": "render.py", "tool_version": TOOL_VERSION, "mode": "verify",
        "spec": str(spec_path), "svg": str(svg_path), "source_root": str(source_root),
        "errors": [], "warnings": [], "sources": [], "quote_checks": [], "ledger": [],
        "scope": "Byte reproducibility and embedded provenance only; not scientific, visual, font, or export certification."
    }

    def finish(code: int) -> int:
        atomic_write(audit_path, json_bytes(audit))
        for item in audit["errors"]:
            print("%s %s: %s" % (item["code"], item.get("path", ""), item["message"]), file=sys.stderr)
        print("Reproduction check: %s; audit: %s" % (audit["status"], audit_path), file=sys.stderr if code else sys.stdout)
        return code

    try:
        spec, layout, ledger, spec_digest, schema_digest = validation_core(spec_path, source_root, audit)
        if audit["errors"] or spec is None or not layout:
            kinds = {item.get("kind") for item in audit["errors"]}
            return finish(3 if kinds and kinds <= {"tool_failure"} else 2)
        first = build_svg(spec, layout, ledger, spec_digest, schema_digest)
        second = build_svg(spec, layout, ledger, spec_digest, schema_digest)
        delivered = svg_path.read_bytes()
        deterministic = first == second
        identical = deterministic and delivered == first
        audit["reproduction"] = {
            "spec_sha256": spec_digest, "schema_sha256": schema_digest,
            "delivered_svg_sha256": sha256_bytes(delivered),
            "regenerated_svg_sha256": sha256_bytes(first),
            "second_regenerated_svg_sha256": sha256_bytes(second),
            "two_regenerations_byte_identical": deterministic,
            "delivered_svg_byte_identical": identical
        }
        if not deterministic:
            audit["errors"].append(error("NONDETERMINISTIC_RENDER", "svg", "Two in-memory renders differ; do not claim reproducibility.", "tool_failure"))
            return finish(3)
        if not identical:
            audit["errors"].append(error("REPRODUCTION_MISMATCH", "svg",
                                         "Delivered SVG bytes differ from this exact spec/schema/tool render; re-render or verify the matching addressed edit version."))
            return finish(4)
        audit["status"] = "passed"
        return finish(0)
    except FileNotFoundError:
        audit["errors"].append(error("DELIVERED_SVG_MISSING", "svg", "Delivered SVG does not exist: " + str(svg_path), "missing_source"))
        return finish(2)
    except CommandError as exc:
        audit["errors"].append(error(exc.error_code, "", str(exc), exc.kind))
        return finish(exc.code)
    except (OSError, ET.ParseError, ValueError, StopIteration) as exc:
        audit["errors"].append(error("REPRODUCTION_TOOL_FAILURE", "", str(exc), "tool_failure"))
        return finish(3)
    except Exception as exc:
        audit["errors"].append(error("UNEXPECTED_TOOL_FAILURE", "", "%s: %s" % (type(exc).__name__, exc), "tool_failure"))
        return finish(3)


def contract_keys(contract: Any) -> List[str]:
    if isinstance(contract, dict):
        return [str(key) for key in contract]
    if isinstance(contract, list):
        result = []
        for item in contract:
            if isinstance(item, str):
                result.append(item)
            elif isinstance(item, dict):
                name = item.get("field", item.get("name", item.get("key")))
                if isinstance(name, str):
                    result.append(name)
        return result
    return []


def initial_contract_value(contract: Any, key: str) -> Any:
    if isinstance(contract, dict) and isinstance(contract.get(key), dict) and "default" in contract[key]:
        return copy.deepcopy(contract[key]["default"])
    return None


def init_result(case_path: Path, output_path: Path) -> int:
    case = read_json(case_path)
    if not isinstance(case, dict) or "case_id" not in case or case["case_id"] is None:
        raise CommandError("case.json must contain the original non-null case_id; none was invented.", 2, "missing_case_id", "CASE_ID_MISSING")
    result: Dict[str, Any] = {}
    created = not output_path.exists()
    if not created:
        existing = read_json(output_path)
        if not isinstance(existing, dict):
            raise CommandError("Existing result is not a JSON object.", 2, "result_contract", "RESULT_INVALID")
        if existing.get("case_id") != case["case_id"]:
            raise CommandError("Existing result case_id differs; refusing to mix cases.", 2, "result_contract", "CASE_ID_MISMATCH")
        result = existing
    contract = case.get("output_contract")
    keys = contract_keys(contract)
    result["case_id"] = case["case_id"]
    result["output_contract"] = copy.deepcopy(contract)
    for key in keys:
        if key not in result:
            result[key] = initial_contract_value(contract, key)
    if result.get("status") is None:
        result["status"] = "partial"
    if result.get("sources") is None:
        result["sources"] = []
    if result.get("uncertainty") is None:
        result["uncertainty"] = ["Initialized before source review; null contract fields are pending, not negative findings."]
    if result.get("changes") is None:
        result["changes"] = []
    if result.get("artifacts") is None:
        result["artifacts"] = {}
    if result.get("export_checks") is None:
        result["export_checks"] = {}
    if result.get("review") is None:
        result["review"] = {"source_review": "not_recorded", "preview_review": "not_recorded"}
    result["skill"] = {"name": SKILL_NAME, "version": TOOL_VERSION}
    result["output_contract_keys"] = keys
    result["pending_output_contract_fields"] = [key for key in keys if result.get(key) is None]
    if not isinstance(contract, (dict, list)):
        note = "case.json output_contract is missing or not an object/list; original fields could not be enumerated."
        if note not in result["uncertainty"]:
            result["uncertainty"].append(note)
    if created:
        result["changes"].append({"operation": "init_result", "skill_version": TOOL_VERSION,
                                  "detail": "Created valid early partial result; preserved case_id and all enumerable original contract fields."})
    atomic_write(output_path, json_bytes(result))
    print("Wrote partial result with %d original output_contract fields: %s" % (len(keys), output_path))
    return 0


def artifact_records(value: Any, prefix: str = "") -> Iterable[Dict[str, Any]]:
    if isinstance(value, dict):
        if isinstance(value.get("path"), str):
            yield {"kind": value.get("kind", prefix), **value}
            return
        for key, child in value.items():
            yield from artifact_records(child, str(key))
    elif isinstance(value, list):
        for child in value:
            yield from artifact_records(child, prefix)
    elif isinstance(value, str) and prefix:
        yield {"kind": prefix, "path": value}


def check_artifact(record: Dict[str, Any]) -> Tuple[Dict[str, Any], Optional[Dict[str, str]]]:
    path = Path(record["path"])
    checked = copy.deepcopy(record)
    if not path.is_absolute():
        return checked, error("ARTIFACT_PATH_NOT_ABSOLUTE", record["path"], "Artifact paths must be explicit absolute runtime paths.")
    if not path.is_file() or path.stat().st_size == 0:
        checked["verification"] = "missing_or_empty"
        return checked, error("ARTIFACT_MISSING", str(path), "Declared artifact is missing or empty.", "artifact_failure")
    checked["verification"] = "present"
    checked["bytes"] = path.stat().st_size
    actual_hash = sha256_file(path)
    checked["actual_sha256"] = actual_hash
    if record.get("sha256") and record["sha256"] != actual_hash:
        checked["verification"] = "hash_mismatch"
        return checked, error("ARTIFACT_HASH_MISMATCH", str(path), "Artifact changed after its hash was recorded.", "artifact_failure")
    suffix = path.suffix.lower()
    try:
        data = path.read_bytes()
        if suffix == ".svg":
            root = ET.fromstring(data)
            if not root.tag.endswith("svg") or not any(element.tag.endswith("text") for element in root.iter()):
                raise ValueError("SVG lacks native editable text")
            identifiers = [element.get("id") for element in root.iter() if element.get("id")]
            if len(identifiers) != len(set(identifiers)):
                raise ValueError("SVG contains duplicate IDs")
            layer_labels = [element.get("{http://www.inkscape.org/namespaces/inkscape}label")
                            for element in root.iter()
                            if element.get("{http://www.inkscape.org/namespaces/inkscape}groupmode") == "layer"]
            provenance_nodes = [element for element in root.iter() if element.get("id") == "metadata.provenance"]
            provenance: Dict[str, Any] = {}
            provenance_status = "missing"
            if len(provenance_nodes) == 1 and provenance_nodes[0].text:
                try:
                    parsed = json.loads(provenance_nodes[0].text)
                    if isinstance(parsed, dict):
                        provenance = parsed
                        provenance_status = "parsed"
                    else:
                        provenance_status = "invalid_not_object"
                except json.JSONDecodeError:
                    provenance_status = "invalid_json"
            checked["svg_structure"] = {
                "unique_id_count": len(identifiers),
                "native_text_element_count": sum(element.tag.endswith("text") for element in root.iter()),
                "named_inkscape_layers": [label for label in layer_labels if label],
                "source_attributed_element_count": sum(element.get("data-source-id") is not None for element in root.iter()),
                "provenance_status": provenance_status,
                "spec_sha256": provenance.get("spec_sha256"),
                "schema_sha256": provenance.get("schema_sha256"),
                "figure_version": provenance.get("figure_version"),
                "ledger_entries": len(provenance.get("ledger", [])) if isinstance(provenance.get("ledger"), list) else 0,
                "declared_source_count": len(provenance.get("sources", [])) if isinstance(provenance.get("sources"), list) else 0,
                "complete_specification_embedded": isinstance(provenance.get("specification"), dict)
            }
        elif suffix == ".png":
            if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) < 24:
                raise ValueError("invalid PNG signature/truncated header")
        elif suffix == ".pdf":
            if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-4096:]:
                raise ValueError("invalid PDF signature or EOF")
    except (OSError, ET.ParseError, ValueError) as exc:
        checked["verification"] = "invalid"
        return checked, error("ARTIFACT_FORMAT_INVALID", str(path), str(exc), "artifact_failure")
    return checked, None


def export_audit_cross_check(result: Dict[str, Any], records: List[Dict[str, Any]]
                             ) -> List[Dict[str, str]]:
    """Verify a claimed passed export against the actual audit and file hashes.

    A claimed status string is never sufficient evidence for complete: the real
    export_check.py audit and the delivered preview files must agree.
    """
    errors: List[Dict[str, str]] = []
    checks = result.get("export_checks")
    if not isinstance(checks, dict):
        return [error("EXPORT_RECORD_MISSING", "export_checks",
                      "Complete requires an export_checks object recording the real audit path and status.", "artifact_failure")]
    audit_path_value = checks.get("audit") or checks.get("audit_path")
    if not isinstance(audit_path_value, str) or not audit_path_value:
        return [error("EXPORT_AUDIT_PATH_MISSING", "export_checks",
                      "export_checks must name the actual export_check.py audit JSON.", "artifact_failure")]
    audit_path = Path(audit_path_value)
    if not audit_path.is_file():
        return [error("EXPORT_AUDIT_MISSING", "export_checks.audit",
                      "Declared export audit does not exist: " + str(audit_path), "artifact_failure")]
    try:
        audit = read_json(audit_path)
    except CommandError as exc:
        return [error("EXPORT_AUDIT_UNREADABLE", "export_checks.audit", str(exc), "tool_failure")]
    if not isinstance(audit, dict):
        return [error("EXPORT_AUDIT_INVALID", "export_checks.audit", "Export audit root must be an object.", "artifact_failure")]
    declared_status = checks.get("status")
    actual_status = audit.get("status")
    if declared_status != actual_status:
        errors.append(error("EXPORT_STATUS_CONFLICT", "export_checks.status",
                            "Result claims %r but the actual export audit records %r." % (declared_status, actual_status), "artifact_failure"))
    if actual_status != "passed":
        errors.append(error("EXPORT_NOT_PASSED", "export_checks.status",
                            "Export audit status is %r; retain a partial result instead of claiming complete." % actual_status, "artifact_failure"))
    exports = audit.get("exports") if isinstance(audit.get("exports"), dict) else {}
    svg_hash = None
    for record in records:
        if Path(record["path"]).suffix.lower() == ".svg" and record.get("verification") == "present":
            svg_hash = record.get("actual_sha256")
            source = audit.get("svg")
            if isinstance(source, str) and Path(source).resolve() != Path(record["path"]).resolve():
                errors.append(error("EXPORT_SOURCE_SVG_MISMATCH", "export_checks.audit",
                                    "Export audit targeted %s but the delivered editable SVG is %s; re-export the final version." % (source, record["path"]), "artifact_failure"))
            inspected_hash = audit.get("svg_inspection", {}).get("sha256") if isinstance(audit.get("svg_inspection"), dict) else None
            if inspected_hash and inspected_hash != svg_hash:
                errors.append(error("EXPORT_SOURCE_SVG_STALE", "export_checks.audit",
                                    "Delivered SVG hash differs from the SVG actually exported; re-export the final SVG instead of reusing previews.", "artifact_failure"))
            if audit.get("source_svg_unchanged_during_export") is False:
                errors.append(error("EXPORT_SOURCE_CHANGED_DURING_RUN", "export_checks.audit",
                                    "The export audit detected that its source SVG changed during export; do not certify those previews.", "artifact_failure"))
            break
    for format_name, expected_kind in (("png", ".png"), ("pdf", ".pdf")):
        record = exports.get(format_name) if isinstance(exports.get(format_name), dict) else None
        if not record or record.get("status") != "rendered_and_checked":
            errors.append(error("EXPORT_PREVIEW_UNVERIFIED", "export_checks." + format_name,
                                "Export audit did not verify a real %s preview." % expected_kind.lstrip("."), "artifact_failure"))
            continue
        delivered = [item for item in records if Path(item["path"]).suffix.lower() == expected_kind]
        audit_path_value = record.get("path")
        if not any(Path(item["path"]).resolve() == Path(audit_path_value).resolve() for item in delivered):
            errors.append(error("EXPORT_PREVIEW_PATH_MISMATCH", "export_checks." + format_name,
                                "The verified %s preview %s is not among the delivered artifacts; previews may be stale or renamed." %
                                (expected_kind.lstrip("."), audit_path_value), "artifact_failure"))
        recorded = record.get("inspection", {}).get("sha256") if isinstance(record.get("inspection"), dict) else None
        for item in delivered:
            if Path(item["path"]).resolve() == Path(audit_path_value).resolve():
                if not item.get("actual_sha256"):
                    continue
                if item.get("sha256") and item["sha256"] != item["actual_sha256"]:
                    continue  # ARTIFACT_HASH_MISMATCH already reported
                if recorded and recorded != item["actual_sha256"]:
                    errors.append(error("EXPORT_PREVIEW_STALE", item["path"],
                                        "Delivered preview hash differs from the hash verified in the export audit; re-export.", "artifact_failure"))
    if svg_hash is None:
        errors.append(error("EDITABLE_SVG_NOT_VERIFIED", "artifacts",
                            "No verified editable SVG artifact exists to compare with the export audit.", "artifact_failure"))
    return errors


def check_change_provenance(result: Dict[str, Any], artifacts: List[Dict[str, Any]]
                            ) -> Tuple[bool, List[Dict[str, Any]], List[Dict[str, str]]]:
    """Validate explicitly referenced edit audits; support pre-existing SVGs without embedded renderer metadata."""
    errors: List[Dict[str, str]] = []
    records: List[Dict[str, Any]] = []
    valid_version = False
    delivered = {str(Path(item["path"]).resolve()): item for item in artifacts
                 if Path(item["path"]).suffix.lower() == ".svg" and item.get("verification") == "present"}
    for index, change in enumerate(result.get("changes", [])):
        if not isinstance(change, dict):
            continue
        operation_name = str(change.get("operation", change.get("type", change.get("kind", "")))).casefold()
        if "edit" not in operation_name:
            continue
        value = change.get("audit") or change.get("audit_path")
        if not isinstance(value, str) or not value:
            continue
        path = Path(value)
        record: Dict[str, Any] = {"change_index": index, "audit": str(path), "status": "failed"}
        records.append(record)
        if not path.is_file():
            errors.append(error("CHANGE_AUDIT_MISSING", "changes[%d]" % index,
                                "Declared change/provenance audit does not exist: " + str(path), "artifact_failure"))
            continue
        try:
            change_audit = read_json(path)
        except CommandError as exc:
            errors.append(error("CHANGE_AUDIT_UNREADABLE", "changes[%d]" % index, str(exc), "tool_failure"))
            continue
        if not isinstance(change_audit, dict):
            errors.append(error("CHANGE_AUDIT_INVALID", "changes[%d]" % index, "Change audit must be a JSON object.", "artifact_failure"))
            continue
        record["tool"] = change_audit.get("tool")
        record["audit_status"] = change_audit.get("status")
        if change_audit.get("tool") != "edit_svg.py" or change_audit.get("status") != "passed":
            errors.append(error("CHANGE_AUDIT_NOT_PASSED", "changes[%d]" % index,
                                "A declared edit audit must be a real passed edit_svg.py audit for version provenance.", "artifact_failure"))
            continue
        output_svg = change_audit.get("output_svg")
        output_hash = change_audit.get("output_sha256")
        delivered_record = delivered.get(str(Path(output_svg).resolve())) if isinstance(output_svg, str) else None
        if delivered_record is None or not output_hash or delivered_record.get("actual_sha256") != output_hash:
            errors.append(error("CHANGE_OUTPUT_NOT_DELIVERED", "changes[%d]" % index,
                                "The passed edit audit's exact output SVG/hash is not the delivered editable artifact.", "artifact_failure"))
            continue
        source_svg = change_audit.get("source_svg")
        source_hash = change_audit.get("source_sha256")
        if not isinstance(source_svg, str) or not Path(source_svg).is_file() or sha256_file(Path(source_svg)) != source_hash:
            errors.append(error("CHANGE_SOURCE_VERSION_MISSING", "changes[%d]" % index,
                                "The original SVG named by the edit audit is missing or no longer matches its recorded hash.", "artifact_failure"))
            continue
        record["status"] = "passed"
        record["source_svg"] = source_svg
        record["source_sha256"] = source_hash
        record["output_svg"] = output_svg
        record["output_sha256"] = output_hash
        valid_version = True
    return valid_version, records, errors


def check_reproduction_provenance(result: Dict[str, Any], artifacts: List[Dict[str, Any]]
                                  ) -> Tuple[bool, Optional[Dict[str, Any]], List[Dict[str, str]]]:
    declaration = result.get("reproduction")
    if declaration is None:
        return False, None, []
    errors: List[Dict[str, str]] = []
    if not isinstance(declaration, dict):
        return False, None, [error("REPRODUCTION_RECORD_INVALID", "reproduction",
                                   "reproduction must contain status and the real verify audit path.", "result_contract")]
    value = declaration.get("audit") or declaration.get("audit_path")
    record: Dict[str, Any] = {"audit": value, "status": "failed"}
    if not isinstance(value, str) or not value:
        return False, record, [error("REPRODUCTION_AUDIT_PATH_MISSING", "reproduction",
                                     "Name the actual render.py verify audit.", "artifact_failure")]
    path = Path(value)
    if not path.is_file():
        return False, record, [error("REPRODUCTION_AUDIT_MISSING", "reproduction",
                                     "Declared reproduction audit does not exist: " + str(path), "artifact_failure")]
    try:
        verify_audit = read_json(path)
    except CommandError as exc:
        return False, record, [error("REPRODUCTION_AUDIT_UNREADABLE", "reproduction", str(exc), "tool_failure")]
    if not isinstance(verify_audit, dict):
        return False, record, [error("REPRODUCTION_AUDIT_INVALID", "reproduction.audit",
                                     "Reproduction audit root must be an object.", "artifact_failure")]
    reproduction = verify_audit.get("reproduction", {})
    if not isinstance(reproduction, dict):
        return False, record, [error("REPRODUCTION_AUDIT_INVALID", "reproduction.audit",
                                     "Reproduction audit lacks a reproduction object.", "artifact_failure")]
    if declaration.get("status") != "passed" or verify_audit.get("status") != "passed":
        errors.append(error("REPRODUCTION_NOT_PASSED", "reproduction.status",
                            "Complete cannot claim a missing/failed reproduction check.", "artifact_failure"))
    if (verify_audit.get("tool") != "render.py" or verify_audit.get("mode") != "verify" or
            reproduction.get("two_regenerations_byte_identical") is not True or
            reproduction.get("delivered_svg_byte_identical") is not True):
        errors.append(error("REPRODUCTION_AUDIT_INVALID", "reproduction.audit",
                            "The audit must be a real passed byte-identical render.py verify run.", "artifact_failure"))
    svg_path = verify_audit.get("svg")
    delivered = next((item for item in artifacts
                      if Path(item["path"]).suffix.lower() == ".svg" and item.get("verification") == "present" and
                      isinstance(svg_path, str) and Path(item["path"]).resolve() == Path(svg_path).resolve()), None)
    if delivered is None or delivered.get("actual_sha256") != reproduction.get("delivered_svg_sha256"):
        errors.append(error("REPRODUCTION_OUTPUT_NOT_DELIVERED", "reproduction.audit",
                            "The verified exact SVG path/hash is not the delivered editable artifact.", "artifact_failure"))
    spec_path = verify_audit.get("spec")
    if not isinstance(spec_path, str) or not Path(spec_path).is_file():
        errors.append(error("REPRODUCTION_SPEC_MISSING", "reproduction.audit",
                            "The exact spec used for verification must still exist for independent reproduction.", "artifact_failure"))
    elif sha256_file(Path(spec_path)) != reproduction.get("spec_sha256"):
        errors.append(error("REPRODUCTION_SPEC_STALE", "reproduction.audit",
                            "The spec changed after verification; re-render and re-verify the final figure.", "artifact_failure"))
    if not errors:
        record.update(status="passed", spec=spec_path, spec_sha256=reproduction.get("spec_sha256"),
                      svg=svg_path, svg_sha256=reproduction.get("delivered_svg_sha256"))
    return not errors, record, errors


def verify_result_source_records(result: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]]]:
    records: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []
    sources = result.get("sources")
    if not isinstance(sources, list) or not sources:
        return records, [error("RESULT_SOURCES_EMPTY", "sources",
                               "Complete requires actual source records with absolute paths, real hashes, and used locators.", "result_contract")]
    for index, source in enumerate(sources):
        path_text = "sources[%d]" % index
        if not isinstance(source, dict):
            errors.append(error("RESULT_SOURCE_RECORD_INVALID", path_text,
                                "Each complete-result source must be an object with path/file, sha256, and locators.", "result_contract"))
            continue
        value = source.get("path") or source.get("file")
        record: Dict[str, Any] = {"index": index, "source_id": source.get("source_id"), "path": value}
        records.append(record)
        if not isinstance(value, str) or not value:
            errors.append(error("RESULT_SOURCE_PATH_REQUIRED", path_text, "Source path/file is required.", "result_contract"))
            continue
        path = Path(value)
        if not path.is_absolute():
            errors.append(error("RESULT_SOURCE_PATH_NOT_ABSOLUTE", path_text, "Use the actual absolute runtime source path.", "result_contract"))
            continue
        if not path.is_file():
            errors.append(error("RESULT_SOURCE_MISSING", path_text, "Declared source file does not exist: " + str(path), "missing_evidence"))
            continue
        declared_hash = source.get("sha256")
        if not isinstance(declared_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", declared_hash):
            errors.append(error("RESULT_SOURCE_HASH_REQUIRED", path_text, "Declare the exact lowercase source SHA-256.", "result_contract"))
            continue
        actual_hash = sha256_file(path)
        record["actual_sha256"] = actual_hash
        if actual_hash != declared_hash:
            errors.append(error("RESULT_SOURCE_HASH_MISMATCH", path_text,
                                "Source file changed after its result hash was recorded; re-read and reconcile the figure.", "source_mismatch"))
            continue
        locators = source.get("locators", source.get("used_locators", source.get("locator")))
        has_locators = (isinstance(locators, str) and bool(locators.strip())) or (isinstance(locators, list) and bool(locators))
        has_locators = has_locators or any(key in source for key in ("page", "section", "lines", "paragraph", "figure", "panel", "table", "cell", "svg_id"))
        if not has_locators:
            errors.append(error("RESULT_SOURCE_LOCATORS_REQUIRED", path_text,
                                "Record the source locators actually used; file/hash alone is not an evidence map.", "missing_evidence"))
            continue
        record["status"] = "verified"
    return records, errors


def check_result(case_path: Path, result_path: Path, audit_path: Path) -> int:
    audit: Dict[str, Any] = {"status": "failed", "tool": "render.py", "mode": "check-result",
                             "case": str(case_path), "result": str(result_path),
                             "checks": [], "errors": [], "artifacts": [],
                             "scope": "Contract, file, and attestation checks only; no scientific certification."}
    try:
        case = read_json(case_path)
        result = read_json(result_path)
        if not isinstance(case, dict) or not isinstance(result, dict):
            raise CommandError("case.json and result.json must be objects.", 2, "result_contract", "RESULT_INVALID")
        if "case_id" not in case or result.get("case_id") != case["case_id"]:
            audit["errors"].append(error("CASE_ID_MISMATCH", "case_id", "Result must preserve the original case_id exactly.", "result_contract"))
        contract = case.get("output_contract")
        keys = contract_keys(contract)
        missing = [key for key in keys if key not in result]
        audit["checks"].append({"name": "all_original_contract_fields_present", "status": "passed" if not missing else "failed",
                                "missing": missing, "count": len(keys)})
        if missing:
            audit["errors"].append(error("CONTRACT_FIELDS_MISSING", "result", "Missing original fields: " + ", ".join(missing), "result_contract"))
        if result.get("output_contract") != contract:
            audit["errors"].append(error("OUTPUT_CONTRACT_CHANGED", "output_contract", "Retain the original output_contract verbatim.", "result_contract"))
        for field in ("sources", "uncertainty", "changes"):
            if not isinstance(result.get(field), list):
                audit["errors"].append(error("HONEST_RECORD_FIELD_INVALID", field, field + " must be a list.", "result_contract"))
        records = list(artifact_records(result.get("artifacts", {})))
        formats = set()
        for record in records:
            checked, artifact_error = check_artifact(record)
            audit["artifacts"].append(checked)
            if artifact_error:
                audit["errors"].append(artifact_error)
            else:
                formats.add(Path(record["path"]).suffix.lower().lstrip("."))
        unresolved = [key for key in keys if key not in ("case_id", "output_contract") and result.get(key) is None]
        status = result.get("status")
        if status not in ("partial", "complete", "failed", "in_progress"):
            audit["errors"].append(error("STATUS_INVALID", "status", "Use honest partial/complete/failed/in_progress status.", "result_contract"))
        if status == "complete":
            source_records, source_errors = verify_result_source_records(result)
            audit["source_records"] = source_records
            audit["errors"].extend(source_errors)
            audit["checks"].append({"name": "result_source_records_verified", "status": "passed" if not source_errors else "failed",
                                    "count": len(source_records)})
            if unresolved:
                audit["errors"].append(error("CONTRACT_FIELDS_UNRESOLVED", "status",
                                             "Complete is not allowed with null contract fields: " + ", ".join(unresolved), "result_contract"))
            missing_formats = sorted({"svg", "png", "pdf"} - formats)
            if missing_formats:
                audit["errors"].append(error("PREVIEWS_MISSING", "status",
                                             "Complete requires real editable SVG and PNG/PDF previews; missing: " + ", ".join(missing_formats), "artifact_failure"))
            svg_records = [item for item in audit["artifacts"]
                           if Path(item["path"]).suffix.lower() == ".svg" and item.get("verification") == "present"]
            edit_provenance_ok, change_records, change_errors = check_change_provenance(result, audit["artifacts"])
            audit["change_audits"] = change_records
            audit["errors"].extend(change_errors)
            reproduction_ok, reproduction_record, reproduction_errors = check_reproduction_provenance(result, audit["artifacts"])
            audit["reproduction_audit"] = reproduction_record
            audit["errors"].extend(reproduction_errors)
            embedded_provenance_ok = False
            for item in svg_records:
                structure = item.get("svg_structure", {})
                valid = (structure.get("provenance_status") == "parsed" and
                         structure.get("ledger_entries", 0) > 0 and
                         structure.get("declared_source_count", 0) > 0 and
                         structure.get("source_attributed_element_count", 0) > 0 and
                         structure.get("complete_specification_embedded") is True and
                         bool(structure.get("spec_sha256")) and bool(structure.get("schema_sha256")))
                embedded_provenance_ok = embedded_provenance_ok or valid
            provenance_ok = edit_provenance_ok or reproduction_ok
            audit["checks"].append({"name": "delivered_svg_reproducible_provenance", "status": "passed" if provenance_ok else "failed",
                                    "embedded_metadata_present": embedded_provenance_ok,
                                    "byte_verify_audit_passed": reproduction_ok, "addressed_edit_audit_passed": edit_provenance_ok,
                                    "required": "real passed verify audit or addressed-edit audit matching the delivered SVG hash; embedded metadata alone is supporting evidence, not proof"})
            if not provenance_ok:
                audit["errors"].append(error("SVG_PROVENANCE_INCOMPLETE", "artifacts",
                                             "Complete requires a real passed render.py verify audit or edit_svg.py audit matching the delivered SVG and preserved spec/original; embedded metadata alone is insufficient.", "artifact_failure"))
            review = result.get("review") if isinstance(result.get("review"), dict) else {}
            if review.get("source_review") != "completed_by_agent":
                audit["errors"].append(error("SOURCE_REVIEW_NOT_ATTESTED", "review.source_review",
                                             "Agent must actually trace source-to-figure content and then record completed_by_agent.", "review_missing"))
            if review.get("preview_review") != "completed_by_agent":
                audit["errors"].append(error("PREVIEW_REVIEW_NOT_ATTESTED", "review.preview_review",
                                             "Agent must actually inspect final-size/thumbnail previews and then record completed_by_agent.", "review_missing"))
            audit["errors"].extend(export_audit_cross_check(result, audit["artifacts"]))
        audit["unresolved_contract_fields"] = unresolved
        audit["verified_formats"] = sorted(formats)
        audit["status"] = "failed" if audit["errors"] else "passed"
        atomic_write(audit_path, json_bytes(audit))
        for item in audit["errors"]:
            print("%s %s: %s" % (item["code"], item.get("path", ""), item["message"]), file=sys.stderr)
        print("Result check: %s; audit: %s" % (audit["status"], audit_path), file=sys.stderr if audit["errors"] else sys.stdout)
        return 4 if audit["errors"] else 0
    except CommandError as exc:
        audit["errors"].append(error(exc.error_code, "", str(exc), exc.kind))
        atomic_write(audit_path, json_bytes(audit))
        print(str(exc), file=sys.stderr)
        return exc.code
    except (OSError, ValueError) as exc:
        audit["errors"].append(error("RESULT_CHECK_TOOL_FAILURE", "", str(exc), "tool_failure"))
        atomic_write(audit_path, json_bytes(audit))
        print(str(exc), file=sys.stderr)
        return 3


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    initial = commands.add_parser("init-result", help="Write an early partial result preserving original contract fields")
    initial.add_argument("--case", required=True, help="Actual /input/case.json")
    initial.add_argument("--output", required=True, help="Actual /app/output/result.json")
    initial.set_defaults(handler=lambda args: init_result(Path(args.case).resolve(), Path(args.output).resolve()))
    for name, help_text, is_render in (("validate", "Validate without writing SVG", False),
                                       ("render", "Validate and render native editable SVG", True)):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--spec", required=True, help="Source-bound specification JSON")
        command.add_argument("--source-root", help="Resolve relative evidence files; default: spec directory")
        if is_render:
            command.add_argument("--output", required=True, help="Native layered SVG output")
        command.add_argument("--audit", required=True, help="Durable validation/provenance audit JSON")
        command.set_defaults(handler=lambda args, flag=is_render: validation_command(args, flag))
    verify = commands.add_parser("verify", help="Prove a delivered SVG reproduces byte-for-byte from the exact spec")
    verify.add_argument("--spec", required=True, help="Exact source-bound specification JSON")
    verify.add_argument("--source-root", help="Resolve relative evidence files; default: spec directory")
    verify.add_argument("--svg", required=True, help="Delivered native SVG to compare")
    verify.add_argument("--audit", required=True, help="Reproduction audit JSON")
    verify.set_defaults(handler=verify_command)
    check = commands.add_parser("check-result", help="Verify result contract, artifacts, exports, and review attestations")
    check.add_argument("--case", required=True, help="Actual /input/case.json")
    check.add_argument("--result", required=True, help="Actual /app/output/result.json")
    check.add_argument("--audit", required=True, help="Result-check audit JSON")
    check.set_defaults(handler=lambda args: check_result(Path(args.case).resolve(), Path(args.result).resolve(), Path(args.audit).resolve()))
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = make_parser().parse_args(argv)
    try:
        return int(args.handler(args))
    except CommandError as exc:
        print("%s %s: %s" % (exc.kind, exc.error_code, exc), file=sys.stderr)
        return exc.code
    except OSError as exc:
        print("tool_failure: " + str(exc), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
