#!/usr/bin/env python3
"""Versioned, evidence-bound, byte-preserving edits to graphical-abstract SVG IDs.

Only replace_text and set_attribute are supported. No operation can rename an ID,
insert/delete elements, or overwrite the source. All replacements are calculated
against the original bytes; reversing only those spans must reproduce the source
exactly. Multi-line renderer text can be edited at its stable tspan IDs.
The audit records scientific/layout review as not assessed; export and inspect
the actual new version before using it.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any, Dict, List, Optional, Sequence, Tuple
import xml.etree.ElementTree as ET
from xml.parsers import expat
from xml.sax.saxutils import escape

TOOL_VERSION = "1.0"
ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]*$")
ATTR_RE = re.compile(rb"([A-Za-z_:][A-Za-z0-9_.:-]*)\s*=\s*([\"'])")
TEXT_SUFFIXES = {
    ".md", ".txt", ".csv", ".tsv", ".json", ".svg", ".xml",
    ".html", ".htm", ".tex", ".yaml", ".yml", ".py"
}


class EditError(Exception):
    def __init__(self, code: str, message: str, kind: str = "specification", exit_code: int = 2):
        super().__init__(message)
        self.code = code
        self.kind = kind
        self.exit_code = exit_code


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def atomic_write(path: Path, data: bytes, refuse_existing: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if refuse_existing and path.exists():
        raise EditError("OUTPUT_EXISTS", "Refusing to overwrite an existing version: " + str(path), "version_conflict")
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if refuse_existing and path.exists():
            raise EditError("OUTPUT_EXISTS", "Output appeared during editing; refusing to replace it: " + str(path), "version_conflict")
        if refuse_existing:
            # Hard-link the completed temporary file to make creation atomic and
            # fail rather than replace if another process won the race.
            try:
                os.link(temporary, path)
                os.unlink(temporary)
            except (FileExistsError, OSError):
                # Platforms without usable hard links still get an existence
                # check and rename; the normal path is a fresh versioned name.
                if path.exists():
                    raise EditError("OUTPUT_EXISTS", "Output version already exists: " + str(path), "version_conflict")
                os.replace(temporary, path)
        else:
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
            raise ValueError("duplicate JSON key: " + key)
        result[key] = value
    return result


def read_json(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise EditError("PLAN_MISSING", "Edit plan does not exist: " + str(path), "missing_source")
    except (OSError, UnicodeError) as exc:
        raise EditError("PLAN_UNREADABLE", "Cannot read UTF-8 edit plan: " + str(exc), "tool_failure", 3)
    try:
        return json.loads(text, object_pairs_hook=unique_object,
                          parse_constant=lambda value: (_ for _ in ()).throw(ValueError("non-finite number " + value)))
    except (json.JSONDecodeError, ValueError) as exc:
        raise EditError("PLAN_INVALID_JSON", str(exc))


def normalized(value: str) -> str:
    return " ".join(value.split())


def validate_evidence(source: Any, path: str) -> Dict[str, Any]:
    if not isinstance(source, dict):
        raise EditError("EVIDENCE_REQUIRED", path + " must be a source object.")
    if not isinstance(source.get("file"), str) or not source["file"].strip():
        raise EditError("EVIDENCE_REQUIRED", path + ".file must name an actual local source file.")
    if not isinstance(source.get("quote"), str) or not source["quote"].strip():
        raise EditError("EVIDENCE_REQUIRED", path + ".quote must contain exact supporting source text.")
    locators = []
    for key in ("page", "section", "lines", "table", "cell", "svg_id"):
        if key not in source:
            continue
        value = source[key]
        valid = ((key == "page" and isinstance(value, int) and not isinstance(value, bool) and value >= 1) or
                 (isinstance(value, str) and bool(value.strip())))
        if valid:
            locators.append(key)
    if not locators:
        raise EditError("LOCATOR_REQUIRED", path + " needs page/section/lines/table/cell/svg_id; file-only provenance is insufficient.")
    if "table" in source and "cell" not in source:
        raise EditError("CELL_REQUIRED", path + " uses a table and therefore also needs a precise cell locator.")
    return source


def check_evidence_files(operations: List[Dict[str, Any]], source_root: Path) -> List[Dict[str, Any]]:
    cache: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for index, operation in enumerate(operations):
        source = operation["source"]
        key = (source["file"], source["quote"])
        if key in cache:
            continue
        record: Dict[str, Any] = {"file": source["file"], "quote": source["quote"]}
        cache[key] = record
        if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", source["file"]):
            raise EditError("EXTERNAL_SOURCE_PROHIBITED", "Network evidence is prohibited at operations[%d]." % index, "missing_source")
        candidate = Path(source["file"])
        resolved = candidate if candidate.is_absolute() else source_root / candidate
        resolved = resolved.resolve()
        record["resolved_file"] = str(resolved)
        if not resolved.is_file():
            raise EditError("EVIDENCE_SOURCE_MISSING", "Evidence file for operations[%d] is missing: %s" % (index, resolved), "missing_source")
        record["exists"] = True
        if resolved.suffix.lower() not in TEXT_SUFFIXES:
            record["quote_check"] = "not_run_nontext_source"
            record["verification_note"] = "Existence checked; inspect the actual page/region independently."
            continue
        try:
            content = resolved.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            raise EditError("EVIDENCE_SOURCE_UNREADABLE", "Cannot read evidence as UTF-8: " + str(exc), "tool_failure", 3)
        if normalized(source["quote"]) not in normalized(content):
            raise EditError("EVIDENCE_QUOTE_MISMATCH", "Evidence quote for operations[%d] was not found in %s; resolve the source mismatch instead of editing." % (index, resolved), "source_mismatch")
        record["quote_check"] = "passed"
    return list(cache.values())


def tag_end(data: bytes, start: int) -> int:
    quote: Optional[int] = None
    index = start
    while index < len(data):
        char = data[index]
        if quote is not None:
            if char == quote:
                quote = None
        elif char in (34, 39):
            quote = char
        elif char == 62:  # >
            return index + 1
        index += 1
    raise EditError("SVG_INDEX_FAILURE", "Unterminated XML start/end tag at byte %d." % start, "tool_failure", 3)


def attribute_spans(data: bytes, start: int, end: int) -> Dict[str, Tuple[int, int, int]]:
    """Return attribute name -> (value_start, value_end, quote_byte)."""
    spans: Dict[str, Tuple[int, int, int]] = {}
    segment = data[start:end]
    for match in ATTR_RE.finditer(segment):
        quote = match.group(2)[0]
        value_start = match.end()
        cursor = value_start
        while cursor < len(segment) and segment[cursor] != quote:
            cursor += 1
        if cursor >= len(segment):
            raise EditError("SVG_INDEX_FAILURE", "Unclosed XML attribute in a start tag.", "tool_failure", 3)
        name = match.group(1).decode("utf-8")
        spans[name] = (start + value_start, start + cursor, quote)
    return spans


def index_svg(data: bytes) -> Tuple[Dict[str, Dict[str, Any]], List[str], List[str]]:
    try:
        data.decode("utf-8-sig")
    except UnicodeError as exc:
        raise EditError("SVG_NOT_UTF8", "Source-preserving editing requires UTF-8 SVG: " + str(exc), "tool_failure", 3)
    parser = expat.ParserCreate()
    records: Dict[str, Dict[str, Any]] = {}
    id_sequence: List[str] = []
    tag_sequence: List[str] = []
    stack: List[Dict[str, Any]] = []

    def start_handler(name: str, attrs: Dict[str, str]) -> None:
        start = parser.CurrentByteIndex
        open_end = tag_end(data, start)
        self_closing = data[max(start, open_end - 2):open_end] == b"/>"
        record = {"tag": name, "start": start, "open_end": open_end, "self_closing": self_closing,
                  "attrs": dict(attrs), "attr_spans": attribute_spans(data, start, open_end),
                  "end_start": open_end, "end_end": open_end}
        stack.append(record)
        tag_sequence.append(name)
        identifier = attrs.get("id")
        if identifier is not None:
            if identifier in records:
                raise EditError("DUPLICATE_SVG_ID", "Source SVG has duplicate id=" + identifier + "; editing would be ambiguous.", "ambiguous_svg")
            record["id"] = identifier
            records[identifier] = record
            id_sequence.append(identifier)

    def end_handler(name: str) -> None:
        if not stack:
            raise EditError("SVG_INDEX_FAILURE", "Unexpected closing tag " + name, "tool_failure", 3)
        record = stack.pop()
        if not record["self_closing"]:
            end_start = parser.CurrentByteIndex
            record["end_start"] = end_start
            record["end_end"] = tag_end(data, end_start)

    parser.StartElementHandler = start_handler
    parser.EndElementHandler = end_handler
    parser.ExternalEntityRefHandler = lambda *args: 0
    try:
        parser.Parse(data, True)
    except EditError:
        raise
    except expat.ExpatError as exc:
        raise EditError("SVG_PARSE_FAILURE", "Input is not well-formed XML/SVG: " + str(exc), "tool_failure", 3)
    if stack:
        raise EditError("SVG_INDEX_FAILURE", "Unclosed element while indexing SVG.", "tool_failure", 3)
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise EditError("SVG_PARSE_FAILURE", "ElementTree could not parse SVG: " + str(exc), "tool_failure", 3)
    if not root.tag.endswith("svg"):
        raise EditError("NOT_SVG", "Document root is not svg.")
    return records, id_sequence, tag_sequence


def validate_plan(plan: Any) -> Tuple[str, List[Dict[str, Any]]]:
    if not isinstance(plan, dict):
        raise EditError("PLAN_SCHEMA", "Edit plan must be a JSON object.")
    if not isinstance(plan.get("plan_id"), str) or not plan["plan_id"].strip():
        raise EditError("PLAN_SCHEMA", "plan_id is required.")
    if not isinstance(plan.get("target_version"), str) or not plan["target_version"].strip():
        raise EditError("PLAN_SCHEMA", "target_version is required; every edit creates a separately reviewable version record.")
    source_hash = plan.get("source_sha256")
    if not isinstance(source_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", source_hash):
        raise EditError("PLAN_SCHEMA", "source_sha256 must be the lowercase SHA-256 of the exact source SVG version.")
    operations = plan.get("operations")
    if not isinstance(operations, list) or not operations:
        raise EditError("PLAN_SCHEMA", "operations must be a non-empty array; a no-op is not a new edited version.")
    seen: set = set()
    for index, operation in enumerate(operations):
        path = "operations[%d]" % index
        if not isinstance(operation, dict):
            raise EditError("PLAN_SCHEMA", path + " must be an object.")
        if operation.get("op") not in ("replace_text", "set_attribute"):
            raise EditError("OPERATION_UNSUPPORTED", path + ".op must be replace_text or set_attribute; structural edits are deliberately prohibited.")
        if not isinstance(operation.get("id"), str) or not ID_RE.fullmatch(operation["id"]):
            raise EditError("PLAN_SCHEMA", path + ".id must be a stable SVG ID.")
        if not isinstance(operation.get("before"), str) or not isinstance(operation.get("after"), str):
            raise EditError("PLAN_SCHEMA", path + " requires explicit string before and after values; null/wildcard replacement is not accepted.")
        if operation["op"] == "set_attribute":
            attribute = operation.get("attribute")
            if not isinstance(attribute, str) or not re.fullmatch(r"[A-Za-z_:][A-Za-z0-9_.:-]*", attribute):
                raise EditError("PLAN_SCHEMA", path + ".attribute is not a valid XML attribute name.")
            if attribute == "id" or attribute == "xmlns" or attribute.startswith("xmlns:"):
                raise EditError("ID_OR_NAMESPACE_EDIT_PROHIBITED", path + " cannot change IDs or namespace declarations; create a new addressed element through a reviewed rebuild instead.")
            key = (operation["id"], "attribute", attribute)
        else:
            key = (operation["id"], "text")
        if key in seen:
            raise EditError("CONFLICTING_OPERATIONS", "Multiple operations address the same original span: " + repr(key), "edit_conflict")
        seen.add(key)
        if not isinstance(operation.get("reason"), str) or not operation["reason"].strip():
            raise EditError("PLAN_SCHEMA", path + ".reason must explain the requested scientific/layout correction.")
        operation["source"] = validate_evidence(operation.get("source"), path + ".source")
        confirmation = operation.get("confirmation", "pending")
        if confirmation not in ("pending", "confirmed", "not_required"):
            raise EditError("PLAN_SCHEMA", path + ".confirmation must be pending, confirmed, or not_required; never invent human approval.")
        operation["confirmation"] = confirmation
    return source_hash, operations


def escaped_text(value: str) -> bytes:
    return escape(value).encode("utf-8")


def escaped_attribute(value: str, quote: int) -> bytes:
    entities = {'"': "&quot;"} if quote == 34 else {"'": "&apos;"}
    return escape(value, entities).encode("utf-8")


def apply_replacements(data: bytes, replacements: List[Dict[str, Any]]) -> Tuple[bytes, List[Dict[str, Any]]]:
    ordered = sorted(replacements, key=lambda item: (item["start"], item["end"], item["operation_index"]))
    previous_end = -1
    for replacement in ordered:
        if replacement["start"] < previous_end:
            raise EditError("OVERLAPPING_REPLACEMENTS", "Two operations overlap in the original XML bytes.", "edit_conflict")
        previous_end = max(previous_end, replacement["end"])
    output = bytearray()
    cursor = 0
    delta = 0
    mapped: List[Dict[str, Any]] = []
    for replacement in ordered:
        output.extend(data[cursor:replacement["start"]])
        new_start = replacement["start"] + delta
        output.extend(replacement["replacement"])
        new_end = new_start + len(replacement["replacement"])
        mapped.append({**replacement, "output_start": new_start, "output_end": new_end,
                       "original": data[replacement["start"]:replacement["end"]]})
        delta += len(replacement["replacement"]) - (replacement["end"] - replacement["start"])
        cursor = replacement["end"]
    output.extend(data[cursor:])
    return bytes(output), mapped


def reverse_verify(original: bytes, edited: bytes, mapped: List[Dict[str, Any]]) -> bool:
    reconstructed = bytearray()
    cursor = 0
    for replacement in sorted(mapped, key=lambda item: (item["output_start"], item["output_end"], item["operation_index"])):
        start, end = replacement["output_start"], replacement["output_end"]
        if start < cursor or end > len(edited):
            return False
        reconstructed.extend(edited[cursor:start])
        reconstructed.extend(replacement["original"])
        cursor = end
    reconstructed.extend(edited[cursor:])
    return bytes(reconstructed) == original


def edit_command(args: argparse.Namespace) -> int:
    source_path = Path(args.source).resolve()
    plan_path = Path(args.plan).resolve()
    output_path = Path(args.output).resolve()
    audit_path = Path(args.audit).resolve()
    source_root = Path(args.source_root).resolve() if args.source_root else plan_path.parent
    audit: Dict[str, Any] = {
        "status": "failed", "tool": "edit_svg.py", "tool_version": TOOL_VERSION,
        "source_svg": str(source_path), "plan": str(plan_path), "output_svg": str(output_path),
        "scientific_accuracy": "not_assessed", "layout_review": "not_assessed",
        "changes": [], "changes_applied": False, "evidence_checks": [], "invariants": {}, "errors": []
    }

    def finish(code: int) -> int:
        atomic_write(audit_path, json_bytes(audit))
        for error in audit["errors"]:
            print("%s: %s" % (error["code"], error["message"]), file=sys.stderr)
        if code == 0:
            print("Created source-preserving edited version: " + str(output_path))
            print("Byte/XML invariants passed; scientific accuracy and layout still require agent inspection.")
        print("Edit audit: " + str(audit_path), file=sys.stderr if code else sys.stdout)
        return code

    try:
        if source_path == output_path:
            raise EditError("INPLACE_EDIT_PROHIBITED", "Output must be a new version path, never the source path.", "version_conflict")
        if audit_path in (source_path, output_path, plan_path):
            raise EditError("AUDIT_PATH_CONFLICT", "Audit must be separate from source, plan, and output SVG.")
        if output_path.exists():
            raise EditError("OUTPUT_EXISTS", "Choose a new version path; refusing to overwrite: " + str(output_path), "version_conflict")
        try:
            original = source_path.read_bytes()
        except FileNotFoundError:
            raise EditError("SOURCE_SVG_MISSING", "Source SVG is missing: " + str(source_path), "missing_source")
        except OSError as exc:
            raise EditError("SOURCE_SVG_UNREADABLE", str(exc), "tool_failure", 3)
        audit["source_sha256"] = digest(original)
        plan = read_json(plan_path)
        expected_hash, operations = validate_plan(plan)
        audit["plan_id"] = plan["plan_id"]
        audit["target_version"] = plan.get("target_version")
        if expected_hash != audit["source_sha256"]:
            raise EditError("SOURCE_VERSION_MISMATCH", "Plan expects source SHA-256 %s but actual source is %s." % (expected_hash, audit["source_sha256"]), "version_conflict")
        audit["evidence_checks"] = check_evidence_files(operations, source_root)
        records, id_sequence, tag_sequence = index_svg(original)
        replacements: List[Dict[str, Any]] = []
        for index, operation in enumerate(operations):
            identifier = operation["id"]
            if identifier not in records:
                raise EditError("ADDRESSED_ID_MISSING", "operations[%d] addresses missing id=%s; no fuzzy substitute is allowed." % (index, identifier), "ambiguous_svg")
            record = records[identifier]
            if operation["op"] == "replace_text":
                if record["self_closing"]:
                    raise EditError("TEXT_TARGET_EMPTY", "replace_text cannot target a self-closing element at id=" + identifier)
                start, end = record["open_end"], record["end_start"]
                inner = original[start:end]
                if b"<" in inner or b">" in inner:
                    raise EditError("NESTED_TEXT_TARGET", "id=%s contains child markup; address the renderer's stable tspan line ID instead of replacing the parent." % identifier, "ambiguous_svg")
                actual = html.unescape(inner.decode("utf-8"))
                if actual != operation["before"]:
                    raise EditError("BEFORE_MISMATCH", "Text at id=%s is %r, not declared before=%r." % (identifier, actual, operation["before"]), "source_mismatch")
                replacement = escaped_text(operation["after"])
            else:
                attribute = operation["attribute"]
                if attribute in record["attr_spans"]:
                    start, end, quote = record["attr_spans"][attribute]
                    actual = html.unescape(original[start:end].decode("utf-8"))
                    if actual != operation["before"]:
                        raise EditError("BEFORE_MISMATCH", "Attribute %s at id=%s is %r, not declared before=%r." % (attribute, identifier, actual, operation["before"]), "source_mismatch")
                    replacement = escaped_attribute(operation["after"], quote)
                else:
                    raise EditError("ATTRIBUTE_MISSING", "Attribute %s is absent at id=%s. This editor requires an explicit existing before value; add new attributes only through a reviewed rebuild." % (attribute, identifier), "source_mismatch")
            replacements.append({"start": start, "end": end, "replacement": replacement, "operation_index": index})
            audit["changes"].append({"operation_index": index, "op": operation["op"], "id": identifier,
                                     "attribute": operation.get("attribute"), "before": operation["before"],
                                     "after": operation["after"], "reason": operation["reason"],
                                     "source": operation["source"], "confirmation": operation["confirmation"],
                                     "applied": False})
        edited, mapped = apply_replacements(original, replacements)
        untouched_preserved = reverse_verify(original, edited, mapped)
        if not untouched_preserved:
            raise EditError("INVARIANT_FAILURE", "Reversing addressed spans did not reproduce the original bytes; output was not written.", "tool_failure", 3)
        output_records, output_ids, output_tags = index_svg(edited)
        invariants = {
            "source_copied_to_new_version": source_path != output_path,
            "source_sha256_unchanged_during_edit": digest(source_path.read_bytes()) == audit["source_sha256"],
            "source_plan_hash_match": expected_hash == audit["source_sha256"],
            "only_requested_byte_spans_changed": untouched_preserved,
            "unaddressed_xml_bytes_preserved": untouched_preserved,
            "ordered_svg_ids_preserved": id_sequence == output_ids,
            "element_tag_sequence_preserved": tag_sequence == output_tags,
            "addressed_ids_present": all(operation["id"] in output_records for operation in operations),
            "output_parses_as_svg": True
        }
        audit["invariants"] = invariants
        if not all(invariants.values()):
            raise EditError("INVARIANT_FAILURE", "One or more source-preservation invariants failed; output was not written.", "tool_failure", 3)
        audit["addressed_ids"] = sorted({operation["id"] for operation in operations})
        atomic_write(output_path, edited, refuse_existing=True)
        audit["output_sha256"] = digest(edited)
        audit["changes_applied"] = True
        for change in audit["changes"]:
            change["applied"] = True
        audit["status"] = "passed"
        return finish(0)
    except EditError as exc:
        audit["errors"].append({"code": exc.code, "kind": exc.kind, "message": str(exc)})
        return finish(exc.exit_code)
    except (OSError, ValueError) as exc:
        audit["errors"].append({"code": "TOOL_FAILURE", "kind": "tool_failure", "message": str(exc)})
        return finish(3)


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="Exact existing UTF-8 SVG version")
    parser.add_argument("--plan", required=True, help="JSON edit plan with source hash and evidence-bound operations")
    parser.add_argument("--source-root", help="Resolve relative evidence paths; default: edit-plan directory")
    parser.add_argument("--output", required=True, help="New, non-existing SVG version path")
    parser.add_argument("--audit", required=True, help="Machine-readable before/after/invariant audit path")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = make_parser().parse_args(argv)
    try:
        return edit_command(args)
    except EditError as exc:
        print("%s %s: %s" % (exc.kind, exc.code, exc), file=sys.stderr)
        return exc.exit_code
    except OSError as exc:
        print("tool_failure: " + str(exc), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
