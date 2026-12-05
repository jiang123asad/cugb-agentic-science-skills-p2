#!/usr/bin/env python3
"""Offline source-bound apparatus/technical-route SVG tooling.

The standard library validates the bundled schema, evidence, explicit ports,
flow semantics, stage/container membership, geometry and stable-ID edits. It
renders native layered SVG only; scientific and visual review remain mandatory.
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
from typing import Any, Dict, List, Optional, Sequence, Tuple

TOOL_VERSION = "1.1.0"
SCHEMA_VERSION = "1.0"
REQUIRED_SVG_LAYERS = ("layer-title", "layer-panels", "layer-stages", "layer-containers",
                        "layer-connections", "layer-components", "layer-ports",
                        "layer-conditions", "layer-legend")
SVG_ELEMENT_PREFIXES = ("panel-", "stage-", "container-", "connection-", "component-",
                        "port-", "condition-")
NUMBER_TOKEN = r"[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][-+]?[0-9]+)?"
SKILL_DIR = Path(__file__).resolve().parents[1]
SCHEMA_PATH = SKILL_DIR / "schema" / "apparatus-route.schema.json"
SVG_NS = "http://www.w3.org/2000/svg"
INKSCAPE_NS = "http://www.inkscape.org/namespaces/inkscape"
ET.register_namespace("", SVG_NS)
ET.register_namespace("inkscape", INKSCAPE_NS)
TEXT_SUFFIXES = {".md", ".txt", ".csv", ".tsv", ".json", ".svg", ".xml", ".html", ".htm", ".tex", ".yaml", ".yml"}
FLOW_STYLE = {
    "material": {"color": "#1565C0", "dash": None, "label": "Material flow — solid blue"},
    "energy": {"color": "#D97706", "dash": "10 4", "label": "Energy flow — long-dashed amber"},
    "information": {"color": "#7C3AED", "dash": "2 4", "label": "Information flow — dotted violet"},
    "sequence": {"color": "#334155", "dash": "14 3 2 3", "label": "Step sequence — dash-dot slate"},
    "other": {"color": "#64748B", "dash": "6 3", "label": "Other sourced flow — dashed gray"},
    "unspecified": {"color": "#78716C", "dash": "1 4", "label": "Unspecified flow — sparse dots; missing material"},
}
CATEGORY_STYLE = {
    "apparatus": {"fill": "#EFF6FF", "stroke": "#2563EB", "label": "Named apparatus unit"},
    "control": {"fill": "#F5F3FF", "stroke": "#7C3AED", "label": "Named sensing/control unit"},
    "route": {"fill": "#F8FAFC", "stroke": "#334155", "label": "Sourced route step/method"},
    "decision": {"fill": "#FFF7ED", "stroke": "#C2410C", "label": "Sourced decision/branch"},
    "terminal": {"fill": "#F0FDF4", "stroke": "#15803D", "label": "Sourced input/output/terminus"},
    "other": {"fill": "#FFFFFF", "stroke": "#64748B", "label": "Other explicitly sourced component"},
}
APPARATUS_KINDS = {"pump", "valve", "reactor", "column", "tank", "vessel", "heater", "cooler", "heat_exchanger", "compressor", "filter", "separator", "mixer", "splitter", "junction", "trap", "dryer", "furnace", "mass_flow_controller", "pressure_regulator", "motor", "agitator"}
CONTROL_KINDS = {"sensor", "controller", "computer", "detector", "analyser", "power_supply", "probe", "gauge"}
ROUTE_KINDS = {"process", "method", "milestone"}
DECISION_KINDS = {"decision"}
TERMINAL_KINDS = {"sample", "feed", "product", "waste", "input", "output", "terminus"}
ISSUE_TYPES = {"missing_material", "ambiguous_source", "source_conflict", "tool_failure", "export_failure", "layout_issue", "contract_issue", "other"}


class CommandError(Exception):
    def __init__(self, message: str, code: int = 2, kind: str = "specification", error_code: str = "COMMAND_FAILURE"):
        super().__init__(message)
        self.code, self.kind, self.error_code = code, kind, error_code


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical_hash(value: Any) -> str:
    return sha256_bytes(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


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


def unique_object(pairs: Sequence[Tuple[str, Any]]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key: " + key)
        result[key] = value
    return result


def reject_constant(value: str) -> None:
    raise ValueError("non-finite JSON number is not allowed: " + value)


def read_json(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise CommandError("JSON input does not exist: " + str(path), 2, "missing_material", "JSON_INPUT_MISSING")
    except (OSError, UnicodeError) as exc:
        raise CommandError("Cannot read UTF-8 JSON " + str(path) + ": " + str(exc), 3, "tool_failure", "JSON_READ_FAILURE")
    try:
        return json.loads(text, object_pairs_hook=unique_object, parse_constant=reject_constant)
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


def type_matches(value: Any, expected: str) -> bool:
    if expected == "object": return isinstance(value, dict)
    if expected == "array": return isinstance(value, list)
    if expected == "string": return isinstance(value, str)
    if expected == "boolean": return isinstance(value, bool)
    if expected == "null": return value is None
    if expected == "number": return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if expected == "integer": return isinstance(value, int) and not isinstance(value, bool)
    return False


def resolve_ref(root: Dict[str, Any], reference: str) -> Dict[str, Any]:
    if not reference.startswith("#/"):
        raise ValueError("Only local schema references are supported: " + reference)
    target: Any = root
    for token in reference[2:].split("/"):
        target = target[token.replace("~1", "/").replace("~0", "~")]
    if not isinstance(target, dict):
        raise ValueError("Schema reference is not an object: " + reference)
    return target


def schema_errors(instance: Any, schema: Dict[str, Any], root: Dict[str, Any], path: str = "$", depth: int = 0) -> List[Dict[str, str]]:
    if depth > 80:
        return [{"code": "SCHEMA_DEPTH", "path": path, "message": "Schema nesting exceeds 80."}]
    if "$ref" in schema:
        try:
            return schema_errors(instance, resolve_ref(root, schema["$ref"]), root, path, depth + 1)
        except (KeyError, ValueError, TypeError) as exc:
            return [{"code": "SCHEMA_RESOURCE", "path": path, "message": str(exc)}]
    errors: List[Dict[str, str]] = []
    if "type" in schema:
        expected = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(type_matches(instance, item) for item in expected):
            return [{"code": "SCHEMA_TYPE", "path": path, "message": "Expected " + ", ".join(expected)}]
    if "const" in schema and instance != schema["const"]:
        errors.append({"code": "SCHEMA_CONST", "path": path, "message": "Expected " + repr(schema["const"])})
    if "enum" in schema and instance not in schema["enum"]:
        errors.append({"code": "SCHEMA_ENUM", "path": path, "message": "Allowed: " + ", ".join(map(str, schema["enum"]))})
    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                errors.append({"code": "SCHEMA_REQUIRED", "path": path, "message": "Missing required property: " + key})
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for key in instance:
                if key not in properties:
                    errors.append({"code": "SCHEMA_ADDITIONAL_PROPERTY", "path": path + "." + key, "message": "Unknown property"})
        for key, child in instance.items():
            if key in properties:
                errors.extend(schema_errors(child, properties[key], root, path + "." + key, depth + 1))
    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append({"code": "SCHEMA_MIN_ITEMS", "path": path, "message": "Need at least %d items" % schema["minItems"]})
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append({"code": "SCHEMA_MAX_ITEMS", "path": path, "message": "Allow at most %d items" % schema["maxItems"]})
        if schema.get("uniqueItems"):
            encoded = [json.dumps(item, sort_keys=True, ensure_ascii=False) for item in instance]
            if len(set(encoded)) != len(encoded):
                errors.append({"code": "SCHEMA_UNIQUE_ITEMS", "path": path, "message": "Items must be unique"})
        if "items" in schema:
            for index, child in enumerate(instance):
                errors.extend(schema_errors(child, schema["items"], root, "%s[%d]" % (path, index), depth + 1))
    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append({"code": "SCHEMA_MIN_LENGTH", "path": path, "message": "Text must not be empty"})
        if "pattern" in schema and re.search(schema["pattern"], instance) is None:
            errors.append({"code": "SCHEMA_PATTERN", "path": path, "message": "Does not match " + schema["pattern"]})
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append({"code": "SCHEMA_MINIMUM", "path": path, "message": "Below minimum"})
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append({"code": "SCHEMA_MAXIMUM", "path": path, "message": "Above maximum"})
        if "exclusiveMinimum" in schema and instance <= schema["exclusiveMinimum"]:
            errors.append({"code": "SCHEMA_EXCLUSIVE_MINIMUM", "path": path, "message": "Must be greater than %s" % schema["exclusiveMinimum"]})
    for alternative in schema.get("allOf", []):
        errors.extend(schema_errors(instance, alternative, root, path, depth + 1))
    if "anyOf" in schema and not any(not schema_errors(instance, alt, root, path, depth + 1) for alt in schema["anyOf"]):
        errors.append({"code": "SCHEMA_ANY_OF", "path": path, "message": "No allowed alternative matched; supply a precise locator"})
    if "oneOf" in schema:
        matches = sum(not schema_errors(instance, alt, root, path, depth + 1) for alt in schema["oneOf"])
        if matches != 1:
            errors.append({"code": "SCHEMA_ONE_OF", "path": path, "message": "Exactly one alternative must match; got %d" % matches})
    if "if" in schema:
        branch = "then" if not schema_errors(instance, schema["if"], root, path, depth + 1) else "else"
        if branch in schema:
            errors.extend(schema_errors(instance, schema[branch], root, path, depth + 1))
    return errors


def normalized_text(value: str) -> str:
    return " ".join(value.split())


def locator_text(evidence: Dict[str, Any]) -> str:
    return "; ".join(key + "=" + str(value) for key, value in evidence["locator"].items())


def collect_ledger(model: Dict[str, Any]) -> List[Dict[str, Any]]:
    ledger: List[Dict[str, Any]] = []
    def add(kind: str, element_id: str, role: str, evidence: Dict[str, Any], display: Optional[str] = None) -> None:
        ledger.append({"kind": kind, "id": element_id, "role": role, "evidence": evidence, "display_text": display})
    if "title_evidence" in model["figure"]:
        add("figure", model["figure"]["id"], "title", model["figure"]["title_evidence"], model["figure"]["title"])
    for panel in model["panels"]:
        add("panel", panel["id"], "label", panel["evidence"], panel["label"])
    for stage in model["stages"]:
        add("stage", stage["id"], "label_and_order", stage["evidence"], stage["label"])
        for member in stage["members"]:
            add("stage_membership", stage["id"], "member:" + member["component"], member["evidence"])
    for container in model["containers"]:
        add("container", container["id"], "label", container["evidence"], container["label"])
        if "parent" in container:
            add("container_containment", container["id"], "parent:" + container["parent"], container["parent_evidence"])
        for member in container["members"]:
            add("container_membership", container["id"], "member:" + member["component"], member["evidence"])
    for component in model["components"]:
        add("component", component["id"], "kind_and_exact_label", component["evidence"], component["label"])
        for port in component["ports"]:
            add("port", component["id"] + "." + port["id"], "exact_port", port["evidence"], port["label"])
        if "step" in component:
            add("step", component["step"]["id"], "label_and_order_on:" + component["id"], component["step"]["evidence"], component["step"]["label"])
    for connection in model["connections"]:
        add("connection", connection["id"], "endpoints_flow_direction", connection["evidence"], connection.get("label"))
        if "role_evidence" in connection:
            add("connection_role", connection["id"], connection["role"], connection["role_evidence"])
    for condition in model["conditions"]:
        add("condition", condition["id"], "target:" + condition["target_type"] + ":" + condition["target_id"], condition["evidence"], condition["text"])
    return ledger


def check_evidence(model: Dict[str, Any], ledger: List[Dict[str, Any]], source_root: Path, verify_quotes: bool) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]], List[Dict[str, str]]]:
    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []
    sources = {source["id"]: source for source in model["sources"]}
    resolved: Dict[str, Path] = {}
    source_records: List[Dict[str, Any]] = []
    text_cache: Dict[str, str] = {}
    for source in model["sources"]:
        raw = source["path"]
        record: Dict[str, Any] = dict(source)
        if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", raw):
            errors.append({"code": "EXTERNAL_SOURCE_PROHIBITED", "path": source["id"], "message": "Use actual local material; no network source is fetched"})
            source_records.append(record)
            continue
        path = Path(raw)
        path = path if path.is_absolute() else source_root / path
        path = path.resolve()
        resolved[source["id"]] = path
        record["resolved_path"] = str(path)
        if not path.is_file():
            errors.append({"code": "SOURCE_MISSING", "path": source["id"], "message": "Actual source material is missing: " + str(path)})
            record["exists"] = False
            source_records.append(record)
            continue
        record["exists"] = True
        try:
            actual = sha256_file(path)
            record["actual_sha256"] = actual
            if "sha256" in source and source["sha256"] != actual:
                errors.append({"code": "SOURCE_HASH_MISMATCH", "path": source["id"], "message": "Expected %s, got %s" % (source["sha256"], actual)})
            if verify_quotes and path.suffix.lower() in TEXT_SUFFIXES:
                text_cache[source["id"]] = normalized_text(path.read_text(encoding="utf-8-sig"))
            elif verify_quotes:
                warnings.append({"code": "QUOTE_NOT_MACHINE_CHECKABLE", "path": source["id"], "message": "Inspect the actual PDF/image/page with runtime tools; standard-library quote checking was not run"})
                record["quote_check"] = "not_run_nontext"
        except (OSError, UnicodeError) as exc:
            errors.append({"code": "SOURCE_READ_FAILURE", "path": source["id"], "message": str(exc)})
        source_records.append(record)
    for entry in ledger:
        evidence = entry["evidence"]
        source_id = evidence["source_id"]
        path = "ledger:" + entry["kind"] + ":" + entry["id"] + ":" + entry["role"]
        if source_id not in sources:
            errors.append({"code": "UNKNOWN_EVIDENCE_SOURCE", "path": path, "message": "Unknown source_id " + source_id})
            continue
        locator = evidence["locator"]
        if "table" in locator and not (locator.get("row") or locator.get("cell")):
            errors.append({"code": "TABLE_LOCATOR_INCOMPLETE", "path": path, "message": "Table evidence must identify a row or cell"})
        if evidence["basis"] in {"visual", "text_and_visual"} and not any(key in locator for key in ("page", "figure", "svg_id")):
            errors.append({"code": "VISUAL_LOCATOR_INCOMPLETE", "path": path, "message": "Visual evidence needs page, figure, or source svg_id"})
        if evidence["basis"] in {"text", "text_and_visual"} and entry["display_text"]:
            if normalized_text(entry["display_text"]) not in normalized_text(evidence["quote"]):
                errors.append({"code": "EXACT_LABEL_NOT_IN_QUOTE", "path": path, "message": "Displayed text %r is not verbatim in the evidence quote" % entry["display_text"]})
        if verify_quotes and evidence["basis"] in {"text", "text_and_visual"} and source_id in text_cache:
            if normalized_text(evidence["quote"]) not in text_cache[source_id]:
                errors.append({"code": "SOURCE_QUOTE_MISMATCH", "path": path, "message": "Evidence quote is absent from the referenced UTF-8 source after whitespace normalization"})
    return source_records, errors, warnings


def display_width(text: str, size: float) -> float:
    units = 0.0
    for char in text:
        units += 1.0 if unicodedata.east_asian_width(char) in ("W", "F") else (2.2 if char == "\t" else 0.56)
    return units * size


def wrap_text(text: str, width: float, size: float) -> List[str]:
    lines: List[str] = []
    for paragraph in text.split("\n"):
        remaining = paragraph.strip()
        if not remaining:
            lines.append("")
        while remaining:
            if display_width(remaining, size) <= width:
                lines.append(remaining)
                break
            cut, last_space = 0, -1
            for index, char in enumerate(remaining):
                if char.isspace(): last_space = index
                if display_width(remaining[:index + 1], size) > width:
                    cut = last_space if last_space > 0 else max(1, index)
                    break
            if cut <= 0: cut = 1
            lines.append(remaining[:cut].strip())
            remaining = remaining[cut:].strip()
    return lines or [""]


def inside(inner: Dict[str, Any], outer: Dict[str, Any], header: float = 0) -> bool:
    return (inner["x"] >= outer["x"] and inner["y"] >= outer["y"] + header and
            inner["x"] + inner["width"] <= outer["x"] + outer["width"] and
            inner["y"] + inner["height"] <= outer["y"] + outer["height"])


def in_canvas(item: Dict[str, Any], figure: Dict[str, Any]) -> bool:
    return item["x"] >= 0 and item["y"] >= 0 and item["x"] + item["width"] <= figure["width"] and item["y"] + item["height"] <= figure["height"]


def overlap(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    return a["x"] < b["x"] + b["width"] and a["x"] + a["width"] > b["x"] and a["y"] < b["y"] + b["height"] and a["y"] + a["height"] > b["y"]


def category(kind: str) -> str:
    if kind in APPARATUS_KINDS: return "apparatus"
    if kind in CONTROL_KINDS: return "control"
    if kind in ROUTE_KINDS: return "route"
    if kind in DECISION_KINDS: return "decision"
    if kind in TERMINAL_KINDS: return "terminal"
    return "other"


def port_point(component: Dict[str, Any], port: Dict[str, Any]) -> Tuple[float, float]:
    if port["side"] == "N": return component["x"] + component["width"] * port["offset"], component["y"]
    if port["side"] == "S": return component["x"] + component["width"] * port["offset"], component["y"] + component["height"]
    if port["side"] == "W": return component["x"], component["y"] + component["height"] * port["offset"]
    return component["x"] + component["width"], component["y"] + component["height"] * port["offset"]


def endpoint_key(endpoint: Dict[str, Any]) -> str:
    return endpoint["component"] + "." + endpoint["port"]


def connection_points(connection: Dict[str, Any], components: Dict[str, Any]) -> List[Tuple[float, float]]:
    source = components[connection["from"]["component"]]
    target = components[connection["to"]["component"]]
    source_port = next(port for port in source["ports"] if port["id"] == connection["from"]["port"])
    target_port = next(port for port in target["ports"] if port["id"] == connection["to"]["port"])
    return [port_point(source, source_port)] + [(point["x"], point["y"]) for point in connection["waypoints"]] + [port_point(target, target_port)]


def polyline_midpoint(points: List[Tuple[float, float]]) -> Tuple[float, float]:
    lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
    halfway = sum(lengths) / 2
    traversed = 0.0
    for (a, b), length in zip(zip(points, points[1:]), lengths):
        if length > 0 and traversed + length >= halfway:
            ratio = (halfway - traversed) / length
            return a[0] + ratio * (b[0] - a[0]), a[1] + ratio * (b[1] - a[1])
        traversed += length
    return points[len(points) // 2]


def orient(a: Tuple[float, float], b: Tuple[float, float], c: Tuple[float, float]) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def segments_cross(a: Tuple[float, float], b: Tuple[float, float], c: Tuple[float, float], d: Tuple[float, float]) -> bool:
    if min(a[0], b[0]) > max(c[0], d[0]) + 1e-7 or min(c[0], d[0]) > max(a[0], b[0]) + 1e-7: return False
    if min(a[1], b[1]) > max(c[1], d[1]) + 1e-7 or min(c[1], d[1]) > max(a[1], b[1]) + 1e-7: return False
    return orient(a, b, c) * orient(a, b, d) < -1e-7 and orient(c, d, a) * orient(c, d, b) < -1e-7


def segment_hits_box(a: Tuple[float, float], b: Tuple[float, float], box: Dict[str, Any]) -> bool:
    # Liang-Barsky clipping; touching an endpoint component is excluded by caller.
    x0, y0, x1, y1 = box["x"] + 1, box["y"] + 1, box["x"] + box["width"] - 1, box["y"] + box["height"] - 1
    if x0 >= x1 or y0 >= y1: return False
    dx, dy = b[0] - a[0], b[1] - a[1]
    t0, t1 = 0.0, 1.0
    for p, q in [(-dx, a[0] - x0), (dx, x1 - a[0]), (-dy, a[1] - y0), (dy, y1 - a[1])]:
        if abs(p) < 1e-12:
            if q < 0: return False
        else:
            ratio = q / p
            if p < 0: t0 = max(t0, ratio)
            else: t1 = min(t1, ratio)
            if t0 > t1: return False
    return True


def scientific_ids(model: Dict[str, Any]) -> List[str]:
    ids = [model["figure"]["id"], model["legend"]["id"]]
    for name in ("panels", "stages", "containers", "components", "connections", "conditions"):
        ids.extend(item["id"] for item in model[name])
    ids.extend(component["step"]["id"] for component in model["components"] if "step" in component)
    return ids


def open_issue_for(model: Dict[str, Any], element_id: str, types: set) -> bool:
    return any(issue["status"] == "open" and issue["type"] in types and element_id in issue["elements"] for issue in model["issues"])


def cyclic_components(nodes: Sequence[str], adjacency: Dict[str, Sequence[str]]) -> List[List[str]]:
    """Iterative Tarjan SCCs; returns components that contain a directed cycle.

    Sourced feedback/recycle edges are removed by the caller first, so every
    returned component is an unsourced cycle. Iteration avoids recursion limits
    on long sourced apparatus trains.
    """
    index = 0
    indices: Dict[str, int] = {}
    low: Dict[str, int] = {}
    stack: List[str] = []
    on_stack: set = set()
    components: List[List[str]] = []
    for root in nodes:
        if root in indices:
            continue
        indices[root] = low[root] = index
        index += 1
        stack.append(root)
        on_stack.add(root)
        work: List[Tuple[str, int]] = [(root, 0)]
        while work:
            node, position = work[-1]
            neighbours = adjacency.get(node, ())
            if position < len(neighbours):
                work[-1] = (node, position + 1)
                target = neighbours[position]
                if target not in indices:
                    indices[target] = low[target] = index
                    index += 1
                    stack.append(target)
                    on_stack.add(target)
                    work.append((target, 0))
                elif target in on_stack:
                    low[node] = min(low[node], indices[target])
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == indices[node]:
                component: List[str] = []
                while True:
                    member = stack.pop()
                    on_stack.remove(member)
                    component.append(member)
                    if member == node:
                        break
                if len(component) > 1 or node in adjacency.get(node, ()):
                    components.append(sorted(component))
    return components


def semantic_checks(model: Dict[str, Any]) -> Tuple[List[Dict[str, str]], List[Dict[str, str]], Dict[str, Any]]:
    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []
    figure = model["figure"]
    def err(code: str, path: str, message: str) -> None: errors.append({"code": code, "path": path, "message": message})
    def warn(code: str, path: str, message: str) -> None: warnings.append({"code": code, "path": path, "message": message})
    collections = {name: {item["id"]: item for item in model[name]} for name in ("sources", "panels", "stages", "containers", "components", "connections", "conditions", "issues")}
    ids = [source["id"] for source in model["sources"]] + scientific_ids(model) + [issue["id"] for issue in model["issues"]]
    duplicates = sorted({item for item in ids if ids.count(item) > 1})
    for item in duplicates: err("DUPLICATE_ID", item, "Stable IDs must be globally unique across source and scientific element classes")
    components = collections["components"]
    ports: Dict[str, Dict[str, Any]] = {}
    steps: Dict[str, Dict[str, Any]] = {}
    all_reference_ids = set(scientific_ids(model))
    for issue in model["issues"]:
        if issue["status"] == "resolved" and "resolution" not in issue:
            err("RESOLUTION_MISSING", issue["id"], "Resolved issue needs an honest resolution record")
        for element in issue["elements"]:
            if element not in all_reference_ids: err("ISSUE_TARGET_UNKNOWN", issue["id"], "Unknown element ID " + element)
        if issue["status"] == "open": warn("OPEN_ISSUE", issue["id"], issue["type"] + ": " + issue["detail"])
    for name in ("panels", "stages", "containers", "components", "conditions"):
        for item in model[name]:
            if not in_canvas(item, figure): err("OUTSIDE_CANVAS", item["id"], "Move/resize the item entirely inside the figure canvas")
    legend = model["legend"]
    if not in_canvas(legend, figure): err("LEGEND_OUTSIDE_CANVAS", legend["id"], "Legend must fit on the canvas")
    for index, first in enumerate(model["panels"]):
        for second in model["panels"][index + 1:]:
            if overlap(first, second): err("PANEL_OVERLAP", first["id"] + "/" + second["id"], "Combined-figure panels must be disjoint")
    for index, first in enumerate(model["components"]):
        for second in model["components"][index + 1:]:
            if overlap(first, second): err("COMPONENT_OVERLAP", first["id"] + "/" + second["id"], "Component boxes overlap; revise explicit layout")
    for component in model["components"]:
        if component["panel"] not in collections["panels"]:
            err("UNKNOWN_PANEL", component["id"], component["panel"])
        elif not inside(component, collections["panels"][component["panel"]], 36):
            err("PANEL_MEMBERSHIP_GEOMETRY", component["id"], "Component must lie in its declared panel below the panel label band")
        local_ports: Dict[str, Any] = {}
        for port in component["ports"]:
            if port["id"] in local_ports: err("DUPLICATE_PORT_ID", component["id"] + "." + port["id"], "Port IDs must be unique within a component")
            local_ports[port["id"]] = port
            compound_key = component["id"] + "." + port["id"]
            if compound_key in ports: err("DUPLICATE_PORT_ADDRESS", compound_key, "Component/port IDs create an ambiguous compound address; rename one stable ID")
            ports[compound_key] = port
            if port["flow"] == "unspecified" and not open_issue_for(model, component["id"], {"missing_material"}):
                err("UNRECORDED_MISSING_PORT_TYPE", component["id"] + "." + port["id"], "Unspecified port flow requires an open missing_material issue on the component")
        for index, first in enumerate(component["ports"]):
            p1 = port_point(component, first)
            for second in component["ports"][index + 1:]:
                p2 = port_point(component, second)
                if math.dist(p1, p2) < 1: err("PORT_OVERLAP", component["id"], "Two ports occupy the same point; use explicit distinct side/offset")
                elif math.dist(p1, p2) < 12: warn("PORT_CROWDING", component["id"], "Port markers are under 12 units apart; inspect alignment and label clearance")
        if "step" in component:
            step = component["step"]
            steps[step["id"]] = step
            if category(component["kind"]) not in {"route", "decision", "terminal", "other"}:
                warn("APPARATUS_STEP_LABEL", component["id"], "An apparatus unit carries a step number; verify this is explicitly sourced rather than inferred order")
    stage_membership: Dict[str, str] = {}
    for stage in model["stages"]:
        if stage["panel"] not in collections["panels"]: err("UNKNOWN_PANEL", stage["id"], stage["panel"])
        elif not inside(stage, collections["panels"][stage["panel"]], 36): err("PANEL_MEMBERSHIP_GEOMETRY", stage["id"], "Stage must lie in its panel")
        for member in stage["members"]:
            cid = member["component"]
            if cid not in components: err("UNKNOWN_STAGE_MEMBER", stage["id"], cid); continue
            if cid in stage_membership: err("MULTIPLE_STAGE_PARENTS", cid, "A component has more than one immediate stage")
            stage_membership[cid] = stage["id"]
            if components[cid]["panel"] != stage["panel"]: err("STAGE_PANEL_MISMATCH", cid, "Component and stage panels differ")
            if not inside(components[cid], stage, 32): err("STAGE_CONTAINMENT_GEOMETRY", cid, "Component must be inside its stage below the label band")
    for index, first in enumerate(model["stages"]):
        for second in model["stages"][index + 1:]:
            if overlap(first, second): err("STAGE_OVERLAP", first["id"] + "/" + second["id"], "Stages are logical groups and must not ambiguously overlap")
    container_membership: Dict[str, str] = {}
    for container in model["containers"]:
        if container["panel"] not in collections["panels"]: err("UNKNOWN_PANEL", container["id"], container["panel"])
        elif not inside(container, collections["panels"][container["panel"]], 36): err("PANEL_MEMBERSHIP_GEOMETRY", container["id"], "Container must lie in its panel")
        if "parent" in container:
            parent = collections["containers"].get(container["parent"])
            if not parent: err("UNKNOWN_CONTAINER_PARENT", container["id"], container["parent"])
            elif not inside(container, parent, 32): err("CONTAINER_CONTAINMENT_GEOMETRY", container["id"], "Nested container must be inside its sourced parent")
        for member in container["members"]:
            cid = member["component"]
            if cid not in components: err("UNKNOWN_CONTAINER_MEMBER", container["id"], cid); continue
            if cid in container_membership: err("MULTIPLE_CONTAINER_PARENTS", cid, "Component has multiple immediate physical containers")
            container_membership[cid] = container["id"]
            if components[cid]["panel"] != container["panel"]: err("CONTAINER_PANEL_MISMATCH", cid, "Component and container panels differ")
            if not inside(components[cid], container, 32): err("CONTAINER_CONTAINMENT_GEOMETRY", cid, "Component must be geometrically inside its sourced container")
    for container in model["containers"]:
        seen, current = set(), container
        while "parent" in current:
            if current["id"] in seen: err("CONTAINER_CYCLE", container["id"], "Container parent cycle"); break
            seen.add(current["id"])
            current = collections["containers"].get(current["parent"], {})
            if not current: break
    def container_ancestor(ancestor: Dict[str, Any], descendant: Dict[str, Any]) -> bool:
        seen = set()
        current = descendant
        while "parent" in current and current["parent"] not in seen:
            seen.add(current["parent"])
            if current["parent"] == ancestor["id"]: return True
            current = collections["containers"].get(current["parent"], {})
        return False
    for index, first in enumerate(model["containers"]):
        for second in model["containers"][index + 1:]:
            nested = container_ancestor(first, second) or container_ancestor(second, first)
            if not nested and overlap(first, second): err("CONTAINER_OVERLAP", first["id"] + "/" + second["id"], "Non-nested physical containers overlap")
    routes: Dict[str, List[Tuple[float, float]]] = {}
    endpoint_degrees: Dict[str, int] = {}
    for connection in model["connections"]:
        cid = connection["id"]
        source_id, target_id = connection["from"]["component"], connection["to"]["component"]
        source_key, target_key = endpoint_key(connection["from"]), endpoint_key(connection["to"])
        if source_key not in ports or target_key not in ports:
            err("UNKNOWN_CONNECTION_ENDPOINT", cid, "Both ends must identify an existing component and explicit port: %s -> %s" % (source_key, target_key)); continue
        if source_key == target_key or source_id == target_id:
            err("SELF_CONNECTION_UNSUPPORTED", cid, "Do not invent a self-loop; use a sourced intermediate component/port")
        endpoint_degrees[source_key] = endpoint_degrees.get(source_key, 0) + 1
        endpoint_degrees[target_key] = endpoint_degrees.get(target_key, 0) + 1
        source_component, target_component = components[source_id], components[target_id]
        if source_component["panel"] != target_component["panel"]:
            if not connection.get("cross_panel", False): err("CROSS_PANEL_NOT_DECLARED", cid, "Cross-panel connection must be explicitly declared and source-reviewed")
            else: warn("CROSS_PANEL_CONNECTION", cid, "Inspect that this sourced cross-panel route is not an accidental panel shortcut")
        if connection["direction"] == "unknown" and not open_issue_for(model, cid, {"ambiguous_source", "source_conflict"}):
            err("UNRECORDED_UNKNOWN_DIRECTION", cid, "Unknown direction requires uncertainty plus an open ambiguous_source/source_conflict issue")
        if (connection["flow"] == "unspecified" or connection["connector"] == "unspecified") and not open_issue_for(model, cid, {"missing_material"}):
            err("UNRECORDED_MISSING_CONNECTOR", cid, "Unspecified flow/connector requires an open missing_material issue; never silently select a tube or wire")
        if connection["role"] == "branch" and "role_evidence" not in connection:
            err("ROLE_EVIDENCE_REQUIRED", cid, "Branch role requires role_evidence")
        if connection["flow"] == "sequence":
            if connection["direction"] != "from_to": err("SEQUENCE_DIRECTION", cid, "Step sequence requires source-bound from_to direction; feedback is a separate sourced backward connection")
            if connection["connector"] not in {"route", "other", "unspecified"}: err("SEQUENCE_CONNECTOR", cid, "Technical sequence is a route, not a tube/wire")
            if "step" not in source_component or "step" not in target_component:
                err("SEQUENCE_STEP_REQUIRED", cid, "Both endpoints of a sequence connection must carry sourced steps")
            else:
                before, after = source_component["step"]["order"], target_component["step"]["order"]
                if connection["role"] in {"feedback", "recycle"}:
                    if before <= after: warn("FEEDBACK_ORDER", cid, "Feedback/recycle does not go backward in step order; verify source mapping")
                elif before >= after:
                    err("STEP_ORDER_CONTRADICTION", cid, "Non-feedback sequence has source step order %s -> %s" % (before, after))
                source_stage, target_stage = stage_membership.get(source_id), stage_membership.get(target_id)
                if source_stage and target_stage and source_stage != target_stage and connection["role"] not in {"feedback", "recycle"}:
                    source_order = collections["stages"][source_stage]["order"]
                    target_order = collections["stages"][target_stage]["order"]
                    if source_order > target_order: err("STAGE_ORDER_CONTRADICTION", cid, "Non-feedback sequence moves from stage order %s to %s" % (source_order, target_order))
        if connection["flow"] == "material" and connection["connector"] in {"wire", "cable", "signal"}:
            err("FLOW_CONNECTOR_MISMATCH", cid, "Material cannot be visually encoded as an information wire/signal")
        if connection["flow"] == "information" and connection["connector"] in {"tube", "pipe", "hose", "duct"}:
            err("FLOW_CONNECTOR_MISMATCH", cid, "Information cannot be silently represented by a material tube/duct")
        for endpoint in (connection["from"], connection["to"]):
            port = ports[endpoint["component"] + "." + endpoint["port"]]
            if port["flow"] not in {"unspecified", "other"} and connection["flow"] not in {"unspecified", "other"} and port["flow"] != connection["flow"]:
                err("PORT_FLOW_MISMATCH", cid, "Connection flow %s disagrees with port %s flow %s" % (connection["flow"], endpoint_key(endpoint), port["flow"]))
        points = connection_points(connection, components)
        routes[cid] = points
        for point in points:
            if not (0 <= point[0] <= figure["width"] and 0 <= point[1] <= figure["height"]): err("ROUTE_OUTSIDE_CANVAS", cid, "Every port/waypoint must lie inside the canvas")
        for a, b in zip(points, points[1:]):
            if math.dist(a, b) < 1e-7: err("ZERO_LENGTH_SEGMENT", cid, "Remove duplicate waypoints or revise explicit ports")
    for key, degree in endpoint_degrees.items():
        if degree > 1: warn("SHARED_PORT", key, "Port has degree %d; verify the source explicitly supports branching/junction and inspect the joint" % degree)
    for connection in model["connections"]:
        if connection["role"] == "branch":
            source_key, target_key = endpoint_key(connection["from"]), endpoint_key(connection["to"])
            if endpoint_degrees.get(source_key, 0) < 2 and endpoint_degrees.get(target_key, 0) < 2 and components.get(connection["from"]["component"], {}).get("kind") not in {"splitter", "junction", "decision"}:
                warn("BRANCH_WITHOUT_SHARED_NODE", connection["id"], "Branch has no shared port or explicit splitter/junction/decision; verify topology")
    route_items = list(routes.items())
    for index, (first_id, first) in enumerate(route_items):
        first_segments = list(zip(first, first[1:]))
        for second_id, second in route_items[index + 1:]:
            if any(segments_cross(a, b, c, d) for a, b in first_segments for c, d in zip(second, second[1:])):
                warn("CONNECTION_CROSSING", first_id + "/" + second_id, "Routes cross; add explicit waypoints or visually justify the crossing")
    for connection in model["connections"]:
        if connection["id"] not in routes: continue
        endpoint_components = {connection["from"]["component"], connection["to"]["component"]}
        for a, b in zip(routes[connection["id"]], routes[connection["id"]][1:]):
            for component in model["components"]:
                if component["id"] not in endpoint_components and segment_hits_box(a, b, component):
                    warn("ROUTE_THROUGH_COMPONENT", connection["id"] + "/" + component["id"], "A route crosses an unrelated component; revise waypoints")
                    break
    # Every directed cycle must contain an explicitly sourced feedback/recycle
    # edge. Remove those edges, then find any remaining cycle by SCC. This is
    # stronger than inspecting only DFS back-edge paths: a component with one
    # sourced recycle and a second unsourced loop is still rejected.
    connection_map = collections["connections"]
    residual: Dict[str, List[str]] = {node: [] for node in components}
    for connection in model["connections"]:
        if connection["direction"] != "from_to" or connection["role"] in {"feedback", "recycle"}:
            continue
        source_id = connection["from"]["component"]
        if source_id in residual:
            residual[source_id].append(connection["to"]["component"])
    for component_group in cyclic_components(list(components), residual):
        err("UNSOURCED_CYCLE_ROLE", ",".join(component_group),
            "Directed cycle among %s remains after sourced feedback/recycle edges are removed; add source-backed feedback/recycle semantics or correct the topology" % " -> ".join(component_group))
    stage_orders: Dict[int, str] = {}
    for stage in model["stages"]:
        if stage["order"] in stage_orders: warn("DUPLICATE_STAGE_ORDER", stage["id"], "Stage order %d also appears on %s; retain only for explicitly sourced parallel numbering" % (stage["order"], stage_orders[stage["order"]]))
        stage_orders[stage["order"]] = stage["id"]
    order_steps: Dict[int, str] = {}
    for component in model["components"]:
        if "step" in component:
            order = component["step"]["order"]
            if order in order_steps: warn("DUPLICATE_STEP_ORDER", component["step"]["id"], "Step order %d also appears on %s; retain only if the source explicitly uses parallel/shared numbering" % (order, order_steps[order]))
            order_steps[order] = component["step"]["id"]
    for condition in model["conditions"]:
        target_type, target_id = condition["target_type"], condition["target_id"]
        target = None
        target_panel = None
        if target_type == "component":
            target = components.get(target_id)
            if target: target_panel = target["panel"]
        elif target_type == "connection":
            target = connection_map.get(target_id)
            if target and target["from"]["component"] in components: target_panel = components[target["from"]["component"]]["panel"]
        elif target_type == "step":
            target = steps.get(target_id)
            owner = next((item for item in model["components"] if item.get("step", {}).get("id") == target_id), None)
            if owner: target_panel = owner["panel"]
        elif target_type == "stage":
            target = collections["stages"].get(target_id)
            if target: target_panel = target["panel"]
        elif target_type == "container":
            target = collections["containers"].get(target_id)
            if target: target_panel = target["panel"]
        if target is None: err("UNKNOWN_CONDITION_TARGET", condition["id"], target_type + ":" + target_id)
        elif target_panel in collections["panels"] and not inside(condition, collections["panels"][target_panel]):
            err("CONDITION_PANEL_MISMATCH", condition["id"], "Condition must be visually located in its declared target's panel; do not imply assignment to another panel")
        lines = wrap_text(condition["text"], condition["width"] - 14, 11)
        if len(lines) * 14 + 12 > condition["height"]: err("CONDITION_TEXT_OVERFLOW", condition["id"], "Increase condition box height; never truncate source text")
        for component in model["components"]:
            if overlap(condition, component): warn("CONDITION_COMPONENT_OVERLAP", condition["id"] + "/" + component["id"], "Condition box overlaps a component; inspect actual preview")
    for component in model["components"]:
        size = figure.get("font_size", 15)
        lines = wrap_text(component["label"], max(20, component["width"] - 48), size)
        extra = 17 if "step" in component else 0
        if len(lines) * size * 1.18 + 18 + extra > component["height"]:
            err("COMPONENT_TEXT_OVERFLOW", component["id"], "Wrapped exact label/step needs more height; enlarge rather than truncate")
    for panel in model["panels"]:
        if len(wrap_text(panel["label"], panel["width"] - 24, 16)) != 1: err("PANEL_LABEL_OVERFLOW", panel["id"], "Panel label must fit one line")
    for stage in model["stages"]:
        rendered_label = str(stage["order"]) + " | " + stage["label"]
        if len(wrap_text(rendered_label, stage["width"] - 24, 11)) != 1: err("GROUP_LABEL_OVERFLOW", stage["id"], "Rendered stage order and label must fit one line")
    for container in model["containers"]:
        if len(wrap_text(container["label"], container["width"] - 24, 11)) != 1: err("GROUP_LABEL_OVERFLOW", container["id"], "Container label must fit one line")
    if "title_evidence" not in figure: warn("TITLE_EVIDENCE_NOT_DECLARED", figure["id"], "A layout/task title is allowed, but do not present it as a sourced scientific claim")
    if display_width(figure["title"], 22) > figure["width"] - 40: err("TITLE_OVERFLOW", figure["id"], "Figure title exceeds canvas width")
    for panel in model["panels"]:
        if overlap(panel, legend): warn("LEGEND_PANEL_OVERLAP", legend["id"] + "/" + panel["id"], "Legend overlaps a panel; inspect and revise layout")
    context = {"collections": collections, "ports": ports, "steps": steps, "routes": routes, "stage_membership": stage_membership, "container_membership": container_membership}
    return errors, warnings, context


def source_attributes(evidence: Dict[str, Any]) -> Dict[str, str]:
    return {"data-source-id": evidence["source_id"], "data-source-locator": locator_text(evidence), "data-evidence-basis": evidence["basis"]}


def add_text(parent: ET.Element, element_id: str, text: str, x: float, y: float, size: float, color: str = "#111827", anchor: str = "middle", weight: Optional[str] = None, lines: Optional[List[str]] = None) -> ET.Element:
    attrs = {"id": element_id, "x": fmt(x), "y": fmt(y), "text-anchor": anchor, "font-size": fmt(size), "fill": color, "data-full-label": text}
    if weight: attrs["font-weight"] = weight
    element = sub(parent, "text", **attrs)
    wrapped = [text] if lines is None else lines
    if len(wrapped) == 1:
        element.text = wrapped[0]
    else:
        for index, line in enumerate(wrapped):
            tspan = sub(element, "tspan", id=element_id + ".line." + str(index + 1), x=fmt(x), y=fmt(y + index * size * 1.18))
            tspan.text = line
    return element


def layer(root: ET.Element, identifier: str, label: str) -> ET.Element:
    return sub(root, "g", id=identifier, **{"inkscape:groupmode": "layer", "inkscape:label": label, "data-layer": label})


def draw_arrow(parent: ET.Element, identifier: str, point: Tuple[float, float], previous: Tuple[float, float], color: str) -> None:
    dx, dy = point[0] - previous[0], point[1] - previous[1]
    length = math.hypot(dx, dy)
    if length < 1e-9: return
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    back = (point[0] - ux * 12, point[1] - uy * 12)
    left = (back[0] + px * 5, back[1] + py * 5)
    right = (back[0] - px * 5, back[1] - py * 5)
    sub(parent, "polygon", id=identifier, points=" ".join(fmt(x) + "," + fmt(y) for x, y in (point, left, right)), fill=color, stroke=color, stroke_width="1", data_arrowhead="explicit-editable-geometry")


def connection_style(connection: Dict[str, Any]) -> Dict[str, Any]:
    style = dict(FLOW_STYLE[connection["flow"]])
    if connection["direction"] == "unknown":
        style["color"], style["dash"] = "#78716C", "3 3"
    return style


def draw_component_icon(parent: ET.Element, component: Dict[str, Any], color: str) -> None:
    cid, kind = component["id"], component["kind"]
    x, y = component["x"] + 10, component["y"] + component["height"] / 2 - 8
    common = {"fill": "none", "stroke": color, "stroke_width": "1.8", "stroke_linecap": "round", "stroke_linejoin": "round"}
    if kind == "pump":
        sub(parent, "circle", id="icon-" + cid, cx=fmt(x + 13), cy=fmt(y), r="12", **common)
        sub(parent, "path", id="icon-pump-arrow-" + cid, d="M %s %s L %s %s L %s %s Z" % (fmt(x + 9), fmt(y - 5), fmt(x + 20), fmt(y), fmt(x + 9), fmt(y + 5)), fill=color, stroke="none")
    elif kind == "valve":
        sub(parent, "path", id="icon-" + cid, d="M %s %s L %s %s L %s %s L %s %s Z M %s %s L %s %s L %s %s L %s %s Z" % (fmt(x), fmt(y - 9), fmt(x + 13), fmt(y), fmt(x), fmt(y + 9), fmt(x), fmt(y - 9), fmt(x + 13), fmt(y), fmt(x + 26), fmt(y - 9), fmt(x + 26), fmt(y + 9), fmt(x + 13), fmt(y)), **common)
    elif kind in CONTROL_KINDS:
        sub(parent, "circle", id="icon-" + cid, cx=fmt(x + 13), cy=fmt(y), r="11", **common)
        sub(parent, "path", id="icon-control-" + cid, d="M %s %s L %s %s M %s %s L %s %s" % (fmt(x + 13), fmt(y - 15), fmt(x + 13), fmt(y - 11), fmt(x + 13), fmt(y + 11), fmt(x + 13), fmt(y + 15)), **common)
    elif kind in {"reactor", "vessel", "tank", "column"}:
        sub(parent, "rect", id="icon-" + cid, x=fmt(x + 4), y=fmt(y - 13), width="18", height="26", rx="7", **common)
        sub(parent, "path", id="icon-vessel-" + cid, d="M %s %s L %s %s M %s %s L %s %s" % (fmt(x + 13), fmt(y - 17), fmt(x + 13), fmt(y + 7), fmt(x + 7), fmt(y + 7), fmt(x + 19), fmt(y + 7)), **common)
    elif kind == "decision":
        sub(parent, "polygon", id="icon-" + cid, points="%s,%s %s,%s %s,%s %s,%s" % (fmt(x + 13), fmt(y - 13), fmt(x + 26), fmt(y), fmt(x + 13), fmt(y + 13), fmt(x), fmt(y)), **common)
    elif kind in ROUTE_KINDS:
        sub(parent, "path", id="icon-" + cid, d="M %s %s L %s %s L %s %s L %s %s M %s %s L %s %s" % (fmt(x), fmt(y - 8), fmt(x + 18), fmt(y - 8), fmt(x + 18), fmt(y + 8), fmt(x), fmt(y + 8), fmt(x + 18), fmt(y), fmt(x + 26), fmt(y)), **common)
    else:
        sub(parent, "rect", id="icon-" + cid, x=fmt(x + 2), y=fmt(y - 11), width="22", height="22", rx="3", **common)


def used_legend_entries(model: Dict[str, Any]) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for flow in FLOW_STYLE:
        if any(connection["flow"] == flow for connection in model["connections"]):
            entries.append({"kind": "flow", "key": flow, "label": FLOW_STYLE[flow]["label"]})
    for direction in ("from_to", "bidirectional", "undirected", "unknown"):
        if any(connection["direction"] == direction for connection in model["connections"]):
            labels = {"from_to": "Directed from explicit from-port to to-port — filled arrow", "bidirectional": "Sourced bidirectional flow — arrows at both ends", "undirected": "Sourced connection without asserted flow direction — no arrow", "unknown": "Direction unresolved — gray dashed line and uncertainty issue"}
            entries.append({"kind": "direction", "key": direction, "label": labels[direction]})
    for cat in CATEGORY_STYLE:
        if any(category(component["kind"]) == cat for component in model["components"]):
            entries.append({"kind": "category", "key": cat, "label": CATEGORY_STYLE[cat]["label"]})
    if model["stages"]: entries.append({"kind": "note", "label": "Slate dashed group = sourced logical stage; order is explicit"})
    if model["containers"]: entries.append({"kind": "note", "label": "Teal solid group = sourced physical containment, not a flow arrow"})
    if model["conditions"]: entries.append({"kind": "note", "label": "Amber callout = sourced condition attached to its declared target"})
    return entries


def build_svg(model: Dict[str, Any], context: Dict[str, Any], ledger: List[Dict[str, Any]], model_digest: str, schema_digest: str) -> Tuple[bytes, List[Dict[str, Any]]]:
    figure = model["figure"]
    base_size = figure.get("font_size", 15)
    family = figure.get("font_family", "Arial, Helvetica, sans-serif")
    components = context["collections"]["components"]
    root = ET.Element(qname("svg"), {"id": "apparatus-route-root", "width": fmt(figure["width"]) + "px", "height": fmt(figure["height"]) + "px", "viewBox": "0 0 %s %s" % (fmt(figure["width"]), fmt(figure["height"])), "version": "1.1", "font-family": family, "color-interpolation": "sRGB", "role": "img", "aria-labelledby": "figure-accessible-title figure-accessible-description", "data-model-sha256": model_digest, "data-case-id": str(model["case_id"]), "data-schema-version": SCHEMA_VERSION})
    title = sub(root, "title", id="figure-accessible-title"); title.text = figure["title"]
    desc = sub(root, "desc", id="figure-accessible-description"); desc.text = "Native editable apparatus and technical route diagram. Explicit ports and source locators are recorded. Technical checks do not certify scientific correctness or experimental soundness."
    metadata = sub(root, "metadata", id="metadata-provenance")
    metadata.text = json.dumps({"generator": "apparatus_tool.py", "tool_version": TOOL_VERSION, "schema_sha256": schema_digest, "model_sha256": model_digest, "scientific_correctness_certified": False, "ledger": ledger}, ensure_ascii=False, sort_keys=True)
    sub(root, "rect", id="canvas-background", x="0", y="0", width=fmt(figure["width"]), height=fmt(figure["height"]), fill=figure.get("background", "#FFFFFF"), stroke="none")
    title_layer = layer(root, "layer-title", "Title and case identification")
    add_text(title_layer, "figure-heading", figure["title"], figure["width"] / 2, 28, 22, weight="bold")
    add_text(title_layer, "figure-case", "case_id: " + str(model["case_id"]) + " · source-bound; technical checks are not scientific certification", 20, 51, 10, "#475569", "start")
    if model.get("synthetic_example") is True:
        add_text(title_layer, "synthetic-watermark", "SYNTHETIC EXAMPLE — NOT AN OFFICIAL CASE OR SCIENTIFIC EVIDENCE", figure["width"] - 20, 51, 11, "#B91C1C", "end", "bold")
    panel_layer = layer(root, "layer-panels", "Combined figure panels")
    for panel in model["panels"]:
        group = sub(panel_layer, "g", id="panel-" + panel["id"], data_element_id=panel["id"], data_panel_kind=panel["kind"], **source_attributes(panel["evidence"]))
        sub(group, "rect", id="panel-" + panel["id"] + "-shape", x=fmt(panel["x"]), y=fmt(panel["y"]), width=fmt(panel["width"]), height=fmt(panel["height"]), rx="7", fill="#FFFFFF", stroke="#64748B", stroke_width="1.4")
        add_text(group, "panel-" + panel["id"] + "-label", panel["label"], panel["x"] + 12, panel["y"] + 23, 16, "#0F172A", "start", "bold")
    stage_layer = layer(root, "layer-stages", "Sourced logical stages")
    for stage in model["stages"]:
        group = sub(stage_layer, "g", id="stage-" + stage["id"], data_element_id=stage["id"], data_panel=stage["panel"], data_order=stage["order"], **source_attributes(stage["evidence"]))
        sub(group, "rect", id="stage-" + stage["id"] + "-shape", x=fmt(stage["x"]), y=fmt(stage["y"]), width=fmt(stage["width"]), height=fmt(stage["height"]), rx="7", fill="#F8FAFC", fill_opacity="0.65", stroke="#64748B", stroke_width="1.4", stroke_dasharray="7 4")
        add_text(group, "stage-" + stage["id"] + "-label", str(stage["order"]) + " | " + stage["label"], stage["x"] + 10, stage["y"] + 21, 11, "#334155", "start", "bold")
    container_layer = layer(root, "layer-containers", "Sourced physical containment")
    for container in model["containers"]:
        group = sub(container_layer, "g", id="container-" + container["id"], data_element_id=container["id"], data_container_kind=container["kind"], data_parent=container.get("parent"), **source_attributes(container["evidence"]))
        sub(group, "rect", id="container-" + container["id"] + "-shape", x=fmt(container["x"]), y=fmt(container["y"]), width=fmt(container["width"]), height=fmt(container["height"]), rx="8", fill="#F0FDFA", fill_opacity="0.35", stroke="#0F766E", stroke_width="1.8")
        add_text(group, "container-" + container["id"] + "-label", container["label"], container["x"] + 10, container["y"] + 21, 11, "#115E59", "start", "bold")
    connection_layer = layer(root, "layer-connections", "Explicit port-to-port flows and sequence")
    for connection in model["connections"]:
        if connection["id"] not in context["routes"]: continue
        cid, points = connection["id"], context["routes"][connection["id"]]
        style = connection_style(connection)
        group = sub(connection_layer, "g", id="connection-" + cid, data_element_id=cid, data_from=endpoint_key(connection["from"]), data_to=endpoint_key(connection["to"]), data_flow=connection["flow"], data_connector=connection["connector"], data_direction=connection["direction"], data_role=connection["role"], **source_attributes(connection["evidence"]))
        data = "M " + " L ".join(fmt(x) + " " + fmt(y) for x, y in points)
        sub(group, "path", id="connection-" + cid + "-path", d=data, fill="none", stroke=style["color"], stroke_width="2.6", stroke_dasharray=style["dash"], stroke_linecap="round", stroke_linejoin="round")
        if connection["direction"] in {"from_to", "bidirectional"}:
            draw_arrow(group, "connection-" + cid + "-arrow-end", points[-1], points[-2], style["color"])
        if connection["direction"] == "bidirectional":
            draw_arrow(group, "connection-" + cid + "-arrow-start", points[0], points[1], style["color"])
        tags: List[str] = []
        if "label" in connection: tags.append(connection["label"])
        if connection["role"] not in {"main", "other"}: tags.append("[" + connection["role"] + "]")
        if connection["flow"] == "unspecified": tags.append("[flow unspecified]")
        if connection["connector"] == "unspecified": tags.append("[connector unspecified]")
        if connection["direction"] == "unknown": tags.append("[" + connection["flow"] + "; direction unknown]")
        if tags:
            x, y = connection.get("label_position", {}).get("x"), connection.get("label_position", {}).get("y")
            if x is None or y is None: x, y = polyline_midpoint(points)
            text = " ".join(tags)
            lines = wrap_text(text, 210, 10)
            if len(lines) > 4: raise CommandError("Connection label %s needs more than four lines; reposition and preserve the complete wording" % cid, 2, "layout_issue", "CONNECTION_LABEL_OVERFLOW")
            width = max(display_width(line, 10) for line in lines) + 12
            height = len(lines) * 12 + 8
            sub(group, "rect", id="connection-" + cid + "-label-background", x=fmt(x - width / 2), y=fmt(y - height / 2), width=fmt(width), height=fmt(height), rx="3", fill="#FFFFFF", fill_opacity="0.94", stroke="none")
            add_text(group, "connection-" + cid + "-label", text, x, y - (len(lines) - 1) * 6 + 3.5, 10, style["color"], lines=lines)
    component_layer = layer(root, "layer-components", "Typed components and sourced steps")
    for component in model["components"]:
        cid, kind = component["id"], component["kind"]
        cat = category(kind)
        style = CATEGORY_STYLE[cat]
        group = sub(component_layer, "g", id="component-" + cid, data_element_id=cid, data_component_kind=kind, data_panel=component["panel"], data_stage=context["stage_membership"].get(cid), data_container=context["container_membership"].get(cid), **source_attributes(component["evidence"]))
        rx = "12" if cat in {"route", "terminal"} else "4"
        if kind == "terminus": rx = "16"
        sub(group, "rect", id="component-" + cid + "-shape", x=fmt(component["x"]), y=fmt(component["y"]), width=fmt(component["width"]), height=fmt(component["height"]), rx=rx, fill=style["fill"], stroke=style["stroke"], stroke_width="2")
        draw_component_icon(group, component, style["stroke"])
        lines = wrap_text(component["label"], max(20, component["width"] - 48), base_size)
        total_height = len(lines) * base_size * 1.18
        first_y = component["y"] + (component["height"] - total_height) / 2 + base_size * 0.85
        add_text(group, "component-" + cid + "-label", component["label"], component["x"] + 40, first_y, base_size, "#111827", "start", "bold", lines)
        if "step" in component:
            step = component["step"]
            badge = step["label"] + " · order " + str(step["order"])
            add_text(group, "step-" + step["id"] + "-label", badge, component["x"] + component["width"] - 7, component["y"] + 12, 9, style["stroke"], "end", "bold")
            group.set("data-step-id", step["id"])
            group.set("data-step-order", str(step["order"]))
    port_layer = layer(root, "layer-ports", "Explicit named ports and exact endpoints")
    for component in model["components"]:
        for port in component["ports"]:
            key = component["id"] + "." + port["id"]
            x, y = port_point(component, port)
            color = FLOW_STYLE.get(port["flow"], {"color": "#475569"})["color"]
            group = sub(port_layer, "g", id="port-" + key, data_element_id=key, data_component=component["id"], data_port=port["id"], data_side=port["side"], data_offset=fmt(port["offset"]), data_x=fmt(x), data_y=fmt(y), **source_attributes(port["evidence"]))
            sub(group, "circle", id="port-" + key + "-marker", cx=fmt(x), cy=fmt(y), r="4.2", fill="#FFFFFF", stroke=color, stroke_width="2")
            if port["label"]:
                dx, dy, anchor = {"N": (0, -9, "middle"), "S": (0, 12, "middle"), "W": (-8, 3, "end"), "E": (8, 3, "start")}[port["side"]]
                add_text(group, "port-" + key + "-label", port["label"], x + dx, y + dy, 9, color, anchor)
    condition_layer = layer(root, "layer-conditions", "Sourced conditions with declared targets")
    for condition in model["conditions"]:
        cid = condition["id"]
        group = sub(condition_layer, "g", id="condition-" + cid, data_element_id=cid, data_target_type=condition["target_type"], data_target_id=condition["target_id"], **source_attributes(condition["evidence"]))
        sub(group, "rect", id="condition-" + cid + "-shape", x=fmt(condition["x"]), y=fmt(condition["y"]), width=fmt(condition["width"]), height=fmt(condition["height"]), rx="5", fill="#FFFBEB", stroke="#D97706", stroke_width="1.3", stroke_dasharray="4 2")
        lines = wrap_text(condition["text"], condition["width"] - 14, 11)
        first_y = condition["y"] + (condition["height"] - len(lines) * 14) / 2 + 11
        add_text(group, "condition-" + cid + "-text", condition["text"], condition["x"] + condition["width"] / 2, first_y, 11, "#92400E", lines=lines)
    entries = used_legend_entries(model)
    legend_layer = layer(root, "layer-legend", "Generated exact flow and component legend")
    legend = model["legend"]
    sub(legend_layer, "rect", id="legend-background", x=fmt(legend["x"]), y=fmt(legend["y"]), width=fmt(legend["width"]), height=fmt(legend["height"]), rx="6", fill="#FFFFFF", stroke="#475569", stroke_width="1.2")
    add_text(legend_layer, "legend-heading", "LEGEND — generated from the same model mappings", legend["x"] + 12, legend["y"] + 19, 12, "#111827", "start", "bold")
    columns = legend.get("columns", 2)
    rows = max(1, math.ceil(len(entries) / columns))
    column_width = legend["width"] / columns
    wrapped = [wrap_text(entry["label"], column_width - 76, 10) for entry in entries]
    row_heights = [30] * rows
    for index, lines in enumerate(wrapped): row_heights[index % rows] = max(row_heights[index % rows], len(lines) * 12 + 12)
    required = 34 + sum(row_heights)
    if required > legend["height"]:
        raise CommandError("Legend needs %s units but %s are allocated; enlarge legend/canvas or reduce distinct encodings" % (fmt(required), fmt(legend["height"])), 2, "layout_issue", "LEGEND_OVERFLOW")
    tops = [legend["y"] + 34]
    for height in row_heights[:-1]: tops.append(tops[-1] + height)
    for index, entry in enumerate(entries):
        column, row = index // rows, index % rows
        x, y = legend["x"] + column * column_width + 12, tops[row] + row_heights[row] / 2
        item = sub(legend_layer, "g", id="legend-item-%02d" % index, data_encoding_kind=entry["kind"], data_encoding_key=entry.get("key"))
        if entry["kind"] == "flow":
            style = FLOW_STYLE[entry["key"]]
            sub(item, "path", id="legend-item-%02d-sample" % index, d="M %s %s L %s %s" % (fmt(x), fmt(y), fmt(x + 48), fmt(y)), fill="none", stroke=style["color"], stroke_width="2.6", stroke_dasharray=style["dash"])
            draw_arrow(item, "legend-item-%02d-arrow" % index, (x + 48, y), (x, y), style["color"])
        elif entry["kind"] == "direction":
            sample = {"id": "legend", "flow": "other", "direction": entry["key"]}
            style = connection_style(sample)
            sub(item, "path", id="legend-item-%02d-sample" % index, d="M %s %s L %s %s" % (fmt(x), fmt(y), fmt(x + 48), fmt(y)), fill="none", stroke=style["color"], stroke_width="2.6", stroke_dasharray=style["dash"])
            if entry["key"] in {"from_to", "bidirectional"}: draw_arrow(item, "legend-item-%02d-arrow-end" % index, (x + 48, y), (x, y), style["color"])
            if entry["key"] == "bidirectional": draw_arrow(item, "legend-item-%02d-arrow-start" % index, (x, y), (x + 48, y), style["color"])
        elif entry["kind"] == "category":
            style = CATEGORY_STYLE[entry["key"]]
            sub(item, "rect", id="legend-item-%02d-sample" % index, x=fmt(x + 5), y=fmt(y - 10), width="38", height="20", rx="4", fill=style["fill"], stroke=style["stroke"], stroke_width="2")
        else:
            color = "#0F766E" if "physical containment" in entry["label"] else ("#D97706" if "condition" in entry["label"] else "#64748B")
            sub(item, "rect", id="legend-item-%02d-sample" % index, x=fmt(x + 5), y=fmt(y - 10), width="38", height="20", rx="4", fill="#FFFFFF", stroke=color, stroke_width="1.5", stroke_dasharray=("7 4" if "stage" in entry["label"] else None))
        lines = wrapped[index]
        add_text(item, "legend-item-%02d-text" % index, entry["label"], x + 58, y - (len(lines) - 1) * 6 + 3, 10, "#111827", "start", lines=lines)
    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    payload = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8", xml_declaration=False) + b"\n"
    ET.fromstring(payload)
    return payload, entries


def validate_model(model: Any, spec_path: Path, source_root: Path, verify_quotes: bool) -> Dict[str, Any]:
    audit: Dict[str, Any] = {"status": "failed", "tool": "apparatus_tool.py", "tool_version": TOOL_VERSION, "spec": str(spec_path), "source_root": str(source_root), "errors": [], "warnings": [], "sources": [], "ledger": [], "scientific_correctness_certified": False, "experimental_design_soundness_assessed": False}
    if not isinstance(model, dict):
        audit["errors"].append({"code": "MODEL_TYPE", "path": "$", "message": "Model root must be an object"})
        return audit
    schema = read_json(SCHEMA_PATH)
    audit["schema"] = str(SCHEMA_PATH)
    audit["schema_sha256"] = sha256_file(SCHEMA_PATH)
    audit["model_file_sha256"] = sha256_file(spec_path) if spec_path.is_file() else None
    audit["model_canonical_sha256"] = canonical_hash(model)
    audit["errors"].extend(schema_errors(model, schema, schema))
    if audit["errors"]: return audit
    ledger = collect_ledger(model)
    audit["ledger"] = ledger
    sources, source_errors, source_warnings = check_evidence(model, ledger, source_root, verify_quotes)
    audit["sources"], audit["source_checks"] = sources, {"quotes_verified": verify_quotes, "scope": "UTF-8 text only; PDF/visual claims require native inspection"}
    audit["errors"].extend(source_errors)
    audit["warnings"].extend(source_warnings)
    errors, warnings, context = semantic_checks(model)
    audit["errors"].extend(errors)
    audit["warnings"].extend(warnings)
    audit["counts"] = {"panels": len(model["panels"]), "stages": len(model["stages"]), "containers": len(model["containers"]), "components": len(model["components"]), "ports": len(context["ports"]), "connections": len(model["connections"]), "steps": len(context["steps"]), "conditions": len(model["conditions"]), "ledger_entries": len(ledger)}
    audit["open_issues"] = [issue for issue in model["issues"] if issue["status"] == "open"]
    audit["context"] = context
    return audit


def save_audit(path: Optional[Path], audit: Dict[str, Any]) -> None:
    if path:
        clean = {key: value for key, value in audit.items() if key != "context"}
        atomic_write(path, json_bytes(clean))


def print_problems(audit: Dict[str, Any]) -> None:
    for item in audit["errors"]:
        print("ERROR %s %s: %s" % (item["code"], item.get("path", ""), item["message"]), file=sys.stderr)
    for item in audit["warnings"]:
        print("WARNING %s %s: %s" % (item["code"], item.get("path", ""), item["message"]), file=sys.stderr)


def validate_command(args: argparse.Namespace) -> int:
    spec = Path(args.spec).resolve()
    audit = validate_model(read_json(spec), spec, Path(args.source_root).resolve() if args.source_root else spec.parent, args.verify_quotes)
    if args.strict and audit["warnings"]:
        audit["errors"].extend(dict(item, code="STRICT_" + item["code"]) for item in audit["warnings"])
    audit["status"] = "failed" if audit["errors"] else "passed_with_warnings" if audit["warnings"] else "passed"
    save_audit(Path(args.audit).resolve() if args.audit else None, audit)
    print_problems(audit)
    print(json.dumps({"status": audit["status"], "errors": len(audit["errors"]), "warnings": len(audit["warnings"]), "scientific_correctness_certified": False}, ensure_ascii=False))
    return 2 if audit["errors"] else 0


def render_command(args: argparse.Namespace) -> int:
    spec, output = Path(args.spec).resolve(), Path(args.output).resolve()
    audit_path = Path(args.audit).resolve()
    model = read_json(spec)
    audit = validate_model(model, spec, Path(args.source_root).resolve() if args.source_root else spec.parent, args.verify_quotes)
    if args.strict and audit["warnings"]: audit["errors"].extend(dict(item, code="STRICT_" + item["code"]) for item in audit["warnings"])
    if audit["errors"]:
        audit["status"] = "failed"; save_audit(audit_path, audit); print_problems(audit); return 2
    try:
        payload, entries = build_svg(model, audit["context"], audit["ledger"], audit["model_canonical_sha256"], audit["schema_sha256"])
        atomic_write(output, payload)
        audit["output"] = str(output)
        audit["output_sha256"] = sha256_bytes(payload)
        audit["legend_mapping"] = entries
        audit["editable_features"] = {"native_layered_svg": True, "editable_text": True, "stable_ids": True, "explicit_port_markers": True, "stage_groups": True, "physical_container_groups": True, "arrowheads": "explicit editable polygons; no exporter-specific marker dependency"}
        audit["review_required"] = ["every component/kind/exact label and port against actual source", "every endpoint/flow/direction/role and step order", "stages/branches/feedback/containment and condition targets", "actual PNG and independent PDF preview for crossings/port alignment/overlap/fonts", "export dimensions/DPI/color/font/line checks"]
        audit["status"] = "passed_with_warnings" if audit["warnings"] else "passed"
        save_audit(audit_path, audit)
        print_problems(audit)
        print(json.dumps({"status": audit["status"], "svg": str(output), "audit": str(audit_path), "sha256": audit["output_sha256"], "scientific_correctness_certified": False}, ensure_ascii=False, indent=2))
        return 0
    except CommandError as exc:
        audit["errors"].append({"code": exc.error_code, "path": "", "message": str(exc), "kind": exc.kind})
        audit["status"] = "failed"; save_audit(audit_path, audit); print_problems(audit); return exc.code


def svg_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def svg_path_points(data: str) -> Optional[List[Tuple[float, float]]]:
    """Parse only the absolute M/L/Z polylines emitted by build_svg.

    Unsupported syntax returns None and becomes an explicit warning; endpoints
    are never guessed from curves, arcs or relative commands.
    """
    pattern = re.compile(r"[MLZmlz]|" + NUMBER_TOKEN)
    tokens: List[str] = []
    cursor = 0
    for match in pattern.finditer(data or ""):
        if data[cursor:match.start()].strip(" \t\r\n,"):
            return None
        tokens.append(match.group(0))
        cursor = match.end()
    if data[cursor:].strip(" \t\r\n,"):
        return None
    if not tokens or tokens[0] != "M" or any(token in ("m", "l", "z") for token in tokens):
        return None
    points: List[Tuple[float, float]] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token in ("M", "L"):
            if token == "M" and index != 0:
                return None
            index += 1
            if index + 1 >= len(tokens):
                return None
            try:
                points.append((float(tokens[index]), float(tokens[index + 1])))
            except ValueError:
                return None
            index += 2
        elif token == "Z":
            if index != len(tokens) - 1:
                return None
            index += 1
        else:
            return None
    return points if len(points) >= 2 else None


def polygon_tip(element: ET.Element) -> Optional[Tuple[float, float]]:
    values = re.findall(NUMBER_TOKEN, element.get("points", ""))
    if len(values) < 2:
        return None
    try:
        return float(values[0]), float(values[1])
    except ValueError:
        return None


def points_close(first: Optional[Tuple[float, float]], second: Optional[Tuple[float, float]], tolerance: float = 0.02) -> bool:
    return first is not None and second is not None and math.dist(first, second) <= tolerance


def compact_text(value: str) -> str:
    return re.sub(r"\s+", "", value or "")


def audit_svg_payload(model: Dict[str, Any], svg_bytes: bytes) -> Tuple[List[Dict[str, str]], List[Dict[str, str]], Dict[str, Any]]:
    """Independently compare a delivered SVG with its source-bound model.

    Model validation alone cannot detect a stale, hand-edited or exporter-rewritten
    SVG. This audit rechecks layers, exact labels, geometry, port endpoints, route
    polylines, arrow direction and generated legend entries against model semantics.
    It is a technical fidelity check, never scientific certification.
    """
    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []
    facts: Dict[str, Any] = {"scientific_correctness_certified": False,
                             "scope": "SVG versus model structure/geometry/text/provenance; visual and source review remain mandatory"}

    def err(code: str, path: str, message: str) -> None:
        errors.append({"code": code, "path": path, "message": message})

    def warn(code: str, path: str, message: str) -> None:
        warnings.append({"code": code, "path": path, "message": message})

    try:
        root = ET.fromstring(svg_bytes)
    except (ET.ParseError, UnicodeError) as exc:
        err("SVG_PARSE_FAILURE", "svg", str(exc))
        return errors, warnings, facts
    if svg_local(root.tag) != "svg":
        err("NOT_SVG", "svg", "Delivered root element is not SVG")
        return errors, warnings, facts
    ids: List[str] = []
    id_map: Dict[str, ET.Element] = {}
    groups: Dict[str, ET.Element] = {}
    for element in root.iter():
        element_id = element.get("id")
        name = svg_local(element.tag)
        if element_id:
            ids.append(element_id)
            id_map[element_id] = element
            if name == "g":
                groups[element_id] = element
        if name in {"script", "foreignObject"}:
            err("SVG_UNSAFE", element_id or name, "Scripts/foreignObject are not accepted in the editable deliverable")
        for key, value in element.attrib.items():
            if svg_local(key) == "href" and value and not value.startswith("#"):
                err("EXTERNAL_REFERENCE_PROHIBITED", element_id or name, "External/nonembedded href: " + value)
    duplicates = sorted({item for item in ids if ids.count(item) > 1})
    if duplicates:
        err("DUPLICATE_SVG_ID", ",".join(duplicates[:10]), "Duplicate IDs make stable-ID editing ambiguous")
    for match in re.finditer(rb"url\(\s*[\"']?([^\)\"']+)", svg_bytes, re.IGNORECASE):
        if not match.group(1).strip().startswith(b"#"):
            err("EXTERNAL_REFERENCE_PROHIBITED", "svg", "Only internal url(#id) references are allowed")
    if not any(svg_local(element.tag) == "text" for element in root.iter()):
        err("EDITABLE_TEXT_ABSENT", "svg", "No native editable SVG text was found")
    for layer_id in REQUIRED_SVG_LAYERS:
        if layer_id not in groups:
            err("SVG_LAYER_MISSING", layer_id, "Required named editable layer/group is missing")
    model_hash = canonical_hash(model)
    facts["model_canonical_sha256"] = model_hash
    facts["svg_declared_model_sha256"] = root.get("data-model-sha256")
    facts["delivered_svg_sha256"] = sha256_bytes(svg_bytes)
    if not root.get("data-model-sha256"):
        warn("SVG_PROVENANCE_ABSENT", "svg", "SVG has no data-model-sha256; regenerate from the model for a verifiable provenance chain")
    elif root.get("data-model-sha256") != model_hash:
        err("SVG_MODEL_HASH_MISMATCH", "svg", "Delivered SVG was rendered from a different model version; re-render or restore the matching model")
    if root.get("data-case-id") != str(model["case_id"]):
        err("SVG_CASE_ID_MISMATCH", "svg", "SVG data-case-id does not preserve the original case_id")
    if root.get("data-schema-version") != SCHEMA_VERSION:
        warn("SVG_SCHEMA_VERSION_MISMATCH", "svg", "SVG schema version differs from this tool; review compatibility")
    expected_groups: set = set()

    def require_group(group_id: str, model_id: str) -> Optional[ET.Element]:
        expected_groups.add(group_id)
        group = groups.get(group_id)
        if group is None:
            err("SVG_ELEMENT_GROUP_MISSING", model_id, "Expected editable group " + group_id)
        return group

    def check_geometry(group_id: str, item: Dict[str, Any], code: str) -> None:
        shape = id_map.get(group_id + "-shape")
        if shape is None:
            err("SVG_SHAPE_MISSING", item["id"], "Expected shape " + group_id + "-shape")
            return
        for key in ("x", "y", "width", "height"):
            try:
                actual = float(shape.get(key, ""))
            except ValueError:
                err(code, item["id"], "Shape %s is not numeric: %r" % (key, shape.get(key)))
                return
            if abs(actual - item[key]) > 0.02:
                err(code, item["id"], "%s drifted from model: expected %s, SVG has %s" % (key, item[key], actual))

    def check_label(text_id: str, expected: str, model_id: str) -> None:
        element = id_map.get(text_id)
        if element is None:
            err("SVG_LABEL_MISSING", model_id, "Expected editable text " + text_id)
            return
        declared = element.get("data-full-label")
        if declared is not None and declared != expected:
            err("LABEL_NOT_EXACT", model_id, "data-full-label is not the exact sourced text")
        if compact_text("".join(element.itertext())) != compact_text(expected):
            err("VISIBLE_LABEL_DRIFT", model_id, "Visible text does not match the exact model/source text; restore every character")

    components = {item["id"]: item for item in model["components"]}
    for panel in model["panels"]:
        group_id = "panel-" + panel["id"]
        if require_group(group_id, panel["id"]) is not None:
            check_geometry(group_id, panel, "PANEL_GEOMETRY_DRIFT")
            check_label(group_id + "-label", panel["label"], panel["id"])
    for stage in model["stages"]:
        group_id = "stage-" + stage["id"]
        group = require_group(group_id, stage["id"])
        if group is not None:
            check_geometry(group_id, stage, "STAGE_GEOMETRY_DRIFT")
            check_label(group_id + "-label", str(stage["order"]) + " | " + stage["label"], stage["id"])
            if group.get("data-order") != str(stage["order"]):
                err("STAGE_ORDER_DRIFT", stage["id"], "SVG data-order differs from the sourced stage order")
    for container in model["containers"]:
        group_id = "container-" + container["id"]
        if require_group(group_id, container["id"]) is not None:
            check_geometry(group_id, container, "CONTAINER_GEOMETRY_DRIFT")
            check_label(group_id + "-label", container["label"], container["id"])
    for component in model["components"]:
        cid = component["id"]
        group_id = "component-" + cid
        group = require_group(group_id, cid)
        if group is None:
            continue
        check_geometry(group_id, component, "COMPONENT_GEOMETRY_DRIFT")
        check_label(group_id + "-label", component["label"], cid)
        if group.get("data-component-kind") != component["kind"]:
            err("COMPONENT_KIND_DRIFT", cid, "SVG data-component-kind differs from the source-bound model kind")
        if group.get("data-panel") != component["panel"]:
            err("COMPONENT_PANEL_DRIFT", cid, "SVG data-panel differs from the declared panel")
        if "step" in component:
            step = component["step"]
            badge = step["label"] + " · order " + str(step["order"])
            check_label("step-" + step["id"] + "-label", badge, step["id"])
        for port in component["ports"]:
            port_group_id = "port-" + cid + "." + port["id"]
            port_group = require_group(port_group_id, cid + "." + port["id"])
            if port_group is None:
                continue
            expected_point = port_point(component, port)
            marker = id_map.get(port_group_id + "-marker")
            if marker is None:
                err("PORT_MARKER_MISSING", cid + "." + port["id"], "Explicit editable port circle is missing")
            else:
                try:
                    actual_point = (float(marker.get("cx", "")), float(marker.get("cy", "")))
                except ValueError:
                    actual_point = None
                if not points_close(actual_point, expected_point):
                    err("PORT_ENDPOINT_DRIFT", cid + "." + port["id"], "Port marker is not on the model-declared boundary point %r" % (expected_point,))
            for attribute, value in (("data-x", expected_point[0]), ("data-y", expected_point[1])):
                try:
                    actual_value = float(port_group.get(attribute, ""))
                except ValueError:
                    actual_value = None
                if actual_value is None or abs(actual_value - value) > 0.02:
                    err("PORT_ENDPOINT_DRIFT", cid + "." + port["id"], attribute + " does not match the model port coordinate")
            if port["label"]:
                check_label(port_group_id + "-label", port["label"], cid + "." + port["id"])
    for connection in model["connections"]:
        cid = connection["id"]
        group_id = "connection-" + cid
        group = require_group(group_id, cid)
        if group is None:
            continue
        for attribute, expected in (("data-from", endpoint_key(connection["from"])),
                                    ("data-to", endpoint_key(connection["to"])),
                                    ("data-flow", connection["flow"]),
                                    ("data-connector", connection["connector"]),
                                    ("data-direction", connection["direction"]),
                                    ("data-role", connection["role"])):
            if group.get(attribute) != expected:
                err("CONNECTION_ATTRIBUTE_DRIFT", cid, "%s expected %r, SVG has %r" % (attribute, expected, group.get(attribute)))
        try:
            expected_points: Optional[List[Tuple[float, float]]] = connection_points(connection, components)
        except (KeyError, StopIteration):
            expected_points = None
            warn("CONNECTION_ENDPOINT_UNRESOLVED", cid, "Model endpoints are unresolved; validate the model before relying on route checks")
        path = id_map.get(group_id + "-path")
        points: Optional[List[Tuple[float, float]]] = None
        if path is None:
            err("CONNECTION_PATH_MISSING", cid, "Editable connection path is missing")
        else:
            points = svg_path_points(path.get("d", ""))
            if points is None:
                warn("CONNECTION_PATH_UNSUPPORTED", cid, "Only absolute M/L/Z paths are endpoint-audited; inspect this route manually")
            elif expected_points is not None:
                if len(points) != len(expected_points) or any(not points_close(a, b) for a, b in zip(points, expected_points)):
                    err("CONNECTION_ROUTE_DRIFT", cid, "SVG polyline does not pass through the declared from-port, waypoints and to-port")
            style = connection_style(connection)
            if path.get("stroke") != style["color"]:
                err("CONNECTION_ENCODING_DRIFT", cid, "Stroke colour differs from the generated flow/direction mapping")
            if (path.get("stroke-dasharray") or None) != style["dash"]:
                err("CONNECTION_ENCODING_DRIFT", cid, "Dash pattern differs from the generated flow/direction mapping")
        end_arrow = id_map.get(group_id + "-arrow-end")
        start_arrow = id_map.get(group_id + "-arrow-start")
        direction = connection["direction"]
        target_point = expected_points[-1] if expected_points else (points[-1] if points else None)
        source_point = expected_points[0] if expected_points else (points[0] if points else None)
        if direction in {"from_to", "bidirectional"}:
            if end_arrow is None:
                err("CONNECTION_ARROW_MISSING", cid, "Directed connection has no arrowhead at its to-port")
            else:
                tip = polygon_tip(end_arrow)
                if not points_close(tip, target_point):
                    if points_close(tip, source_point):
                        err("CONNECTION_ARROW_REVERSED", cid, "Arrowhead points at the from-port, opposite to the sourced from/to direction")
                    else:
                        err("CONNECTION_ARROW_ENDPOINT_DRIFT", cid, "Arrowhead tip is not on the declared to-port")
        elif end_arrow is not None:
            err("CONNECTION_ARROW_UNEXPECTED", cid, "Undirected/unknown-direction connection must not assert an arrow")
        if direction == "bidirectional":
            if start_arrow is None:
                err("CONNECTION_ARROW_MISSING", cid, "Sourced bidirectional connection needs arrowheads at both ports")
            elif not points_close(polygon_tip(start_arrow), source_point):
                err("CONNECTION_ARROW_ENDPOINT_DRIFT", cid, "Start arrowhead tip is not on the declared from-port")
        elif start_arrow is not None:
            err("CONNECTION_ARROW_UNEXPECTED", cid, "Unexpected start arrowhead asserts unsupported bidirectionality")
    for condition in model["conditions"]:
        group_id = "condition-" + condition["id"]
        group = require_group(group_id, condition["id"])
        if group is not None:
            check_geometry(group_id, condition, "CONDITION_GEOMETRY_DRIFT")
            check_label(group_id + "-text", condition["text"], condition["id"])
            if group.get("data-target-id") != condition["target_id"] or group.get("data-target-type") != condition["target_type"]:
                err("CONDITION_TARGET_DRIFT", condition["id"], "SVG condition target differs from the declared target")
    legend_items: List[Tuple[int, ET.Element]] = []
    for group_id, group in groups.items():
        match = re.fullmatch(r"legend-item-(\d+)", group_id)
        if match and group.get("data-encoding-kind"):
            legend_items.append((int(match.group(1)), group))
    legend_items.sort(key=lambda item: item[0])
    expected_entries = used_legend_entries(model)
    for index, entry in enumerate(expected_entries):
        if index >= len(legend_items):
            err("LEGEND_ENTRY_MISSING", entry["label"], "Generated legend entry is absent from the delivered SVG")
            continue
        item = legend_items[index][1]
        if item.get("data-encoding-kind") != entry["kind"] or item.get("data-encoding-key", "") != entry.get("key", ""):
            err("LEGEND_ENTRY_MISMATCH", entry["label"], "Legend entry encoding kind/key differs from the model-derived mapping")
        check_label(item.get("id", "") + "-text", entry["label"], "legend:" + entry["label"])
    if len(legend_items) > len(expected_entries):
        err("LEGEND_ENTRY_UNEXPECTED", "legend", "SVG has %d legend entries but the current model generates %d; remove stale legend content" % (len(legend_items), len(expected_entries)))
    for group_id in groups:
        if group_id in expected_groups or group_id in REQUIRED_SVG_LAYERS or group_id.startswith("legend-item-"):
            continue
        if group_id.startswith(SVG_ELEMENT_PREFIXES):
            err("SVG_UNDECLARED_ELEMENT_GROUP", group_id, "SVG contains a scientific element group absent from the current model; remove stale topology or rebuild from the reviewed model")
    facts["counts"] = {"svg_ids": len(ids), "editable_groups": len(groups),
                       "model_components": len(model["components"]),
                       "model_connections": len(model["connections"]),
                       "model_conditions": len(model["conditions"]),
                       "legend_entries_expected": len(used_legend_entries(model))}
    return errors, warnings, facts


def audit_svg_command(args: argparse.Namespace) -> int:
    spec, svg_path = Path(args.model).resolve(), Path(args.svg).resolve()
    model = read_json(spec)
    svg_bytes = svg_path.read_bytes()
    source_root = Path(args.source_root).resolve() if args.source_root else spec.parent
    model_audit = validate_model(model, spec, source_root, args.verify_quotes)
    required_keys = {"figure", "sources", "panels", "stages", "containers", "components",
                     "connections", "conditions", "issues", "legend"}
    if required_keys <= set(model):
        errors, warnings, facts = audit_svg_payload(model, svg_bytes)
    else:
        errors, warnings = [], [{"code": "SVG_AUDIT_SKIPPED_INVALID_MODEL", "path": str(spec),
                                 "message": "Model lacks required top-level collections; fix the reported schema errors before SVG/model comparison"}]
        facts = {"scientific_correctness_certified": False}
    if model_audit["errors"]:
        warnings.append({"code": "SVG_RENDER_COMPARE_SKIPPED", "path": str(spec),
                         "message": "Model validation failed; deterministic re-render comparison was not attempted"})
    else:
        payload, _ = build_svg(model, model_audit["context"], model_audit["ledger"],
                               model_audit["model_canonical_sha256"], model_audit["schema_sha256"])
        matches = payload == svg_bytes
        facts["regeneration"] = {"matches_current_model_render": matches,
                                 "regenerated_sha256": sha256_bytes(payload),
                                 "delivered_sha256": sha256_bytes(svg_bytes)}
        if not matches:
            warnings.append({"code": "SVG_DIFFERS_FROM_REGENERATED", "path": str(svg_path),
                             "message": "SVG bytes differ from a fresh deterministic render; a reviewed svg-edit can explain this, but any scientific drift reported above must be resolved"})
    all_errors = list(model_audit["errors"]) + errors
    all_warnings = list(model_audit["warnings"]) + warnings
    if args.strict and all_warnings:
        all_errors.extend(dict(item, code="STRICT_" + item["code"]) for item in all_warnings)
    report = {"status": "failed" if all_errors else ("passed_with_warnings" if all_warnings else "passed"),
              "tool": "apparatus_tool.py audit-svg", "tool_version": TOOL_VERSION,
              "model": str(spec), "svg": str(svg_path),
              "model_validation_status": "failed" if model_audit["errors"] else "passed",
              "errors": all_errors, "warnings": all_warnings, "facts": facts,
              "scientific_correctness_certified": False}
    if args.report:
        atomic_write(Path(args.report).resolve(), json_bytes(report))
    print_problems({"errors": all_errors, "warnings": all_warnings})
    print(json.dumps({"status": report["status"], "errors": len(all_errors), "warnings": len(all_warnings),
                      "scientific_correctness_certified": False}, ensure_ascii=False))
    return 2 if all_errors else 0


def require_before(operation: Dict[str, Any], actual: Any, path: str) -> None:
    if "before" not in operation or operation["before"] != actual:
        raise CommandError("%s before-state mismatch: expected %r, actual %r; re-read the current model" % (path, operation.get("before", "<missing>"), actual), 2, "specification", "BEFORE_MISMATCH")


def edit_evidence(operation: Dict[str, Any], after: Optional[str], path: str) -> Dict[str, Any]:
    evidence = operation.get("evidence")
    if not isinstance(evidence, dict): raise CommandError(path + " requires direct replacement evidence", 2, "missing_material", "EDIT_EVIDENCE_MISSING")
    for key in ("source_id", "basis", "locator"):
        if key not in evidence: raise CommandError(path + " evidence lacks " + key, 2, "missing_material", "EDIT_EVIDENCE_MISSING")
    if evidence["basis"] in {"text", "text_and_visual"}:
        if not evidence.get("quote"): raise CommandError(path + " text evidence needs quote", 2, "missing_material", "EDIT_EVIDENCE_MISSING")
        if after and normalized_text(after) not in normalized_text(evidence["quote"]): raise CommandError(path + " replacement text is not verbatim in evidence quote", 2, "specification", "EXACT_LABEL_NOT_IN_QUOTE")
    if evidence["basis"] in {"visual", "text_and_visual"} and not evidence.get("visual_note"):
        raise CommandError(path + " visual evidence needs visual_note", 2, "missing_material", "EDIT_EVIDENCE_MISSING")
    return copy.deepcopy(evidence)


def apply_model_edit(model: Dict[str, Any], document: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(document, dict) or not isinstance(document.get("operations"), list) or not document["operations"]:
        raise CommandError("Edit document needs a nonempty operations array", 2, "specification", "OPERATIONS_REQUIRED")
    expected = document.get("source_sha256")
    actual = canonical_hash(model)
    if expected != actual: raise CommandError("source_sha256 mismatch: expected %r, actual canonical model hash %s" % (expected, actual), 2, "specification", "SOURCE_VERSION_MISMATCH")
    updated = copy.deepcopy(model)
    components = {item["id"]: item for item in updated["components"]}
    connections = {item["id"]: item for item in updated["connections"]}
    conditions = {item["id"]: item for item in updated["conditions"]}
    issues = {item["id"]: item for item in updated["issues"]}
    before_ids = scientific_ids(model)
    for index, operation in enumerate(document["operations"]):
        path = "operations[%d]" % index
        if not isinstance(operation, dict) or "op" not in operation: raise CommandError(path + " must be an operation object", 2, "specification", "OPERATION_INVALID")
        op, target_id = operation["op"], operation.get("id")
        if op == "set_component_label":
            if target_id not in components or not isinstance(operation.get("after"), str): raise CommandError(path + " needs component id and after string", 2, "specification", "OPERATION_INVALID")
            target = components[target_id]; require_before(operation, target["label"], path)
            target["label"] = operation["after"]; target["evidence"] = edit_evidence(operation, operation["after"], path)
        elif op == "set_component_bounds":
            if target_id not in components or not isinstance(operation.get("after"), dict): raise CommandError(path + " needs component id and after bounds", 2, "specification", "OPERATION_INVALID")
            target = components[target_id]
            before = {key: target[key] for key in ("x", "y", "width", "height")}; require_before(operation, before, path)
            if set(operation["after"]) != set(before): raise CommandError(path + " after must contain exactly x/y/width/height", 2, "specification", "OPERATION_INVALID")
            target.update(operation["after"])
        elif op == "move_port":
            if target_id not in components or "port" not in operation: raise CommandError(path + " needs component id and port", 2, "specification", "OPERATION_INVALID")
            matches = [port for port in components[target_id]["ports"] if port["id"] == operation["port"]]
            if not matches: raise CommandError(path + " unknown port " + str(operation["port"]), 2, "specification", "ADDRESSED_ID_MISSING")
            before = {key: matches[0][key] for key in ("side", "offset")}; require_before(operation, before, path)
            if not isinstance(operation.get("after"), dict) or set(operation["after"]) != {"side", "offset"}: raise CommandError(path + " after needs exactly side/offset", 2, "specification", "OPERATION_INVALID")
            matches[0].update(operation["after"])
        elif op == "set_connection_route":
            if target_id not in connections or not isinstance(operation.get("after"), list): raise CommandError(path + " needs connection id and after waypoints array", 2, "specification", "OPERATION_INVALID")
            require_before(operation, connections[target_id]["waypoints"], path); connections[target_id]["waypoints"] = copy.deepcopy(operation["after"])
        elif op == "set_connection_semantics":
            if target_id not in connections or not isinstance(operation.get("after"), dict): raise CommandError(path + " needs connection id and after semantics", 2, "specification", "OPERATION_INVALID")
            target = connections[target_id]
            before = {key: target[key] for key in ("flow", "connector", "direction", "role")}; require_before(operation, before, path)
            if set(operation["after"]) != set(before): raise CommandError(path + " after needs exactly flow/connector/direction/role", 2, "specification", "OPERATION_INVALID")
            target.update(operation["after"]); target["evidence"] = edit_evidence(operation, None, path)
            if "uncertainty" in operation:
                if not isinstance(operation["uncertainty"], str) or not operation["uncertainty"].strip(): raise CommandError(path + " uncertainty must be a nonempty string", 2, "specification", "OPERATION_INVALID")
                target["uncertainty"] = operation["uncertainty"]
            elif target["direction"] == "unknown" and not str(target.get("uncertainty", "")).strip():
                raise CommandError(path + " unknown direction needs an uncertainty string", 2, "missing_material", "UNCERTAINTY_REQUIRED")
            if "role_evidence" in operation: target["role_evidence"] = copy.deepcopy(operation["role_evidence"])
            elif target["role"] in {"feedback", "recycle", "waste", "termination", "branch"}: raise CommandError(path + " sourced special role needs role_evidence", 2, "missing_material", "ROLE_EVIDENCE_REQUIRED")
        elif op == "set_condition_text":
            if target_id not in conditions or not isinstance(operation.get("after"), str): raise CommandError(path + " needs condition id and after text", 2, "specification", "OPERATION_INVALID")
            require_before(operation, conditions[target_id]["text"], path); conditions[target_id]["text"] = operation["after"]; conditions[target_id]["evidence"] = edit_evidence(operation, operation["after"], path)
        elif op == "set_step":
            if target_id not in components or "step" not in components[target_id] or not isinstance(operation.get("after"), dict): raise CommandError(path + " needs stepped component id and after", 2, "specification", "OPERATION_INVALID")
            step = components[target_id]["step"]; before = {"label": step["label"], "order": step["order"]}; require_before(operation, before, path)
            if set(operation["after"]) != {"label", "order"} or not isinstance(operation["after"].get("label"), str) or not isinstance(operation["after"].get("order"), int) or isinstance(operation["after"].get("order"), bool): raise CommandError(path + " after needs string label and integer order", 2, "specification", "OPERATION_INVALID")
            step.update(operation["after"]); step["evidence"] = edit_evidence(operation, step["label"], path)
        elif op == "add_issue":
            issue = operation.get("issue")
            if not isinstance(issue, dict) or not issue.get("id") or issue["id"] in issues: raise CommandError(path + " needs a new issue object", 2, "specification", "OPERATION_INVALID")
            updated["issues"].append(copy.deepcopy(issue)); issues[issue["id"]] = issue
        elif op == "resolve_issue":
            if target_id not in issues: raise CommandError(path + " unknown issue", 2, "specification", "ADDRESSED_ID_MISSING")
            require_before(operation, issues[target_id]["status"], path)
            if operation.get("after") != "resolved" or not str(operation.get("resolution", "")).strip(): raise CommandError(path + " needs after='resolved' and resolution", 2, "specification", "OPERATION_INVALID")
            issues[target_id]["status"] = "resolved"; issues[target_id]["resolution"] = operation["resolution"]
        else:
            raise CommandError(path + " unsupported op " + repr(op), 2, "specification", "OPERATION_UNSUPPORTED")
    if scientific_ids(updated) != before_ids: raise CommandError("Scientific stable IDs changed during an addressed edit", 3, "tool_failure", "STABLE_ID_INVARIANT")
    updated["revisions"].append({"revision": document.get("revision", "r%04d" % (len(model["revisions"]) + 1)), "previous_model_sha256": actual, "reason": document.get("reason", "Source-preserving addressed apparatus/route edit"), "timestamp_utc": document.get("timestamp_utc"), "operations": copy.deepcopy(document["operations"])})
    return updated


def edit_command(args: argparse.Namespace) -> int:
    source, output, record = Path(args.model).resolve(), Path(args.output).resolve(), Path(args.record).resolve()
    if len({source, output, record}) != 3: raise CommandError("--model, --output and --record must be distinct; never overwrite source", 2, "specification", "SOURCE_PRESERVATION")
    original_file_hash = sha256_file(source)
    model = read_json(source)
    document = read_json(Path(args.operations).resolve())
    updated = apply_model_edit(model, document)
    audit = validate_model(updated, output, Path(args.source_root).resolve() if args.source_root else source.parent, args.verify_quotes)
    if args.strict and audit["warnings"]: audit["errors"].extend(dict(item, code="STRICT_" + item["code"]) for item in audit["warnings"])
    if audit["errors"]:
        save_audit(record, audit); print_problems(audit); return 2
    atomic_write(output, json_bytes(updated))
    if sha256_file(source) != original_file_hash: raise CommandError("Source model changed during edit", 3, "tool_failure", "SOURCE_PRESERVATION")
    result = {"status": "passed_with_warnings" if audit["warnings"] else "passed", "source_model": str(source), "source_file_sha256": original_file_hash, "previous_model_sha256": canonical_hash(model), "edited_model": str(output), "edited_model_sha256": canonical_hash(updated), "edited_file_sha256": sha256_file(output), "stable_scientific_ids_preserved": True, "revision": updated["revisions"][-1], "validation_warnings": audit["warnings"], "scientific_correctness_certified": False}
    atomic_write(record, json_bytes(result))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def svg_edit_command(args: argparse.Namespace) -> int:
    source, output = Path(args.svg).resolve(), Path(args.output).resolve()
    original_copy, record = Path(args.original_copy).resolve(), Path(args.record).resolve()
    if len({source, output, original_copy, record}) != 4: raise CommandError("SVG/output/original-copy/record paths must be distinct", 2, "specification", "SOURCE_PRESERVATION")
    source_bytes = source.read_bytes()
    actual_hash = sha256_bytes(source_bytes)
    document = read_json(Path(args.operations).resolve())
    if document.get("source_sha256") != actual_hash: raise CommandError("SVG source_sha256 mismatch; actual byte hash is " + actual_hash, 2, "specification", "SOURCE_VERSION_MISMATCH")
    try: root = ET.fromstring(source_bytes)
    except ET.ParseError as exc: raise CommandError("Cannot parse source SVG: " + str(exc), 3, "tool_failure", "SVG_PARSE_FAILURE")
    if local_name(root.tag) != "svg": raise CommandError("Input root is not SVG", 2, "specification", "SVG_ROOT_INVALID")
    original_ids = [element.get("id") for element in root.iter() if element.get("id")]
    if len(original_ids) != len(set(original_ids)): raise CommandError("Source SVG contains duplicate IDs", 2, "specification", "DUPLICATE_SVG_ID")
    id_map = {element.get("id"): element for element in root.iter() if element.get("id")}
    operations = document.get("operations")
    if not isinstance(operations, list) or not operations: raise CommandError("SVG edit operations must be nonempty", 2, "specification", "OPERATIONS_REQUIRED")
    allowed = {"transform", "fill", "stroke", "stroke-width", "stroke-dasharray", "x", "y", "x1", "x2", "y1", "y2", "opacity", "visibility"}
    source_registry = {item["id"]: item for item in document.get("sources", [])}
    svg_source_records: List[Dict[str, Any]] = []
    svg_text_ledger: List[Dict[str, Any]] = []
    for index, operation in enumerate(operations):
        path = "operations[%d]" % index
        element = id_map.get(operation.get("id"))
        if element is None: raise CommandError(path + " addressed SVG ID is missing", 2, "specification", "ADDRESSED_ID_MISSING")
        if operation.get("op") == "set_text":
            if local_name(element.tag) not in {"text", "tspan", "title", "desc"} or list(element): raise CommandError(path + " set_text needs a simple text/tspan/title/desc without children", 2, "specification", "SVG_OPERATION_INVALID")
            require_before(operation, element.text or "", path)
            after = operation.get("after")
            if not isinstance(after, str): raise CommandError(path + " after string required", 2, "specification", "OPERATION_INVALID")
            evidence = edit_evidence(operation, after, path)
            if evidence["source_id"] not in source_registry: raise CommandError(path + " source_id is absent from edit document sources", 2, "missing_material", "UNKNOWN_EVIDENCE_SOURCE")
            svg_text_ledger.append({"kind": "svg_text", "id": operation["id"], "role": "replacement", "evidence": evidence, "display_text": after})
            element.text = after
        elif operation.get("op") == "set_attribute":
            name = operation.get("name")
            if name not in allowed or not isinstance(operation.get("after"), str): raise CommandError(path + " allowlisted attribute and string after required; geometry/IDs/hrefs are immutable in svg-edit", 2, "specification", "SVG_OPERATION_INVALID")
            require_before(operation, element.get(name), path)
            element.set(name, operation["after"])
        else: raise CommandError(path + " unsupported SVG op", 2, "specification", "OPERATION_UNSUPPORTED")
    for element in root.iter():
        if local_name(element.tag) in {"script", "foreignObject"}: raise CommandError("Scripts/foreignObject are not accepted", 2, "specification", "SVG_UNSAFE")
    svg_source_records, svg_source_errors, svg_source_warnings = check_evidence({"sources": document.get("sources", [])}, svg_text_ledger, Path(args.source_root).resolve() if args.source_root else source.parent, args.verify_quotes)
    if svg_source_errors:
        raise CommandError("SVG edit evidence failed: " + json.dumps(svg_source_errors, ensure_ascii=False), 2, "missing_material", "SVG_EDIT_EVIDENCE_FAILURE")
    new_ids = [element.get("id") for element in root.iter() if element.get("id")]
    if new_ids != original_ids: raise CommandError("Ordered stable SVG IDs changed", 3, "tool_failure", "STABLE_ID_INVARIANT")
    ET.indent(root, space="  ")
    payload = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8", xml_declaration=False) + b"\n"
    atomic_write(original_copy, source_bytes)
    if sha256_file(original_copy) != actual_hash or sha256_file(source) != actual_hash: raise CommandError("Original SVG/copy hash invariant failed", 3, "tool_failure", "SOURCE_PRESERVATION")
    atomic_write(output, payload)
    record_value = {"status": "passed", "source_svg": str(source), "source_sha256": actual_hash, "original_copy": str(original_copy), "original_copy_sha256": sha256_file(original_copy), "edited_svg": str(output), "edited_sha256": sha256_bytes(payload), "case_id": args.case_id, "reason": document.get("reason", "Source-preserving native SVG edit"), "operations": operations, "ordered_stable_ids_preserved": True, "source_records": svg_source_records, "source_warnings": svg_source_warnings, "serialization_note": "Original bytes are preserved in original_copy; XML formatting of the edited version may differ. No unaddressed-byte identity claim is made.", "scientific_correctness_certified": False, "review_required": "Re-render and inspect changed text/style, ports, crossings, legend and source fidelity"}
    atomic_write(record, json_bytes(record_value))
    print(json.dumps(record_value, ensure_ascii=False, indent=2))
    return 0


def contract_fields(contract: Any) -> List[str]:
    if contract is None: return []
    if isinstance(contract, list):
        fields: List[str] = []
        for item in contract:
            name = item if isinstance(item, str) else item.get("name", item.get("field", item.get("key"))) if isinstance(item, dict) else None
            if isinstance(name, str): fields.append(name)
        return fields
    if not isinstance(contract, dict): return []
    for key in ("properties", "fields"):
        if key in contract: return contract_fields(contract[key])
    metadata = {"$schema", "$id", "title", "description", "type", "required", "additionalProperties", "definitions", "$defs"}
    return [key for key in contract if key not in metadata]


CONTRACT_SCHEMA_MARKERS = {"type", "properties", "required", "items", "enum", "const",
                           "minimum", "maximum", "exclusiveMinimum", "minItems", "maxItems",
                           "uniqueItems", "additionalProperties", "minLength", "pattern",
                           "allOf", "anyOf", "oneOf", "if", "then", "else", "$ref"}
CONTRACT_SCHEMA_ANNOTATIONS = {"$schema", "$id", "$comment", "title", "description", "default",
                               "examples", "deprecated", "readOnly", "writeOnly", "format",
                               "contentEncoding", "contentMediaType", "$defs", "definitions",
                               "name", "field", "key"}


def check_contract_schema_keywords(schema: Any, path: str, root: Dict[str, Any]) -> None:
    """Reject unsupported validation keywords instead of silently ignoring them."""
    if not isinstance(schema, dict):
        return
    unsupported = sorted(set(schema) - CONTRACT_SCHEMA_MARKERS - CONTRACT_SCHEMA_ANNOTATIONS)
    if unsupported:
        raise CommandError("%s: unsupported output_contract schema keyword(s): %s; validate these manually or simplify the contract descriptor" % (path, ", ".join(unsupported)),
                           2, "contract_issue", "CONTRACT_SCHEMA_UNSUPPORTED")
    for key in ("properties", "$defs", "definitions"):
        children = schema.get(key)
        if isinstance(children, dict):
            for name, child in children.items():
                check_contract_schema_keywords(child, path + "." + key + "." + str(name), root)
    for key in ("items", "if", "then", "else", "not"):
        if key in schema:
            check_contract_schema_keywords(schema[key], path + "." + key, root)
    for key in ("allOf", "anyOf", "oneOf"):
        for index, child in enumerate(schema.get(key, []) if isinstance(schema.get(key), list) else []):
            check_contract_schema_keywords(child, "%s.%s[%d]" % (path, key, index), root)


def result_contract_value_errors(result: Dict[str, Any], contract: Any) -> List[Dict[str, str]]:
    """Validate contract field values with the same local JSON Schema subset.

    Legacy field maps/lists keep their historical presence-only behaviour unless a
    descriptor actually uses schema keywords. Root-level additionalProperties is
    not applied to the Skill's own run-record keys; nested contract objects are
    fully checked, including required fields, types, enum/const, bounds and items.
    """
    descriptors: Dict[str, Any] = {}
    schema_root: Dict[str, Any] = contract if isinstance(contract, dict) else {}
    if isinstance(contract, dict):
        full_schema = any(key in contract for key in CONTRACT_SCHEMA_MARKERS)
        if full_schema:
            check_contract_schema_keywords(contract, "output_contract", schema_root)
        if full_schema:
            raw = contract.get("properties", contract.get("fields", {}))
        else:
            raw = contract.get("properties", contract.get("fields", contract))
        if isinstance(raw, dict):
            descriptors = raw
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key")
                if isinstance(name, str):
                    descriptors[name] = item
    errors: List[Dict[str, str]] = []
    for field, descriptor in descriptors.items():
        if field not in result or not isinstance(descriptor, dict):
            continue
        if not (set(descriptor) & CONTRACT_SCHEMA_MARKERS):
            continue  # legacy descriptive hint, not a schema
        check_contract_schema_keywords(descriptor, "output_contract." + field, schema_root)
        root = schema_root if "$defs" in schema_root or "definitions" in schema_root else descriptor
        for item in schema_errors(result[field], descriptor, root, "result." + field):
            errors.append({"code": "CONTRACT_" + item["code"], "path": item["path"], "message": item["message"]})
    return errors


def contract_descriptors(contract: Any) -> Dict[str, Any]:
    if not isinstance(contract, dict): return {}
    if isinstance(contract.get("properties"), dict): return contract["properties"]
    if isinstance(contract.get("fields"), dict): return contract["fields"]
    return contract


def placeholder(name: str, descriptor: Any) -> Any:
    lowered = name.lower()
    if lowered == "status": return "partial"
    if lowered in {"sources", "uncertainty", "uncertainties", "changes", "change_records"}: return []
    if isinstance(descriptor, dict):
        if descriptor.get("type") == "array": return []
        if descriptor.get("type") == "object": return {}
    return None


def init_result_command(args: argparse.Namespace) -> int:
    case_path, output = Path(args.case).resolve(), Path(args.output).resolve()
    case = read_json(case_path)
    if not isinstance(case, dict) or not isinstance(case.get("case_id"), (str, int)) or isinstance(case.get("case_id"), bool) or (isinstance(case.get("case_id"), str) and not case["case_id"].strip()): raise CommandError("case.json needs original non-null nonempty string or integer case_id", 2, "contract_issue", "CASE_ID_MISSING")
    case_id = case["case_id"]
    existed = output.exists()
    if existed and not args.update: raise CommandError("Result exists; use --update to merge real state without resetting fields", 2, "contract_issue", "RESULT_EXISTS")
    result = read_json(output) if existed else {}
    if not isinstance(result, dict): raise CommandError("Existing result must be an object", 2, "contract_issue", "RESULT_INVALID")
    if existed and result.get("case_id") != case_id: raise CommandError("Refusing to combine different case IDs", 2, "contract_issue", "CASE_ID_MISMATCH")
    contract = case.get("output_contract", {})
    fields = contract_fields(contract)
    descriptors = contract_descriptors(contract)
    pending = set(result.get("placeholder_fields", []))
    for field in fields:
        if field is None: continue
        if field not in result:
            result[field] = placeholder(field, descriptors.get(field) if isinstance(descriptors, dict) else None)
            if result[field] is None: pending.add(field)
    result["case_id"] = case_id
    pending = {field for field in pending if field in fields and result.get(field) is None}
    pending.update(field for field in fields if result.get(field) is None)
    result.setdefault("status", "partial")
    result.setdefault("sources", [])
    if result.get("uncertainty") is None or (not existed and result.get("uncertainty") == []):
        result["uncertainty"] = [{"type": "missing_material", "status": "open", "detail": "Initialized before source extraction; no component, connection, scientific or export success is claimed"}]
    result.setdefault("changes", [])
    result.setdefault("artifacts", {})
    result.setdefault("export_checks", {})
    result["placeholder_fields"] = sorted(pending)
    result["output_contract_keys"] = fields
    provenance = result.setdefault("run_provenance", {})
    provenance.update({"case_json_sha256": sha256_file(case_path), "tool_version": TOOL_VERSION})
    if args.task:
        task = Path(args.task).resolve(); provenance["task_md_sha256"] = sha256_file(task)
    atomic_write(output, json_bytes(result))
    print(json.dumps({"result": str(output), "case_id": case_id, "output_contract_fields": fields, "placeholder_fields": result["placeholder_fields"], "status": result["status"], "merged_existing": existed}, ensure_ascii=False, indent=2))
    return 0


def check_result_command(args: argparse.Namespace) -> int:
    result_path, case_path = Path(args.result).resolve(), Path(args.case).resolve()
    result, case = read_json(result_path), read_json(case_path)
    errors: List[Dict[str, str]] = []
    def err(code: str, path: str, message: str) -> None: errors.append({"code": code, "path": path, "message": message})
    if not isinstance(result, dict) or not isinstance(case, dict): raise CommandError("Result and case must be objects", 4, "contract_issue", "RESULT_INVALID")
    expected = case.get("case_id")
    if result.get("case_id") != expected: err("CASE_ID_MISMATCH", "case_id", "Result does not preserve original case_id")
    fields = contract_fields(case.get("output_contract"))
    for field in fields:
        if field not in result: err("CONTRACT_FIELD_MISSING", field, "Original output_contract field was dropped")
    errors.extend(result_contract_value_errors(result, case.get("output_contract")))
    if result.get("status") not in {"complete", "completed", "partial", "failed"}: err("RESULT_STATUS", "status", "Use complete/completed/partial/failed")
    if "sources" not in result or not isinstance(result["sources"], list): err("SOURCES_REQUIRED", "sources", "Actual source records array required")
    uncertainty_key = "uncertainties" if "uncertainties" in result else "uncertainty"
    if uncertainty_key not in result or not isinstance(result[uncertainty_key], list): err("UNCERTAINTY_REQUIRED", "uncertainty", "Honest uncertainty array required")
    if "changes" not in result or not isinstance(result["changes"], list): err("CHANGES_REQUIRED", "changes", "Change/version records array required")
    placeholders = result.get("placeholder_fields", [])
    if not isinstance(placeholders, list): err("PLACEHOLDER_TYPE", "placeholder_fields", "Must be an array"); placeholders = []
    for field in fields:
        if result.get(field) is None and field not in placeholders: err("UNDECLARED_PLACEHOLDER", field, "Null original contract field must be declared in placeholder_fields")
    if result.get("status") in {"complete", "completed"}:
        if placeholders: err("COMPLETE_WITH_PLACEHOLDERS", "placeholder_fields", "Complete result cannot retain placeholders")
        if not result.get("sources"): err("COMPLETE_WITHOUT_SOURCES", "sources", "Complete result needs actual sources")
        for field in fields:
            if result.get(field) is None: err("COMPLETE_NULL_FIELD", field, "Complete result cannot have a null contract field")
        for item in result.get(uncertainty_key, []):
            if isinstance(item, dict) and item.get("status") == "open": err("COMPLETE_WITH_OPEN_UNCERTAINTY", uncertainty_key, "Open uncertainty must be resolved or status must remain partial")
    output_root = Path(args.output_root).resolve() if args.output_root else result_path.parent
    path_keys = {"path", "file", "svg", "png", "pdf", "source", "source_svg", "edited_svg", "ledger", "model", "preview", "pdf_preview", "provenance", "audit", "record"}
    def check_artifact(value: Any, path: str, hint: Optional[str] = None) -> None:
        is_path = hint in path_keys or (hint and hint.endswith("_path"))
        if isinstance(value, str) and value and is_path:
            candidate = Path(value); candidate = candidate if candidate.is_absolute() else output_root / candidate
            if not candidate.is_file(): err("ARTIFACT_MISSING", path, "Declared artifact does not exist: " + str(candidate))
        elif isinstance(value, dict):
            for key, child in value.items(): check_artifact(child, path + "." + key, key)
        elif isinstance(value, list):
            for index, child in enumerate(value): check_artifact(child, "%s[%d]" % (path, index), hint)
    for field in fields:
        value = result.get(field)
        if isinstance(value, str) and Path(value).suffix.lower() in {".svg", ".png", ".pdf", ".json", ".jsonl", ".csv", ".tsv"}:
            check_artifact(value, field, "path")
    if "artifacts" in result:
        if not isinstance(result["artifacts"], dict): err("ARTIFACTS_TYPE", "artifacts", "Artifacts must be an object")
        else: check_artifact(result["artifacts"], "artifacts")
    for item in args.require:
        candidate = Path(item)
        resolved = (output_root / candidate).resolve()
        inside = not candidate.is_absolute() and ".." not in candidate.parts
        if inside:
            try:
                resolved.relative_to(output_root)
            except ValueError:
                inside = False
        if not inside:
            err("REQUIRED_ARTIFACT_PATH_INVALID", item, "--require needs a relative path inside output-root; absolute paths and parent traversal are rejected")
        elif not resolved.is_file():
            err("REQUIRED_ARTIFACT_MISSING", item, "Required final artifact does not exist: " + str(resolved))
        elif resolved.stat().st_size == 0:
            err("REQUIRED_ARTIFACT_EMPTY", item, "Required final artifact is empty: " + str(resolved))
    report = {"valid": not errors, "case_id": expected, "output_contract_fields": fields, "required_artifacts": args.require,
              "contract_value_checks": "local JSON Schema subset on schema-shaped descriptors; legacy descriptive hints are presence-only",
              "status": result.get("status"), "errors": errors, "scientific_correctness_certified": False}
    if args.report: atomic_write(Path(args.report).resolve(), json_bytes(report))
    if errors:
        for item in errors: print("ERROR %s %s: %s" % (item["code"], item["path"], item["message"]), file=sys.stderr)
        return 4
    print(json.dumps(report, ensure_ascii=False, indent=2)); return 0


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=TOOL_VERSION)
    commands = parser.add_subparsers(dest="command", required=True)
    initial = commands.add_parser("init-result", help="Save an early honest partial preserving every original contract field")
    initial.add_argument("--case", required=True); initial.add_argument("--task"); initial.add_argument("--output", required=True); initial.add_argument("--update", action="store_true"); initial.set_defaults(handler=init_result_command)
    validate = commands.add_parser("validate", help="Validate schema, sources, explicit endpoints, topology and geometry")
    validate.add_argument("--spec", required=True); validate.add_argument("--source-root"); validate.add_argument("--verify-quotes", action="store_true"); validate.add_argument("--strict", action="store_true"); validate.add_argument("--audit"); validate.set_defaults(handler=validate_command)
    render = commands.add_parser("render", help="Render deterministic native layered SVG and provenance audit")
    render.add_argument("--spec", required=True); render.add_argument("--source-root"); render.add_argument("--verify-quotes", action="store_true"); render.add_argument("--strict", action="store_true"); render.add_argument("--output", required=True); render.add_argument("--audit", required=True); render.set_defaults(handler=render_command)
    audit_svg = commands.add_parser("audit-svg", help="Independently audit a delivered SVG against its source-bound model")
    audit_svg.add_argument("--model", required=True); audit_svg.add_argument("--svg", required=True)
    audit_svg.add_argument("--source-root"); audit_svg.add_argument("--verify-quotes", action="store_true")
    audit_svg.add_argument("--strict", action="store_true"); audit_svg.add_argument("--report")
    audit_svg.set_defaults(handler=audit_svg_command)
    edit = commands.add_parser("edit", help="Apply checked ID-addressed model operations and append version ledger")
    edit.add_argument("--model", required=True); edit.add_argument("--operations", required=True); edit.add_argument("--output", required=True); edit.add_argument("--record", required=True); edit.add_argument("--source-root"); edit.add_argument("--verify-quotes", action="store_true"); edit.add_argument("--strict", action="store_true"); edit.set_defaults(handler=edit_command)
    svg_edit = commands.add_parser("svg-edit", help="Edit simple SVG text/style by stable ID with original-copy and record")
    svg_edit.add_argument("--svg", required=True); svg_edit.add_argument("--operations", required=True); svg_edit.add_argument("--output", required=True); svg_edit.add_argument("--original-copy", required=True); svg_edit.add_argument("--record", required=True); svg_edit.add_argument("--case-id", required=True); svg_edit.add_argument("--source-root"); svg_edit.add_argument("--verify-quotes", action="store_true"); svg_edit.set_defaults(handler=svg_edit_command)
    result = commands.add_parser("check-result", help="Check case ID, every original contract field, run records and artifacts")
    result.add_argument("--case", required=True); result.add_argument("--result", required=True); result.add_argument("--output-root"); result.add_argument("--report")
    result.add_argument("--require", action="append", default=[], help="Relative required final artifact inside output-root; repeatable")
    result.set_defaults(handler=check_result_command)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = make_parser().parse_args(argv)
    try: return int(args.handler(args))
    except CommandError as exc:
        print("%s %s: %s" % (exc.kind, exc.error_code, exc), file=sys.stderr); return exc.code
    except (OSError, ValueError, KeyError, StopIteration, ET.ParseError) as exc:
        print("tool_failure TOOL_EXCEPTION: %s: %s" % (type(exc).__name__, exc), file=sys.stderr); return 3


if __name__ == "__main__":
    sys.exit(main())
