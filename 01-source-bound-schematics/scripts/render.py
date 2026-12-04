#!/usr/bin/env python3
"""Deterministic, source-bound JSON-to-SVG rendering with no third-party imports.

Subcommands:
  init-result  Create/update a partial result.json without losing contract keys.
  render       Validate a specification, check local evidence, and write native SVG.

The schema validator implements the JSON Schema keywords used by the bundled
schema. It never retrieves $schema or $ref values over a network.
"""
from __future__ import annotations

import argparse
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

TOOL_VERSION = "1.0"
SKILL_DIR = Path(__file__).resolve().parents[1]
SCHEMA_PATH = SKILL_DIR / "schema" / "schematic.schema.json"
SVG_NS = "http://www.w3.org/2000/svg"
INKSCAPE_NS = "http://www.inkscape.org/namespaces/inkscape"
ET.register_namespace("", SVG_NS)
ET.register_namespace("inkscape", INKSCAPE_NS)
TEXT_SUFFIXES = {
    ".md", ".txt", ".csv", ".tsv", ".json", ".svg", ".xml",
    ".html", ".htm", ".tex", ".yaml", ".yml", ".py"
}


class CommandError(Exception):
    def __init__(self, message: str, code: int = 2, kind: str = "specification"):
        super().__init__(message)
        self.code = code
        self.kind = kind


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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
        raise CommandError("JSON input does not exist: " + str(path), 2, "missing_source")
    except (OSError, UnicodeError) as exc:
        raise CommandError("Cannot read UTF-8 JSON " + str(path) + ": " + str(exc), 3, "tool_failure")
    try:
        return json.loads(text, object_pairs_hook=unique_object, parse_constant=reject_json_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise CommandError("Invalid JSON " + str(path) + ": " + str(exc), 2, "specification")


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
    """Validate the keywords used in schematic.schema.json; never fetch a URL."""
    if depth > 80:
        return [{"code": "SCHEMA_DEPTH", "path": path, "message": "Schema nesting exceeds 80 levels."}]
    errors: List[Dict[str, str]] = []
    if "$ref" in schema:
        try:
            target = resolve_local_ref(root, schema["$ref"])
        except (KeyError, ValueError, TypeError) as exc:
            return [{"code": "SCHEMA_RESOURCE", "path": path, "message": str(exc)}]
        return schema_errors(instance, target, root, path, depth + 1)
    if "type" in schema:
        expected = schema["type"]
        expected_types = expected if isinstance(expected, list) else [expected]
        if not any(type_matches(instance, item) for item in expected_types):
            return [{"code": "SCHEMA_TYPE", "path": path,
                     "message": "Expected " + ", ".join(expected_types) + "."}]
    if "const" in schema and instance != schema["const"]:
        errors.append({"code": "SCHEMA_CONST", "path": path,
                       "message": "Expected constant " + repr(schema["const"]) + "."})
    if "enum" in schema and instance not in schema["enum"]:
        errors.append({"code": "SCHEMA_ENUM", "path": path,
                       "message": "Allowed values: " + ", ".join(map(str, schema["enum"])) + "."})
    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                errors.append({"code": "SCHEMA_REQUIRED", "path": path,
                               "message": "Missing required property: " + key})
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for key in instance:
                if key not in properties:
                    errors.append({"code": "SCHEMA_ADDITIONAL_PROPERTY", "path": path + "." + str(key),
                                   "message": "Unknown property; use only fields declared by the schema."})
        for key, child in instance.items():
            if key in properties:
                errors.extend(schema_errors(child, properties[key], root,
                                            path + "." + str(key), depth + 1))
    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append({"code": "SCHEMA_MIN_ITEMS", "path": path,
                           "message": "Need at least %d items." % schema["minItems"]})
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append({"code": "SCHEMA_MAX_ITEMS", "path": path,
                           "message": "Allow at most %d items." % schema["maxItems"]})
        if schema.get("uniqueItems"):
            encoded = [json.dumps(item, sort_keys=True, ensure_ascii=False) for item in instance]
            if len(set(encoded)) != len(encoded):
                errors.append({"code": "SCHEMA_UNIQUE_ITEMS", "path": path,
                               "message": "Array items must be unique."})
        if "items" in schema:
            for index, child in enumerate(instance):
                errors.extend(schema_errors(child, schema["items"], root,
                                            "%s[%d]" % (path, index), depth + 1))
    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append({"code": "SCHEMA_MIN_LENGTH", "path": path,
                           "message": "Text must not be empty."})
        if "pattern" in schema and re.search(schema["pattern"], instance) is None:
            errors.append({"code": "SCHEMA_PATTERN", "path": path,
                           "message": "Text does not match " + schema["pattern"] + "."})
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append({"code": "SCHEMA_MINIMUM", "path": path,
                           "message": "Number is below the allowed minimum."})
        if "exclusiveMinimum" in schema and instance <= schema["exclusiveMinimum"]:
            errors.append({"code": "SCHEMA_EXCLUSIVE_MINIMUM", "path": path,
                           "message": "Number must be greater than %s." % schema["exclusiveMinimum"]})
    for alternative in schema.get("allOf", []):
        errors.extend(schema_errors(instance, alternative, root, path, depth + 1))
    if "anyOf" in schema:
        matches = [not schema_errors(instance, alternative, root, path, depth + 1)
                   for alternative in schema["anyOf"]]
        if not any(matches):
            errors.append({"code": "SCHEMA_ANY_OF", "path": path,
                           "message": "No allowed alternative matched; a source needs at least one precise locator."})
    if "oneOf" in schema:
        matches = [not schema_errors(instance, alternative, root, path, depth + 1)
                   for alternative in schema["oneOf"]]
        if sum(matches) != 1:
            errors.append({"code": "SCHEMA_ONE_OF", "path": path,
                           "message": "Exactly one alternative must match; matched %d." % sum(matches)})
    if "if" in schema:
        condition_matches = not schema_errors(instance, schema["if"], root, path, depth + 1)
        branch = "then" if condition_matches else "else"
        if branch in schema:
            errors.extend(schema_errors(instance, schema[branch], root, path, depth + 1))
    return errors


def evidence_text(source: Dict[str, Any]) -> str:
    parts = ["file=" + source["file"]]
    for key in ("page", "section", "lines", "table", "cell", "svg_id"):
        if key in source:
            parts.append(key + "=" + str(source[key]))
    return "; ".join(parts)


def collect_ledger(spec: Dict[str, Any]) -> List[Dict[str, Any]]:
    ledger: List[Dict[str, Any]] = []

    def add(element_id: str, kind: str, source: Dict[str, Any], role: str = "content") -> None:
        ledger.append({"element_id": element_id, "element_kind": kind, "role": role,
                       "source": source, "locator": evidence_text(source)})

    figure = spec["figure"]
    add(figure["id"], "figure_title", figure["source"])
    for group in spec["groups"]:
        add(group["id"], "containment_group", group["source"])
    for node in spec["nodes"]:
        add(node["id"], "entity", node["source"])
        for attribute in node.get("attributes", []):
            add(attribute["id"], "entity_attribute", attribute["source"])
    for relation in spec["relation_types"]:
        add(relation["id"], "relation_type_and_legend", relation["source"])
    for edge in spec["edges"]:
        add(edge["id"], "directed_or_undirected_relation", edge["source"])
    return ledger


def normalized_text(value: str) -> str:
    return " ".join(value.split())


def check_sources(ledger: List[Dict[str, Any]], source_root: Path) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]]]:
    checks: Dict[Tuple[str, str], Dict[str, Any]] = {}
    errors: List[Dict[str, str]] = []
    for entry in ledger:
        source = entry["source"]
        key = (source["file"], source["quote"])
        if key in checks:
            continue
        record: Dict[str, Any] = {"file": source["file"], "quote": source["quote"]}
        checks[key] = record
        if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", source["file"]):
            record.update(exists=False, quote_check="failed")
            errors.append({"code": "EXTERNAL_SOURCE_PROHIBITED", "path": source["file"],
                           "message": "Use an actual local source file; network retrieval is prohibited."})
            continue
        candidate = Path(source["file"])
        resolved = candidate if candidate.is_absolute() else source_root / candidate
        try:
            resolved = resolved.resolve()
        except OSError as exc:
            record.update(exists=False, quote_check="failed")
            errors.append({"code": "SOURCE_PATH_FAILURE", "path": source["file"],
                           "message": "Cannot resolve source path: " + str(exc)})
            continue
        record["resolved_file"] = str(resolved)
        if not resolved.is_file():
            record.update(exists=False, quote_check="not_run_missing_source")
            errors.append({"code": "SOURCE_MISSING", "path": source["file"],
                           "message": "Source file is missing; resolved to " + str(resolved)})
            continue
        record["exists"] = True
        if resolved.suffix.lower() not in TEXT_SUFFIXES:
            record["quote_check"] = "not_run_nontext_source"
            record["verification_note"] = "Existence checked; page/quote require independent source inspection."
            continue
        try:
            content = resolved.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            record["quote_check"] = "failed"
            errors.append({"code": "SOURCE_UNREADABLE", "path": source["file"],
                           "message": "Local text source is not readable as UTF-8: " + str(exc)})
            continue
        if normalized_text(source["quote"]) in normalized_text(content):
            record["quote_check"] = "passed"
        else:
            record["quote_check"] = "failed"
            errors.append({"code": "SOURCE_QUOTE_MISMATCH", "path": source["file"],
                           "message": "Exact evidence quote (after whitespace normalization) was not found: " + source["quote"]})
    return list(checks.values()), errors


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
                candidate = remaining[:index + 1]
                if display_width(candidate, font_size) > max_width:
                    cut = last_space if last_space > 0 else max(1, index)
                    break
            if cut <= 0:
                cut = 1
            lines.append(remaining[:cut].strip())
            remaining = remaining[cut:].strip()
    return lines


def boxes_overlap(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    return (a["x"] < b["x"] + b["width"] and a["x"] + a["width"] > b["x"] and
            a["y"] < b["y"] + b["height"] and a["y"] + a["height"] > b["y"])


def semantic_checks(spec: Dict[str, Any]) -> Tuple[List[Dict[str, str]], List[Dict[str, str]], Dict[str, Any]]:
    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []
    figure = spec["figure"]
    nodes = {item["id"]: item for item in spec["nodes"]}
    groups = {item["id"]: item for item in spec["groups"]}
    relation_types = {item["id"]: item for item in spec["relation_types"]}
    all_items = ([figure] + spec["groups"] + spec["nodes"] + spec["relation_types"] + spec["edges"] +
                 ([spec["legend"]] if "legend" in spec else []) +
                 [attribute for node in spec["nodes"] for attribute in node.get("attributes", [])])
    identifiers = [item["id"] for item in all_items]
    duplicates = sorted({item for item in identifiers if identifiers.count(item) > 1})
    for identifier in duplicates:
        errors.append({"code": "DUPLICATE_ID", "path": identifier,
                       "message": "IDs must be globally unique and stable across entities, relations, attributes, and groups."})
    if len(nodes) != len(spec["nodes"]) or len(groups) != len(spec["groups"]):
        return errors, warnings, {"wraps": {}}

    def inside_canvas(item: Dict[str, Any], label: str) -> None:
        if item["x"] < 0 or item["y"] < 0 or item["x"] + item["width"] > figure["width"] or item["y"] + item["height"] > figure["height"]:
            errors.append({"code": "OUTSIDE_CANVAS", "path": label,
                           "message": "Move/resize this element to lie entirely inside the declared canvas."})

    for node in spec["nodes"]:
        inside_canvas(node, node["id"])
    for group in spec["groups"]:
        inside_canvas(group, group["id"])
    parents: Dict[str, List[str]] = {}
    for group in spec["groups"]:
        for child in group["children"]:
            if child not in nodes and child not in groups:
                errors.append({"code": "UNKNOWN_CONTAINMENT_CHILD", "path": group["id"],
                               "message": "Contained ID does not identify a declared node or group: " + child})
                continue
            if child == group["id"]:
                errors.append({"code": "CONTAINMENT_CYCLE", "path": group["id"],
                               "message": "A group cannot contain itself."})
            parents.setdefault(child, []).append(group["id"])
            child_box = nodes.get(child) or groups.get(child)
            if child_box:
                contained = (child_box["x"] >= group["x"] and child_box["y"] >= group["y"] and
                             child_box["x"] + child_box["width"] <= group["x"] + group["width"] and
                             child_box["y"] + child_box["height"] <= group["y"] + group["height"])
                if not contained:
                    errors.append({"code": "CONTAINMENT_GEOMETRY", "path": group["id"],
                                   "message": "Child " + child + " is not geometrically inside this containment group."})
                elif child_box["y"] < group["y"] + 32:
                    errors.append({"code": "GROUP_TITLE_OVERLAP", "path": child,
                                   "message": "Move the child below the 32-unit group-title band."})
    for child, parent_ids in parents.items():
        if len(parent_ids) > 1:
            errors.append({"code": "MULTIPLE_CONTAINMENT_PARENTS", "path": child,
                           "message": "Containment is a tree; child has multiple parents: " + ", ".join(parent_ids)})

    def reaches(group_id: str, target: str) -> bool:
        # Traverse children, so testing reaches(g, g) detects a real cycle rather
        # than treating the starting node itself as a cycle.
        pending = [child for child in groups.get(group_id, {}).get("children", []) if child in groups]
        seen: set = set()
        while pending:
            current = pending.pop()
            if current == target:
                return True
            if current in seen:
                continue
            seen.add(current)
            pending.extend(child for child in groups[current]["children"] if child in groups)
        return False

    for group in groups:
        if reaches(group, group):
            errors.append({"code": "CONTAINMENT_CYCLE", "path": group,
                           "message": "Containment graph contains a cycle."})
    for index, first in enumerate(spec["nodes"]):
        for second in spec["nodes"][index + 1:]:
            if boxes_overlap(first, second):
                errors.append({"code": "NODE_OVERLAP", "path": first["id"] + " / " + second["id"],
                               "message": "Node boxes overlap; adjust explicit coordinates or sizes."})
    for index, first in enumerate(spec["groups"]):
        for second in spec["groups"][index + 1:]:
            nested = reaches(first["id"], second["id"]) or reaches(second["id"], first["id"])
            if not nested and boxes_overlap(first, second):
                errors.append({"code": "GROUP_OVERLAP", "path": first["id"] + " / " + second["id"],
                               "message": "Non-nested containment boxes overlap; make compartments disjoint."})
    wraps: Dict[str, List[str]] = {}
    attribute_lines: Dict[str, List[str]] = {}
    for node in spec["nodes"]:
        font_size = node.get("font_size", figure.get("font_size", 16))
        usable = node["width"] - 20
        if node.get("shape", "rounded") == "ellipse":
            usable *= 0.78
        lines = wrap_text(node["label"], usable, font_size)
        wraps[node["id"]] = lines
        attrs = []
        for attribute in node.get("attributes", []):
            value = attribute["value"] if isinstance(attribute["value"], str) else json.dumps(attribute["value"], ensure_ascii=False)
            unit = (" " + attribute["unit"]) if "unit" in attribute else ""
            line = "%s: %s%s" % (attribute["name"], value, unit)
            attrs.append(line)
            if display_width(line, font_size * 0.8) > usable:
                errors.append({"code": "ATTRIBUTE_TEXT_OVERFLOW", "path": attribute["id"],
                               "message": "Attribute is too wide; enlarge the node or preserve the full text in a taller layout, never truncate it."})
        attribute_lines[node["id"]] = attrs
        required_height = len(lines) * font_size * 1.18 + len(attrs) * font_size * 0.96 + 14
        if required_height > node["height"]:
            errors.append({"code": "NODE_TEXT_OVERFLOW", "path": node["id"],
                           "message": "Wrapped label/attributes need about %s units but node height is %s." % (fmt(required_height), fmt(node["height"]))})
    for group in spec["groups"]:
        size = group.get("font_size", figure.get("font_size", 16))
        if len(wrap_text(group["label"], group["width"] - 20, size)) != 1:
            errors.append({"code": "GROUP_LABEL_OVERFLOW", "path": group["id"],
                           "message": "Group label must fit one line; enlarge the group or adjust its layout."})
    title_size = figure.get("font_size", 16) * 1.25
    if display_width(figure["title"], title_size) > figure["width"] - 32:
        errors.append({"code": "FIGURE_TITLE_OVERFLOW", "path": figure["id"],
                       "message": "Figure title is wider than the canvas; enlarge the canvas rather than clipping text."})

    used_types: List[str] = []
    seen_parallel: Dict[Tuple[str, str, str], str] = {}
    for edge in spec["edges"]:
        if edge["type"] not in relation_types:
            errors.append({"code": "UNKNOWN_RELATION_TYPE", "path": edge["id"],
                           "message": "Relation type is not declared: " + edge["type"]})
            continue
        if edge["type"] not in used_types:
            used_types.append(edge["type"])
        if edge["from"] not in nodes or edge["to"] not in nodes:
            errors.append({"code": "UNKNOWN_EDGE_ENDPOINT", "path": edge["id"],
                           "message": "Both from/to must be declared node IDs; groups express containment, not edge endpoints."})
            continue
        if edge["from"] == edge["to"]:
            errors.append({"code": "SELF_LOOP_UNSUPPORTED", "path": edge["id"],
                           "message": "Self-loops are not supported; use an explicit sourced intermediary or revise the layout."})
        relation_label = relation_types[edge["type"]]["label"].lower()
        edge_label = edge.get("label", "").lower()
        if any(token in relation_label or token in edge_label for token in ("contains", "containment", "包含")):
            errors.append({"code": "CONTAINMENT_AS_EDGE", "path": edge["id"],
                           "message": "Represent containment with groups[].children, not an interaction arrow."})
        for point in edge.get("waypoints", []):
            if not (0 <= point["x"] <= figure["width"] and 0 <= point["y"] <= figure["height"]):
                errors.append({"code": "WAYPOINT_OUTSIDE_CANVAS", "path": edge["id"],
                               "message": "Every explicit edge waypoint must lie inside the canvas."})
        key = (edge["from"], edge["to"], edge["type"])
        if key in seen_parallel and not edge.get("waypoints"):
            warnings.append({"code": "PARALLEL_EDGE_OVERLAP", "path": edge["id"],
                             "message": "Parallel relation " + seen_parallel[key] + " has the same default path; provide distinct waypoints."})
        seen_parallel[key] = edge["id"]
    for relation_id in relation_types:
        if relation_id not in used_types:
            warnings.append({"code": "UNUSED_RELATION_TYPE", "path": relation_id,
                             "message": "Unused relation type is retained in the ledger but omitted from the exact used-relation legend."})
    if "legend" in spec:
        legend = spec["legend"]
        estimated = {"x": legend["x"], "y": legend["y"], "width": legend["width"],
                     "height": 28 + len(used_types) * legend["row_height"]}
        inside_canvas(estimated, legend["id"])
        size = legend.get("font_size", 14)
        for relation_id in used_types:
            if display_width(relation_types[relation_id]["label"], size) > legend["width"] - 94:
                errors.append({"code": "LEGEND_TEXT_OVERFLOW", "path": legend["id"],
                               "message": "Legend label does not fit; increase legend width without changing its sourced wording."})
    elif used_types:
        errors.append({"code": "LEGEND_REQUIRED", "path": "$.legend",
                       "message": "Declare a legend so every used relation type has exactly one matching entry."})

    fixed_ids = {"defs.markers", "metadata.provenance", "layer.groups", "layer.edges",
                 "layer.nodes", "layer.legend", "layer.title"}
    generated_ids = set(fixed_ids)
    generated_ids.update([figure["id"] + ".accessible-title", figure["id"] + ".accessible-description",
                          figure["id"] + ".title", figure["id"] + ".canvas"])
    for relation_id in relation_types:
        generated_ids.add("marker." + relation_id)
    for node in spec["nodes"]:
        node_id = node["id"]
        generated_ids.update([node_id + ".shape", node_id + ".label"])
        generated_ids.update(node_id + ".label.line.%d" % (i + 1) for i in range(len(wraps.get(node_id, []))))
        generated_ids.update(attribute["id"] + ".text" for attribute in node.get("attributes", []))
    for group_id in groups:
        generated_ids.update([group_id + ".background", group_id + ".label"])
    for edge in spec["edges"]:
        generated_ids.update([edge["id"] + ".path", edge["id"] + ".label", edge["id"] + ".label.background"])
    if "legend" in spec:
        legend_id = spec["legend"]["id"]
        generated_ids.update([legend_id + ".background", legend_id + ".title"])
        for relation_id in used_types:
            generated_ids.update([legend_id + ".item." + relation_id, legend_id + ".sample." + relation_id,
                                  legend_id + ".label." + relation_id])
    collisions = sorted(set(identifiers) & generated_ids)
    for identifier in collisions:
        errors.append({"code": "RESERVED_ID_COLLISION", "path": identifier,
                       "message": "This input ID collides with a generated native-SVG ID; choose another stable input ID."})
    return errors, warnings, {"wraps": wraps, "attribute_lines": attribute_lines,
                              "used_types": used_types, "nodes": nodes, "groups": groups,
                              "relation_types": relation_types}


def source_attributes(source: Dict[str, Any]) -> Dict[str, str]:
    return {"data-source-file": source["file"], "data-source-locator": evidence_text(source)}


def add_text(parent: ET.Element, element_id: str, text: str, x: float, y: float,
             font_size: float, color: str, anchor: str = "middle", weight: Optional[str] = None,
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


def boundary(node: Dict[str, Any], toward: Tuple[float, float]) -> Tuple[float, float]:
    cx = node["x"] + node["width"] / 2
    cy = node["y"] + node["height"] / 2
    dx = toward[0] - cx
    dy = toward[1] - cy
    if abs(dx) < 1e-12 and abs(dy) < 1e-12:
        raise CommandError("Cannot route edge through coincident node centers at " + node["id"], 2, "ambiguous_layout")
    if node.get("shape", "rounded") == "ellipse":
        rx, ry = node["width"] / 2, node["height"] / 2
        scale = 1.0 / math.sqrt((dx * dx) / (rx * rx) + (dy * dy) / (ry * ry))
    else:
        candidates = []
        if abs(dx) > 1e-12:
            candidates.append((node["width"] / 2) / abs(dx))
        if abs(dy) > 1e-12:
            candidates.append((node["height"] / 2) / abs(dy))
        scale = min(candidates)
    return cx + dx * scale, cy + dy * scale


def edge_points(edge: Dict[str, Any], nodes: Dict[str, Any]) -> List[Tuple[float, float]]:
    source = nodes[edge["from"]]
    target = nodes[edge["to"]]
    waypoints = [(point["x"], point["y"]) for point in edge.get("waypoints", [])]
    source_center = (source["x"] + source["width"] / 2, source["y"] + source["height"] / 2)
    target_center = (target["x"] + target["width"] / 2, target["y"] + target["height"] / 2)
    start = boundary(source, waypoints[0] if waypoints else target_center)
    end = boundary(target, waypoints[-1] if waypoints else source_center)
    return [start] + waypoints + [end]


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


def build_svg(spec: Dict[str, Any], layout: Dict[str, Any], ledger: List[Dict[str, Any]],
              spec_digest: str, schema_digest: str) -> bytes:
    figure = spec["figure"]
    nodes = layout["nodes"]
    relation_types = layout["relation_types"]
    font_family = figure.get("font_family", "Arial")
    base_font = figure.get("font_size", 16)
    root = ET.Element(qname("svg"), {
        "id": figure["id"], "width": fmt(figure["width"]) + "px", "height": fmt(figure["height"]) + "px",
        "viewBox": "0 0 %s %s" % (fmt(figure["width"]), fmt(figure["height"])),
        "version": "1.1", "font-family": font_family, "color-interpolation": "sRGB",
        "role": "img", "aria-labelledby": figure["id"] + ".accessible-title " + figure["id"] + ".accessible-description"
    })
    accessible_title = sub(root, "title", id=figure["id"] + ".accessible-title")
    accessible_title.text = figure["title"]
    accessible_desc = sub(root, "desc", id=figure["id"] + ".accessible-description")
    accessible_desc.text = "Native editable relationship schematic. Technical checks do not certify scientific accuracy; inspect the provenance ledger and source materials."
    metadata = sub(root, "metadata", id="metadata.provenance")
    metadata.text = json.dumps({
        "generator": "source-bound-schematics/render.py", "generator_version": TOOL_VERSION,
        "schema_version": spec["schema_version"], "spec_sha256": spec_digest,
        "schema_sha256": schema_digest, "synthetic_example": spec.get("synthetic_example", False),
        "scientific_accuracy": "not_certified_by_renderer", "ledger": ledger
    }, ensure_ascii=False, sort_keys=True)
    defs = sub(root, "defs", id="defs.markers")
    for relation_id, relation in relation_types.items():
        if relation["semantics"] == "undirected":
            continue
        marker = sub(defs, "marker", id="marker." + relation_id, viewBox="0 0 12 12",
                     refX="11", refY="6", markerWidth="12", markerHeight="12",
                     markerUnits="userSpaceOnUse", orient="auto")
        if relation["semantics"] == "inhibition":
            sub(marker, "path", d="M 11 1 L 11 11", fill="none", stroke=relation["color"],
                stroke_width=fmt(relation["width"]), stroke_linecap="square")
        else:
            sub(marker, "path", d="M 1 1 L 11 6 L 1 11 Z", fill=relation["color"], stroke="none")
    sub(root, "rect", id=figure["id"] + ".canvas", x="0", y="0", width=fmt(figure["width"]),
        height=fmt(figure["height"]), fill=figure.get("background", "#FFFFFF"), stroke="none")

    groups_layer = sub(root, "g", id="layer.groups", **{"inkscape:groupmode": "layer", "inkscape:label": "Containment groups"})
    for group in spec["groups"]:
        container = sub(groups_layer, "g", id=group["id"], **{"data-kind": "containment-group",
                        "data-children": " ".join(group["children"]), **source_attributes(group["source"])})
        sub(container, "rect", id=group["id"] + ".background", x=fmt(group["x"]), y=fmt(group["y"]),
            width=fmt(group["width"]), height=fmt(group["height"]), rx="12", fill=group.get("fill", "#F8FAFC"),
            stroke=group.get("stroke", "#64748B"), stroke_width="1.5")
        add_text(container, group["id"] + ".label", group["label"], group["x"] + 12, group["y"] + 23,
                 group.get("font_size", base_font), group.get("text_color", "#111827"), anchor="start", weight="bold")

    edges_layer = sub(root, "g", id="layer.edges", **{"inkscape:groupmode": "layer", "inkscape:label": "Directed relations"})
    for edge in spec["edges"]:
        relation = relation_types[edge["type"]]
        container = sub(edges_layer, "g", id=edge["id"], **{"data-kind": "relation", "data-from": edge["from"],
                        "data-to": edge["to"], "data-relation-type": edge["type"],
                        "data-semantics": relation["semantics"], **source_attributes(edge["source"])})
        points = edge_points(edge, nodes)
        path_data = "M " + " L ".join(fmt(x) + " " + fmt(y) for x, y in points)
        marker = None if relation["semantics"] == "undirected" else "url(#marker." + edge["type"] + ")"
        sub(container, "path", id=edge["id"] + ".path", d=path_data, fill="none", stroke=relation["color"],
            stroke_width=fmt(relation["width"]), stroke_dasharray=(" ".join(fmt(v) for v in relation["dash"]) if "dash" in relation else None),
            stroke_linecap="round", stroke_linejoin="round", marker_end=marker)
        if "label" in edge:
            label_size = base_font * 0.85
            label_x, label_y = (edge["label_x"], edge["label_y"]) if "label_x" in edge and "label_y" in edge else polyline_midpoint(points)
            label_width = display_width(edge["label"], label_size) + 12
            sub(container, "rect", id=edge["id"] + ".label.background", x=fmt(label_x - label_width / 2),
                y=fmt(label_y - label_size), width=fmt(label_width), height=fmt(label_size * 1.3),
                rx="3", fill=figure.get("background", "#FFFFFF"), stroke="none")
            add_text(container, edge["id"] + ".label", edge["label"], label_x, label_y,
                     label_size, relation["color"])

    nodes_layer = sub(root, "g", id="layer.nodes", **{"inkscape:groupmode": "layer", "inkscape:label": "Entities and attributes"})
    parent_by_child = {child: group["id"] for group in spec["groups"] for child in group["children"]}
    for node in spec["nodes"]:
        container = sub(nodes_layer, "g", id=node["id"], **{"data-kind": "entity",
                        "data-parent": parent_by_child.get(node["id"]), **source_attributes(node["source"])})
        shape_arguments = {"id": node["id"] + ".shape", "fill": node.get("fill", "#FFFFFF"),
                           "stroke": node.get("stroke", "#1F2937"), "stroke_width": "1.5"}
        if node.get("shape", "rounded") == "ellipse":
            sub(container, "ellipse", cx=fmt(node["x"] + node["width"] / 2), cy=fmt(node["y"] + node["height"] / 2),
                rx=fmt(node["width"] / 2), ry=fmt(node["height"] / 2), **shape_arguments)
        else:
            sub(container, "rect", x=fmt(node["x"]), y=fmt(node["y"]), width=fmt(node["width"]),
                height=fmt(node["height"]), rx=("12" if node.get("shape", "rounded") == "rounded" else "0"),
                **shape_arguments)
        font_size = node.get("font_size", base_font)
        lines = layout["wraps"][node["id"]]
        attributes = layout["attribute_lines"][node["id"]]
        total_height = len(lines) * font_size * 1.18 + len(attributes) * font_size * 0.96
        first_baseline = node["y"] + (node["height"] - total_height) / 2 + font_size
        add_text(container, node["id"] + ".label", node["label"], node["x"] + node["width"] / 2,
                 first_baseline, font_size, node.get("text_color", "#111827"), lines=lines)
        for index, (attribute, line) in enumerate(zip(node.get("attributes", []), attributes)):
            baseline = first_baseline + len(lines) * font_size * 1.18 + index * font_size * 0.96
            text = add_text(container, attribute["id"] + ".text", line, node["x"] + node["width"] / 2,
                            baseline, font_size * 0.8, node.get("text_color", "#111827"))
            text.set("data-attribute-id", attribute["id"])
            text.set("data-source-file", attribute["source"]["file"])
            text.set("data-source-locator", evidence_text(attribute["source"]))

    if "legend" in spec:
        legend = spec["legend"]
        layer = sub(root, "g", id="layer.legend", **{"inkscape:groupmode": "layer", "inkscape:label": "Exact used-relation legend"})
        container = sub(layer, "g", id=legend["id"], **{"data-kind": "legend",
                        "data-relation-types": " ".join(layout["used_types"])})
        height = 28 + len(layout["used_types"]) * legend["row_height"]
        sub(container, "rect", id=legend["id"] + ".background", x=fmt(legend["x"]), y=fmt(legend["y"]),
            width=fmt(legend["width"]), height=fmt(height), rx="6", fill="#FFFFFF", stroke="#CBD5E1", stroke_width="1")
        add_text(container, legend["id"] + ".title", "Relation key", legend["x"] + 12, legend["y"] + 20,
                 legend.get("font_size", 14), "#111827", anchor="start", weight="bold")
        for index, relation_id in enumerate(layout["used_types"]):
            relation = relation_types[relation_id]
            y = legend["y"] + 28 + index * legend["row_height"] + legend["row_height"] / 2
            item = sub(container, "g", id=legend["id"] + ".item." + relation_id,
                       **{"data-relation-type": relation_id, "data-semantics": relation["semantics"],
                          **source_attributes(relation["source"])})
            marker = None if relation["semantics"] == "undirected" else "url(#marker." + relation_id + ")"
            sub(item, "path", id=legend["id"] + ".sample." + relation_id,
                d="M %s %s L %s %s" % (fmt(legend["x"] + 16), fmt(y), fmt(legend["x"] + 64), fmt(y)),
                fill="none", stroke=relation["color"], stroke_width=fmt(relation["width"]),
                stroke_dasharray=(" ".join(fmt(v) for v in relation["dash"]) if "dash" in relation else None),
                marker_end=marker)
            add_text(item, legend["id"] + ".label." + relation_id, relation["label"], legend["x"] + 78,
                     y + legend.get("font_size", 14) * 0.35, legend.get("font_size", 14), "#111827", anchor="start")

    title_layer = sub(root, "g", id="layer.title", **{"inkscape:groupmode": "layer", "inkscape:label": "Figure title"})
    add_text(title_layer, figure["id"] + ".title", figure["title"], figure["width"] / 2, 38,
             base_font * 1.25, "#111827", weight="bold")
    tree = ET.ElementTree(root)
    try:
        ET.indent(tree, space="  ")
    except AttributeError:
        pass
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8", xml_declaration=False) + b"\n"


def init_result(case_path: Path, output_path: Path) -> int:
    case = read_json(case_path)
    if not isinstance(case, dict) or "case_id" not in case or case["case_id"] is None:
        raise CommandError("case.json must contain a non-null original case_id; none was invented.", 2, "missing_case_id")
    contract = case.get("output_contract")
    if not isinstance(contract, dict):
        raise CommandError("case.json must contain an object output_contract; inspect the actual input instead of guessing fields.", 2, "missing_contract")
    result: Dict[str, Any]
    if output_path.exists():
        existing = read_json(output_path)
        if not isinstance(existing, dict):
            raise CommandError("Existing result is not a JSON object: " + str(output_path), 2, "result_contract")
        if existing.get("case_id") != case["case_id"]:
            raise CommandError("Existing result case_id differs from input; refusing to mix cases.", 2, "result_contract")
        result = existing
    else:
        result = {}
    for key in contract:
        if key not in result:
            result[key] = None
    result["case_id"] = case["case_id"]
    if result.get("status") is None:
        result["status"] = "in_progress"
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
    result["pending_output_contract_fields"] = [key for key in contract if result.get(key) is None]
    result["output_contract_keys"] = list(contract.keys())
    atomic_write(output_path, json_bytes(result))
    print("Wrote honest partial result with %d original output_contract fields: %s" % (len(contract), output_path))
    return 0


def render_command(args: argparse.Namespace) -> int:
    spec_path = Path(args.spec).resolve()
    output_path = Path(args.output).resolve()
    audit_path = Path(args.audit).resolve()
    source_root = Path(args.source_root).resolve() if args.source_root else spec_path.parent
    audit: Dict[str, Any] = {
        "status": "failed", "tool": "render.py", "tool_version": TOOL_VERSION,
        "technical_checks_only": True, "scientific_accuracy": "not_assessed",
        "spec": str(spec_path), "output": str(output_path), "source_root": str(source_root),
        "errors": [], "warnings": [], "sources": [], "ledger": []
    }

    def finish(code: int) -> int:
        atomic_write(audit_path, json_bytes(audit))
        if code == 0:
            print("Rendered native editable SVG: " + str(output_path))
            print("Technical/provenance checks passed; scientific and visual judgement remain mandatory.")
        for item in audit["errors"]:
            print("%s %s: %s" % (item["code"], item.get("path", ""), item["message"]), file=sys.stderr)
        for item in audit["warnings"]:
            print("WARNING %s %s: %s" % (item["code"], item.get("path", ""), item["message"]), file=sys.stderr)
        print("Audit: " + str(audit_path), file=sys.stderr if code else sys.stdout)
        return code

    try:
        spec = read_json(spec_path)
        schema = read_json(SCHEMA_PATH)
        if not isinstance(spec, dict) or not isinstance(schema, dict):
            raise CommandError("Specification and bundled schema must be JSON objects.", 2, "specification")
        spec_digest = sha256_bytes(spec_path.read_bytes())
        schema_digest = sha256_bytes(SCHEMA_PATH.read_bytes())
        audit["spec_sha256"] = spec_digest
        audit["schema_sha256"] = schema_digest
        audit["schema"] = str(SCHEMA_PATH)
        audit["validation_engine"] = "bundled standard-library JSON Schema subset covering every keyword in this schema"
        audit["errors"].extend(schema_errors(spec, schema, schema))
        if audit["errors"]:
            return finish(2)
        ledger = collect_ledger(spec)
        audit["ledger"] = ledger
        source_checks, source_errors = check_sources(ledger, source_root)
        audit["sources"] = source_checks
        audit["errors"].extend(source_errors)
        semantic_errors, warnings, layout = semantic_checks(spec)
        audit["errors"].extend(semantic_errors)
        audit["warnings"].extend(warnings)
        audit["relation_mapping"] = [
            {"relation_type": relation_id, "legend_entry": spec["legend"]["id"] + ".item." + relation_id,
             "marker": ("none" if layout["relation_types"][relation_id]["semantics"] == "undirected" else "marker." + relation_id)}
            for relation_id in layout.get("used_types", []) if "legend" in spec
        ]
        audit["counts"] = {"nodes": len(spec["nodes"]), "groups": len(spec["groups"]),
                           "edges": len(spec["edges"]), "ledger_entries": len(ledger)}
        if audit["errors"]:
            return finish(2)
        svg = build_svg(spec, layout, ledger, spec_digest, schema_digest)
        # Parse the actual bytes before delivery; no rasterization or scientific claim is implied.
        ET.fromstring(svg)
        atomic_write(output_path, svg)
        audit["output_sha256"] = sha256_bytes(svg)
        audit["editable_features"] = {"native_svg": True, "text_elements_remain_text": True,
                                      "stable_ids": True, "named_layers": True,
                                      "markers": "directed=arrow; inhibition=end-bar; undirected=no-marker"}
        audit["status"] = "passed"
        return finish(0)
    except CommandError as exc:
        audit["errors"].append({"code": "COMMAND_FAILURE", "path": "", "message": str(exc), "kind": exc.kind})
        return finish(exc.code)
    except (OSError, ET.ParseError, ValueError) as exc:
        audit["errors"].append({"code": "TOOL_FAILURE", "path": "", "message": str(exc), "kind": "tool_failure"})
        return finish(3)


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    initial = commands.add_parser("init-result", help="Write an early partial result preserving all contract keys")
    initial.add_argument("--case", required=True, help="Actual case.json path")
    initial.add_argument("--output", required=True, help="Actual result.json path")
    initial.set_defaults(handler=lambda args: init_result(Path(args.case).resolve(), Path(args.output).resolve()))
    render = commands.add_parser("render", help="Validate source-bound JSON and render native SVG")
    render.add_argument("--spec", required=True, help="Specification JSON path")
    render.add_argument("--source-root", help="Resolve relative evidence file names from this directory; default: spec directory")
    render.add_argument("--output", required=True, help="New native SVG path")
    render.add_argument("--audit", required=True, help="Machine-readable validation/provenance audit path")
    render.set_defaults(handler=render_command)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = make_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except CommandError as exc:
        print("%s: %s" % (exc.kind, exc), file=sys.stderr)
        return exc.code
    except OSError as exc:
        print("tool_failure: " + str(exc), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
