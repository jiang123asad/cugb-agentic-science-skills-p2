#!/usr/bin/env python3
"""Deterministic, source-bound biological pathway SVG tooling.

Standard-library rendering/editing/validation is offline. PNG/PDF export uses an
explicitly detected local SVG converter. This tool checks structure and file
integrity; it does NOT certify biological correctness.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import textwrap
import xml.etree.ElementTree as ET
import zlib

TOOL_VERSION = "1.1.0"
SCHEMA_VERSION = "1.0"
SVG_NS = "http://www.w3.org/2000/svg"
INKSCAPE_NS = "http://www.inkscape.org/namespaces/inkscape"
ET.register_namespace("", SVG_NS)
ET.register_namespace("inkscape", INKSCAPE_NS)
ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
NODE_TYPES = {
    "gene", "rna", "protein", "complex", "small_molecule", "cell_type",
    "process", "other",
}
PHYSICAL_TYPES = {"gene", "rna", "protein", "complex", "small_molecule"}
COMPARTMENT_KINDS = {
    "extracellular", "cell", "cytosol", "nucleus", "membrane", "organelle",
    "other",
}
LOCATION_ROLES = {
    "soluble", "membrane_bound", "transmembrane", "extracellular_surface",
    "intracellular_surface", "unknown",
}
RELATIONS = {"activation", "inhibition", "binding", "modification", "transport", "unknown"}
DIRECTIONS = {"source_to_target", "undirected", "unknown"}
ISSUE_TYPES = {
    "missing_evidence", "ambiguous_mechanism", "export_failure", "tool_failure",
    "layout_issue", "data_mapping", "other",
}
TEXT_SUFFIXES = {".txt", ".md", ".csv", ".tsv", ".json", ".svg", ".xml", ".html", ".htm"}

NODE_STYLES = {
    "gene": {"fill": "#fef3c7", "stroke": "#92400e", "shape": "rect", "legend": "Gene"},
    "rna": {"fill": "#ede9fe", "stroke": "#6d28d9", "shape": "rect", "legend": "RNA/transcript"},
    "protein": {"fill": "#dbeafe", "stroke": "#1d4ed8", "shape": "roundrect", "legend": "Protein"},
    "complex": {"fill": "#f3e8ff", "stroke": "#7e22ce", "shape": "complex", "legend": "Complex container"},
    "small_molecule": {"fill": "#ffedd5", "stroke": "#c2410c", "shape": "ellipse", "legend": "Small molecule"},
    "cell_type": {"fill": "#dcfce7", "stroke": "#15803d", "shape": "ellipse", "legend": "Cell type/context"},
    "process": {"fill": "#f1f5f9", "stroke": "#475569", "shape": "diamond", "legend": "Process/state"},
    "other": {"fill": "#ffffff", "stroke": "#64748b", "shape": "rect", "legend": "Other typed entity"},
}
COMPARTMENT_STYLES = {
    "extracellular": {"fill": "#f0f9ff", "stroke": "#0284c7", "legend": "Extracellular compartment"},
    "cell": {"fill": "#ffffff", "stroke": "#475569", "legend": "Cell boundary"},
    "cytosol": {"fill": "#f8fafc", "stroke": "#64748b", "legend": "Cytosol"},
    "nucleus": {"fill": "#fdf4ff", "stroke": "#a21caf", "legend": "Nucleus"},
    "membrane": {"fill": "#fff7ed", "stroke": "#9a3412", "legend": "Membrane (double line)"},
    "organelle": {"fill": "#f0fdf4", "stroke": "#15803d", "legend": "Organelle"},
    "other": {"fill": "#fafafa", "stroke": "#71717a", "legend": "Other compartment"},
}
RELATION_STYLES = {
    "activation": {"color": "#166534", "marker": "activation", "legend": "Activation: filled arrow"},
    "inhibition": {"color": "#b91c1c", "marker": "inhibition", "legend": "Inhibition: T-bar"},
    "binding": {"color": "#1d4ed8", "marker": "binding", "legend": "Binding: open circle"},
    "modification": {"color": "#7e22ce", "marker": "modification", "legend": "Modification: diamond"},
    "transport": {"color": "#0f766e", "marker": "transport", "legend": "Transport: double chevron"},
    "unknown": {"color": "#64748b", "marker": "unknown", "legend": "Unknown relation: open arrow"},
}
EVIDENCE_COLORS = {"direct": None, "inferred": "#6d28d9", "unapproved": "#78716c"}
FONT_STACK = "Arial, Helvetica, sans-serif"


class ToolError(Exception):
    def __init__(self, code: str, message: str, exit_code: int = 2):
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code


class Problems:
    def __init__(self) -> None:
        self.errors: list[dict] = []
        self.warnings: list[dict] = []

    def error(self, code: str, message: str, path: str = "") -> None:
        self.errors.append({"code": code, "path": path, "message": message})

    def warning(self, code: str, message: str, path: str = "") -> None:
        self.warnings.append({"code": code, "path": path, "message": message})

    def raise_if_invalid(self, strict: bool = False) -> None:
        if self.errors or (strict and self.warnings):
            selected = self.errors if self.errors else self.warnings
            detail = "\n".join(
                f"[{p['code']}] {p['path']}: {p['message']}" for p in selected[:30]
            )
            if len(selected) > 30:
                detail += f"\n... {len(selected) - 30} more problem(s)"
            raise ToolError("E_VALIDATION", detail, 2)


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ToolError("E_DUPLICATE_JSON_KEY", f"Duplicate JSON key: {key!r}")
        result[key] = value
    return result


def load_json(path: Path):
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle, object_pairs_hook=_no_duplicate_keys)
    except ToolError:
        raise
    except FileNotFoundError:
        raise ToolError("E_INPUT_NOT_FOUND", f"File not found: {path}")
    except json.JSONDecodeError as exc:
        raise ToolError("E_JSON", f"Invalid JSON in {path} at line {exc.lineno}, column {exc.colno}: {exc.msg}")
    except UnicodeError as exc:
        raise ToolError("E_ENCODING", f"Expected UTF-8 JSON {path}: {exc}")


def atomic_write_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_bytes(payload)
    os.replace(temporary, path)


def write_json(path: Path, value) -> None:
    payload = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    atomic_write_bytes(path, payload)


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def model_hash(model) -> str:
    payload = json.dumps(model, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256_bytes(payload)


def qname(tag: str) -> str:
    return f"{{{SVG_NS}}}{tag}"


def sub(parent, tag: str, **attrs):
    element = ET.SubElement(parent, qname(tag))
    for key, value in attrs.items():
        if value is None:
            continue
        key = key.rstrip("_").replace("__", ":").replace("_", "-")
        element.set(key, str(value))
    return element


def add_layer(parent, layer_id: str, label: str, data_layer: str):
    """Create a real Inkscape layer as well as a stable ordinary SVG group."""
    element = sub(parent, "g", id=layer_id, data_layer=data_layer)
    element.set(f"{{{INKSCAPE_NS}}}groupmode", "layer")
    element.set(f"{{{INKSCAPE_NS}}}label", label)
    return element


def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def require_id(value, path: str, problems: Problems) -> bool:
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        problems.error("E_STABLE_ID", "ID must match [A-Za-z][A-Za-z0-9_.-]*", path)
        return False
    return True


def normalized_text(value: str) -> str:
    return " ".join(value.split())


def approval_is_explicit(evidence) -> bool:
    if not isinstance(evidence, dict) or evidence.get("status") != "inference":
        return False
    approval = evidence.get("approval")
    return bool(
        isinstance(approval, dict)
        and approval.get("approved") is True
        and isinstance(approval.get("approved_by"), str)
        and approval.get("approved_by").strip()
        and isinstance(approval.get("reference"), str)
        and approval.get("reference").strip()
    )


def unapproved_inference(evidence) -> bool:
    return isinstance(evidence, dict) and evidence.get("status") == "inference" and not approval_is_explicit(evidence)


def validate_evidence(evidence, path: str, source_ids: set[str], problems: Problems,
                      exact_text: str | None = None, direct_only: bool = False) -> None:
    if not isinstance(evidence, dict):
        problems.error("E_EVIDENCE_MISSING", "Evidence object is required", path)
        return
    status = evidence.get("status")
    if direct_only and status != "direct":
        problems.error("E_DIRECT_ONLY", "This name, placement, membership, or measured value requires direct source evidence; inferred content is not accepted for this field", path)
    if status == "direct":
        source_id = evidence.get("source_id")
        if source_id not in source_ids:
            problems.error("E_SOURCE_REFERENCE", f"Unknown direct-evidence source_id {source_id!r}", path)
        for field in ("locator", "source_text"):
            if not isinstance(evidence.get(field), str) or not evidence.get(field).strip():
                problems.error("E_DIRECT_LOCATOR", f"Direct evidence requires nonempty {field}", f"{path}.{field}")
        if exact_text is not None and isinstance(evidence.get("source_text"), str):
            if normalized_text(exact_text) not in normalized_text(evidence["source_text"]):
                problems.error(
                    "E_EXACT_SOURCE_TEXT",
                    f"Displayed text {exact_text!r} is not verbatim in evidence.source_text; preserve the source name or supply the correct direct quote",
                    path,
                )
    elif status == "inference":
        if direct_only:
            return
        if not isinstance(evidence.get("rationale"), str) or not evidence.get("rationale").strip():
            problems.error("E_INFERENCE_RATIONALE", "Inference requires a rationale and must never masquerade as observation", path)
        approval = evidence.get("approval")
        if approval is not None:
            if not isinstance(approval, dict) or not isinstance(approval.get("approved"), bool):
                problems.error("E_APPROVAL", "approval must be an object with boolean approved", f"{path}.approval")
            elif approval.get("approved") and not approval_is_explicit(evidence):
                problems.error(
                    "E_APPROVAL_REFERENCE",
                    "Approved inference requires nonempty approval.approved_by and approval.reference (user/task approval); do not self-approve",
                    f"{path}.approval",
                )
    else:
        problems.error("E_EVIDENCE_STATUS", "evidence.status must be 'direct' or 'inference'", f"{path}.status")


def bounds(item):
    return float(item["x"]), float(item["y"]), float(item["width"]), float(item["height"])


def inside(inner, outer) -> bool:
    ix, iy, iw, ih = bounds(inner)
    ox, oy, ow, oh = bounds(outer)
    return ix >= ox and iy >= oy and ix + iw <= ox + ow and iy + ih <= oy + oh


def center(item):
    x, y, width, height = bounds(item)
    return x + width / 2, y + height / 2


def rectangles_overlap(first, second) -> bool:
    ax, ay, aw, ah = bounds(first)
    bx, by, bw, bh = bounds(second)
    return min(ax + aw, bx + bw) > max(ax, bx) and min(ay + ah, by + bh) > max(ay, by)


def segments_intersect(a, b, c, d) -> bool:
    """Return true for crossing or touching finite line segments."""
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    def on_segment(p, q, r):
        return min(p[0], r[0]) <= q[0] <= max(p[0], r[0]) and min(p[1], r[1]) <= q[1] <= max(p[1], r[1])
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    if (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0):
        return True
    return any((
        abs(o1) < 1e-9 and on_segment(a, c, b),
        abs(o2) < 1e-9 and on_segment(a, d, b),
        abs(o3) < 1e-9 and on_segment(c, a, d),
        abs(o4) < 1e-9 and on_segment(c, b, d),
    ))


def segment_intersects_box(a, b, item) -> bool:
    x, y, width, height = bounds(item)
    corners = [(x, y), (x + width, y), (x + width, y + height), (x, y + height)]
    if all(x < point[0] < x + width and y < point[1] < y + height for point in (a, b)):
        return True
    if any(x < point[0] < x + width and y < point[1] < y + height for point in (a, b)):
        return True
    sides = list(zip(corners, corners[1:] + corners[:1]))
    return any(segments_intersect(a, b, c, d) for c, d in sides)


def validate_model(model, model_path: Path, source_root: Path | None = None,
                   verify_quotes: bool = False):
    problems = Problems()
    if not isinstance(model, dict):
        problems.error("E_MODEL_TYPE", "Model root must be an object")
        problems.raise_if_invalid()
    if model.get("schema_version") != SCHEMA_VERSION:
        problems.error("E_SCHEMA_VERSION", f"schema_version must be {SCHEMA_VERSION!r}", "schema_version")
    if not isinstance(model.get("case_id"), str) or not model.get("case_id", "").strip():
        problems.error("E_CASE_ID", "Nonempty case_id is required", "case_id")
    if not isinstance(model.get("title"), str) or not model.get("title", "").strip():
        problems.error("E_TITLE", "Nonempty title is required", "title")
    canvas = model.get("canvas")
    if not isinstance(canvas, dict) or not all(is_number(canvas.get(k)) and canvas.get(k) > 0 for k in ("width", "height")):
        problems.error("E_CANVAS", "canvas.width and canvas.height must be positive finite numbers", "canvas")
        canvas = {"width": 1200, "height": 800}
    sources = model.get("sources")
    compartments = model.get("compartments")
    nodes = model.get("nodes")
    edges = model.get("edges")
    for field, value in (("sources", sources), ("compartments", compartments), ("nodes", nodes), ("edges", edges)):
        if not isinstance(value, list):
            problems.error("E_ARRAY", f"{field} must be an array", field)
    sources = sources if isinstance(sources, list) else []
    compartments = compartments if isinstance(compartments, list) else []
    nodes = nodes if isinstance(nodes, list) else []
    edges = edges if isinstance(edges, list) else []
    if not sources:
        problems.error("E_SOURCES_EMPTY", "At least one actual source record is required", "sources")
    source_map = {}
    for index, source in enumerate(sources):
        path = f"sources[{index}]"
        if not isinstance(source, dict):
            problems.error("E_SOURCE_TYPE", "Source must be an object", path)
            continue
        source_id = source.get("id")
        if require_id(source_id, f"{path}.id", problems):
            if source_id in source_map:
                problems.error("E_DUPLICATE_ID", f"Duplicate source ID {source_id!r}", f"{path}.id")
            source_map[source_id] = source
        if not isinstance(source.get("path"), str) or not source.get("path", "").strip():
            problems.error("E_SOURCE_PATH", "Every source requires a local path; optional uri is metadata only", f"{path}.path")
        if "sha256" in source and (not isinstance(source["sha256"], str) or not SHA256_RE.fullmatch(source["sha256"])):
            problems.error("E_SHA256", "Source sha256 must be 64 lowercase hexadecimal characters", f"{path}.sha256")
    source_ids = set(source_map)
    element_map = {}
    for collection_name, collection in (("compartments", compartments), ("nodes", nodes), ("edges", edges)):
        for index, item in enumerate(collection):
            if not isinstance(item, dict):
                problems.error("E_ELEMENT_TYPE", "Element must be an object", f"{collection_name}[{index}]")
                continue
            element_id = item.get("id")
            path = f"{collection_name}[{index}].id"
            if require_id(element_id, path, problems):
                if element_id in element_map:
                    problems.error("E_DUPLICATE_ID", f"Duplicate element ID {element_id!r}; IDs are stable SVG anchors", path)
                element_map[element_id] = item
    compartment_map = {c.get("id"): c for c in compartments if isinstance(c, dict) and isinstance(c.get("id"), str)}
    node_map = {n.get("id"): n for n in nodes if isinstance(n, dict) and isinstance(n.get("id"), str)}
    edge_map = {e.get("id"): e for e in edges if isinstance(e, dict) and isinstance(e.get("id"), str)}

    def validate_box(item, path):
        for field in ("x", "y", "width", "height"):
            if not is_number(item.get(field)):
                problems.error("E_COORDINATE", f"{field} must be a finite number", f"{path}.{field}")
        if is_number(item.get("width")) and item["width"] <= 0:
            problems.error("E_SIZE", "width must be > 0", f"{path}.width")
        if is_number(item.get("height")) and item["height"] <= 0:
            problems.error("E_SIZE", "height must be > 0", f"{path}.height")
        if all(is_number(item.get(k)) for k in ("x", "y", "width", "height")):
            x, y, width, height = bounds(item)
            if x < 0 or y < 0 or x + width > float(canvas["width"]) or y + height > float(canvas["height"]):
                problems.error("E_OUTSIDE_CANVAS", "Element extends outside the canvas", path)

    for index, compartment in enumerate(compartments):
        path = f"compartments[{index}]"
        if not isinstance(compartment, dict):
            continue
        validate_box(compartment, path)
        if compartment.get("type", "compartment") != "compartment":
            problems.error("E_COMPARTMENT_TYPE", "Compartments must have type='compartment'", f"{path}.type")
        if compartment.get("compartment_kind") not in COMPARTMENT_KINDS:
            problems.error("E_COMPARTMENT_KIND", f"Unknown compartment_kind {compartment.get('compartment_kind')!r}", path)
        validate_evidence(compartment.get("evidence"), f"{path}.evidence", source_ids, problems, compartment.get("label"))
        if compartment.get("evidence", {}).get("status") == "inference":
            validate_evidence(compartment.get("name_evidence"), f"{path}.name_evidence", source_ids, problems, compartment.get("label"), direct_only=True)
        parent = compartment.get("parent")
        if parent is not None:
            validate_evidence(compartment.get("parent_evidence"), f"{path}.parent_evidence", source_ids, problems, direct_only=True)
        if parent is not None and parent not in compartment_map:
            problems.error("E_COMPARTMENT_PARENT", f"Unknown parent compartment {parent!r}", f"{path}.parent")
        if parent in compartment_map and parent != compartment.get("id") and all(
            is_number(compartment.get(k)) for k in ("x", "y", "width", "height")
        ) and all(is_number(compartment_map[parent].get(k)) for k in ("x", "y", "width", "height")):
            if not inside(compartment, compartment_map[parent]):
                problems.error("E_COMPARTMENT_CONTAINMENT", f"Compartment must be geometrically inside parent {parent!r}", path)

    for compartment in compartments:
        if not isinstance(compartment, dict):
            continue
        seen = set()
        current = compartment
        while isinstance(current, dict) and current.get("parent") is not None:
            current_id = current.get("id")
            if current_id in seen:
                problems.error("E_COMPARTMENT_CYCLE", f"Compartment parent cycle at {current_id!r}", "compartments")
                break
            seen.add(current_id)
            current = compartment_map.get(current.get("parent"), {})

    def inherited_compartment(node):
        seen = set()
        current = node
        while isinstance(current, dict):
            if current.get("compartment") is not None:
                return current.get("compartment")
            member_of = current.get("member_of")
            if not member_of or member_of in seen:
                return None
            seen.add(member_of)
            current = node_map.get(member_of)
        return None

    for index, node in enumerate(nodes):
        path = f"nodes[{index}]"
        if not isinstance(node, dict):
            continue
        validate_box(node, path)
        node_type = node.get("type")
        if node_type not in NODE_TYPES:
            problems.error("E_NODE_TYPE", f"type must be one of {sorted(NODE_TYPES)}", f"{path}.type")
        validate_evidence(node.get("evidence"), f"{path}.evidence", source_ids, problems, node.get("label"))
        if node.get("evidence", {}).get("status") == "inference":
            validate_evidence(node.get("name_evidence"), f"{path}.name_evidence", source_ids, problems, node.get("label"), direct_only=True)
        if node.get("compartment") is not None and node_type in PHYSICAL_TYPES:
            validate_evidence(node.get("location_evidence"), f"{path}.location_evidence", source_ids, problems, direct_only=True)
        compartment_id = inherited_compartment(node)
        if compartment_id is not None and compartment_id not in compartment_map:
            problems.error("E_NODE_COMPARTMENT", f"Unknown compartment {compartment_id!r}", f"{path}.compartment")
        if node_type in PHYSICAL_TYPES and compartment_id is None:
            problems.warning(
                "W_COMPARTMENT_UNKNOWN",
                "Physical entity has no established compartment; it will be visibly marked and needs a missing_evidence issue",
                path,
            )
        member_of = node.get("member_of")
        if member_of is not None:
            validate_evidence(node.get("membership_evidence"), f"{path}.membership_evidence", source_ids, problems, direct_only=True)
            parent = node_map.get(member_of)
            if not parent or parent.get("type") != "complex":
                problems.error("E_COMPLEX_MEMBER", "member_of must reference a node of type complex", f"{path}.member_of")
            elif member_of == node.get("id"):
                problems.error("E_COMPLEX_CYCLE", "A complex cannot be its own member", f"{path}.member_of")
            else:
                if inherited_compartment(parent) != compartment_id:
                    problems.error("E_COMPLEX_COMPARTMENT", "Complex and member must have the same inherited compartment", path)
                if all(is_number(node.get(k)) for k in ("x", "y", "width", "height")) and all(
                    is_number(parent.get(k)) for k in ("x", "y", "width", "height")
                ) and not inside(node, parent):
                    problems.error("E_COMPLEX_GEOMETRY", f"Member must be geometrically contained in complex {member_of!r}", path)
        modifications = node.get("modifications", [])
        if not isinstance(modifications, list):
            problems.error("E_MODIFICATION", "modifications must be an array", f"{path}.modifications")
            modifications = []
        for modification_index, modification in enumerate(modifications):
            mpath = f"{path}.modifications[{modification_index}]"
            if not isinstance(modification, dict) or not isinstance(modification.get("text"), str) or not modification.get("text", "").strip():
                problems.error("E_MODIFICATION", "Modification requires nonempty exact source text", mpath)
                continue
            validate_evidence(modification.get("evidence"), f"{mpath}.evidence", source_ids, problems, modification["text"], direct_only=True)
        measurements = node.get("measurements", [])
        if not isinstance(measurements, list):
            problems.error("E_MEASUREMENT", "measurements must be an array", f"{path}.measurements")
            measurements = []
        for measurement_index, measurement in enumerate(measurements):
            mpath = f"{path}.measurements[{measurement_index}]"
            if not isinstance(measurement, dict):
                problems.error("E_MEASUREMENT", "Measurement must be an object", mpath)
                continue
            if measurement.get("kind") not in {"expression", "significance", "other"}:
                problems.error("E_MEASUREMENT_KIND", "Measurement kind must be expression, significance, or other", f"{mpath}.kind")
            if not isinstance(measurement.get("display"), str) or not measurement.get("display", "").strip():
                problems.error("E_MEASUREMENT_DISPLAY", "Measurement display is required", f"{mpath}.display")
            if "value" in measurement and not is_number(measurement["value"]):
                problems.error("E_MEASUREMENT_VALUE", "Measurement value must be finite numeric when present", f"{mpath}.value")
            if is_number(measurement.get("value")) and isinstance(measurement.get("display"), str) and str(measurement["value"]) not in measurement["display"]:
                problems.error("E_MEASUREMENT_VALUE", "Numeric value must agree with and appear in display; omit value when source formatting is not directly comparable", f"{mpath}.value")
            if measurement.get("unit") is not None and (not isinstance(measurement.get("unit"), str) or not measurement["unit"].strip() or measurement["unit"] not in str(measurement.get("display", ""))):
                problems.error("E_MEASUREMENT_UNIT", "Measurement unit must be nonempty and appear verbatim in display", f"{mpath}.unit")
            validate_evidence(measurement.get("evidence"), f"{mpath}.evidence", source_ids, problems, measurement.get("display"), direct_only=True)
        role = node.get("location_role", "soluble")
        if role not in LOCATION_ROLES:
            problems.error("E_LOCATION_ROLE", f"Unknown location_role {role!r}", f"{path}.location_role")
        compartment = compartment_map.get(compartment_id)
        if role in {"membrane_bound", "extracellular_surface", "intracellular_surface"}:
            if not compartment or compartment.get("compartment_kind") != "membrane":
                problems.error(
                    "E_MEMBRANE_ROLE",
                    f"location_role={role!r} requires assignment to a membrane compartment; use direct location evidence and do not substitute a soluble compartment",
                    f"{path}.location_role",
                )
        if compartment and all(is_number(node.get(k)) for k in ("x", "y", "width", "height")):
            if role == "transmembrane":
                if compartment.get("compartment_kind") != "membrane":
                    problems.error("E_MEMBRANE_ROLE", "transmembrane entities must be assigned to a membrane compartment", path)
                elif all(is_number(compartment.get(k)) for k in ("x", "y", "width", "height")):
                    nx, ny, nw, nh = bounds(node)
                    cx, cy, cw, ch = bounds(compartment)
                    center_x, center_y = center(node)
                    if not (cx <= center_x <= cx + cw and cy <= center_y <= cy + ch and ny < cy and ny + nh > cy + ch):
                        problems.error("E_TRANSMEMBRANE_SPAN", "Transmembrane node must be centered on and cross both boundaries of its membrane rectangle", path)
            elif compartment.get("compartment_kind") == "membrane":
                if role == "soluble":
                    problems.error("E_MEMBRANE_SOLUBLE", "A soluble entity cannot be placed inside a membrane; use membrane_bound or a neighboring compartment", path)
                elif all(is_number(compartment.get(k)) for k in ("x", "y", "width", "height")):
                    x, y = center(node)
                    cx, cy, cw, ch = bounds(compartment)
                    if not (cx <= x <= cx + cw and cy <= y <= cy + ch):
                        problems.error("E_MEMBRANE_CENTER", "Membrane-associated node center must lie in its membrane", path)
            elif all(is_number(compartment.get(k)) for k in ("x", "y", "width", "height")):
                if node_type in PHYSICAL_TYPES and not inside(node, compartment):
                    problems.error("E_COMPARTMENT_PLACEMENT", f"Node must be fully inside compartment {compartment_id!r}", path)

    for node in nodes:
        if not isinstance(node, dict):
            continue
        seen = set()
        current = node
        while isinstance(current, dict) and current.get("member_of") is not None:
            current_id = current.get("id")
            if current_id in seen:
                problems.error("E_COMPLEX_CYCLE", f"Complex membership cycle at {current_id!r}", "nodes")
                break
            seen.add(current_id)
            current = node_map.get(current.get("member_of"), {})

    for index, edge in enumerate(edges):
        path = f"edges[{index}]"
        if not isinstance(edge, dict):
            continue
        source, target = edge.get("source"), edge.get("target")
        if source not in node_map or target not in node_map:
            problems.error("E_EDGE_ENDPOINT", "Edge source and target must reference existing nodes", path)
        if source == target and source is not None:
            problems.error("E_SELF_EDGE", "Self-edges are not auto-routed; represent distinct source-supported states instead", path)
        relation = edge.get("relation")
        direction = edge.get("direction")
        certainty = edge.get("certainty", "certain")
        if relation not in RELATIONS:
            problems.error("E_RELATION", f"relation must be one of {sorted(RELATIONS)}", f"{path}.relation")
        if direction not in DIRECTIONS:
            problems.error("E_DIRECTION", f"direction must be one of {sorted(DIRECTIONS)}; source is upstream and target downstream for source_to_target", f"{path}.direction")
        if certainty not in {"certain", "uncertain"}:
            problems.error("E_CERTAINTY", "certainty must be certain or uncertain", f"{path}.certainty")
        if relation in {"activation", "inhibition", "modification", "transport"} and direction == "undirected":
            problems.error("E_DIRECTION_REQUIRED", f"{relation} requires explicit source_to_target direction; if unknown, use direction='unknown' and certainty='uncertain'", path)
        if relation == "binding" and direction == "unknown" and certainty != "uncertain":
            problems.error("E_UNKNOWN_DIRECTION", "Unknown direction must be explicitly uncertain", path)
        if direction == "unknown" and certainty != "uncertain":
            problems.error("E_UNKNOWN_DIRECTION", "direction='unknown' requires certainty='uncertain'", path)
        if (certainty == "uncertain" or direction == "unknown" or relation == "unknown") and not str(edge.get("uncertainty", "")).strip():
            problems.error("E_UNCERTAINTY_NOTE", "Uncertain/unknown edges require an uncertainty explanation; add an ambiguous_mechanism issue when unresolved", path)
        validate_evidence(edge.get("evidence"), f"{path}.evidence", source_ids, problems, edge.get("label") if edge.get("label") else None)
        if relation == "modification":
            target_node = node_map.get(target, {})
            if not target_node.get("modifications") and not str(edge.get("label", "")).strip():
                problems.warning(
                    "W_MODIFICATION_DETAIL",
                    "Modification edge has neither target modification text nor an exact edge label; add the source-stated modified state/detail or record an ambiguity",
                    path,
                )
        label_position = edge.get("label_position")
        if label_position is not None:
            if not isinstance(label_position, dict) or not is_number(label_position.get("x")) or not is_number(label_position.get("y")):
                problems.error("E_LABEL_POSITION", "label_position requires finite x and y", f"{path}.label_position")
            elif not (0 <= label_position["x"] <= float(canvas["width"]) and 0 <= label_position["y"] <= float(canvas["height"])):
                problems.error("E_OUTSIDE_CANVAS", "label_position lies outside the canvas", f"{path}.label_position")
        points = edge.get("points", [])
        if not isinstance(points, list):
            problems.error("E_EDGE_POINTS", "points must be an array of finite {x,y} objects", f"{path}.points")
        else:
            for point_index, point in enumerate(points):
                if not isinstance(point, dict) or not is_number(point.get("x")) or not is_number(point.get("y")):
                    problems.error("E_EDGE_POINT", "Route point requires finite x and y", f"{path}.points[{point_index}]")
                elif point["x"] < 0 or point["y"] < 0 or point["x"] > float(canvas["width"]) or point["y"] > float(canvas["height"]):
                    problems.error("E_OUTSIDE_CANVAS", "Route point lies outside the canvas", f"{path}.points[{point_index}]")
        if relation == "transport":
            from_compartment, to_compartment = edge.get("from_compartment"), edge.get("to_compartment")
            if not from_compartment or not to_compartment:
                if certainty != "uncertain":
                    problems.error("E_TRANSPORT_ROUTE", "Transport needs from_compartment and to_compartment, or explicit uncertainty", path)
            else:
                if from_compartment not in compartment_map or to_compartment not in compartment_map:
                    problems.error("E_TRANSPORT_COMPARTMENT", "Transport route references an unknown compartment", path)
                if from_compartment == to_compartment:
                    problems.error("E_TRANSPORT_ROUTE", "Transport origin and destination must differ", path)
                if source in node_map and inherited_compartment(node_map[source]) != from_compartment:
                    problems.error("E_TRANSPORT_ORIGIN", "Transport source node compartment must equal from_compartment", path)
                if target in node_map and inherited_compartment(node_map[target]) != to_compartment:
                    problems.error("E_TRANSPORT_DESTINATION", "Transport target node compartment must equal to_compartment", path)

    issues = model.get("issues", [])
    if not isinstance(issues, list):
        problems.error("E_ISSUES", "issues must be an array", "issues")
        issues = []
    for index, issue in enumerate(issues):
        path = f"issues[{index}]"
        if not isinstance(issue, dict):
            problems.error("E_ISSUE", "Issue must be an object", path)
            continue
        require_id(issue.get("id"), f"{path}.id", problems)
        if issue.get("type") not in ISSUE_TYPES:
            problems.error("E_ISSUE_TYPE", f"Issue type must distinguish {sorted(ISSUE_TYPES)}", f"{path}.type")
        if issue.get("status") not in {"open", "resolved"}:
            problems.error("E_ISSUE_STATUS", "Issue status must be open or resolved", f"{path}.status")
        if not isinstance(issue.get("detail"), str) or not issue.get("detail", "").strip():
            problems.error("E_ISSUE_DETAIL", "Issue detail is required", f"{path}.detail")
        if "blocks_completion" in issue and not isinstance(issue["blocks_completion"], bool):
            problems.error("E_ISSUE_BLOCKING", "blocks_completion must be boolean when supplied", f"{path}.blocks_completion")
        issue_elements = issue.get("elements", [])
        if not isinstance(issue_elements, list):
            problems.error("E_ISSUE_REFERENCE", "issue.elements must be an array", f"{path}.elements")
            issue_elements = []
        for element_id in issue_elements:
            if element_id not in element_map:
                problems.error("E_ISSUE_REFERENCE", f"Issue references unknown element {element_id!r}", f"{path}.elements")

    known_references = set(source_ids) | set(element_map)
    open_issue_elements = {
        element_id
        for issue in issues if isinstance(issue, dict) and issue.get("status") == "open"
        for element_id in (issue.get("elements", []) if isinstance(issue.get("elements", []), list) else []) if isinstance(element_id, str)
    }
    for kind, collection in (("compartment", compartments), ("node", nodes), ("edge", edges)):
        for index, element in enumerate(collection):
            if not isinstance(element, dict):
                continue
            path = f"{kind}s[{index}]"
            evidence = element.get("evidence", {})
            if isinstance(evidence, dict) and evidence.get("status") == "inference":
                based_on = evidence.get("based_on")
                if not isinstance(based_on, list) or not based_on:
                    problems.warning("W_INFERENCE_BASIS", "Inference should list the source/element IDs in based_on", f"{path}.evidence.based_on")
                    based_on = based_on if isinstance(based_on, list) else []
                for reference in based_on:
                    if reference not in known_references:
                        problems.error("E_INFERENCE_BASIS", f"Unknown inference based_on reference {reference!r}", f"{path}.evidence.based_on")
            unresolved = unapproved_inference(evidence) or (
                kind == "edge" and (
                    element.get("certainty") == "uncertain" or element.get("direction") == "unknown" or element.get("relation") == "unknown"
                )
            )
            if unresolved and element.get("id") not in open_issue_elements:
                problems.warning("W_UNRESOLVED_ISSUE", "Unresolved inference/uncertainty should be linked to an open typed issue", path)
            if kind == "node" and element.get("type") in PHYSICAL_TYPES and inherited_compartment(element) is None and element.get("id") not in open_issue_elements:
                problems.warning("W_MISSING_ISSUE", "Unknown physical compartment should be linked to an open missing_evidence issue", path)

    if not problems.errors:
        for first_index, first in enumerate(nodes):
            for second in nodes[first_index + 1:]:
                first_ancestors = set()
                current = first
                while current.get("member_of") in node_map:
                    first_ancestors.add(current["member_of"])
                    current = node_map[current["member_of"]]
                second_ancestors = set()
                current = second
                while current.get("member_of") in node_map:
                    second_ancestors.add(current["member_of"])
                    current = node_map[current["member_of"]]
                contained_pair = first.get("id") in second_ancestors or second.get("id") in first_ancestors
                if not contained_pair and rectangles_overlap(first, second):
                    problems.warning("W_NODE_OVERLAP", f"Nodes {first['id']!r} and {second['id']!r} overlap; adjust bounds unless this is a deliberate source-faithful containment", "nodes")
        routes = {}
        for edge in edges:
            routes[edge["id"]] = edge_route(edge, node_map)
            endpoint_ancestors = {edge["source"], edge["target"]}
            for endpoint in (edge["source"], edge["target"]):
                current = node_map[endpoint]
                while current.get("member_of") in node_map:
                    endpoint_ancestors.add(current["member_of"])
                    current = node_map[current["member_of"]]
            points = routes[edge["id"]]
            for node_id, node in node_map.items():
                if node_id in endpoint_ancestors:
                    continue
                if any(segment_intersects_box(points[i], points[i + 1], node) for i in range(len(points) - 1)):
                    problems.warning("W_EDGE_NODE_OVERLAP", f"Edge {edge['id']!r} crosses non-endpoint node {node_id!r}; reroute or inspect the intended semantics", f"edges.{edge['id']}")
        edge_items = list(routes.items())
        for first_index, (first_id, first_points) in enumerate(edge_items):
            first_edge = edge_map[first_id]
            for second_id, second_points in edge_items[first_index + 1:]:
                second_edge = edge_map[second_id]
                if {first_edge["source"], first_edge["target"]} & {second_edge["source"], second_edge["target"]}:
                    continue
                crossed = any(
                    segments_intersect(first_points[i], first_points[i + 1], second_points[j], second_points[j + 1])
                    for i in range(len(first_points) - 1) for j in range(len(second_points) - 1)
                )
                if crossed:
                    problems.warning("W_EDGE_CROSSING", f"Edges {first_id!r} and {second_id!r} cross; add explicit bend points and visually inspect", "edges")

    revisions = model.get("revisions", [])
    if not isinstance(revisions, list):
        problems.error("E_REVISIONS", "revisions must be an array", "revisions")
    else:
        for index, revision in enumerate(revisions):
            if not isinstance(revision, dict) or not SHA256_RE.fullmatch(str(revision.get("previous_model_sha256", ""))):
                problems.error("E_REVISION_HASH", "Each revision requires previous_model_sha256", f"revisions[{index}]")
    legend = model.get("legend", {"x": 20, "y": float(canvas["height"]) - 160, "width": float(canvas["width"]) - 40, "height": 140})
    if not isinstance(legend, dict):
        problems.error("E_LEGEND", "legend must be a bounds object", "legend")
    else:
        validate_box(legend, "legend")

    base_root = source_root if source_root is not None else model_path.parent
    quote_cache = {}
    for source_id, source in source_map.items():
        local = Path(source.get("path", ""))
        if not local.is_absolute():
            local = base_root / local
        if local.exists() and local.is_file():
            try:
                actual_hash = sha256_file(local)
                if source.get("sha256") and source["sha256"] != actual_hash:
                    problems.error("E_SOURCE_HASH", f"Source hash mismatch for {source_id}: expected {source['sha256']}, got {actual_hash}", "sources")
            except OSError as exc:
                problems.error("E_SOURCE_READ", str(exc), str(local))
            if verify_quotes:
                if local.suffix.lower() in TEXT_SUFFIXES:
                    try:
                        quote_cache[source_id] = normalized_text(local.read_text(encoding="utf-8"))
                    except (OSError, UnicodeError) as exc:
                        problems.error("E_SOURCE_READ", f"Cannot verify UTF-8 source text: {exc}", str(local))
                else:
                    problems.warning("W_QUOTE_NOT_CHECKABLE", f"Standard-library quote check does not parse {local.suffix}; verify {local.name} with actual PDF/data tools and retain page/row locators", "sources")
        elif verify_quotes or source.get("sha256"):
            problems.error("E_SOURCE_NOT_FOUND", f"Local source not found: {local}", "sources")
    if verify_quotes:
        def check_quotes(value, path="model"):
            if isinstance(value, dict):
                if value.get("status") == "direct" and isinstance(value.get("source_text"), str):
                    source_text = quote_cache.get(value.get("source_id"))
                    if source_text is not None and normalized_text(value["source_text"]) not in source_text:
                        problems.error("E_QUOTE_MISMATCH", "Direct source_text is not present in the referenced UTF-8 source (whitespace-normalized)", path)
                for key, child in value.items():
                    check_quotes(child, f"{path}.{key}")
            elif isinstance(value, list):
                for index, child in enumerate(value):
                    check_quotes(child, f"{path}[{index}]")
        check_quotes(model)
    return problems, {
        "sources": source_map, "compartments": compartment_map, "nodes": node_map,
        "edges": edge_map, "elements": element_map, "issues": issues,
        "inherited_compartment": inherited_compartment, "legend": legend,
        "source_root": base_root,
        "quote_verification_requested": verify_quotes,
        "quote_checked_sources": sorted(quote_cache),
    }


def evidence_class(element) -> str:
    evidence = element.get("evidence", {})
    if evidence.get("status") == "inference":
        return "inferred" if approval_is_explicit(evidence) else "unapproved"
    return "direct"


def edge_style(edge):
    relation = edge.get("relation", "unknown")
    eclass = evidence_class(edge)
    color = EVIDENCE_COLORS[eclass] or RELATION_STYLES[relation]["color"]
    dash = None
    if edge.get("certainty", "certain") == "uncertain" or edge.get("direction") == "unknown":
        dash = "8 4"
    if eclass == "inferred":
        dash = "6 3" if dash is None else "8 3 2 3"
    elif eclass == "unapproved":
        dash = "3 2 1 2"
    return {"color": color, "dash": dash, "marker": RELATION_STYLES[relation]["marker"], "evidence_class": eclass}


def add_text(parent, element_id, x, y, value, size=14, fill="#0f172a", weight="normal",
             anchor="middle", family=FONT_STACK, extra=None):
    attrs = {
        "id": element_id, "x": round(x, 3), "y": round(y, 3), "fill": fill,
        "font-size": size, "font-family": family, "font-weight": weight,
        "text-anchor": anchor, "dominant-baseline": "middle",
    }
    if extra:
        attrs.update(extra)
    element = sub(parent, "text", **attrs)
    element.text = str(value)
    return element


def wrapped_lines(value, width, size):
    max_chars = max(4, int(max(10, width - 12) / (size * 0.56)))
    return textwrap.wrap(str(value), width=max_chars, break_long_words=True, break_on_hyphens=False) or [""]


def draw_node(parent, node, model, context, show_unapproved):
    node_id = node["id"]
    eclass = evidence_class(node)
    compartment_id = context["inherited_compartment"](node)
    style = NODE_STYLES[node["type"]]
    stroke = style["stroke"]
    dash = None
    if eclass == "inferred":
        stroke, dash = EVIDENCE_COLORS["inferred"], "6 3"
    elif eclass == "unapproved":
        stroke, dash = EVIDENCE_COLORS["unapproved"], "3 2 1 2"
    if compartment_id is None and node["type"] in PHYSICAL_TYPES:
        stroke, dash = "#78716c", "1 3"
    group = sub(
        parent, "g", id=f"node-{node_id}", data_element_id=node_id, data_entity_type=node["type"],
        data_compartment=compartment_id or "unknown", data_member_of=node.get("member_of"),
        data_evidence_status=node.get("evidence", {}).get("status"), data_label=node["label"],
    )
    title = sub(group, "title")
    title.text = node["label"]
    x, y, width, height = bounds(node)
    shape_attrs = {"fill": style["fill"], "stroke": stroke, "stroke-width": 2.2, "stroke-dasharray": dash}
    if style["shape"] == "ellipse":
        sub(group, "ellipse", id=f"node-{node_id}-shape", cx=x + width / 2, cy=y + height / 2, rx=width / 2, ry=height / 2, **shape_attrs)
    elif style["shape"] == "diamond":
        points = f"{x + width / 2},{y} {x + width},{y + height / 2} {x + width / 2},{y + height} {x},{y + height / 2}"
        sub(group, "polygon", id=f"node-{node_id}-shape", points=points, **shape_attrs)
    else:
        radius = 14 if style["shape"] in {"roundrect", "complex"} else 3
        sub(group, "rect", id=f"node-{node_id}-shape", x=x, y=y, width=width, height=height, rx=radius, **shape_attrs)
    family = model.get("font_family", FONT_STACK)
    entries = [(node["label"], 14 if node["type"] == "complex" else 15, "bold", "label")]
    for modification in node.get("modifications", []):
        entries.append((modification["text"], 10, "normal", "modification"))
    for measurement in node.get("measurements", []):
        entries.append((measurement["display"], 9, "normal", "measurement"))
    if compartment_id is None and node["type"] in PHYSICAL_TYPES:
        entries.append(("[compartment unknown]", 9, "normal", "placement-warning"))
    if eclass == "inferred":
        entries.append(("[INFERRED — APPROVED]", 9, "bold", "evidence-warning"))
    elif eclass == "unapproved" and show_unapproved:
        entries.append(("[UNAPPROVED INFERENCE]", 9, "bold", "evidence-warning"))
    lines = []
    for value, size, weight, kind in entries:
        for line in wrapped_lines(value, width, size):
            lines.append((line, size, weight, kind))
    total_height = sum(size * 1.18 for _, size, _, _ in lines)
    available = height - (24 if node["type"] == "complex" else 12)
    if total_height > available:
        raise ToolError(
            "E_LABEL_OVERFLOW",
            f"Node {node_id!r} needs {total_height:.1f}px text height but has {available:.1f}px. Enlarge the node, reduce source-faithful annotations, or increase canvas; labels are never silently truncated.",
        )
    cursor = y + (20 if node["type"] == "complex" else (height - total_height) / 2 + lines[0][1] * 0.59)
    for index, (value, size, weight, kind) in enumerate(lines):
        color = "#b91c1c" if kind in {"placement-warning", "evidence-warning"} else "#0f172a"
        add_text(group, f"{kind}-{node_id}-{index}", x + width / 2, cursor, value, size=size, fill=color, weight=weight, family=family)
        cursor += size * 1.18


def boundary_point(item, toward):
    cx, cy = center(item)
    tx, ty = toward
    dx, dy = tx - cx, ty - cy
    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        return cx, cy
    _, _, width, height = bounds(item)
    candidates = []
    if abs(dx) > 1e-9:
        candidates.append((width / 2) / abs(dx))
    if abs(dy) > 1e-9:
        candidates.append((height / 2) / abs(dy))
    scale = min(candidates)
    return cx + dx * scale, cy + dy * scale


def edge_route(edge, nodes):
    source, target = nodes[edge["source"]], nodes[edge["target"]]
    source_center, target_center = center(source), center(target)
    bends = [(float(p["x"]), float(p["y"])) for p in edge.get("points", [])]
    first = bends[0] if bends else target_center
    last = bends[-1] if bends else source_center
    start = boundary_point(source, first)
    end = boundary_point(target, last)
    return [start] + bends + [end]


def polyline_midpoint(points):
    lengths = [math.dist(points[i], points[i + 1]) for i in range(len(points) - 1)]
    total = sum(lengths)
    if total == 0:
        return points[0]
    halfway = total / 2
    traversed = 0
    for index, length in enumerate(lengths):
        if traversed + length >= halfway:
            ratio = (halfway - traversed) / length if length else 0
            x = points[index][0] + ratio * (points[index + 1][0] - points[index][0])
            y = points[index][1] + ratio * (points[index + 1][1] - points[index][1])
            return x, y
        traversed += length
    return points[-1]


def draw_endpoint_glyph(parent, element_id, point, previous_point, marker_kind, color):
    """Draw portable marker geometry; some SVG/PDF engines ignore <marker>."""
    dx, dy = point[0] - previous_point[0], point[1] - previous_point[1]
    angle = math.degrees(math.atan2(dy, dx)) if abs(dx) + abs(dy) > 1e-9 else 0
    group = sub(
        parent, "g", id=element_id, data_relation_marker=marker_kind,
        transform=f"translate({point[0]:.3f} {point[1]:.3f}) rotate({angle:.4f})",
    )
    common = {"fill": "none", "stroke": color, "stroke-width": 2.1, "stroke-linecap": "round", "stroke-linejoin": "round"}
    if marker_kind == "activation":
        sub(group, "path", d="M -11 -5 L 0 0 L -11 5 Z", fill=color, stroke=color)
    elif marker_kind == "inhibition":
        sub(group, "path", d="M 0 -7 L 0 7", **common)
    elif marker_kind == "binding":
        sub(group, "circle", cx=-5, cy=0, r=4, fill="#ffffff", stroke=color, **{"stroke-width": 2})
    elif marker_kind == "modification":
        sub(group, "path", d="M -12 0 L -6 -5 L 0 0 L -6 5 Z", fill=color, stroke=color)
    elif marker_kind == "transport":
        sub(group, "path", d="M -12 -5 L -6 0 L -12 5 M -6 -5 L 0 0 L -6 5", **common)
    else:
        sub(group, "path", d="M -11 -5 L 0 0 L -11 5", **common)


def draw_edge(parent, edge, nodes, model, show_unapproved):
    edge_id = edge["id"]
    style = edge_style(edge)
    points = edge_route(edge, nodes)
    group = sub(
        parent, "g", id=f"edge-{edge_id}", data_element_id=edge_id,
        data_source=edge["source"], data_target=edge["target"], data_relation=edge["relation"],
        data_direction=edge["direction"], data_certainty=edge.get("certainty", "certain"),
        data_evidence_status=edge.get("evidence", {}).get("status"),
    )
    path_data = "M " + " L ".join(f"{x:.3f} {y:.3f}" for x, y in points)
    attrs = {
        "id": f"edge-{edge_id}-path", "d": path_data, "fill": "none",
        "stroke": style["color"], "stroke-width": 2.4, "stroke-linejoin": "round",
        "stroke-linecap": "round", "stroke-dasharray": style["dash"],
    }
    attrs["data-relation-marker"] = style["marker"] if edge["direction"] != "unknown" else "none-direction-unknown"
    sub(group, "path", **attrs)
    if edge["direction"] == "source_to_target":
        draw_endpoint_glyph(group, f"edge-{edge_id}-marker-end", points[-1], points[-2], style["marker"], style["color"])
    elif edge["relation"] == "binding" and edge["direction"] == "undirected":
        draw_endpoint_glyph(group, f"edge-{edge_id}-marker-start", points[0], points[1], style["marker"], style["color"])
        draw_endpoint_glyph(group, f"edge-{edge_id}-marker-end", points[-1], points[-2], style["marker"], style["color"])
    tags = []
    if edge.get("label"):
        tags.append(edge["label"])
    if edge.get("certainty", "certain") == "uncertain":
        tags.append("[uncertain]")
    if edge["direction"] == "unknown":
        tags.append("[direction unknown]")
    if style["evidence_class"] == "inferred":
        tags.append("[INFERRED — APPROVED]")
    elif style["evidence_class"] == "unapproved" and show_unapproved:
        tags.append("[UNAPPROVED INFERENCE]")
    if tags:
        x, y = polyline_midpoint(points)
        if is_number(edge.get("label_position", {}).get("x")) and is_number(edge.get("label_position", {}).get("y")):
            x, y = edge["label_position"]["x"], edge["label_position"]["y"]
        value = " ".join(tags)
        label_lines = textwrap.wrap(value, width=68, break_long_words=True, break_on_hyphens=False) or [""]
        if len(label_lines) > 3:
            raise ToolError("E_LABEL_OVERFLOW", f"Edge {edge_id!r} label needs more than three lines; set a clear label_position and reduce nonessential text while preserving inference/uncertainty marks")
        width = min(430, max(70, max(len(line) for line in label_lines) * 6.3 + 10))
        label_height = len(label_lines) * 14 + 6
        sub(group, "rect", id=f"edge-{edge_id}-label-bg", x=x - width / 2, y=y - label_height / 2, width=width, height=label_height, rx=3, fill="#ffffff", opacity=0.9)
        for line_index, line in enumerate(label_lines):
            line_id = f"edge-{edge_id}-label" if line_index == 0 else f"edge-{edge_id}-label-{line_index}"
            add_text(group, line_id, x, y + (line_index - (len(label_lines) - 1) / 2) * 14, line, size=11, fill=style["color"], weight="bold" if len(tags) > 1 else "normal", family=model.get("font_family", FONT_STACK))


def draw_marker(defs, marker_kind, eclass):
    relation = next(key for key, value in RELATION_STYLES.items() if value["marker"] == marker_kind)
    color = EVIDENCE_COLORS[eclass] or RELATION_STYLES[relation]["color"]
    marker = sub(
        defs, "marker", id=f"marker-{marker_kind}-{eclass}", viewBox="0 -7 12 14",
        refX=10, refY=0, markerWidth=12, markerHeight=14, markerUnits="userSpaceOnUse",
        orient="auto-start-reverse",
    )
    common = {"fill": "none", "stroke": color, "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round"}
    if marker_kind == "activation":
        sub(marker, "path", d="M 0 -5 L 10 0 L 0 5 Z", fill=color, stroke=color)
    elif marker_kind == "inhibition":
        sub(marker, "path", d="M 10 -6 L 10 6", **common)
        sub(marker, "path", d="M 0 0 L 10 0", **common)
    elif marker_kind == "binding":
        sub(marker, "circle", cx=7, cy=0, r=4, fill="#ffffff", stroke=color, **{"stroke-width": 1.8})
    elif marker_kind == "modification":
        sub(marker, "path", d="M 1 0 L 6 -5 L 11 0 L 6 5 Z", fill=color, stroke=color)
    elif marker_kind == "transport":
        sub(marker, "path", d="M 0 -5 L 5 0 L 0 5 M 5 -5 L 10 0 L 5 5", **common)
    else:
        sub(marker, "path", d="M 0 -5 L 10 0 L 0 5", **common)


def legend_entries(rendered_nodes, rendered_edges, rendered_compartments):
    entries = []
    seen_nodes = set()
    for node in rendered_nodes:
        if node["type"] not in seen_nodes:
            seen_nodes.add(node["type"])
            entries.append({"kind": "node", "type": node["type"], "label": NODE_STYLES[node["type"]]["legend"]})
    seen_edges = set()
    for edge in rendered_edges:
        style = edge_style(edge)
        key = (edge["relation"], edge["direction"], edge.get("certainty", "certain"), style["evidence_class"])
        if key in seen_edges:
            continue
        seen_edges.add(key)
        direction = {"source_to_target": "directed", "undirected": "undirected", "unknown": "direction unknown"}[edge["direction"]]
        certainty = edge.get("certainty", "certain")
        evidence = {"direct": "direct", "inferred": "approved inference", "unapproved": "UNAPPROVED inference"}[style["evidence_class"]]
        entries.append({"kind": "edge", "edge": edge, "label": f"{RELATION_STYLES[edge['relation']]['legend']}; {direction}; {certainty}; {evidence}"})
    seen_compartments = set()
    for compartment in rendered_compartments:
        kind = compartment["compartment_kind"]
        if kind not in seen_compartments:
            seen_compartments.add(kind)
            entries.append({"kind": "compartment", "compartment_kind": kind, "label": COMPARTMENT_STYLES[kind]["legend"]})
    if any(evidence_class(n) == "inferred" for n in rendered_nodes) or any(evidence_class(c) == "inferred" for c in rendered_compartments):
        entries.append({"kind": "note", "label": "Purple dashed border + INFERRED label: approved agent inference", "dash": "6 3", "color": EVIDENCE_COLORS["inferred"]})
    if any(evidence_class(n) == "unapproved" for n in rendered_nodes) or any(evidence_class(c) == "unapproved" for c in rendered_compartments):
        entries.append({"kind": "note", "label": "Gray dash-dot border + UNAPPROVED label: unobserved review draft", "dash": "3 2 1 2", "color": EVIDENCE_COLORS["unapproved"]})
    if any(n["type"] in PHYSICAL_TYPES and not n.get("compartment") and not n.get("member_of") for n in rendered_nodes):
        entries.append({"kind": "note", "label": "Dotted gray node border: compartment not established", "dash": "1 3", "color": "#78716c"})
    if any(n.get("measurements") for n in rendered_nodes):
        entries.append({"kind": "note", "label": "Value text: direct data only; not color-encoded (see ledger locators)", "dash": "0", "color": "#475569"})
    return entries


def draw_legend(parent, model, entries):
    box = model.get("legend")
    x, y, width, height = bounds(box)
    group = add_layer(parent, "layer-legend", "Legend", "legend")
    sub(group, "rect", id="legend-background", x=x, y=y, width=width, height=height, rx=5, fill="#ffffff", stroke="#334155", **{"stroke-width": 1.2})
    add_text(group, "legend-title", x + 12, y + 18, "LEGEND (generated from the same visual mappings)", size=13, weight="bold", anchor="start", family=model.get("font_family", FONT_STACK))
    columns = 3
    rows = math.ceil(len(entries) / columns) if entries else 1
    column_width = width / columns
    wrap_characters = max(12, int((column_width - 62) / 5.5))
    wrapped = [textwrap.wrap(entry["label"], width=wrap_characters, break_long_words=True, break_on_hyphens=False) or [""] for entry in entries]
    row_heights = [29] * rows
    for index, lines in enumerate(wrapped):
        row = index % rows
        row_heights[row] = max(row_heights[row], 8 + len(lines) * 12)
    required = 38 + sum(row_heights)
    if required > height:
        raise ToolError("E_LEGEND_OVERFLOW", f"Legend needs {required}px height but only {height}px is allocated; increase legend.height/canvas/width or reduce distinct encodings")
    row_tops = [y + 38]
    for row_height in row_heights[:-1]:
        row_tops.append(row_tops[-1] + row_height)
    for index, entry in enumerate(entries):
        column = index // rows
        row = index % rows
        ex = x + column * column_width + 12
        ey = row_tops[row] + row_heights[row] / 2
        item = sub(group, "g", id=f"legend-item-{index:02d}", data_encoding=entry["kind"])
        if entry["kind"] == "node":
            style = NODE_STYLES[entry["type"]]
            sub(item, "rect", x=ex, y=ey - 8, width=30, height=16, rx=5 if style["shape"] in {"roundrect", "complex"} else 1, fill=style["fill"], stroke=style["stroke"], **{"stroke-width": 2})
        elif entry["kind"] == "compartment":
            style = COMPARTMENT_STYLES[entry["compartment_kind"]]
            sub(item, "rect", x=ex, y=ey - 8, width=30, height=16, fill=style["fill"], stroke=style["stroke"], **{"stroke-width": 1.5})
            if entry["compartment_kind"] == "membrane":
                sub(item, "path", d=f"M {ex} {ey-4} L {ex+30} {ey-4} M {ex} {ey+4} L {ex+30} {ey+4}", stroke=style["stroke"], **{"stroke-width": 1})
        elif entry["kind"] == "edge":
            edge = entry["edge"]
            style = edge_style(edge)
            attrs = {"id": f"legend-item-{index:02d}-line", "x1": ex, "x2": ex + 42, "y1": ey, "y2": ey, "stroke": style["color"], "stroke-width": 2.4, "stroke-dasharray": style["dash"]}
            sub(item, "line", **attrs)
            if edge["direction"] == "source_to_target":
                draw_endpoint_glyph(item, f"legend-item-{index:02d}-marker-end", (ex + 42, ey), (ex, ey), style["marker"], style["color"])
            elif edge["relation"] == "binding" and edge["direction"] == "undirected":
                draw_endpoint_glyph(item, f"legend-item-{index:02d}-marker-start", (ex, ey), (ex + 42, ey), style["marker"], style["color"])
                draw_endpoint_glyph(item, f"legend-item-{index:02d}-marker-end", (ex + 42, ey), (ex, ey), style["marker"], style["color"])
        else:
            sub(item, "rect", x=ex, y=ey - 8, width=30, height=16, fill="#ffffff", stroke=entry["color"], **{"stroke-width": 2, "stroke-dasharray": entry["dash"]})
        lines = wrapped[index]
        for line_index, line in enumerate(lines):
            text_id = f"legend-item-{index:02d}-text" if line_index == 0 else f"legend-item-{index:02d}-text-{line_index}"
            add_text(item, text_id, ex + 50, ey + (line_index - (len(lines) - 1) / 2) * 11, line, size=10, anchor="start", family=model.get("font_family", FONT_STACK))


def render_model(model, model_path: Path, svg_path: Path, ledger_path: Path | None,
                 source_root: Path | None, show_unapproved: bool = False,
                 strict: bool = False, verify_quotes: bool = False):
    problems, context = validate_model(model, model_path, source_root, verify_quotes)
    problems.raise_if_invalid(strict)
    compartments = list(context["compartments"].values())
    nodes = list(context["nodes"].values())
    edges = list(context["edges"].values())
    exclusions = []

    def excluded(element, kind):
        if unapproved_inference(element.get("evidence")) and not show_unapproved:
            exclusions.append({"kind": kind, "id": element.get("id"), "reason": "unapproved inference excluded; use --show-unapproved-inference only for an explicitly marked review draft"})
            return True
        return False

    rendered_compartments = [c for c in compartments if not excluded(c, "compartment")]
    compartment_ids = {c["id"] for c in rendered_compartments}
    rendered_nodes = []
    for node in nodes:
        if excluded(node, "nodes"):
            continue
        compartment_id = context["inherited_compartment"](node)
        if compartment_id and compartment_id not in compartment_ids:
            exclusions.append({"kind": "nodes", "id": node["id"], "reason": f"compartment {compartment_id} was excluded"})
            continue
        rendered_nodes.append(node)
    rendered_node_map = {n["id"]: n for n in rendered_nodes}
    rendered_edges = []
    for edge in edges:
        if excluded(edge, "edges"):
            continue
        if edge["source"] not in rendered_node_map or edge["target"] not in rendered_node_map:
            exclusions.append({"kind": "edges", "id": edge["id"], "reason": "one or both endpoints were excluded"})
            continue
        rendered_edges.append(edge)
    canvas = model["canvas"]
    root = ET.Element(qname("svg"), {
        "id": "pathway-root", "width": str(canvas["width"]), "height": str(canvas["height"]),
        "viewBox": f"0 0 {canvas['width']} {canvas['height']}", "version": "1.1",
        "role": "img", "aria-labelledby": "figure-title figure-description",
        "data-generator": f"pathway_tool/{TOOL_VERSION}", "data-schema-version": SCHEMA_VERSION,
        "data-model-sha256": model_hash(model), "data-case-id": model["case_id"],
    })
    title = sub(root, "title", id="figure-title")
    title.text = model["title"]
    description = sub(root, "desc", id="figure-description")
    description.text = "Layered biological mechanism diagram. Scientific claims require source review; structural/export checks do not certify biological correctness."
    defs = sub(root, "defs", id="pathway-definitions")
    for marker_kind in sorted({v["marker"] for v in RELATION_STYLES.values()}):
        for eclass in ("direct", "inferred", "unapproved"):
            draw_marker(defs, marker_kind, eclass)
    sub(root, "rect", id="canvas-background", x=0, y=0, width=canvas["width"], height=canvas["height"], fill=model.get("background", "#ffffff"))
    add_text(root, "figure-heading", 28, 30, model["title"], size=22, weight="bold", anchor="start", family=model.get("font_family", FONT_STACK))
    add_text(root, "figure-subtitle", 28, 55, f"case_id: {model['case_id']} · source-bound; see provenance ledger", size=11, fill="#475569", anchor="start", family=model.get("font_family", FONT_STACK))
    if model.get("synthetic") is True:
        add_text(root, "synthetic-watermark", float(canvas["width"]) - 28, 32, "SYNTHETIC EXAMPLE — NOT SCIENTIFIC EVIDENCE", size=14, fill="#b91c1c", weight="bold", anchor="end", family=model.get("font_family", FONT_STACK))
    compartment_layer = add_layer(root, "layer-compartments", "Compartments", "compartments")
    for compartment in rendered_compartments:
        cid = compartment["id"]
        style = COMPARTMENT_STYLES[compartment["compartment_kind"]]
        eclass = evidence_class(compartment)
        stroke = EVIDENCE_COLORS[eclass] or style["stroke"]
        dash = "6 3" if eclass == "inferred" else ("3 2 1 2" if eclass == "unapproved" else None)
        group = sub(compartment_layer, "g", id=f"compartment-{cid}", data_element_id=cid, data_compartment_kind=compartment["compartment_kind"], data_parent=compartment.get("parent"), data_evidence_status=compartment.get("evidence", {}).get("status"))
        x, y, width, height = bounds(compartment)
        sub(group, "rect", id=f"compartment-{cid}-shape", x=x, y=y, width=width, height=height, rx=8, fill=style["fill"], stroke=stroke, **{"stroke-width": 1.5, "stroke-dasharray": dash})
        if compartment["compartment_kind"] == "membrane":
            sub(group, "path", id=f"compartment-{cid}-bilayer", d=f"M {x} {y + height * 0.35} L {x + width} {y + height * 0.35} M {x} {y + height * 0.65} L {x + width} {y + height * 0.65}", fill="none", stroke=style["stroke"], **{"stroke-width": 3})
    compartment_label_layer = add_layer(root, "layer-compartment-labels", "Compartment labels", "compartment-labels")
    for compartment in rendered_compartments:
        cid = compartment["id"]
        style = COMPARTMENT_STYLES[compartment["compartment_kind"]]
        eclass = evidence_class(compartment)
        label_color = EVIDENCE_COLORS[eclass] or style["stroke"]
        label_value = compartment["label"]
        if eclass == "inferred":
            label_value += " [INFERRED — APPROVED]"
        elif eclass == "unapproved":
            label_value += " [UNAPPROVED INFERENCE]"
        x, y, width, height = bounds(compartment)
        if len(label_value) * 7.2 > width - 20:
            raise ToolError("E_LABEL_OVERFLOW", f"Compartment {cid!r} label is too wide for its bounds; enlarge the compartment or wrap/reposition it in a source-faithful native edit")
        label_y = y + height - 16 if compartment["compartment_kind"] == "cell" else y + 16
        if compartment["compartment_kind"] == "membrane":
            sub(
                compartment_label_layer, "rect", id=f"compartment-{cid}-label-bg",
                x=x + 5, y=label_y - 10, width=min(width - 10, len(label_value) * 7.2 + 14), height=20,
                rx=2, fill=style["fill"], stroke="none",
            )
        add_text(compartment_label_layer, f"compartment-{cid}-label", x + 10, label_y, label_value, size=13, fill=label_color, weight="bold", anchor="start", family=model.get("font_family", FONT_STACK))
    complex_layer = add_layer(root, "layer-complexes", "Complex containers", "complexes")
    ordinary_layer = add_layer(root, "layer-nodes", "Entities", "nodes")
    for node in rendered_nodes:
        draw_node(complex_layer if node["type"] == "complex" else ordinary_layer, node, model, context, show_unapproved)
    # Endpoints terminate at node boundaries. Paint portable endpoint glyphs last
    # so engines that ignore SVG <marker> still show arrowheads/T-bars clearly.
    edge_layer = add_layer(root, "layer-edges", "Relations", "directed-relations")
    for edge in rendered_edges:
        draw_edge(edge_layer, edge, rendered_node_map, model, show_unapproved)
    entries = legend_entries(rendered_nodes, rendered_edges, rendered_compartments)
    # Legend geometry is required and validated, including its default.
    legend_model = dict(model)
    legend_model["legend"] = context["legend"]
    draw_legend(root, legend_model, entries)
    metadata = sub(root, "metadata", id="pathway-provenance")
    metadata.text = json.dumps({"model_sha256": model_hash(model), "schema_version": SCHEMA_VERSION, "unapproved_inference": "marked" if show_unapproved else "excluded"}, sort_keys=True)
    ET.indent(root, space="  ")
    payload = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    atomic_write_bytes(svg_path, payload)
    source_records = []
    for source_id, source in context["sources"].items():
        local = Path(source["path"])
        if not local.is_absolute():
            local = context["source_root"] / local
        record = dict(source)
        record["resolved_path"] = str(local)
        record["actual_sha256"] = sha256_file(local) if local.exists() and local.is_file() else None
        source_records.append(record)
    records = []
    for kind, collection in (("compartment", compartments), ("node", nodes), ("edge", edges)):
        rendered_ids = {item["id"] for item in {"compartment": rendered_compartments, "node": rendered_nodes, "edge": rendered_edges}[kind]}
        for element in collection:
            record = {
                "kind": kind, "id": element["id"], "rendered": element["id"] in rendered_ids,
                "evidence": copy.deepcopy(element.get("evidence")),
                "semantic_snapshot": copy.deepcopy(element),
            }
            for evidence_field in ("name_evidence", "location_evidence", "membership_evidence", "parent_evidence"):
                if evidence_field in element:
                    record[evidence_field] = copy.deepcopy(element[evidence_field])
            records.append(record)
            for modification in element.get("modifications", []):
                records.append({"kind": "modification", "id": f"{element['id']}:{modification['text']}", "rendered": element["id"] in rendered_ids, "evidence": copy.deepcopy(modification.get("evidence"))})
            for measurement in element.get("measurements", []):
                records.append({"kind": "measurement", "id": f"{element['id']}:{measurement['display']}", "rendered": element["id"] in rendered_ids, "measurement": copy.deepcopy(measurement), "evidence": copy.deepcopy(measurement.get("evidence"))})
    ledger = {
        "schema_version": SCHEMA_VERSION, "tool_version": TOOL_VERSION, "case_id": model["case_id"],
        "model_sha256": model_hash(model), "svg_sha256": sha256_bytes(payload),
        "source_model_path": str(model_path),
        "source_model_file_sha256": sha256_file(model_path) if model_path.exists() and model_path.is_file() else None,
        "quote_verification": {
            "requested": context["quote_verification_requested"],
            "utf8_text_sources_checked": context["quote_checked_sources"],
            "external_pdf_or_binary_review_still_required": context["quote_verification_requested"] and any(source_id not in context["quote_checked_sources"] for source_id in context["sources"]),
        },
        "synthetic_example": model.get("synthetic") is True, "sources": source_records,
        "records": records, "exclusions": exclusions, "issues": copy.deepcopy(model.get("issues", [])),
        "revisions": copy.deepcopy(model.get("revisions", [])),
        "validation_warnings": problems.warnings,
        "legend_entries": [{k: (v if k != "edge" else v["id"]) for k, v in entry.items()} for entry in entries],
        "scientific_correctness_certified": False,
        "review_required": ["source names/modifications", "edge semantics and direction", "membrane/compartment placement", "complex membership", "crossings and label overflow", "legend agreement", "PNG/PDF rendering"],
    }
    if ledger_path:
        write_json(ledger_path, ledger)
    return {"svg": str(svg_path), "ledger": str(ledger_path) if ledger_path else None, "nodes": len(rendered_nodes), "edges": len(rendered_edges), "exclusions": len(exclusions), "warnings": problems.warnings}


def command_render(args):
    model_path = Path(args.model).resolve()
    model = load_json(model_path)
    summary = render_model(model, model_path, Path(args.svg).resolve(), Path(args.ledger).resolve() if args.ledger else None, Path(args.source_root).resolve() if args.source_root else None, args.show_unapproved_inference, args.strict, args.verify_quotes)
    return summary


def command_validate(args):
    model_path = Path(args.model).resolve()
    model = load_json(model_path)
    problems, _ = validate_model(model, model_path, Path(args.source_root).resolve() if args.source_root else None, args.verify_quotes)
    problems.raise_if_invalid(args.strict)
    return {"valid": True, "errors": len(problems.errors), "warnings": problems.warnings, "biological_correctness_certified": False}


def apply_model_operations(model, operations_document, default_reason):
    operations = operations_document.get("operations") if isinstance(operations_document, dict) else operations_document
    if not isinstance(operations, list) or not operations:
        raise ToolError("E_OPERATIONS", "Operations must be a nonempty array or an object containing operations")
    updated = copy.deepcopy(model)
    nodes = {n.get("id"): n for n in updated.get("nodes", [])}
    edges = {e.get("id"): e for e in updated.get("edges", [])}
    compartments = {c.get("id"): c for c in updated.get("compartments", [])}
    issues = {i.get("id"): i for i in updated.get("issues", [])}
    change_records = []
    for index, operation in enumerate(operations):
        path = f"operations[{index}]"
        if not isinstance(operation, dict) or not isinstance(operation.get("op"), str):
            raise ToolError("E_OPERATION", f"{path}: operation object with op is required")
        op = operation["op"]
        target_id = operation.get("id")
        before = copy.deepcopy(nodes.get(target_id) or edges.get(target_id) or compartments.get(target_id) or issues.get(target_id))
        if op == "set_node_label":
            if target_id not in nodes or "label" not in operation or "evidence" not in operation:
                raise ToolError("E_OPERATION", f"{path}: set_node_label needs existing id, label, and replacement direct evidence")
            if not isinstance(operation["evidence"], dict) or operation["evidence"].get("status") != "direct":
                raise ToolError("E_DIRECT_ONLY", f"{path}: set_node_label requires replacement direct evidence containing the exact new label")
            nodes[target_id]["label"] = operation["label"]
            nodes[target_id]["evidence"] = operation["evidence"]
        elif op in {"move_node", "resize_node"}:
            if target_id not in nodes:
                raise ToolError("E_OPERATION", f"{path}: unknown node {target_id!r}")
            fields = ("x", "y") if op == "move_node" else ("width", "height")
            for field in fields:
                if not is_number(operation.get(field)):
                    raise ToolError("E_OPERATION", f"{path}: finite {field} is required")
                nodes[target_id][field] = operation[field]
        elif op == "set_compartment_bounds":
            if target_id not in compartments:
                raise ToolError("E_OPERATION", f"{path}: unknown compartment {target_id!r}")
            for field in ("x", "y", "width", "height"):
                if not is_number(operation.get(field)):
                    raise ToolError("E_OPERATION", f"{path}: finite {field} is required")
                compartments[target_id][field] = operation[field]
        elif op == "set_edge_points":
            if target_id not in edges or not isinstance(operation.get("points"), list):
                raise ToolError("E_OPERATION", f"{path}: set_edge_points needs existing id and points array")
            edges[target_id]["points"] = operation["points"]
        elif op == "set_edge_relation":
            if target_id not in edges:
                raise ToolError("E_OPERATION", f"{path}: unknown edge {target_id!r}")
            for field in ("relation", "direction", "evidence"):
                if field not in operation:
                    raise ToolError("E_OPERATION", f"{path}: set_edge_relation requires relation, direction, and evidence")
            if not isinstance(operation["evidence"], dict) or operation["evidence"].get("status") != "direct":
                raise ToolError("E_DIRECT_ONLY", f"{path}: set_edge_relation requires replacement direct evidence for the stated relation")
            for field in ("relation", "direction", "evidence"):
                edges[target_id][field] = operation[field]
            for field in ("certainty", "uncertainty", "from_compartment", "to_compartment"):
                if field in operation:
                    edges[target_id][field] = operation[field]
        elif op == "approve_inference":
            target = nodes.get(target_id) or edges.get(target_id) or compartments.get(target_id)
            if not target or target.get("evidence", {}).get("status") != "inference":
                raise ToolError("E_OPERATION", f"{path}: approve_inference target must be an inferred element")
            for field in ("approved_by", "reference"):
                if not str(operation.get(field, "")).strip():
                    raise ToolError("E_APPROVAL_REFERENCE", f"{path}: explicit {field} is required; never self-approve")
            target["evidence"]["approval"] = {"approved": True, "approved_by": operation["approved_by"], "reference": operation["reference"], "note": operation.get("note", "")}
        elif op == "add_issue":
            issue = operation.get("issue")
            if not isinstance(issue, dict) or not issue.get("id") or issue["id"] in issues:
                raise ToolError("E_OPERATION", f"{path}: add_issue needs a new issue object with stable id")
            updated.setdefault("issues", []).append(issue)
            issues[issue["id"]] = issue
        elif op == "resolve_issue":
            if target_id not in issues or not str(operation.get("resolution", "")).strip():
                raise ToolError("E_OPERATION", f"{path}: resolve_issue needs existing id and resolution")
            issues[target_id]["status"] = "resolved"
            issues[target_id]["resolution"] = operation["resolution"]
        else:
            raise ToolError("E_OPERATION", f"{path}: unsupported op {op!r}")
        if op == "add_issue":
            after = copy.deepcopy(issues.get(operation["issue"]["id"]))
            change_id = operation["issue"]["id"]
        else:
            after = copy.deepcopy(nodes.get(target_id) or edges.get(target_id) or compartments.get(target_id) or issues.get(target_id))
            change_id = target_id
        change_records.append({"op": op, "id": change_id, "before": before, "after": after})
    previous = model_hash(model)
    revision_number = len(updated.get("revisions", [])) + 1
    revision = {
        "revision": operations_document.get("revision", f"r{revision_number:04d}") if isinstance(operations_document, dict) else f"r{revision_number:04d}",
        "previous_model_sha256": previous,
        "reason": operations_document.get("reason", default_reason) if isinstance(operations_document, dict) else default_reason,
        "timestamp_utc": operations_document.get("timestamp_utc") if isinstance(operations_document, dict) else None,
        "operations": copy.deepcopy(operations),
        "changes": change_records,
    }
    updated.setdefault("revisions", []).append(revision)
    return updated


def command_edit(args):
    source, output = Path(args.model).resolve(), Path(args.output).resolve()
    if source == output:
        raise ToolError("E_SOURCE_PRESERVATION", "Refusing to overwrite the input model; choose a new --output and retain the original")
    model = load_json(source)
    operations_path = Path(args.operations).resolve()
    operations = load_json(operations_path)
    updated = apply_model_operations(model, operations, args.reason)
    problems, _ = validate_model(updated, output, Path(args.source_root).resolve() if args.source_root else source.parent, args.verify_quotes)
    problems.raise_if_invalid(args.strict)
    write_json(output, updated)
    return {"output": str(output), "original_unchanged": str(source), "previous_model_sha256": model_hash(model), "new_model_sha256": model_hash(updated), "warnings": problems.warnings}


def direct_file_copy(source: Path, destination: Path) -> None:
    if source.resolve() == destination.resolve():
        return
    atomic_write_bytes(destination, source.read_bytes())


def local_name(tag):
    return tag.rsplit("}", 1)[-1]


def command_svg_edit(args):
    source, output = Path(args.svg).resolve(), Path(args.output).resolve()
    original_copy = Path(args.original_copy).resolve()
    record_path = Path(args.record).resolve()
    if len({source, output, original_copy}) != 3 or record_path in {source, output, original_copy}:
        raise ToolError("E_SOURCE_PRESERVATION", "--svg, --output, --original-copy, and --record must be distinct paths")
    try:
        tree = ET.parse(source)
    except (ET.ParseError, OSError) as exc:
        raise ToolError("E_SVG_PARSE", f"Cannot parse input SVG {source}: {exc}")
    root = tree.getroot()
    if local_name(root.tag) != "svg":
        raise ToolError("E_SVG_ROOT", "Input root is not SVG")
    original_id_list = [element.get("id") for element in root.iter() if element.get("id")]
    if len(original_id_list) != len(set(original_id_list)):
        raise ToolError("E_STABLE_ID", "Input SVG contains duplicate IDs; repair them in a source-preserving preprocessing step before editing")
    original_ids = set(original_id_list)
    id_map = {element.get("id"): element for element in root.iter() if element.get("id")}
    operations_path = Path(args.operations).resolve()
    operations_doc = load_json(operations_path)
    operations = operations_doc.get("operations") if isinstance(operations_doc, dict) else operations_doc
    if not isinstance(operations, list) or not operations:
        raise ToolError("E_OPERATIONS", "SVG operations must be a nonempty array")
    source_records = operations_doc.get("sources", []) if isinstance(operations_doc, dict) else []
    if not isinstance(source_records, list) or (args.verify_quotes and not source_records):
        raise ToolError("E_SOURCE_REFERENCE", "svg-edit --verify-quotes requires an operations.sources array of actual source records")
    source_root = Path(args.source_root).resolve() if args.source_root else operations_path.parent
    source_map, quote_cache, resolved_sources = {}, {}, []
    for index, record in enumerate(source_records):
        path = f"sources[{index}]"
        if not isinstance(record, dict) or not isinstance(record.get("id"), str) or not ID_RE.fullmatch(record["id"]):
            raise ToolError("E_SOURCE_REFERENCE", f"{path}: every source requires a stable id and local path")
        source_id = record["id"]
        if source_id in source_map or not str(record.get("path", "")).strip():
            raise ToolError("E_SOURCE_REFERENCE", f"{path}: duplicate source id or missing path")
        local = Path(record["path"])
        if not local.is_absolute():
            local = source_root / local
        local = local.resolve()
        resolved = dict(record)
        resolved["resolved_path"] = str(local)
        if local.exists() and local.is_file():
            resolved["actual_sha256"] = sha256_file(local)
            if record.get("sha256") and record["sha256"] != resolved["actual_sha256"]:
                raise ToolError("E_SOURCE_HASH", f"{path}: source hash mismatch")
            if args.verify_quotes:
                if local.suffix.lower() not in TEXT_SUFFIXES:
                    raise ToolError("E_QUOTE_NOT_CHECKABLE", f"{path}: --verify-quotes supports UTF-8 text-like sources; verify PDF/binary quotations with native tools instead")
                try:
                    quote_cache[source_id] = normalized_text(local.read_text(encoding="utf-8"))
                except (OSError, UnicodeError) as exc:
                    raise ToolError("E_SOURCE_READ", f"{path}: cannot read UTF-8 source: {exc}")
        elif args.verify_quotes or record.get("sha256"):
            raise ToolError("E_SOURCE_NOT_FOUND", f"{path}: local source not found: {local}")
        source_map[source_id] = record
        resolved_sources.append(resolved)
    def require_direct_edit_evidence(operation, path, exact_text=None):
        evidence = operation.get("evidence")
        if not isinstance(evidence, dict) or evidence.get("status") != "direct":
            raise ToolError("E_EVIDENCE_MISSING", f"{path}: supplied-SVG scientific edits require direct evidence; inferred edits need a separately marked native review workflow")
        for field in ("source_id", "locator", "source_text"):
            if not str(evidence.get(field, "")).strip():
                raise ToolError("E_DIRECT_LOCATOR", f"{path}: direct edit evidence requires {field}")
        if source_map and evidence.get("source_id") not in source_map:
            raise ToolError("E_SOURCE_REFERENCE", f"{path}: evidence.source_id is absent from operations.sources")
        if exact_text is not None and normalized_text(exact_text) not in normalized_text(evidence["source_text"]):
            raise ToolError("E_EXACT_SOURCE_TEXT", f"{path}: replacement text is not verbatim in direct evidence.source_text")
        if args.verify_quotes:
            source_text = quote_cache.get(evidence.get("source_id"))
            if source_text is None or normalized_text(evidence["source_text"]) not in source_text:
                raise ToolError("E_QUOTE_MISMATCH", f"{path}: direct evidence.source_text is not present in the referenced UTF-8 source")
    allowed_attributes = {"transform", "fill", "stroke", "stroke-width", "stroke-dasharray", "d", "points", "x", "y", "x1", "x2", "y1", "y2", "marker-end", "marker-start", "opacity", "visibility"}
    for index, operation in enumerate(operations):
        path = f"operations[{index}]"
        if not isinstance(operation, dict) or operation.get("id") not in id_map:
            raise ToolError("E_SVG_ID", f"{path}: target stable id is missing from source SVG")
        element = id_map[operation["id"]]
        op = operation.get("op")
        if op == "set_text":
            if local_name(element.tag) not in {"text", "tspan", "title", "desc"}:
                raise ToolError("E_SVG_OPERATION", f"{path}: set_text target must be text/tspan/title/desc")
            if not isinstance(operation.get("text"), str):
                raise ToolError("E_SVG_OPERATION", f"{path}: text is required")
            require_direct_edit_evidence(operation, path, operation["text"])
            for child in list(element):
                if child.get("id"):
                    raise ToolError("E_STABLE_ID", f"{path}: cannot collapse child with stable id {child.get('id')}; edit that tspan directly")
                element.remove(child)
            element.text = operation["text"]
        elif op == "set_attribute":
            name = operation.get("name")
            if name not in allowed_attributes or not isinstance(operation.get("value"), str):
                raise ToolError("E_SVG_OPERATION", f"{path}: allowed attribute name and string value are required; id and external references are immutable")
            if name in {"marker-end", "marker-start"}:
                match = re.fullmatch(r"url\(#([A-Za-z][A-Za-z0-9_.-]*)\)", operation["value"])
                if not match or match.group(1) not in original_ids:
                    raise ToolError("E_MARKER_REFERENCE", f"{path}: marker must reference an existing local SVG marker")
            if name in {"d", "points", "fill", "stroke", "stroke-width", "marker-end", "marker-start", "stroke-dasharray", "opacity", "visibility"}:
                require_direct_edit_evidence(operation, path)
            element.set(name, operation["value"])
        elif op == "translate":
            if not is_number(operation.get("dx")) or not is_number(operation.get("dy")):
                raise ToolError("E_SVG_OPERATION", f"{path}: finite dx/dy required")
            existing = element.get("transform", "")
            element.set("transform", f"translate({operation['dx']} {operation['dy']}) {existing}".strip())
        else:
            raise ToolError("E_SVG_OPERATION", f"{path}: unsupported op {op!r}")
    for element in root.iter():
        if local_name(element.tag) in {"script", "foreignObject"}:
            raise ToolError("E_SVG_UNSAFE", "Scripts/foreignObject are not accepted by this editor")
    new_ids = {element.get("id") for element in root.iter() if element.get("id")}
    if new_ids != original_ids:
        raise ToolError("E_STABLE_ID", "SVG edit changed the stable ID set; edit rejected")
    ET.indent(root, space="  ")
    payload = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    direct_file_copy(source, original_copy)
    if sha256_file(source) != sha256_file(original_copy):
        raise ToolError("E_SOURCE_PRESERVATION", "Original copy hash mismatch; no edit accepted")
    atomic_write_bytes(output, payload)
    record = {
        "tool_version": TOOL_VERSION, "case_id": args.case_id,
        "source_svg": str(source), "source_sha256": sha256_file(source),
        "original_copy": str(original_copy), "original_copy_sha256": sha256_file(original_copy),
        "edited_svg": str(output), "edited_sha256": sha256_bytes(payload),
        "reason": operations_doc.get("reason", args.reason) if isinstance(operations_doc, dict) else args.reason,
        "timestamp_utc": operations_doc.get("timestamp_utc") if isinstance(operations_doc, dict) else None,
        "operations": copy.deepcopy(operations), "stable_ids_preserved": True,
        "sources": resolved_sources,
        "evidence_verification": {
            "utf8_quotes_checked": args.verify_quotes,
            "checked_source_ids": sorted(quote_cache),
            "external_native_review_required": not args.verify_quotes,
        },
        "biological_correctness_certified": False,
        "review_required": "Inspect the changed labels, relation markers, membrane placement, crossings, and legend agreement in rendered previews.",
    }
    write_json(record_path, record)
    return {"edited_svg": str(output), "original_copy": str(original_copy), "record": str(record_path), "stable_ids_preserved": True}


def find_exporter(preferred=None):
    candidates = [preferred] if preferred else ["inkscape", "cairosvg", "rsvg-convert", "pymupdf"]
    for name in candidates:
        if not name:
            continue
        if name == "pymupdf":
            if importlib.util.find_spec("pymupdf") or importlib.util.find_spec("fitz"):
                return name, sys.executable
            continue
        executable = shutil.which(name)
        if executable:
            return name, executable
    raise ToolError(
        "E_EXPORTER_UNAVAILABLE",
        "No local exporter found. Keep the valid SVG and status='partial'; use a preinstalled tool from environment/resources.yaml (Inkscape, CairoSVG, rsvg-convert, or PyMuPDF). Do not rename another file to PNG/PDF or use network installation.",
        3,
    )


def run_process(command, timeout=90):
    try:
        completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ToolError("E_EXPORT_PROCESS", f"Export process failed ({type(exc).__name__}): {exc}; command={command}", 3)
    if completed.returncode != 0:
        raise ToolError("E_EXPORT_PROCESS", f"Exporter exited {completed.returncode}: {completed.stderr.strip() or completed.stdout.strip()}; command={command}", 3)
    return completed


def convert_one(tool, executable, svg: Path, output: Path, fmt: str, dpi: int, timeout: int):
    if tool == "inkscape":
        command = [executable, str(svg), f"--export-type={fmt}", f"--export-filename={output}"]
        if fmt == "png":
            command.append(f"--export-dpi={dpi}")
    elif tool == "cairosvg":
        command = [executable, str(svg), "-f", fmt, "-o", str(output), "--dpi", str(dpi)]
        if fmt == "png":
            command.extend(["-s", f"{dpi / 96:.8f}"])
    elif tool == "pymupdf":
        code = """import sys
from pathlib import Path
try:
    import pymupdf as fitz
except ImportError:
    import fitz
doc = fitz.open(sys.argv[1])
if len(doc) != 1:
    raise RuntimeError('Expected one-page SVG')
if sys.argv[3] == 'png':
    scale = int(sys.argv[4]) / 96.0
    pix = doc[0].get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    pix.set_dpi(int(sys.argv[4]), int(sys.argv[4]))
    pix.save(sys.argv[2])
else:
    Path(sys.argv[2]).write_bytes(doc.convert_to_pdf())
"""
        command = [executable, "-c", code, str(svg), str(output), fmt, str(dpi)]
    else:
        command = [executable, "-f", fmt, "-o", str(output)]
        if fmt == "png":
            command.extend(["-z", f"{dpi / 96:.8f}", "--dpi-x", str(dpi), "--dpi-y", str(dpi)])
        command.append(str(svg))
    run_process(command, timeout)
    if not output.exists() or output.stat().st_size == 0:
        raise ToolError("E_EXPORT_EMPTY", f"Exporter returned success but did not create a nonempty {fmt} file: {output}", 3)
    return command


def inspect_svg(path: Path):
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        raise ToolError("E_SVG_CHECK", f"Invalid SVG {path}: {exc}", 4)
    if local_name(root.tag) != "svg" or not root.get("viewBox"):
        raise ToolError("E_SVG_CHECK", "SVG must have an svg root and viewBox", 4)
    ids = [element.get("id") for element in root.iter() if element.get("id")]
    if len(ids) != len(set(ids)):
        raise ToolError("E_SVG_CHECK", "SVG contains duplicate stable IDs", 4)
    layers = [e.get("id") for e in root.iter() if local_name(e.tag) == "g" and (e.get("id") or "").startswith("layer-")]
    inkscape_layers = [e.get("id") for e in root.iter() if local_name(e.tag) == "g" and e.get(f"{{{INKSCAPE_NS}}}groupmode") == "layer"]
    return {"bytes": path.stat().st_size, "viewBox": root.get("viewBox"), "stable_ids": len(ids), "editable_text_elements": sum(1 for e in root.iter() if local_name(e.tag) == "text"), "layers": layers, "inkscape_layers": inkscape_layers}


def inspect_png(path: Path):
    try:
        with path.open("rb") as handle:
            if handle.read(8) != b"\x89PNG\r\n\x1a\n":
                raise ToolError("E_PNG_CHECK", f"Not a PNG with the required signature: {path}", 4)
            width = height = None
            chunk_count = 0
            idat_seen = iend_seen = False
            dpi = None
            while True:
                chunk_header = handle.read(8)
                if len(chunk_header) != 8:
                    raise ToolError("E_PNG_CHECK", f"Truncated PNG chunk header: {path}", 4)
                length, chunk_type = struct.unpack(">I4s", chunk_header)
                payload = handle.read(length)
                crc_bytes = handle.read(4)
                if len(payload) != length or len(crc_bytes) != 4:
                    raise ToolError("E_PNG_CHECK", f"Truncated PNG {chunk_type!r} chunk: {path}", 4)
                expected_crc = struct.unpack(">I", crc_bytes)[0]
                actual_crc = zlib.crc32(chunk_type + payload) & 0xffffffff
                if actual_crc != expected_crc:
                    raise ToolError("E_PNG_CHECK", f"PNG CRC mismatch in {chunk_type!r}: {path}", 4)
                chunk_count += 1
                if chunk_count == 1 and chunk_type != b"IHDR":
                    raise ToolError("E_PNG_CHECK", "IHDR must be the first PNG chunk", 4)
                if chunk_type == b"IHDR":
                    if length != 13:
                        raise ToolError("E_PNG_CHECK", "PNG IHDR must contain 13 bytes", 4)
                    width, height = struct.unpack(">II", payload[:8])
                elif chunk_type == b"pHYs" and length == 9 and payload[8] == 1:
                    x_ppm, y_ppm = struct.unpack(">II", payload[:8])
                    dpi = {"x": round(x_ppm * 0.0254, 3), "y": round(y_ppm * 0.0254, 3)}
                elif chunk_type == b"IDAT":
                    idat_seen = True
                elif chunk_type == b"IEND":
                    if length != 0:
                        raise ToolError("E_PNG_CHECK", "PNG IEND must be empty", 4)
                    iend_seen = True
                    if handle.read(1):
                        raise ToolError("E_PNG_CHECK", "Unexpected bytes after PNG IEND", 4)
                    break
    except ToolError:
        raise
    except (OSError, struct.error) as exc:
        raise ToolError("E_PNG_CHECK", str(exc), 4)
    if not width or not height:
        raise ToolError("E_PNG_CHECK", "PNG dimensions are missing or zero", 4)
    if not idat_seen or not iend_seen:
        raise ToolError("E_PNG_CHECK", "PNG requires IDAT data and a complete IEND", 4)
    return {"bytes": path.stat().st_size, "width": width, "height": height, "chunks_checked": chunk_count, "crc_checked": True, "dpi_from_phys": dpi}


def inspect_pdf(path: Path):
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            header = handle.read(8)
            handle.seek(max(0, size - 2048))
            tail = handle.read()
            handle.seek(0)
            content = handle.read(min(size, 8 * 1024 * 1024))
    except OSError as exc:
        raise ToolError("E_PDF_CHECK", str(exc), 4)
    if not header.startswith(b"%PDF-") or b"%%EOF" not in tail:
        raise ToolError("E_PDF_CHECK", f"PDF header/EOF check failed: {path}", 4)
    pages = len(re.findall(rb"/Type\s*/Page(?!s)\b", content))
    if pages < 1:
        raise ToolError("E_PDF_CHECK", "No PDF page object found in checked bytes; do not claim a valid rendered PDF", 4)
    return {"bytes": size, "page_objects_detected": pages, "header": header.decode("ascii", "replace").strip()}


def check_files(svg=None, png=None, pdf=None):
    report = {"status": "passed", "checks": {}, "scientific_correctness_certified": False}
    for fmt, path_value, inspector in (("svg", svg, inspect_svg), ("png", png, inspect_png), ("pdf", pdf, inspect_pdf)):
        if path_value:
            path = Path(path_value).resolve()
            if not path.exists():
                raise ToolError("E_EXPORT_MISSING", f"Required {fmt} does not exist: {path}", 4)
            report["checks"][fmt] = inspector(path)
            report["checks"][fmt]["path"] = str(path)
            report["checks"][fmt]["sha256"] = sha256_file(path)
    return report


def command_check_exports(args):
    if not any((args.svg, args.png, args.pdf)):
        raise ToolError("E_EXPORT_MISSING", "Provide at least one actual --svg, --png, or --pdf file to check; an empty check is not a pass", 4)
    report = check_files(args.svg, args.png, args.pdf)
    if args.report:
        write_json(Path(args.report).resolve(), report)
    return report


def command_export(args):
    svg = Path(args.svg).resolve()
    if not svg.exists():
        raise ToolError("E_INPUT_NOT_FOUND", f"SVG not found: {svg}", 3)
    inspect_svg(svg)
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    outputs = {fmt: out_dir / f"{args.basename}.{fmt}" for fmt in args.formats}
    report = {"status": "partial", "tool_version": TOOL_VERSION, "source_svg": str(svg), "source_sha256": sha256_file(svg), "requested_dpi": args.dpi, "exports": {}, "failures": [], "scientific_correctness_certified": False}
    if "svg" in outputs:
        direct_file_copy(svg, outputs["svg"])
        report["exports"]["svg"] = {"path": str(outputs["svg"]), "sha256": sha256_file(outputs["svg"])}
    conversion_formats = [fmt for fmt in args.formats if fmt != "svg"]
    if conversion_formats:
        try:
            tool, executable = find_exporter(args.exporter)
            report["exporter"] = {"name": tool, "path": executable}
            try:
                version_command = [executable, "--version"] if tool != "pymupdf" else [executable, "-c", "import pymupdf; print(pymupdf.VersionBind)"]
                version = run_process(version_command, 20)
                report["exporter"]["version"] = (version.stdout or version.stderr).strip().splitlines()[0]
            except ToolError:
                report["exporter"]["version"] = "unavailable"
            for fmt in conversion_formats:
                final_output = outputs[fmt]
                staged_output = final_output.with_name(f".{final_output.stem}.exporting{final_output.suffix}")
                try:
                    command = convert_one(tool, executable, svg, staged_output, fmt, args.dpi, args.timeout)
                    os.replace(staged_output, final_output)
                    report["exports"][fmt] = {"path": str(final_output), "command": command, "sha256": sha256_file(final_output)}
                except ToolError as exc:
                    report["failures"].append({"format": fmt, "code": exc.code, "message": str(exc), "action": "Retain successful artifacts, record export_failure separately from scientific uncertainty, and rerun with an available local exporter."})
                except OSError as exc:
                    report["failures"].append({"format": fmt, "code": "E_EXPORT_IO", "message": str(exc), "action": "Check output permissions and rerun; staged output was not accepted as a current export."})
        except ToolError as exc:
            report["failures"].append({"format": ",".join(conversion_formats), "code": exc.code, "message": str(exc)})
    stale_outputs = []
    for fmt, output in outputs.items():
        if output.exists() and output.stat().st_size > 0 and fmt not in report["exports"]:
            stale_outputs.append({"format": fmt, "path": str(output), "sha256": sha256_file(output), "warning": "Pre-existing/stale file was not produced by this export run and is not counted as a current export."})
    if stale_outputs:
        report["stale_outputs"] = stale_outputs
    try:
        checks = check_files(*[str(outputs[fmt]) if fmt in report["exports"] else None for fmt in ("svg", "png", "pdf")])
        report["integrity_checks"] = checks["checks"]
    except ToolError as exc:
        report["failures"].append({"format": "integrity", "code": exc.code, "message": str(exc)})
    if "pdf" in report["exports"]:
        pdftoppm = shutil.which("pdftoppm")
        if pdftoppm:
            preview_base = out_dir / f"{args.basename}.pdf_preview"
            preview = out_dir / f"{args.basename}.pdf_preview.png"
            try:
                command = [pdftoppm, "-png", "-singlefile", "-r", str(args.preview_dpi), str(outputs["pdf"]), str(preview_base)]
                run_process(command, args.timeout)
                report["pdf_preview"] = {"status": "passed", "path": str(preview), **inspect_png(preview)}
            except ToolError as exc:
                report["pdf_preview"] = {"status": "failed", "message": str(exc)}
                report["failures"].append({"format": "pdf_preview", "code": exc.code, "message": str(exc)})
        else:
            report["pdf_preview"] = {"status": "unavailable", "message": "pdftoppm not found; inspect actual PDF with an available renderer. SVG-derived PNG is not proof of PDF rendering."}
    pdffonts = shutil.which("pdffonts")
    if pdffonts and "pdf" in report["exports"]:
        try:
            fonts = run_process([pdffonts, str(outputs["pdf"])], 30)
            report["pdf_fonts"] = fonts.stdout.strip()
        except ToolError as exc:
            report["pdf_fonts"] = f"Unavailable: {exc}"
    report["status"] = "passed" if not report["failures"] and all(fmt in report["exports"] for fmt in args.formats) else "failed"
    report_path = Path(args.report).resolve() if args.report else out_dir / f"{args.basename}.export.json"
    write_json(report_path, report)
    if report["status"] != "passed":
        raise ToolError("E_EXPORT_INCOMPLETE", f"One or more exports failed; honest partial report saved at {report_path}: {json.dumps(report['failures'], ensure_ascii=False)}", 3)
    return {"report": str(report_path), "status": report["status"], "exports": report["exports"], "pdf_preview": report.get("pdf_preview")}


def contract_fields(contract):
    if contract is None:
        return []
    if isinstance(contract, list):
        fields = []
        for item in contract:
            if isinstance(item, str):
                fields.append(item)
            elif isinstance(item, dict):
                name = item.get("name", item.get("field", item.get("key")))
                if isinstance(name, str):
                    fields.append(name)
        return fields
    if not isinstance(contract, dict):
        return []
    for key in ("properties", "fields"):
        if key in contract:
            return contract_fields(contract[key])
    metadata = {"$schema", "$id", "title", "description", "type", "required", "additionalProperties", "definitions", "$defs"}
    return [key for key in contract if key not in metadata]


def placeholder_for_contract_field(name, descriptor):
    lowered = name.lower()
    if lowered == "status":
        return "partial"
    if lowered in {"sources", "uncertainties", "uncertainty", "changes", "change_records"}:
        return []
    if isinstance(descriptor, dict):
        kind = descriptor.get("type")
        if kind == "array":
            return []
        if kind == "object":
            return {}
    return None


def command_init_result(args):
    case_path, output = Path(args.case).resolve(), Path(args.output).resolve()
    existed = output.exists()
    if existed and not args.update:
        raise ToolError("E_RESULT_EXISTS", f"Refusing to overwrite existing {output}; update it explicitly with real run state")
    case = load_json(case_path)
    case_id = case.get("case_id", case.get("id")) if isinstance(case, dict) else None
    if not isinstance(case_id, str) or not case_id.strip():
        raise ToolError("E_CASE_ID", "case.json must contain string case_id (or id)")
    result = load_json(output) if existed else {}
    if not isinstance(result, dict):
        raise ToolError("E_RESULT_SCHEMA", "Existing result must be an object before --update")
    if existed and result.get("case_id") != case_id:
        raise ToolError("E_CASE_ID", "Refusing to merge a result from a different case_id")
    contract = case.get("output_contract", {}) if isinstance(case, dict) else {}
    if isinstance(contract, dict) and isinstance(contract.get("properties"), dict):
        descriptors = contract["properties"]
    elif isinstance(contract, dict) and isinstance(contract.get("fields"), dict):
        descriptors = contract["fields"]
    elif isinstance(contract, dict):
        descriptors = contract
    else:
        descriptors = {}
    fields = contract_fields(contract)
    placeholders = set(result.get("placeholder_fields", []))
    for field in fields:
        if field not in result:
            value = placeholder_for_contract_field(field, descriptors.get(field) if isinstance(descriptors, dict) else None)
            result[field] = value
            if value is None or (isinstance(descriptors, dict) and isinstance(descriptors.get(field), dict) and descriptors[field].get("type") == "object" and value == {}):
                placeholders.add(field)
    for field in list(placeholders):
        if field in result and result[field] is not None and result[field] != {}:
            placeholders.discard(field)
    result["case_id"] = case_id
    result.setdefault("status", "partial")
    result.setdefault("sources", [])
    result.setdefault("uncertainties", [{"type": "missing_evidence", "status": "open", "detail": "Run initialized before source extraction; no scientific or export success is claimed yet."}])
    result.setdefault("changes", [])
    result.setdefault("artifacts", {})
    result["placeholder_fields"] = sorted(placeholders)
    provenance = result.setdefault("run_provenance", {})
    provenance.update({"case_json_sha256": sha256_file(case_path), "tool_version": TOOL_VERSION})
    if args.task:
        task = Path(args.task).resolve()
        provenance["task_md_sha256"] = sha256_file(task)
    write_json(output, result)
    return {"result": str(output), "case_id": case_id, "output_contract_fields": fields, "placeholder_fields": result["placeholder_fields"], "status": result["status"], "merged_existing": existed}


def validate_contract_descriptor(value, descriptor, path, problems, complete=False):
    """Validate the interoperable JSON-Schema subset used by case contracts."""
    if not isinstance(descriptor, dict) or value is None:
        return
    if "enum" in descriptor and value not in descriptor.get("enum", []):
        problems.error("E_CONTRACT_VALUE", f"Value is not one of {descriptor.get('enum')!r}", path)
    expected = descriptor.get("type")
    types = expected if isinstance(expected, list) else [expected] if isinstance(expected, str) else []
    type_checks = {
        "object": lambda item: isinstance(item, dict),
        "array": lambda item: isinstance(item, list),
        "string": lambda item: isinstance(item, str),
        "number": lambda item: is_number(item),
        "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
        "boolean": lambda item: isinstance(item, bool),
        "null": lambda item: item is None,
    }
    if types and not any(type_checks.get(kind, lambda item: True)(value) for kind in types):
        problems.error("E_CONTRACT_TYPE", f"Expected contract type {expected!r}", path)
        return
    if isinstance(value, str) and "minLength" in descriptor and len(value) < descriptor["minLength"]:
        problems.error("E_CONTRACT_VALUE", "String is shorter than minLength", path)
    if isinstance(value, list):
        if complete and "minItems" in descriptor and len(value) < descriptor["minItems"]:
            problems.error("E_CONTRACT_VALUE", "Array has fewer than minItems entries", path)
        item_descriptor = descriptor.get("items")
        if item_descriptor is not None:
            for index, item in enumerate(value):
                validate_contract_descriptor(item, item_descriptor, f"{path}[{index}]", problems, complete)
    if isinstance(value, dict):
        for required in descriptor.get("required", []) if isinstance(descriptor.get("required", []), list) else []:
            if required not in value or (complete and value[required] is None):
                problems.error("E_CONTRACT_FIELD", f"Missing required nested contract field {required!r}", path)
        properties = descriptor.get("properties", {})
        if isinstance(properties, dict):
            for key, child_descriptor in properties.items():
                if key in value:
                    validate_contract_descriptor(value[key], child_descriptor, f"{path}.{key}", problems, complete)


def command_check_result(args):
    result_path, case_path = Path(args.result).resolve(), Path(args.case).resolve()
    result, case = load_json(result_path), load_json(case_path)
    problems = Problems()
    if not isinstance(result, dict) or not isinstance(case, dict):
        raise ToolError("E_RESULT_SCHEMA", "Result and case must be JSON objects", 4)
    expected_case_id = case.get("case_id", case.get("id"))
    complete = result.get("status") in {"complete", "completed"}
    if result.get("case_id") != expected_case_id:
        problems.error("E_CASE_ID", f"result case_id {result.get('case_id')!r} != input {expected_case_id!r}", "case_id")
    contract = case.get("output_contract")
    fields = contract_fields(contract)
    for field in fields:
        if field not in result:
            problems.error("E_CONTRACT_FIELD", f"Missing original output_contract field {field!r}", field)
    for field in ("status", "sources", "uncertainties", "changes"):
        if field not in result:
            problems.error("E_RESULT_FIELD", f"Required honest run-record field {field!r} is missing", field)
    if result.get("status") not in {"complete", "completed", "partial", "failed"}:
        problems.error("E_RESULT_STATUS", "status must be complete/completed/partial/failed", "status")
    for field in ("sources", "uncertainties", "changes"):
        if field in result and not isinstance(result[field], list):
            problems.error("E_RESULT_FIELD_TYPE", f"{field} must be an array", field)
    raw_placeholders = result.get("placeholder_fields", [])
    if not isinstance(raw_placeholders, list):
        problems.error("E_RESULT_FIELD_TYPE", "placeholder_fields must be an array", "placeholder_fields")
        raw_placeholders = []
    placeholders = set(raw_placeholders)
    for field in fields:
        if field in result and result[field] is None and field not in placeholders:
            problems.error("E_UNDECLARED_PLACEHOLDER", f"Null contract field {field!r} must be declared in placeholder_fields", field)
    if complete:
        if placeholders:
            problems.error("E_COMPLETE_PLACEHOLDER", f"Complete result still declares placeholders: {sorted(placeholders)}", "placeholder_fields")
        if not result.get("sources"):
            problems.error("E_COMPLETE_SOURCES", "Complete result requires actual source records", "sources")
        for field in fields:
            if result.get(field) is None:
                problems.error("E_COMPLETE_FIELD", f"Complete result has null contract field {field!r}", field)
        for index, uncertainty in enumerate(result.get("uncertainties", [])):
            if isinstance(uncertainty, dict) and uncertainty.get("blocks_completion") is True and uncertainty.get("status", "open") not in {"resolved", "closed"}:
                problems.error("E_BLOCKING_UNCERTAINTY", "Complete result has an unresolved blocking uncertainty", f"uncertainties[{index}]")

    descriptors = contract.get("properties", {}) if isinstance(contract, dict) and isinstance(contract.get("properties"), dict) else contract
    if isinstance(descriptors, dict):
        for field in fields:
            if field in result and field not in placeholders:
                validate_contract_descriptor(result[field], descriptors.get(field), field, problems, complete)

    output_root = Path(args.output_root).resolve() if args.output_root else result_path.parent
    path_keys = {"path", "file", "svg", "png", "pdf", "source_svg", "edited_svg", "ledger", "model", "preview", "pdf_preview", "provenance"}
    metadata_keys = {"uri", "url", "description", "status", "type", "version", "sha256", "case_id", "tool_version"}
    path_suffixes = {".svg", ".png", ".pdf", ".json", ".jsonl", ".csv", ".tsv"}

    def check_artifact(value, path, key_hint=None, expected_hash=None):
        key_hint = key_hint or ""
        suffix = Path(value).suffix.lower() if isinstance(value, str) else ""
        is_path = isinstance(value, str) and bool(value) and key_hint not in metadata_keys and (
            key_hint in path_keys or key_hint.endswith("_path") or suffix in path_suffixes
        )
        if is_path:
            candidate = Path(value)
            if not candidate.is_absolute():
                candidate = output_root / candidate
            candidate = candidate.resolve()
            if not candidate.exists() or not candidate.is_file():
                problems.error("E_ARTIFACT_MISSING", f"Declared artifact does not exist: {candidate}", path)
                return
            if candidate.stat().st_size == 0:
                problems.error("E_ARTIFACT_EMPTY", f"Declared artifact is empty: {candidate}", path)
                return
            if expected_hash is not None:
                if not isinstance(expected_hash, str) or not SHA256_RE.fullmatch(expected_hash) or sha256_file(candidate) != expected_hash:
                    problems.error("E_ARTIFACT_HASH", f"Declared artifact SHA-256 does not match: {candidate}", path)
            if suffix in {".svg", ".png", ".pdf"}:
                inspector = {".svg": inspect_svg, ".png": inspect_png, ".pdf": inspect_pdf}[suffix]
                try:
                    inspector(candidate)
                except ToolError as exc:
                    problems.error(exc.code, f"Declared {suffix} artifact failed integrity inspection: {exc}", path)
            elif suffix == ".json":
                try:
                    load_json(candidate)
                except ToolError as exc:
                    problems.error(exc.code, f"Declared JSON artifact is not valid UTF-8 JSON: {exc}", path)
        elif isinstance(value, dict):
            declared_hash = value.get("sha256") if isinstance(value.get("sha256"), str) else None
            for key, child in value.items():
                child_has_path_suffix = isinstance(child, str) and Path(child).suffix.lower() in path_suffixes
                check_artifact(child, f"{path}.{key}", key, declared_hash if key in path_keys or key.endswith("_path") or child_has_path_suffix else None)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                check_artifact(child, f"{path}[{index}]", key_hint)

    for field in fields:
        if field in result and field not in placeholders:
            check_artifact(result[field], field, field)
    artifacts = result.get("artifacts", {})
    if artifacts is not None and not isinstance(artifacts, dict):
        problems.error("E_ARTIFACTS", "artifacts must be an object when present", "artifacts")
    elif isinstance(artifacts, dict):
        check_artifact(artifacts, "artifacts")

    model = ledger = export_report = None
    validation_warnings = []
    if args.model:
        model_path = Path(args.model).resolve()
        model = load_json(model_path)
        if model.get("case_id") != expected_case_id:
            problems.error("E_CASE_ID", "Final model case_id differs from case.json", "model.case_id")
        model_problems, _ = validate_model(model, model_path, Path(args.source_root).resolve() if args.source_root else None, args.verify_quotes)
        for problem in model_problems.errors:
            problems.error(problem["code"], problem["message"], f"model.{problem['path']}")
        validation_warnings = model_problems.warnings
        if args.strict and model_problems.warnings:
            for problem in model_problems.warnings:
                problems.error(problem["code"], f"Strict final audit warning: {problem['message']}", f"model.{problem['path']}")
        if complete:
            for index, issue in enumerate(model.get("issues", [])):
                if isinstance(issue, dict) and issue.get("status") == "open" and issue.get("blocks_completion") is True:
                    problems.error("E_BLOCKING_ISSUE", "Complete result has an unresolved blocking model issue", f"model.issues[{index}]")
    if args.ledger:
        ledger = load_json(Path(args.ledger).resolve())
        if ledger.get("case_id") != expected_case_id:
            problems.error("E_CASE_ID", "Ledger case_id differs from case.json", "ledger.case_id")
        if model is not None and ledger.get("model_sha256") != model_hash(model):
            problems.error("E_MODEL_HASH", "Ledger model_sha256 does not match the final model", "ledger.model_sha256")
    if args.svg:
        svg_path = Path(args.svg).resolve()
        try:
            inspect_svg(svg_path)
            actual_svg_hash = sha256_file(svg_path)
            if ledger is not None and ledger.get("svg_sha256") != actual_svg_hash:
                problems.error("E_SVG_HASH", "Ledger svg_sha256 does not match the final SVG", "ledger.svg_sha256")
        except ToolError as exc:
            problems.error(exc.code, str(exc), "svg")
    if args.export_report:
        export_report = load_json(Path(args.export_report).resolve())
        if complete and (export_report.get("status") != "passed" or export_report.get("failures")):
            problems.error("E_EXPORT_INCOMPLETE", "Complete result cannot reference a failed/partial export report", "export_report.status")
        if args.svg and export_report.get("source_sha256") != sha256_file(Path(args.svg).resolve()):
            problems.error("E_SVG_HASH", "Export report source hash does not match the final SVG", "export_report.source_sha256")
        for fmt, record in export_report.get("exports", {}).items():
            if isinstance(record, dict) and record.get("path"):
                check_artifact(record["path"], f"export_report.exports.{fmt}.path", "path", record.get("sha256"))
    if problems.errors:
        detail = "\n".join(f"[{p['code']}] {p['path']}: {p['message']}" for p in problems.errors[:50])
        if len(problems.errors) > 50:
            detail += f"\n... {len(problems.errors) - 50} more problem(s)"
        raise ToolError("E_RESULT_INVALID", detail, 4)
    return {
        "valid": True, "case_id": expected_case_id, "output_contract_fields": fields,
        "status": result.get("status"), "model_checked": model is not None,
        "ledger_checked": ledger is not None, "export_report_checked": export_report is not None,
        "validation_warnings": validation_warnings, "biological_correctness_certified": False,
    }


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=TOOL_VERSION)
    commands = parser.add_subparsers(dest="command", required=True)
    validate = commands.add_parser("validate", help="Validate model, evidence, containment, and direction")
    validate.add_argument("model")
    validate.add_argument("--source-root")
    validate.add_argument("--verify-quotes", action="store_true")
    validate.add_argument("--strict", action="store_true", help="Treat warnings as validation failures")
    validate.set_defaults(func=command_validate)
    render = commands.add_parser("render", help="Render native layered SVG and provenance ledger")
    render.add_argument("model")
    render.add_argument("--svg", required=True)
    render.add_argument("--ledger")
    render.add_argument("--source-root")
    render.add_argument("--verify-quotes", action="store_true")
    render.add_argument("--strict", action="store_true")
    render.add_argument("--show-unapproved-inference", action="store_true", help="Review drafts only: visibly mark rather than exclude")
    render.set_defaults(func=command_render)
    edit = commands.add_parser("edit", help="Source-preserving JSON model edit with revision record")
    edit.add_argument("model")
    edit.add_argument("--operations", required=True)
    edit.add_argument("--output", required=True)
    edit.add_argument("--reason", default="Source-preserving pathway edit")
    edit.add_argument("--source-root")
    edit.add_argument("--verify-quotes", action="store_true")
    edit.add_argument("--strict", action="store_true")
    edit.set_defaults(func=command_edit)
    svg_edit = commands.add_parser("svg-edit", help="Edit existing SVG by stable IDs while preserving original bytes")
    svg_edit.add_argument("svg")
    svg_edit.add_argument("--operations", required=True)
    svg_edit.add_argument("--output", required=True)
    svg_edit.add_argument("--original-copy", required=True)
    svg_edit.add_argument("--record", required=True)
    svg_edit.add_argument("--case-id", required=True)
    svg_edit.add_argument("--source-root", help="Root for operations.sources paths")
    svg_edit.add_argument("--verify-quotes", action="store_true", help="Verify direct edit quotes against operations.sources UTF-8 text files")
    svg_edit.add_argument("--reason", default="Source-preserving native SVG edit")
    svg_edit.set_defaults(func=command_svg_edit)
    export = commands.add_parser("export", help="Export actual SVG/PNG/PDF using a detected local converter")
    export.add_argument("svg")
    export.add_argument("--out-dir", required=True)
    export.add_argument("--basename", default="pathway")
    export.add_argument("--formats", nargs="+", choices=["svg", "png", "pdf"], default=["svg", "png", "pdf"])
    export.add_argument("--exporter", choices=["inkscape", "cairosvg", "rsvg-convert", "pymupdf"])
    export.add_argument("--dpi", type=int, default=160)
    export.add_argument("--preview-dpi", type=int, default=120)
    export.add_argument("--timeout", type=int, default=90)
    export.add_argument("--report")
    export.set_defaults(func=command_export)
    checks = commands.add_parser("check-exports", help="Check actual SVG/PNG/PDF signatures and structure")
    checks.add_argument("--svg")
    checks.add_argument("--png")
    checks.add_argument("--pdf")
    checks.add_argument("--report")
    checks.set_defaults(func=command_check_exports)
    init_result = commands.add_parser("init-result", help="Save an honest partial result with every original contract field")
    init_result.add_argument("--case", required=True)
    init_result.add_argument("--task")
    init_result.add_argument("--output", required=True)
    init_result.add_argument("--update", action="store_true")
    init_result.set_defaults(func=command_init_result)
    result = commands.add_parser("check-result", help="Check case ID, contract coverage, run records, and artifacts")
    result.add_argument("--case", required=True)
    result.add_argument("--result", required=True)
    result.add_argument("--output-root")
    result.add_argument("--model", help="Final pathway.source.json for semantic/hash audit")
    result.add_argument("--ledger", help="Final provenance.json for model/SVG hash audit")
    result.add_argument("--svg", help="Final SVG for integrity and ledger/export hash audit")
    result.add_argument("--export-report", help="Actual pathway.export.json; complete requires passed status")
    result.add_argument("--source-root")
    result.add_argument("--verify-quotes", action="store_true")
    result.add_argument("--strict", action="store_true", help="Reject final model warnings during the combined audit")
    result.set_defaults(func=command_check_result)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "dpi", 160) <= 0 or getattr(args, "preview_dpi", 120) <= 0:
        parser.error("dpi values must be positive")
    try:
        summary = args.func(args)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    except ToolError as exc:
        print(f"[{exc.code}] {exc}", file=sys.stderr)
        return exc.exit_code
    except OSError as exc:
        print(f"[E_IO] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
