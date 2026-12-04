#!/usr/bin/env python3
"""Source-bound academic PPTX creation and stable-ID, versioned editing.

No network access, package installation, or working-directory assumptions are
made. Technical checks do not certify scientific correctness or presentation
quality; the agent must inspect every rendered page and original source.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import math
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

TOOL_VERSION = "1.0.0"
RUN_SCHEMA = "academic-slide-editor-run-1.0"
PLAN_SCHEMA = "academic-slide-plan-1.0"
LEDGER_SCHEMA = "academic-slide-edit-ledger-1.0"
EMUS_PER_INCH = 914400
EMUS_PER_POINT = 12700
STRENGTH = {"speculative": 0, "suggested": 1, "supported": 2, "direct": 3}
STAGES = {"title", "question", "gap", "method", "result", "limitation", "conclusion", "other"}
REQUIRED_STAGES = {"question", "gap", "method", "result", "limitation", "conclusion"}
CONTENT_ACTIONS = {"create", "append", "replace"}
TARGET_ACTIONS = {"replace", "retain", "delete"}
TEXT_SUFFIXES = {".md", ".txt", ".csv", ".tsv", ".json", ".html", ".htm", ".xml", ".yaml", ".yml"}
NUMBER_RE = re.compile(r"(?<![\w.])\d+(?:\.\d+)?")
NUMBER_UNIT_RE = re.compile(
    r"(?<![\w.])\d+(?:\.\d+)?\s*(?:%|ms|s|min|h|Hz|kHz|MHz|KB|MB|GB|mM|µM|μM|nM|mol|mL|µL|μL|L|mg|g|kg|cm|mm|nm|°C|bp|kb|fold)\b",
    re.IGNORECASE,
)


class SkillError(Exception):
    def __init__(self, code: str, message: str, category: str = "input", exit_code: int = 2):
        super().__init__(message)
        self.code = code
        self.category = category
        self.exit_code = exit_code


def no_duplicate_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def load_json(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise SkillError("E_INPUT_NOT_FOUND", f"Required JSON file is missing: {path}", "missing_source")
    except UnicodeDecodeError as exc:
        raise SkillError("E_UTF8", f"Not valid UTF-8: {path}: {exc}")
    try:
        return json.loads(text, object_pairs_hook=no_duplicate_pairs)
    except (json.JSONDecodeError, ValueError) as exc:
        raise SkillError("E_JSON", f"Invalid JSON at {path}: {exc}")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical_hash(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def slide_uid(slide: Any) -> str:
    """Stable within a copied PPTX: OOXML slide ID, not mutable list position."""
    return f"s{int(slide.slide_id)}"


def shape_uid(slide: Any, shape: Any) -> str:
    return f"{slide_uid(slide)}:sh{int(shape.shape_id)}"


def xml_sha256(element: Any) -> str:
    try:
        payload = ET.tostring(element, encoding="utf-8")
    except Exception:
        payload = str(element).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def safe_notes_text(slide: Any) -> str:
    try:
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            return slide.notes_slide.notes_text_frame.text or ""
    except Exception:
        return ""
    return ""


def notes_sha256(slide: Any) -> str:
    return hashlib.sha256(safe_notes_text(slide).encode("utf-8")).hexdigest()


def bounds_inches(bounds: tuple[int, int, int, int] | None) -> dict[str, float] | None:
    if not bounds:
        return None
    return {key: round(value / EMUS_PER_INCH, 4) for key, value in zip(("x", "y", "width", "height"), bounds)}


def valid_bounds(value: Any, width_in: float, height_in: float) -> bool:
    if not isinstance(value, dict):
        return False
    values = [value.get(key) for key in ("x", "y", "width", "height")]
    if not all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in values):
        return False
    x, y, width, height = values
    return x >= 0 and y >= 0 and width > 0 and height > 0 and x + width <= width_in + 1e-6 and y + height <= height_in + 1e-6


def table_data(shape: Any) -> list[list[str]] | None:
    if not getattr(shape, "has_table", False):
        return None
    table = shape.table
    return [[table.cell(row, col).text for col in range(len(table.columns))] for row in range(len(table.rows))]


def write_json(path: Path, value: Any, *, overwrite: bool = True) -> None:
    if path.exists() and not overwrite:
        raise SkillError("E_OUTPUT_EXISTS", f"Refusing to overwrite versioned output: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{time.time_ns()}.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def resolve_path(value: str | Path, base: Path) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = base / path
    return path.resolve()


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


def norm_compact(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", text))


def unique_dicts(values: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    result = []
    for value in values:
        key = canonical_hash(value)
        if key not in seen:
            seen.add(key)
            result.append(value)
    return result


def require_pptx() -> dict[str, Any]:
    try:
        import pptx
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER
        from pptx.enum.text import MSO_AUTO_SIZE
        from pptx.util import Inches, Pt
    except (ImportError, ModuleNotFoundError) as exc:
        raise SkillError(
            "E_DEPENDENCY_PYTHON_PPTX",
            f"python-pptx >=1.0 is required and must be preinstalled: {exc}",
            "tool_failure",
            3,
        )
    version = tuple(int(x) for x in re.findall(r"\d+", pptx.__version__)[:2])
    if version < (1, 0):
        raise SkillError(
            "E_DEPENDENCY_VERSION",
            f"python-pptx >=1.0 is required for notes support; detected {pptx.__version__}",
            "tool_failure",
            3,
        )
    return {
        "pptx": pptx,
        "Presentation": Presentation,
        "MSO_SHAPE_TYPE": MSO_SHAPE_TYPE,
        "PP_PLACEHOLDER": PP_PLACEHOLDER,
        "MSO_AUTO_SIZE": MSO_AUTO_SIZE,
        "Inches": Inches,
        "Pt": Pt,
    }


def require_pillow() -> Any:
    try:
        from PIL import Image
    except (ImportError, ModuleNotFoundError) as exc:
        raise SkillError(
            "E_DEPENDENCY_PILLOW",
            f"Pillow is required for source-image inspection and aspect preservation: {exc}",
            "tool_failure",
            3,
        )
    return Image


def parse_line_range(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d+)(?:-(\d+))?", value)
    if not match:
        raise ValueError("lines must have the form N or N-M")
    start = int(match.group(1))
    end = int(match.group(2) or start)
    if start < 1 or end < start:
        raise ValueError("invalid line range")
    return start, end


def verify_quote(source: dict[str, Any], locator: dict[str, Any], quote: str) -> dict[str, Any]:
    path: Path = source["_resolved_path"]
    suffix = path.suffix.lower()
    if suffix == ".pdf" or source.get("kind") == "paper_pdf":
        page_number = locator.get("pdf_page")
        if not isinstance(page_number, int):
            return {"status": "failed", "method": "pymupdf_page_text", "detail": "pdf_page is required"}
        try:
            import fitz
        except (ImportError, ModuleNotFoundError):
            return {
                "status": "failed",
                "method": "pymupdf_page_text",
                "detail": "PyMuPDF is unavailable; install/provide it in the declared runtime or use externally verified page text",
            }
        try:
            with fitz.open(path) as document:
                if page_number > len(document):
                    return {"status": "failed", "method": "pymupdf_page_text", "detail": "pdf_page exceeds document length"}
                page_text = document[page_number - 1].get_text("text")
        except Exception as exc:  # PDF parser errors must be reported, not hidden.
            return {"status": "failed", "method": "pymupdf_page_text", "detail": f"PDF extraction failed: {type(exc).__name__}: {exc}"}
        matched = norm(quote) in norm(page_text)
        return {
            "status": "verified" if matched else "mismatch",
            "method": "pymupdf_page_text_whitespace_normalized",
            "detail": "Exact contiguous quote after whitespace normalization" if matched else "Quote not found on the specified extracted PDF page; inspect encoding, line breaks, and source text",
        }
    if suffix not in TEXT_SUFFIXES:
        return {"status": "failed", "method": "none", "detail": f"Quote verification does not support {suffix or 'this file type'}"}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        return {"status": "failed", "method": "utf8_text", "detail": str(exc)}
    segment = text
    if "lines" in locator:
        try:
            start, end = parse_line_range(str(locator["lines"]))
        except ValueError as exc:
            return {"status": "failed", "method": "utf8_text_lines", "detail": str(exc)}
        lines = text.splitlines()
        if end > len(lines):
            return {"status": "failed", "method": "utf8_text_lines", "detail": "Line range exceeds source length"}
        segment = "\n".join(lines[start - 1 : end])
    matched = norm(quote) in norm(segment)
    return {
        "status": "verified" if matched else "mismatch",
        "method": "utf8_text_whitespace_normalized",
        "detail": "Exact contiguous quote in the declared source segment" if matched else "Quote not found in the declared source segment",
    }


def check_numeric_provenance(text: str, quotes: list[str]) -> list[str]:
    """Return missing literal numbers/unit pairs; semantic review is still required."""
    normalized_quotes = [norm(q) for q in quotes]
    compact_quotes = [norm_compact(q) for q in quotes]
    missing: list[str] = []
    for token in NUMBER_RE.findall(text):
        if not any(re.search(rf"(?<![\w.]){re.escape(token)}(?![\w]|\.\d)", q) for q in normalized_quotes):
            missing.append(token)
    for match in NUMBER_UNIT_RE.findall(text):
        compact = norm_compact(match)
        if not any(compact in q for q in compact_quotes):
            missing.append(match)
    return sorted(set(missing))


def final_slide_map(plan: dict[str, Any], original_count: int) -> list[dict[str, Any]]:
    slides = plan.get("slides", [])
    if plan.get("mode") == "create":
        return [
            {"slide_id": item.get("slide_id"), "action": "create", "final_slide": index, "plan_slide_id": item.get("slide_id")}
            for index, item in enumerate(slides, 1)
            if item.get("action") != "delete"
        ]
    by_target = {item.get("target_slide"): item for item in slides if item.get("action") in TARGET_ACTIONS}
    mapping: list[dict[str, Any]] = []
    for original in range(1, original_count + 1):
        item = by_target.get(original)
        if item and item.get("action") == "delete":
            continue
        if item:
            mapping.append({
                "slide_id": item.get("slide_id"),
                "action": item.get("action"),
                "original_slide": original,
                "final_slide": len(mapping) + 1,
                "plan_slide_id": item.get("slide_id"),
            })
        else:
            mapping.append({
                "slide_id": f"unmodified-original-{original:03d}",
                "action": "retain_unlisted",
                "original_slide": original,
                "final_slide": len(mapping) + 1,
                "plan_slide_id": None,
            })
    for item in slides:
        if item.get("action") == "append":
            mapping.append({
                "slide_id": item.get("slide_id"),
                "action": "append",
                "final_slide": len(mapping) + 1,
                "plan_slide_id": item.get("slide_id"),
            })
    return mapping


def validate_plan(plan_path: Path, root: Path | None, verify_quotes: bool, strict: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
    plan_path = plan_path.resolve()
    plan = load_json(plan_path)
    if not isinstance(plan, dict):
        raise SkillError("E_PLAN_ROOT", "Slide plan root must be an object")
    base = root.resolve() if root else plan_path.parent
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    quote_records: dict[str, dict[str, Any]] = {}
    resolved_visuals: dict[str, dict[str, Any]] = {}

    def issue(code: str, detail: str, category: str = "input", severity: str = "error", slide_id: str | None = None) -> None:
        item = {"code": code, "category": category, "detail": detail}
        if slide_id:
            item["slide_id"] = slide_id
        (errors if severity == "error" else warnings).append(item)

    if plan.get("schema_version") != "1.0":
        issue("E_SCHEMA_VERSION", "schema_version must be '1.0'")
    if not isinstance(plan.get("case_id"), str) or not plan.get("case_id"):
        issue("E_CASE_ID", "A nonempty case_id copied from case.json is required", "contract_issue")
    if plan.get("mode") not in ("create", "adapt"):
        issue("E_MODE", "mode must be create or adapt")
    if not isinstance(plan.get("audience"), str) or not plan.get("audience", "").strip():
        issue("E_AUDIENCE", "Fixed audience must be explicit")
    duration = plan.get("duration_minutes")
    if not isinstance(duration, (int, float)) or duration <= 0:
        issue("E_DURATION", "duration_minutes must be positive")
    if not isinstance(plan.get("slide_count"), int) or plan.get("slide_count", 0) < 1:
        issue("E_SLIDE_COUNT", "slide_count must be a positive integer")
    if not isinstance(plan.get("reserved_qa_seconds"), int) or plan.get("reserved_qa_seconds", -1) < 0:
        issue("E_TIMING", "reserved_qa_seconds must be a nonnegative integer")

    sources: dict[str, dict[str, Any]] = {}
    source_records: list[dict[str, Any]] = []
    raw_sources = plan.get("sources")
    if not isinstance(raw_sources, list) or not raw_sources:
        issue("E_SOURCES", "At least one actual source record is required", "missing_source")
        raw_sources = []
    for raw in raw_sources:
        if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
            issue("E_SOURCE_RECORD", "Every source needs a stable string id", "missing_source")
            continue
        source = copy.deepcopy(raw)
        source_id = source["id"]
        if source_id in sources:
            issue("E_SOURCE_ID", f"Duplicate source id: {source_id}", "missing_source")
            continue
        path_value = source.get("path")
        if not isinstance(path_value, str) or not path_value:
            issue("E_SOURCE_PATH", f"Source {source_id} has no path", "missing_source")
            continue
        path = resolve_path(path_value, base)
        source["_resolved_path"] = path
        if not path.is_file():
            issue("E_SOURCE_NOT_FOUND", f"Source {source_id} is missing: {path}", "missing_source")
        else:
            actual = sha256(path)
            source["actual_sha256"] = actual
            if source.get("sha256") != actual:
                issue("E_SOURCE_HASH", f"Source {source_id} SHA-256 differs from the plan: expected {source.get('sha256')}, actual {actual}", "missing_source")
            source_records.append({k: v for k, v in source.items() if not k.startswith("_")} | {"resolved_path": str(path)})
        sources[source_id] = source

    baseline_path: Path | None = None
    original_count = 0
    layout_names: set[str] = set()
    slide_width_in = 0.0
    slide_height_in = 0.0
    baseline_key = "template_path" if plan.get("mode") == "create" else "starting_deck_path"
    if not isinstance(plan.get(baseline_key), str):
        issue("E_BASELINE_PATH", f"{baseline_key} is required for {plan.get('mode')} mode", "missing_template")
    else:
        baseline_path = resolve_path(plan[baseline_key], base)
        if not baseline_path.is_file():
            issue("E_BASELINE_NOT_FOUND", f"Actual template/starting deck is missing: {baseline_path}", "missing_template")
        else:
            expected_baseline_sha = plan.get("template_sha256" if plan.get("mode") == "create" else "starting_deck_sha256")
            if expected_baseline_sha and expected_baseline_sha != sha256(baseline_path):
                issue("E_BASE_HASH", f"Actual baseline SHA-256 differs from declared baseline: expected {expected_baseline_sha}, actual {sha256(baseline_path)}", "missing_template")
            try:
                api = require_pptx()
                baseline_prs = api["Presentation"](str(baseline_path))
                original_count = len(baseline_prs.slides)
                layout_names = {layout.name for layout in baseline_prs.slide_layouts}
                slide_width_in = baseline_prs.slide_width / EMUS_PER_INCH
                slide_height_in = baseline_prs.slide_height / EMUS_PER_INCH
            except SkillError:
                raise
            except Exception as exc:
                issue("E_BASELINE_OPEN", f"Cannot open actual PPTX {baseline_path}: {type(exc).__name__}: {exc}", "tool_failure")

    slides = plan.get("slides")
    if not isinstance(slides, list) or not slides:
        issue("E_SLIDES", "slides must be a nonempty array")
        slides = []
    slide_ids: set[str] = set()
    targets: set[int] = set()
    stages_seen: set[str] = set()
    total_talk_seconds = 0
    for item in slides:
        if not isinstance(item, dict):
            issue("E_SLIDE_RECORD", "Every slide entry must be an object")
            continue
        slide_id = item.get("slide_id")
        if not isinstance(slide_id, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", slide_id):
            issue("E_SLIDE_ID", f"Invalid slide_id: {slide_id!r}")
            slide_id = f"invalid-{len(slide_ids) + 1}"
        if slide_id in slide_ids:
            issue("E_SLIDE_ID", f"Duplicate slide_id: {slide_id}", slide_id=slide_id)
        slide_ids.add(slide_id)
        action = item.get("action")
        mode = plan.get("mode")
        if mode == "create" and action != "create":
            issue("E_ACTION", f"Create mode requires action=create, got {action}", slide_id=slide_id)
        if mode == "adapt" and action not in {"append", "replace", "retain", "delete"}:
            issue("E_ACTION", f"Adapt mode action is invalid: {action}", slide_id=slide_id)
        if action in TARGET_ACTIONS:
            target = item.get("target_slide")
            if not isinstance(target, int) or target < 1 or target > original_count:
                issue("E_TARGET_SLIDE", f"{slide_id}: target_slide must address an original slide in 1..{original_count}", slide_id=slide_id)
            elif target in targets:
                issue("E_TARGET_SLIDE", f"Original slide {target} is targeted more than once", slide_id=slide_id)
            else:
                targets.add(target)
        if action in ("create", "append"):
            layout = item.get("layout")
            if layout not in layout_names:
                issue("E_LAYOUT", f"{slide_id}: layout {layout!r} is absent from the actual baseline; available: {sorted(layout_names)}", "missing_template", slide_id=slide_id)
        if action not in CONTENT_ACTIONS:
            continue
        stage = item.get("stage")
        if stage not in STAGES:
            issue("E_STAGE", f"{slide_id}: invalid stage {stage!r}", slide_id=slide_id)
        else:
            stages_seen.add(stage)
        seconds = item.get("time_seconds")
        if not isinstance(seconds, int) or seconds < 1:
            issue("E_TIMING", f"{slide_id}: time_seconds must be a positive integer", slide_id=slide_id)
        else:
            total_talk_seconds += seconds
        claim = item.get("claim")
        if not isinstance(claim, dict) or not isinstance(claim.get("text"), str) or not claim.get("text", "").strip():
            issue("E_CLAIM", f"{slide_id}: one explicit claim object is required", "ambiguous_claim", slide_id=slide_id)
            claim = {"text": "", "strength": "direct", "evidence_ids": []}
        if claim.get("strength") not in STRENGTH:
            issue("E_CLAIM_STRENGTH", f"{slide_id}: invalid claim strength", "ambiguous_claim", slide_id=slide_id)
        evidence_list = item.get("evidence")
        if not isinstance(evidence_list, list) or not evidence_list:
            issue("E_EVIDENCE", f"{slide_id}: at least one source evidence object is required", "missing_source", slide_id=slide_id)
            evidence_list = []
        evidence: dict[str, dict[str, Any]] = {}
        for ev in evidence_list:
            if not isinstance(ev, dict) or not isinstance(ev.get("id"), str):
                issue("E_EVIDENCE_RECORD", f"{slide_id}: evidence requires a stable id", "missing_source", slide_id=slide_id)
                continue
            ev_id = ev["id"]
            if ev_id in evidence:
                issue("E_EVIDENCE_ID", f"{slide_id}: duplicate evidence id {ev_id}", slide_id=slide_id)
                continue
            evidence[ev_id] = ev
            source = sources.get(ev.get("source_id"))
            if source is None:
                issue("E_SOURCE_REFERENCE", f"{slide_id}/{ev_id}: unknown source_id {ev.get('source_id')!r}", "missing_source", slide_id=slide_id)
            if not isinstance(ev.get("source_text"), str) or len(ev.get("source_text", "").strip()) < 5:
                issue("E_SOURCE_TEXT", f"{slide_id}/{ev_id}: contiguous source_text is required", "missing_source", slide_id=slide_id)
            if ev.get("strength") not in STRENGTH:
                issue("E_EVIDENCE_STRENGTH", f"{slide_id}/{ev_id}: invalid evidence strength", "ambiguous_claim", slide_id=slide_id)
            locator = ev.get("locator")
            if not isinstance(locator, dict):
                issue("E_LOCATOR", f"{slide_id}/{ev_id}: locator object is required", "missing_source", slide_id=slide_id)
                locator = {}
            if not any(locator.get(k) for k in ("section", "figure", "table", "equation", "data_cell")):
                issue("E_LOCATOR_GRANULARITY", f"{slide_id}/{ev_id}: require section, figure, table, equation, or data_cell in addition to page/line", "missing_source", slide_id=slide_id)
            if source:
                source_path: Path = source["_resolved_path"]
                if (source.get("kind") == "paper_pdf" or source_path.suffix.lower() == ".pdf") and not isinstance(locator.get("pdf_page"), int):
                    issue("E_PDF_PAGE", f"{slide_id}/{ev_id}: exact 1-based pdf_page is required", "missing_source", slide_id=slide_id)
                if source_path.suffix.lower() in TEXT_SUFFIXES and "lines" not in locator:
                    issue("E_TEXT_LINES", f"{slide_id}/{ev_id}: exact source line/range is required for UTF-8 text sources", "missing_source", slide_id=slide_id)
                if verify_quotes and source_path.is_file() and isinstance(ev.get("source_text"), str):
                    verification = verify_quote(source, locator, ev["source_text"])
                    quote_records[f"{slide_id}/{ev_id}"] = verification
                    if verification["status"] != "verified":
                        code = "E_QUOTE_MISMATCH" if verification["status"] == "mismatch" else "E_QUOTE_VERIFY"
                        category = "ambiguous_claim" if verification["status"] == "mismatch" else "tool_failure"
                        issue(code, f"{slide_id}/{ev_id}: {verification['detail']}", category, slide_id=slide_id)
        def linked_evidence(ids: Any, owner: str) -> list[dict[str, Any]]:
            if not isinstance(ids, list) or not ids:
                issue("E_EVIDENCE_LINK", f"{slide_id}/{owner}: nonempty evidence_ids required", "missing_source", slide_id=slide_id)
                return []
            linked = []
            for ev_id in ids:
                if ev_id not in evidence:
                    issue("E_EVIDENCE_LINK", f"{slide_id}/{owner}: unknown local evidence id {ev_id!r}", "missing_source", slide_id=slide_id)
                else:
                    linked.append(evidence[ev_id])
            return linked
        claim_links = linked_evidence(claim.get("evidence_ids"), "claim")
        if claim.get("strength") in STRENGTH:
            strongest = max((STRENGTH.get(ev.get("strength"), -1) for ev in claim_links), default=-1)
            if strongest < STRENGTH[claim["strength"]]:
                issue("E_OVERCLAIM", f"{slide_id}: claim strength {claim['strength']} exceeds linked evidence", "ambiguous_claim", slide_id=slide_id)
        missing_numbers = check_numeric_provenance(claim.get("text", ""), [ev.get("source_text", "") for ev in claim_links])
        if missing_numbers:
            issue("E_NUMERIC_PROVENANCE", f"{slide_id}/claim: literal numbers/units absent from linked quotes: {missing_numbers}", "ambiguous_claim", slide_id=slide_id)
        bullets = item.get("bullets", [])
        if not isinstance(bullets, list) or len(bullets) > 6:
            issue("E_BULLETS", f"{slide_id}: bullets must be an array of at most six", slide_id=slide_id)
            bullets = []
        for index, bullet in enumerate(bullets, 1):
            if not isinstance(bullet, dict) or not isinstance(bullet.get("text"), str):
                issue("E_BULLET", f"{slide_id}: bullet {index} is invalid", slide_id=slide_id)
                continue
            if bullet.get("level") not in (0, 1, 2):
                issue("E_BULLET_LEVEL", f"{slide_id}: bullet {index} level must be 0, 1, or 2", slide_id=slide_id)
            links = linked_evidence(bullet.get("evidence_ids"), f"bullet-{index}")
            missing = check_numeric_provenance(bullet["text"], [ev.get("source_text", "") for ev in links])
            if missing:
                issue("E_NUMERIC_PROVENANCE", f"{slide_id}/bullet-{index}: literal numbers/units absent from linked quotes: {missing}", "ambiguous_claim", slide_id=slide_id)
        notes = item.get("speaker_notes")
        if not isinstance(notes, dict):
            issue("E_NOTES", f"{slide_id}: speaker_notes with talk_track, transition, and caveats required", slide_id=slide_id)
        else:
            talk = notes.get("talk_track", "")
            transition = notes.get("transition", "")
            caveats = notes.get("caveats", "")
            if not isinstance(talk, str) or len(talk.strip()) < 20:
                issue("E_NOTES", f"{slide_id}: substantive talk_track is required", slide_id=slide_id)
            if not isinstance(transition, str) or len(transition.strip()) < 5:
                issue("E_NOTES", f"{slide_id}: an explicit transition/closing cue is required", slide_id=slide_id)
            if not isinstance(caveats, (str, list)) or not caveats:
                issue("E_NOTES", f"{slide_id}: caveats must be a nonempty string or list", slide_id=slide_id)
            slide_lines = [claim.get("text", "")] + [b.get("text", "") for b in bullets if isinstance(b, dict)]
            if any(norm(talk).lower() == norm(line).lower() for line in slide_lines):
                issue("E_NOTES_DUPLICATE", f"{slide_id}: talk_track duplicates a slide line", slide_id=slide_id)
            tokens = lambda s: set(re.findall(r"[^\W_]+", s.lower(), re.UNICODE))
            talk_tokens = tokens(talk)
            slide_tokens = tokens(" ".join(slide_lines))
            if talk_tokens and slide_tokens:
                containment = len(talk_tokens & slide_tokens) / len(talk_tokens)
                if containment > 0.85:
                    issue("W_NOTES_DUPLICATIVE", f"{slide_id}: talk_track token containment in slide text is {containment:.2f}; add transitions/caveats rather than reading the slide", "layout_issue", "warning", slide_id)
        visual = item.get("visual")
        if visual is not None:
            if not isinstance(visual, dict) or visual.get("kind") != "source_image":
                issue("E_VISUAL_KIND", f"{slide_id}: only source_image visuals are accepted; generated/placeholder charts are forbidden", "ambiguous_claim", slide_id=slide_id)
            else:
                visual_path_value = visual.get("path")
                if not isinstance(visual_path_value, str) or not visual_path_value:
                    issue("E_VISUAL_PATH", f"{slide_id}: visual path must be a nonempty string", "missing_source", slide_id=slide_id)
                    visual_path = base / "__missing_visual__"
                else:
                    visual_path = resolve_path(visual_path_value, base)
                resolved_visuals[slide_id] = {"path": visual_path}
                if not visual_path.is_file():
                    issue("E_VISUAL_NOT_FOUND", f"{slide_id}: source image is missing: {visual_path}", "missing_source", slide_id=slide_id)
                else:
                    actual = sha256(visual_path)
                    resolved_visuals[slide_id]["actual_sha256"] = actual
                    if visual.get("sha256") != actual:
                        issue("E_VISUAL_HASH", f"{slide_id}: source image hash differs from plan", "missing_source", slide_id=slide_id)
                    try:
                        Image = require_pillow()
                        with Image.open(visual_path) as image:
                            if getattr(image, "n_frames", 1) != 1:
                                issue("E_ANIMATED_IMAGE", f"{slide_id}: animated/multi-frame images are not accepted", slide_id=slide_id)
                            resolved_visuals[slide_id]["pixel_size"] = [image.width, image.height]
                            resolved_visuals[slide_id]["format"] = image.format
                    except SkillError:
                        raise
                    except Exception as exc:
                        issue("E_IMAGE_DECODE", f"{slide_id}: cannot decode source image: {type(exc).__name__}: {exc}", "tool_failure", slide_id=slide_id)
                if visual.get("source_id") not in sources:
                    issue("E_VISUAL_SOURCE", f"{slide_id}: visual source_id is unknown", "missing_source", slide_id=slide_id)
                visual_links = linked_evidence(visual.get("evidence_ids"), "visual")
                if not any(ev.get("locator", {}).get(k) for ev in visual_links for k in ("figure", "table", "data_cell")):
                    issue("E_VISUAL_LOCATOR", f"{slide_id}: visual evidence must identify a figure, table, or data cell", "missing_source", slide_id=slide_id)
                missing = check_numeric_provenance(str(visual.get("caption") or ""), [ev.get("source_text", "") for ev in visual_links])
                if missing:
                    issue("E_NUMERIC_PROVENANCE", f"{slide_id}/visual-caption: literal numbers/units absent from linked quotes: {missing}", "ambiguous_claim", slide_id=slide_id)
                bounds = visual.get("bounds_inches")
                if not isinstance(bounds, dict):
                    issue("E_VISUAL_BOUNDS", f"{slide_id}: explicit visual bounds_inches required", "layout_issue", slide_id=slide_id)
        table_spec = item.get("table")
        if table_spec is not None:
            if not isinstance(table_spec, dict):
                issue("E_TABLE", f"{slide_id}: table must be an object", slide_id=slide_id)
                table_spec = {}
            if not isinstance(table_spec.get("bounds_inches"), dict):
                issue("E_TABLE_BOUNDS", f"{slide_id}: explicit table bounds_inches required", "layout_issue", slide_id=slide_id)
            rows = table_spec.get("rows")
            if not isinstance(rows, list) or not (1 <= len(rows) <= 20) or any(not isinstance(row, list) or not (1 <= len(row) <= 8) for row in rows):
                issue("E_TABLE_ROWS", f"{slide_id}: table rows must contain 1-20 rows and 1-8 columns", slide_id=slide_id)
                rows = []
            column_count = len(rows[0]) if rows else 0
            if any(len(row) != column_count or any(not isinstance(cell, str) for cell in row) for row in rows):
                issue("E_TABLE_CELLS", f"{slide_id}: every table row must have the same number of text cells", slide_id=slide_id)
            table_links = linked_evidence(table_spec.get("evidence_ids"), "table")
            if not any(ev.get("locator", {}).get(k) for ev in table_links for k in ("table", "figure", "data_cell", "section")):
                issue("E_TABLE_LOCATOR", f"{slide_id}: table evidence needs table/figure/data_cell/section locator detail", "missing_source", slide_id=slide_id)
            for row_index, row in enumerate(rows):
                for col_index, cell in enumerate(row):
                    missing = check_numeric_provenance(cell, [ev.get("source_text", "") for ev in table_links])
                    if missing:
                        issue("E_NUMERIC_PROVENANCE", f"{slide_id}/table-r{row_index}c{col_index}: literal numbers/units absent from linked quotes: {missing}", "ambiguous_claim", slide_id=slide_id)
            caption_missing = check_numeric_provenance(str(table_spec.get("caption", "")), [ev.get("source_text", "") for ev in table_links])
            if caption_missing:
                issue("E_NUMERIC_PROVENANCE", f"{slide_id}/table-caption: literal numbers/units absent from linked quotes: {caption_missing}", "ambiguous_claim", slide_id=slide_id)
        visible_text = " ".join([claim.get("text", "")] + [b.get("text", "") for b in bullets if isinstance(b, dict)])
        if len(claim.get("text", "")) > 180 or len(visible_text) > 750 or sum(len(b.get("text", "")) for b in bullets if isinstance(b, dict) and len(b.get("text", "")) > 240):
            issue("W_TEXT_DENSITY", f"{slide_id}: text-density heuristic triggered; shorten paragraphs, preserve one claim, and inspect the render", "layout_issue", "warning", slide_id)
        for bounds_key in ("body_bounds_inches",):
            bounds = item.get(bounds_key)
            if bounds is not None and not isinstance(bounds, dict):
                issue("E_BODY_BOUNDS", f"{slide_id}: {bounds_key} must be an object", "layout_issue", slide_id=slide_id)
        for bounds_key in ("body_bounds_inches",):
            bounds = item.get(bounds_key)
            if isinstance(bounds, dict) and slide_width_in and slide_height_in:
                values = [bounds.get(k) for k in ("x", "y", "width", "height")]
                if not all(isinstance(v, (int, float)) for v in values):
                    issue("E_BOUNDS", f"{slide_id}: {bounds_key} requires finite numeric x/y/width/height", "layout_issue", slide_id=slide_id)
                elif bounds["x"] < 0 or bounds["y"] < 0 or bounds["width"] <= 0 or bounds["height"] <= 0 or bounds["x"] + bounds["width"] > slide_width_in or bounds["y"] + bounds["height"] > slide_height_in:
                    issue("E_BOUNDS", f"{slide_id}: {bounds_key} exceeds actual slide dimensions {slide_width_in:.3f} x {slide_height_in:.3f} in", "layout_issue", slide_id=slide_id)
        if isinstance(visual, dict) and isinstance(visual.get("bounds_inches"), dict) and slide_width_in and slide_height_in:
            b = visual["bounds_inches"]
            values = [b.get(k) for k in ("x", "y", "width", "height")]
            if not all(isinstance(v, (int, float)) for v in values) or b["x"] < 0 or b["y"] < 0 or b["width"] <= 0 or b["height"] <= 0 or b["x"] + b["width"] > slide_width_in or b["y"] + b["height"] > slide_height_in:
                issue("E_BOUNDS", f"{slide_id}: visual bounds are invalid or outside actual slide dimensions", "layout_issue", slide_id=slide_id)
        if isinstance(table_spec, dict) and table_spec.get("bounds_inches") is not None and slide_width_in and slide_height_in:
            if not valid_bounds(table_spec.get("bounds_inches"), slide_width_in, slide_height_in):
                issue("E_BOUNDS", f"{slide_id}: table bounds are invalid or outside actual slide dimensions", "layout_issue", slide_id=slide_id)
    if plan.get("mode") == "create":
        expected_count = sum(1 for item in slides if isinstance(item, dict) and item.get("action") == "create")
    else:
        expected_count = original_count
        expected_count -= sum(1 for item in slides if isinstance(item, dict) and item.get("action") == "delete")
        expected_count += sum(1 for item in slides if isinstance(item, dict) and item.get("action") == "append")
    if plan.get("slide_count") != expected_count:
        issue("E_SLIDE_COUNT", f"Declared slide_count {plan.get('slide_count')} but actions/baseline imply {expected_count}", "contract_issue")
    reserved = plan.get("reserved_qa_seconds") if isinstance(plan.get("reserved_qa_seconds"), int) else 0
    if isinstance(duration, (int, float)) and total_talk_seconds + reserved != round(duration * 60):
        issue("E_TIMING_BUDGET", f"Talk seconds ({total_talk_seconds}) + reserved Q&A ({reserved}) must equal fixed duration ({round(duration * 60)})", "contract_issue")
    missing_stages = sorted(REQUIRED_STAGES - stages_seen)
    if missing_stages:
        message = f"Narrative stages absent from modified slides: {missing_stages}"
        if plan.get("mode") == "create":
            issue("E_NARRATIVE", message, "ambiguous_claim")
        else:
            issue("W_ADAPT_NARRATIVE", message + "; retained slides require full-deck native review", "ambiguous_claim", "warning")
    raw_issues = plan.get("issues", [])
    if not isinstance(raw_issues, list):
        issue("E_ISSUE_RECORD", "Plan issues must be an array")
        raw_issues = []
    for raw_issue in raw_issues:
        if not isinstance(raw_issue, dict):
            issue("E_ISSUE_RECORD", "Plan issues must be objects")
        elif raw_issue.get("status") == "open" and raw_issue.get("severity") == "error":
            issue("E_OPEN_PLAN_ISSUE", f"Open error {raw_issue.get('id')}: {raw_issue.get('detail')}", raw_issue.get("type", "other"))
    if strict and warnings:
        issue("E_STRICT_WARNINGS", f"Strict mode rejects {len(warnings)} warning(s); resolve or explicitly downgrade status")
    mapping = final_slide_map(plan, original_count) if plan.get("mode") in ("create", "adapt") else []
    report = {
        "schema_version": "1.0",
        "tool_version": TOOL_VERSION,
        "plan_path": str(plan_path),
        "plan_sha256": sha256(plan_path),
        "status": "fail" if errors else ("warning" if warnings else "pass"),
        "errors": errors,
        "warnings": warnings,
        "quote_verification": {
            "requested": verify_quotes,
            "verified": sum(1 for q in quote_records.values() if q["status"] == "verified"),
            "failed": sum(1 for q in quote_records.values() if q["status"] != "verified"),
            "records": quote_records,
        },
        "expected_slide_count": expected_count,
        "talk_seconds": total_talk_seconds,
        "reserved_qa_seconds": reserved,
        "stages_seen": sorted(stages_seen),
        "final_slide_map": mapping,
        "sources": source_records,
        "technical_scope": "Schema, provenance mechanics, timing, and source quotation checks only; scientific and visual quality require native agent review.",
    }
    context = {
        "plan": plan,
        "plan_path": plan_path,
        "base": base,
        "sources": sources,
        "source_records": source_records,
        "baseline_path": baseline_path,
        "original_count": original_count,
        "layout_names": layout_names,
        "slide_width_in": slide_width_in,
        "slide_height_in": slide_height_in,
        "resolved_visuals": resolved_visuals,
        "quote_records": quote_records,
        "report": report,
        "mapping": mapping,
    }
    return report, context


def evidence_map(context: dict[str, Any]) -> dict[str, Any]:
    plan = context["plan"]
    by_id = {item.get("slide_id"): item for item in plan.get("slides", []) if isinstance(item, dict)}
    slides = []
    for mapped in context["mapping"]:
        item = by_id.get(mapped.get("plan_slide_id"))
        if item is None:
            slides.append(mapped | {
                "stage": "other",
                "claim": None,
                "evidence": [],
                "review_required": "Unlisted original slide retained byte-for-byte as an input version and structurally compared; its scientific role was not inferred.",
            })
            continue
        enriched = copy.deepcopy(item)
        for ev in enriched.get("evidence", []):
            key = f"{item['slide_id']}/{ev.get('id')}"
            ev["quote_verification"] = context["quote_records"].get(key, {"status": "not_requested" if not context["report"]["quote_verification"]["requested"] else "not_checked"})
        if "visual" in enriched and item["slide_id"] in context["resolved_visuals"]:
            enriched["visual"]["resolved_path"] = str(context["resolved_visuals"][item["slide_id"]]["path"])
            enriched["visual"]["actual_sha256"] = context["resolved_visuals"][item["slide_id"]].get("actual_sha256")
        slides.append(mapped | enriched)
    return {
        "schema_version": "1.0",
        "case_id": plan.get("case_id"),
        "synthetic": bool(plan.get("synthetic", False)),
        "plan_sha256": sha256(context["plan_path"]),
        "audience": plan.get("audience"),
        "language": plan.get("language"),
        "mode": plan.get("mode"),
        "duration_minutes": plan.get("duration_minutes"),
        "reserved_qa_seconds": plan.get("reserved_qa_seconds"),
        "slide_count": plan.get("slide_count"),
        "sources": context["source_records"],
        "slides": slides,
        "issues": copy.deepcopy(plan.get("issues", [])),
        "validation": context["report"],
        "scope": "Claim-to-source map and technical validation, not scientific certification. Retained unrelated slides have no inferred paper evidence.",
    }


def package_part_hashes(path: Path, prefixes: tuple[str, ...]) -> dict[str, str]:
    with zipfile.ZipFile(path) as archive:
        return {name: hashlib.sha256(archive.read(name)).hexdigest() for name in archive.namelist() if name.startswith(prefixes)}


def shape_bounds(slide: Any, shape: Any) -> tuple[int, int, int, int] | None:
    values = [shape.left, shape.top, shape.width, shape.height]
    if all(isinstance(v, int) for v in values):
        return tuple(values)  # type: ignore[return-value]
    if getattr(shape, "is_placeholder", False) and hasattr(slide, "slide_layout"):
        try:
            idx = shape.placeholder_format.idx
            for layout_shape in slide.slide_layout.placeholders:
                if layout_shape.placeholder_format.idx == idx:
                    inherited = [layout_shape.left, layout_shape.top, layout_shape.width, layout_shape.height]
                    if all(isinstance(v, int) for v in inherited):
                        return tuple(inherited)  # type: ignore[return-value]
        except (ValueError, KeyError):
            pass
    return None


def shape_state(slide: Any, shape: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "shape_uid": shape_uid(slide, shape),
        "shape_id": int(shape.shape_id),
        "name": shape.name,
        "shape_type": str(shape.shape_type),
        "placeholder_idx": shape.placeholder_format.idx if getattr(shape, "is_placeholder", False) else None,
        "placeholder_type": str(shape.placeholder_format.type) if getattr(shape, "is_placeholder", False) else None,
        "bounds_emu": shape_bounds(slide, shape),
        "bounds_inches": bounds_inches(shape_bounds(slide, shape)),
        "text": shape.text if getattr(shape, "has_text_frame", False) else None,
        "table": table_data(shape),
        "xml_sha256": xml_sha256(shape._element),
    }
    if shape.shape_type == 13:  # MSO_SHAPE_TYPE.PICTURE, numeric avoids import here
        try:
            record["image_sha256"] = hashlib.sha256(shape.image.blob).hexdigest()
            record["crop"] = {key: float(getattr(shape, key, 0.0)) for key in ("crop_left", "crop_right", "crop_top", "crop_bottom")}
        except Exception as exc:
            record["image_error"] = f"{type(exc).__name__}: {exc}"
    record["shape_sha256"] = canonical_hash({k: v for k, v in record.items() if k != "shape_sha256"})
    return record


def slide_state(slide: Any) -> dict[str, Any]:
    shapes = [shape_state(slide, shape) for shape in slide.shapes]
    record = {
        "slide_uid": slide_uid(slide),
        "layout": slide.slide_layout.name,
        "notes": safe_notes_text(slide),
        "notes_sha256": notes_sha256(slide),
        "shapes": shapes,
        "slide_xml_sha256": xml_sha256(slide._element),
    }
    record["slide_sha256"] = canonical_hash(record)
    return record


def slide_fingerprint(slide: Any) -> dict[str, Any]:
    """Logical retention fingerprint; stable IDs and formatting XML included."""
    state = slide_state(slide)
    return {
        "slide_uid": state["slide_uid"],
        "layout": state["layout"],
        "shapes": [
            {key: shape[key] for key in ("shape_uid", "name", "shape_type", "text", "bounds_emu", "table", "xml_sha256")}
            for shape in state["shapes"]
        ],
        "notes": state["notes"],
    }


def find_slide(prs: Any, uid: str) -> Any:
    for slide in prs.slides:
        if slide_uid(slide) == uid:
            return slide
    raise SkillError("E_SLIDE_UID", f"Slide UID {uid!r} is absent from the actual base deck; inspect the base and refresh the ledger", "missing_template")


def find_shape(slide: Any, uid: str) -> Any:
    for shape in slide.shapes:
        if shape_uid(slide, shape) == uid:
            return shape
    raise SkillError("E_SHAPE_UID", f"Shape UID {uid!r} is absent from actual slide {slide_uid(slide)}; inspect the base and refresh the ledger", "missing_template")


def inspect_presentation(path: Path) -> dict[str, Any]:
    api = require_pptx()
    prs = api["Presentation"](str(path))
    report: dict[str, Any] = {
        "schema_version": PLAN_SCHEMA,
        "tool_version": TOOL_VERSION,
        "python_pptx_version": api["pptx"].__version__,
        "path": str(path),
        "sha256": sha256(path),
        "slide_size_inches": [prs.slide_width / EMUS_PER_INCH, prs.slide_height / EMUS_PER_INCH],
        "slide_count": len(prs.slides),
        "master_count": len(prs.slide_masters),
        "masters": [],
        "slides": [],
        "theme_fonts": [],
        "id_addressing": {
            "slide_uid": "s<OOXML p:sldId/@id>; stable in copies and across python-pptx saves",
            "shape_uid": "<slide_uid>:sh<OOXML p:cNvPr/@id>; use the exact value from inspect",
            "scope": "Top-level shapes only; grouped child shapes are not independently addressable",
        },
    }
    for master_index, master in enumerate(prs.slide_masters, 1):
        report["masters"].append({
            "master_index": master_index,
            "layout_count": len(master.slide_layouts),
            "layouts": [{
                "name": layout.name,
                "placeholders": [{
                    "idx": ph.placeholder_format.idx,
                    "type": str(ph.placeholder_format.type),
                    "name": ph.name,
                    "bounds_emu": shape_bounds(layout, ph),
                } for ph in layout.placeholders],
            } for layout in master.slide_layouts],
        })
    for index, slide in enumerate(prs.slides, 1):
        state = slide_state(slide)
        report["slides"].append({
            "slide": index,
            "slide_uid": state["slide_uid"],
            "layout": state["layout"],
            "slide_sha256": state["slide_sha256"],
            "notes": state["notes"],
            "notes_sha256": state["notes_sha256"],
            "shapes": state["shapes"],
        })
    try:
        with zipfile.ZipFile(path) as archive:
            for name in sorted(n for n in archive.namelist() if n.startswith("ppt/theme/") and n.endswith(".xml")):
                root = ET.fromstring(archive.read(name))
                fonts = []
                for element in root.iter():
                    if element.tag.endswith("}latin") or element.tag.endswith("}ea") or element.tag.endswith("}cs"):
                        fonts.append({"part": name, "kind": element.tag.rsplit("}", 1)[-1], "typeface": element.attrib.get("typeface", "")})
                report["theme_fonts"].extend(fonts)
    except (zipfile.BadZipFile, ET.ParseError) as exc:
        report["theme_font_error"] = str(exc)
    report["scope"] = "Actual PPTX structure and stable IDs only; not a rendering, scientific, or aesthetic certification."
    return report


def delete_slide(prs: Any, slide: Any) -> None:
    for slide_id_element in list(prs.slides._sldIdLst):
        if int(slide_id_element.id) == slide.slide_id:
            rel_id = slide_id_element.rId
            prs.slides._sldIdLst.remove(slide_id_element)
            prs.part.drop_rel(rel_id)
            return
    raise SkillError("E_SLIDE_DELETE", "Could not locate slide relationship for requested deletion", "tool_failure", 3)


def clone_latent_placeholders(slide: Any, extra_elements: list[Any] | None = None) -> list[str]:
    api = require_pptx()
    latent = {api["PP_PLACEHOLDER"].DATE, api["PP_PLACEHOLDER"].FOOTER, api["PP_PLACEHOLDER"].SLIDE_NUMBER}
    existing = {ph.placeholder_format.idx for ph in slide.placeholders if ph.placeholder_format.type in latent}
    cloned = []
    sources = list(slide.slide_layout.placeholders)
    for ph in sources:
        if ph.placeholder_format.type in latent and ph.placeholder_format.idx not in existing:
            slide.shapes._spTree.insert_element_before(copy.deepcopy(ph.element), "p:extLst")
            existing.add(ph.placeholder_format.idx)
            cloned.append(ph.name)
    for element in extra_elements or []:
        idx = int(element.nvSpPr.nvPr.ph.idx) if element.nvSpPr.nvPr.ph is not None else -1
        if idx not in existing:
            slide.shapes._spTree.insert_element_before(copy.deepcopy(element), "p:extLst")
            existing.add(idx)
            cloned.append(f"template-slide-footer-{idx}")
    return cloned


def apply_font_to_paragraph(paragraph: Any, font: dict[str, Any], size_key: str, Pt: Any) -> None:
    for run in paragraph.runs:
        if font.get("name"):
            run.font.name = font["name"]
        if font.get(size_key):
            run.font.size = Pt(font[size_key])


def add_source_picture(slide: Any, item: dict[str, Any], visual_path: Path) -> dict[str, Any]:
    api = require_pptx()
    Image = require_pillow()
    bounds = item["visual"]["bounds_inches"]
    x = int(round(bounds["x"] * EMUS_PER_INCH))
    y = int(round(bounds["y"] * EMUS_PER_INCH))
    width = int(round(bounds["width"] * EMUS_PER_INCH))
    height = int(round(bounds["height"] * EMUS_PER_INCH))
    caption = item["visual"].get("caption", "")
    caption_height = int(round(0.62 * EMUS_PER_INCH)) if caption else 0
    image_box_height = height - caption_height - (int(round(0.04 * EMUS_PER_INCH)) if caption else 0)
    if image_box_height <= 0:
        raise SkillError("E_VISUAL_BOUNDS", f"{item['slide_id']}: no height remains for image after caption", "layout_issue")
    with Image.open(visual_path) as source:
        source.load()
        pixel_width, pixel_height = source.size
        if pixel_width < 1 or pixel_height < 1:
            raise SkillError("E_IMAGE_DECODE", f"{item['slide_id']}: image has zero dimensions", "tool_failure", 3)
        if source.mode not in ("RGB", "RGBA"):
            source = source.convert("RGBA" if "transparency" in source.info else "RGB")
        buffer = io.BytesIO()
        source.save(buffer, format="PNG")
    buffer.seek(0)
    scale = min(width / pixel_width, image_box_height / pixel_height)
    picture_width = max(1, int(round(pixel_width * scale)))
    picture_height = max(1, int(round(pixel_height * scale)))
    left = x + (width - picture_width) // 2
    top = y + (image_box_height - picture_height) // 2
    picture = slide.shapes.add_picture(buffer, left, top, width=picture_width, height=picture_height)
    picture.name = f"SRC_{item['slide_id']}_image"
    picture._element.nvPicPr.cNvPr.set("descr", item["visual"].get("alt_text", ""))
    if caption:
        caption_box = slide.shapes.add_textbox(x, y + height - caption_height, width, caption_height)
        caption_box.name = f"SRC_{item['slide_id']}_caption"
        caption_box.text_frame.text = caption
        caption_box.text_frame.word_wrap = True
        caption_box.text_frame.auto_size = api["MSO_AUTO_SIZE"].NONE
        font = item.get("font", {})
        for paragraph in caption_box.text_frame.paragraphs:
            apply_font_to_paragraph(paragraph, {"name": font.get("name"), "caption_size_pt": font.get("caption_size_pt", 12)}, "caption_size_pt", api["Pt"])
            for run in paragraph.runs:
                run.font.italic = True
    return {
        "source_path": str(visual_path),
        "source_sha256": sha256(visual_path),
        "source_pixel_size": [pixel_width, pixel_height],
        "embedded_bounds_emu": [left, top, picture_width, picture_height],
        "aspect_ratio_source": pixel_width / pixel_height,
        "aspect_ratio_embedded": picture_width / picture_height,
        "transcode": "Decoded source raster and encoded PNG without resampling or cropping; positioned with contain fit",
    }


def add_native_table(slide: Any, item: dict[str, Any]) -> dict[str, Any]:
    """Insert a real PowerPoint table, not a rasterized table or fake grid."""
    api = require_pptx()
    spec = item["table"]
    bounds = spec["bounds_inches"]
    x, y, width, height = [int(round(bounds[key] * EMUS_PER_INCH)) for key in ("x", "y", "width", "height")]
    caption = str(spec.get("caption", ""))
    caption_height = int(round(0.48 * EMUS_PER_INCH)) if caption else 0
    table_height = height - caption_height
    if table_height <= 0:
        raise SkillError("E_TABLE_BOUNDS", f"{item['slide_id']}: table caption leaves no table height", "layout_issue")
    rows, cols = len(spec["rows"]), len(spec["rows"][0])
    shape = slide.shapes.add_table(rows, cols, x, y, width, table_height)
    shape.name = f"SRC_{item['slide_id']}_table"
    for row in range(rows):
        for col in range(cols):
            cell = shape.table.cell(row, col)
            cell.text = str(spec["rows"][row][col])
            cell.text_frame.word_wrap = True
            cell.text_frame.auto_size = api["MSO_AUTO_SIZE"].NONE
            for paragraph in cell.text_frame.paragraphs:
                apply_font_to_paragraph(paragraph, {"name": item.get("font", {}).get("name"), "body_size_pt": item.get("font", {}).get("body_size_pt", 14)}, "body_size_pt", api["Pt"])
    if caption:
        box = slide.shapes.add_textbox(x, y + table_height, width, caption_height)
        box.name = f"SRC_{item['slide_id']}_table_caption"
        box.text_frame.text = caption
        box.text_frame.word_wrap = True
        box.text_frame.auto_size = api["MSO_AUTO_SIZE"].NONE
        for paragraph in box.text_frame.paragraphs:
            apply_font_to_paragraph(paragraph, {"name": item.get("font", {}).get("name"), "caption_size_pt": item.get("font", {}).get("caption_size_pt", 11)}, "caption_size_pt", api["Pt"])
    return {"shape_uid": shape_uid(slide, shape), "rows": rows, "columns": cols, "caption": caption, "native_editable": True, "source_table_evidence_ids": spec.get("evidence_ids", [])}


def populate_slide(slide: Any, item: dict[str, Any], context: dict[str, Any], extra_footer: list[Any] | None = None) -> dict[str, Any]:
    api = require_pptx()
    PP = api["PP_PLACEHOLDER"]
    replace = item["action"] == "replace"
    cloned_footer = clone_latent_placeholders(slide, extra_footer)
    title = slide.shapes.title
    if title is None:
        raise SkillError("E_TITLE_PLACEHOLDER", f"{item['slide_id']}: selected actual layout has no title placeholder; choose another layout", "missing_template")
    bullets = item.get("bullets", [])
    body = None
    if bullets:
        desired_idx = item.get("body_placeholder_idx")
        for ph in slide.placeholders:
            if ph == title or ph.placeholder_format.type in {PP.DATE, PP.FOOTER, PP.SLIDE_NUMBER}:
                continue
            if desired_idx is not None and ph.placeholder_format.idx != desired_idx:
                continue
            if desired_idx is not None or ph.placeholder_format.type in {PP.BODY, PP.OBJECT, PP.SUBTITLE}:
                body = ph
                break
        if body is None:
            raise SkillError("E_BODY_PLACEHOLDER", f"{item['slide_id']}: no matching body/content placeholder in actual layout", "missing_template")
    preserve_names = set(item.get("preserve_shape_names", []))
    existing_names = {shape.name for shape in slide.shapes}
    missing_preserved = sorted(preserve_names - existing_names)
    if missing_preserved:
        raise SkillError("E_PRESERVE_SHAPE", f"{item['slide_id']}: requested preserved shapes are absent: {missing_preserved}", "missing_template")
    keep_elements = {title._element}
    if body is not None:
        keep_elements.add(body._element)
    for shape in list(slide.shapes):
        latent = getattr(shape, "is_placeholder", False) and shape.placeholder_format.type in {PP.DATE, PP.FOOTER, PP.SLIDE_NUMBER}
        if shape.name in preserve_names or latent:
            keep_elements.add(shape._element)
    for shape in list(slide.shapes):
        if shape._element not in keep_elements:
            shape._element.getparent().remove(shape._element)
    title.text_frame.text = item["claim"]["text"]
    title.text_frame.word_wrap = True
    title.text_frame.auto_size = api["MSO_AUTO_SIZE"].NONE
    font = item.get("font", {})
    for paragraph in title.text_frame.paragraphs:
        apply_font_to_paragraph(paragraph, font, "title_size_pt", api["Pt"])
    if body is not None:
        if "body_bounds_inches" in item:
            b = item["body_bounds_inches"]
            body.left = int(round(b["x"] * EMUS_PER_INCH))
            body.top = int(round(b["y"] * EMUS_PER_INCH))
            body.width = int(round(b["width"] * EMUS_PER_INCH))
            body.height = int(round(b["height"] * EMUS_PER_INCH))
        frame = body.text_frame
        frame.clear()
        frame.word_wrap = True
        frame.auto_size = api["MSO_AUTO_SIZE"].NONE
        for index, bullet in enumerate(bullets):
            paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
            paragraph.text = bullet["text"]
            paragraph.level = bullet.get("level", 0)
            apply_font_to_paragraph(paragraph, font, "body_size_pt", api["Pt"])
    visual_record = None
    if "visual" in item:
        visual_record = add_source_picture(slide, item, context["resolved_visuals"][item["slide_id"]]["path"])
    table_record = add_native_table(slide, item) if "table" in item else None
    notes = item["speaker_notes"]
    caveats = notes["caveats"]
    if isinstance(caveats, list):
        caveats = "\n".join(f"- {entry}" for entry in caveats)
    notes_text = f"{notes['talk_track'].strip()}\n\nTransition: {notes['transition'].strip()}\n\nCaveats:\n{caveats}\n\nEvidence map key: {item['slide_id']}"
    try:
        frame = slide.notes_slide.notes_text_frame
        if frame is None:
            raise SkillError("E_NOTES_PLACEHOLDER", f"{item['slide_id']}: notes master has no notes text placeholder", "missing_template")
        frame.text = notes_text
    except SkillError:
        raise
    except Exception as exc:
        raise SkillError("E_NOTES_WRITE", f"{item['slide_id']}: cannot write speaker notes: {type(exc).__name__}: {exc}", "tool_failure", 3)
    return {
        "slide_id": item["slide_id"],
        "action": item["action"],
        "target_slide": item.get("target_slide"),
        "layout": slide.slide_layout.name,
        "cloned_footer_placeholders": cloned_footer,
        "replaced_existing_shapes": replace,
        "preserved_shape_names": sorted(preserve_names),
        "visual": visual_record,
        "table": table_record,
        "notes_characters": len(notes_text),
    }


def installed_font_families() -> dict[str, Any]:
    executable = shutil.which("fc-list")
    if not executable:
        return {"status": "unavailable", "families": [], "detail": "fc-list not found; font availability is unknown, not assumed"}
    try:
        proc = subprocess.run([executable, ":", "family"], capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "failed", "families": [], "detail": str(exc)}
    if proc.returncode != 0:
        return {"status": "failed", "families": [], "detail": proc.stderr.strip()}
    families = sorted({part.strip().lower() for line in proc.stdout.splitlines() for part in line.split(",") if part.strip()})
    return {"status": "available", "families": families, "executable": executable}


def estimate_text_overflow(slide: Any, shape: Any) -> dict[str, Any] | None:
    if not getattr(shape, "has_text_frame", False) or not shape.text.strip():
        return None
    bounds = shape_bounds(slide, shape)
    if not bounds:
        return {"shape": shape.name, "status": "unknown", "detail": "Effective bounds unavailable"}
    left, top, width, height = bounds
    frame = shape.text_frame
    margin_left = frame.margin_left or 0
    margin_right = frame.margin_right or 0
    margin_top = frame.margin_top or 0
    margin_bottom = frame.margin_bottom or 0
    usable_width = max(1, (width - margin_left - margin_right) / EMUS_PER_POINT)
    usable_height = max(1, (height - margin_top - margin_bottom) / EMUS_PER_POINT)
    is_title = getattr(shape, "is_placeholder", False) and "TITLE" in str(shape.placeholder_format.type)
    is_latent = getattr(shape, "is_placeholder", False) and any(token in str(shape.placeholder_format.type) for token in ("DATE", "FOOTER", "SLIDE_NUMBER"))
    required_height = 0.0
    total_lines = 0
    for paragraph in frame.paragraphs:
        sizes = [run.font.size.pt for run in paragraph.runs if run.font.size is not None]
        font_size = max(sizes) if sizes else (28.0 if is_title else (10.0 if is_latent else 18.0))
        text = paragraph.text or " "
        units = sum(1.0 if unicodedata.east_asian_width(char) in ("W", "F") else 0.55 for char in text)
        lines = max(1, math.ceil(units * font_size / usable_width))
        total_lines += lines
        required_height += lines * font_size * 1.20 + 2.0
    return {
        "shape": shape.name,
        "estimated_lines": total_lines,
        "estimated_required_height_pt": round(required_height, 2),
        "available_height_pt": round(usable_height, 2),
        "overflow_risk": required_height > usable_height + 1.0,
        "method": "Conservative glyph-width estimate; inherited fonts default to 28 pt title/18 pt body/10 pt footer-date-number. Not renderer metrics.",
    }


def audit_presentation(pptx_path: Path, context: dict[str, Any]) -> dict[str, Any]:
    api = require_pptx()
    prs = api["Presentation"](str(pptx_path))
    baseline_path = context["baseline_path"]
    baseline = api["Presentation"](str(baseline_path))
    plan = context["plan"]
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    def add(code: str, detail: str, severity: str = "error", slide: int | None = None) -> None:
        item = {"code": code, "detail": detail}
        if slide:
            item["slide"] = slide
        (errors if severity == "error" else warnings).append(item)

    if len(prs.slides) != plan["slide_count"]:
        add("E_SLIDE_COUNT", f"Actual {len(prs.slides)} != required {plan['slide_count']}")
    if (prs.slide_width, prs.slide_height) != (baseline.slide_width, baseline.slide_height):
        add("E_SLIDE_SIZE", "Output slide size differs from actual baseline")
    if len(prs.slide_masters) != len(baseline.slide_masters):
        add("E_MASTER_COUNT", f"Master count changed: {len(baseline.slide_masters)} -> {len(prs.slide_masters)}")
    prefixes = ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")
    before_parts = package_part_hashes(baseline_path, prefixes)
    after_parts = package_part_hashes(pptx_path, prefixes)
    changed_parts = sorted(name for name in before_parts.keys() & after_parts.keys() if before_parts[name] != after_parts[name])
    missing_parts = sorted(before_parts.keys() - after_parts.keys())
    added_parts = sorted(after_parts.keys() - before_parts.keys())
    added_structural = [name for name in added_parts if not name.startswith("ppt/theme/")]
    if changed_parts or missing_parts or added_structural:
        add("E_TEMPLATE_PARTS", f"Template master/layout/theme parts changed; changed={changed_parts}, missing={missing_parts}, added={added_parts}")
    elif added_parts:
        add("W_THEME_PART_ADDED", f"Original master/layout/theme parts are unchanged; auxiliary theme part(s) were added, typically with a notes master: {added_parts}", "warning")
    plan_by_id = {item["slide_id"]: item for item in plan["slides"] if item.get("action") in CONTENT_ACTIONS or item.get("action") == "retain"}
    overflow: list[dict[str, Any]] = []
    explicit_fonts: set[str] = set()
    picture_checks: list[dict[str, Any]] = []
    table_checks: list[dict[str, Any]] = []
    panel_alignment: list[dict[str, Any]] = []
    for mapped in context["mapping"]:
        final_index = mapped["final_slide"]
        if final_index > len(prs.slides):
            add("E_FINAL_MAP", f"Mapped slide {final_index} is absent")
            continue
        slide = prs.slides[final_index - 1]
        item = plan_by_id.get(mapped.get("plan_slide_id"))
        if item and item.get("action") in CONTENT_ACTIONS:
            if slide.shapes.title is None or not slide.shapes.title.text.strip():
                add("E_TITLE_PLACEHOLDER", f"Generated slide {final_index} lacks a populated title placeholder", slide=final_index)
            if item.get("action") in ("create", "append") and slide.slide_layout.name != item.get("layout"):
                add("E_LAYOUT", f"Slide uses {slide.slide_layout.name!r}, plan requires {item.get('layout')!r}", slide=final_index)
            if item.get("action") == "replace" and item.get("layout") and slide.slide_layout.name != item["layout"]:
                add("E_LAYOUT", f"Replacement slide layout changed unexpectedly to {slide.slide_layout.name!r}", slide=final_index)
            if not slide.has_notes_slide or slide.notes_slide.notes_text_frame is None or not slide.notes_slide.notes_text_frame.text.strip():
                add("E_NOTES_MISSING", "Generated slide has no speaker notes", slide=final_index)
            layout_latent = {ph.placeholder_format.type for ph in slide.slide_layout.placeholders}
            slide_latent = {ph.placeholder_format.type for ph in slide.placeholders}
            if api["PP_PLACEHOLDER"].FOOTER in layout_latent and api["PP_PLACEHOLDER"].FOOTER not in slide_latent:
                add("E_FOOTER", "Layout provides a footer placeholder but generated slide does not retain it", slide=final_index)
        if (item and item.get("action") == "retain") or mapped["action"] == "retain_unlisted":
            original_index = mapped.get("original_slide")
            if original_index and original_index <= len(baseline.slides):
                before = slide_fingerprint(baseline.slides[original_index - 1])
                after = slide_fingerprint(slide)
                if before != after:
                    add("E_UNRELATED_SLIDE", f"Retained original slide {original_index} differs structurally/textually after adaptation", slide=final_index)
        for shape in slide.shapes:
            bounds = shape_bounds(slide, shape)
            if bounds:
                left, top, width, height = bounds
                if left < 0 or top < 0 or width < 0 or height < 0 or left + width > prs.slide_width or top + height > prs.slide_height:
                    add("E_OUT_OF_BOUNDS", f"Shape {shape.name!r} exceeds slide boundaries", slide=final_index)
            estimate = estimate_text_overflow(slide, shape)
            if estimate:
                estimate["slide"] = final_index
                overflow.append(estimate)
                if estimate.get("overflow_risk"):
                    add("W_TEXT_OVERFLOW", f"Possible text overflow in {shape.name!r}: {estimate}", "warning", final_index)
                if len(shape.text) > 700:
                    add("W_TEXT_DENSITY", f"Shape {shape.name!r} contains {len(shape.text)} visible characters; review for paragraph dumping", "warning", final_index)
            if getattr(shape, "has_table", False):
                table = shape.table
                rows, cols = len(table.rows), len(table.columns)
                cell_records = []
                for row_index in range(rows):
                    row_height_pt = (table.rows[row_index].height or 0) / EMUS_PER_POINT
                    for col_index in range(cols):
                        cell = table.cell(row_index, col_index)
                        frame = cell.text_frame
                        usable_width = max(1.0, ((shape.width / cols) - (frame.margin_left or 0) - (frame.margin_right or 0)) / EMUS_PER_POINT)
                        sizes = [run.font.size.pt for p in frame.paragraphs for run in p.runs if run.font.size is not None]
                        for p in frame.paragraphs:
                            for run in p.runs:
                                if run.font.name:
                                    explicit_fonts.add(run.font.name)
                                if run.font.size and run.font.size.pt < 10:
                                    add("W_SMALL_FONT", f"Explicit {run.font.size.pt:g} pt table text in {shape.name!r} r{row_index}c{col_index}", "warning", final_index)
                        size = max(sizes) if sizes else 14.0
                        units = sum(1.0 if unicodedata.east_asian_width(char) in ("W", "F") else 0.55 for char in (cell.text or " "))
                        lines = max(1, math.ceil(units * size / usable_width))
                        required = lines * size * 1.2 + 2.0
                        risk = required > max(1.0, row_height_pt) + 1.0
                        cell_records.append({"row": row_index, "column": col_index, "characters": len(cell.text), "estimated_lines": lines, "overflow_risk": risk})
                        if risk:
                            add("W_TABLE_CELL_OVERFLOW", f"Table {shape.name!r} cell r{row_index}c{col_index} may overflow its row height; inspect the render", "warning", final_index)
                table_checks.append({"slide": final_index, "shape": shape.name, "shape_uid": shape_uid(slide, shape), "rows": rows, "columns": cols, "native_editable": True, "cells": cell_records})
            if getattr(shape, "has_text_frame", False):
                for paragraph in shape.text_frame.paragraphs:
                    for run in paragraph.runs:
                        if run.font.name:
                            explicit_fonts.add(run.font.name)
                        if run.font.size and run.font.size.pt < 12:
                            add("W_SMALL_FONT", f"Explicit {run.font.size.pt:g} pt text in {shape.name!r}; inspect legibility", "warning", final_index)
            if shape.shape_type == api["MSO_SHAPE_TYPE"].PICTURE:
                try:
                    Image = require_pillow()
                    with Image.open(io.BytesIO(shape.image.blob)) as image:
                        native_ratio = image.width / image.height
                    shape_ratio = shape.width / shape.height
                    difference = abs(shape_ratio - native_ratio) / native_ratio
                    record = {"slide": final_index, "shape": shape.name, "native_ratio": native_ratio, "shape_ratio": shape_ratio, "relative_difference": difference}
                    picture_checks.append(record)
                    if difference > 0.005:
                        add("E_IMAGE_ASPECT", f"Picture {shape.name!r} is distorted: {record}", slide=final_index)
                    if any(abs(getattr(shape, attr, 0.0)) > 1e-8 for attr in ("crop_left", "crop_right", "crop_top", "crop_bottom")):
                        add("W_IMAGE_CROP", f"Picture {shape.name!r} has cropping; verify it was source-authorized", "warning", final_index)
                except Exception as exc:
                    add("E_IMAGE_CHECK", f"Cannot verify picture {shape.name!r}: {type(exc).__name__}: {exc}", slide=final_index)
        # Detect only text/picture intersections; intentional background and master art are excluded.
        text_shapes = [s for s in slide.shapes if getattr(s, "has_text_frame", False) and s.text.strip() and shape_bounds(slide, s)]
        pictures = [s for s in slide.shapes if s.shape_type == api["MSO_SHAPE_TYPE"].PICTURE and shape_bounds(slide, s)]
        for text_shape in text_shapes:
            a = shape_bounds(slide, text_shape)
            for picture in pictures:
                b = shape_bounds(slide, picture)
                ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
                iy = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
                if ix * iy > 0.02 * min(a[2] * a[3], b[2] * b[3]):
                    add("W_TEXT_IMAGE_OVERLAP", f"Text {text_shape.name!r} overlaps picture {picture.name!r}", "warning", final_index)
        panels = [s for s in slide.shapes if shape_bounds(slide, s) and (s.shape_type == api["MSO_SHAPE_TYPE"].PICTURE or getattr(s, "has_table", False))]
        for first_index, first in enumerate(panels):
            for second in panels[first_index + 1:]:
                a, b = shape_bounds(slide, first), shape_bounds(slide, second)
                horizontal_overlap = min(a[0] + a[2], b[0] + b[2]) > max(a[0], b[0])
                vertical_overlap = min(a[1] + a[3], b[1] + b[3]) > max(a[1], b[1])
                near_top = 0.02 < abs(a[1] - b[1]) / EMUS_PER_INCH <= 0.15 and horizontal_overlap
                near_left = 0.02 < abs(a[0] - b[0]) / EMUS_PER_INCH <= 0.15 and vertical_overlap
                if near_top or near_left:
                    record = {"slide": final_index, "first": first.name, "second": second.name, "near_top_inches": round(abs(a[1] - b[1]) / EMUS_PER_INCH, 4), "near_left_inches": round(abs(a[0] - b[0]) / EMUS_PER_INCH, 4)}
                    panel_alignment.append(record)
                    add("W_PANEL_ALIGNMENT", f"Panels {first.name!r} and {second.name!r} are near- but not exactly aligned; inspect intended grid", "warning", final_index)
    font_report = installed_font_families()
    if font_report["status"] == "available":
        available = set(font_report["families"])
        for font in sorted(explicit_fonts):
            if font.lower() not in available:
                add("W_FONT_MISSING", f"Explicit font {font!r} was not listed by fc-list; substitution is possible", "warning")
    elif explicit_fonts:
        warnings.append({"code": "W_FONT_STATE_UNKNOWN", "detail": f"Cannot verify explicit fonts {sorted(explicit_fonts)}: {font_report.get('detail')}"})
    return {
        "schema_version": "1.0",
        "tool_version": TOOL_VERSION,
        "pptx": str(pptx_path),
        "pptx_sha256": sha256(pptx_path),
        "baseline": str(baseline_path),
        "baseline_sha256": sha256(baseline_path),
        "python_pptx_version": api["pptx"].__version__,
        "status": "fail" if errors else ("warning" if warnings else "pass"),
        "slide_count": len(prs.slides),
        "master_count": len(prs.slide_masters),
        "layout_count": sum(len(master.slide_layouts) for master in prs.slide_masters),
        "template_part_comparison": {"changed": changed_parts, "missing": missing_parts, "added": added_parts, "compared_prefixes": list(prefixes)},
        "errors": errors,
        "warnings": warnings,
        "text_fit_estimates": overflow,
        "picture_checks": picture_checks,
        "table_checks": table_checks,
        "panel_alignment": panel_alignment,
        "reference_checks": context.get("report", {}).get("quote_verification", {"requested": False, "status": "not_available"}),
        "explicit_fonts": sorted(explicit_fonts),
        "font_discovery": {k: v for k, v in font_report.items() if k != "families"},
        "final_slide_map": context["mapping"],
        "technical_scope": "Structural and deterministic risk checks only. Passing does not certify source fidelity, scientific correctness, visual quality, or renderer fidelity; inspect every rendered slide.",
    }


def attach_deck_identity(mapping: dict[str, Any], pptx_path: Path) -> dict[str, Any]:
    """Attach persistent IDs to a newly built evidence map after the save."""
    inspection = inspect_presentation(pptx_path)
    for slide_record in mapping.get("slides", []):
        index = slide_record.get("final_slide")
        if isinstance(index, int) and 1 <= index <= len(inspection["slides"]):
            actual = inspection["slides"][index - 1]
            slide_record["slide_uid"] = actual["slide_uid"]
            slide_record["shape_uids"] = [shape["shape_uid"] for shape in actual["shapes"]]
            slide_record["visible_shape_text"] = {shape["shape_uid"]: shape.get("text") for shape in actual["shapes"] if shape.get("text")}
            slide_record["actual_notes_sha256"] = actual["notes_sha256"]
    mapping["deck_inspection"] = {"path": str(pptx_path), "sha256": sha256(pptx_path), "id_addressing": inspection["id_addressing"]}
    return mapping


def build_deck(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan).resolve()
    output = Path(args.output).resolve()
    evidence_path = Path(args.evidence_map).resolve()
    audit_path = Path(args.audit).resolve()
    run_path = Path(args.run_record).resolve()
    original_copy = Path(args.original_copy).resolve() if args.original_copy else None
    targets = [output, evidence_path, audit_path, run_path] + ([original_copy] if original_copy else [])
    if len(set(targets)) != len(targets):
        raise SkillError("E_OUTPUT_PATH", "All output paths must be distinct")
    for path in targets:
        if path.exists():
            raise SkillError("E_OUTPUT_EXISTS", f"Refusing to overwrite versioned output: {path}")
    report, context = validate_plan(plan_path, Path(args.root).resolve() if args.root else None, args.verify_quotes, args.strict)
    if report["status"] == "fail":
        raise SkillError("E_PLAN_INVALID", "Plan validation failed: " + json.dumps(report["errors"], ensure_ascii=False))
    plan = context["plan"]
    if plan["mode"] == "adapt" and original_copy is None:
        raise SkillError("E_ORIGINAL_COPY", "Adapt mode requires --original-copy to preserve the actual starting deck")
    if plan["mode"] == "create" and original_copy is not None:
        raise SkillError("E_ORIGINAL_COPY", "--original-copy is only valid in adapt mode")
    api = require_pptx()
    baseline_path = context["baseline_path"]
    prs = api["Presentation"](str(baseline_path))
    original_slides = list(prs.slides)
    extra_footer: list[Any] = []
    if plan.get("footer_source_slide"):
        source_index = plan["footer_source_slide"]
        if source_index > len(original_slides):
            raise SkillError("E_FOOTER_SOURCE", "footer_source_slide exceeds baseline slide count", "missing_template")
        latent = {api["PP_PLACEHOLDER"].DATE, api["PP_PLACEHOLDER"].FOOTER, api["PP_PLACEHOLDER"].SLIDE_NUMBER}
        extra_footer = [copy.deepcopy(ph.element) for ph in original_slides[source_index - 1].placeholders if ph.placeholder_format.type in latent]
    operations: list[dict[str, Any]] = []
    if plan["mode"] == "create":
        for slide in list(prs.slides):
            delete_slide(prs, slide)
        operations.append({"operation": "remove_template_sample_slides", "count": len(original_slides), "detail": "Slide masters, layouts, theme, and footer-bearing layouts are retained"})
        for item in plan["slides"]:
            layout = next(layout for layout in prs.slide_layouts if layout.name == item["layout"])
            slide = prs.slides.add_slide(layout)
            operations.append(populate_slide(slide, item, context, extra_footer))
    else:
        if original_copy:
            original_copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(baseline_path, original_copy)
            if sha256(original_copy) != sha256(baseline_path):
                raise SkillError("E_ORIGINAL_COPY", "Original starting-deck copy does not hash-match the input", "tool_failure", 3)
        for item in plan["slides"]:
            action = item["action"]
            if action in ("replace", "retain"):
                slide = original_slides[item["target_slide"] - 1]
                if action == "replace":
                    if item.get("layout") and slide.slide_layout.name != item["layout"]:
                        raise SkillError("E_LAYOUT_CHANGE", f"{item['slide_id']}: in-place replacement cannot change layout; choose the matching actual layout", "missing_template")
                    operations.append(populate_slide(slide, item, context, extra_footer))
                else:
                    operations.append({"slide_id": item["slide_id"], "action": "retain", "target_slide": item["target_slide"], "detail": "No slide or notes content changed"})
            elif action == "delete":
                operations.append({"slide_id": item["slide_id"], "action": "delete", "target_slide": item["target_slide"]})
        for item in sorted((x for x in plan["slides"] if x["action"] == "delete"), key=lambda x: x["target_slide"], reverse=True):
            delete_slide(prs, original_slides[item["target_slide"] - 1])
        for item in plan["slides"]:
            if item["action"] == "append":
                layout = next(layout for layout in prs.slide_layouts if layout.name == item["layout"])
                slide = prs.slides.add_slide(layout)
                operations.append(populate_slide(slide, item, context, extra_footer))
        listed_targets = {item["target_slide"] for item in plan["slides"] if item["action"] in TARGET_ACTIONS}
        for index in range(1, len(original_slides) + 1):
            if index not in listed_targets:
                operations.append({"slide_id": f"unmodified-original-{index:03d}", "action": "retain_unlisted", "target_slide": index, "detail": "Unrelated original slide retained"})
    output.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(output))
    if not output.is_file() or sha256(output) == sha256(baseline_path) and plan["mode"] == "create":
        raise SkillError("E_PPTX_WRITE", "PPTX was not written as a distinct output", "tool_failure", 3)
    audit = audit_presentation(output, context)
    write_json(audit_path, audit, overwrite=False)
    mapping = evidence_map(context)
    mapping["pptx"] = {"path": str(output), "sha256": sha256(output)}
    mapping["base_version"] = baseline_path.stem
    mapping["output_version"] = output.stem
    mapping = attach_deck_identity(mapping, output)
    mapping["structural_audit"] = {"path": str(audit_path), "status": audit["status"]}
    write_json(evidence_path, mapping, overwrite=False)
    artifacts = [
        {"kind": "editable_pptx", "path": str(output)},
        {"kind": "evidence_map", "path": str(evidence_path)},
        {"kind": "structural_audit", "path": str(audit_path)},
    ]
    if original_copy:
        artifacts.append({"kind": "original_pptx", "path": str(original_copy)})
    for artifact in artifacts:
        artifact["sha256"] = sha256(Path(artifact["path"]))
        artifact["bytes"] = Path(artifact["path"]).stat().st_size
    uncertainties = [{"type": ("font_issue" if "FONT" in w["code"] else "layout_issue") if w["code"].startswith("W_") else "other", "detail": w["detail"]} for w in audit["warnings"]]
    uncertainties.extend({"type": "ambiguous_claim" if e["category"] == "ambiguous_claim" else e["category"], "detail": e["detail"]} for e in report["warnings"])
    run = {
        "run_schema": RUN_SCHEMA,
        "kind": "build",
        "tool_version": TOOL_VERSION,
        "status": "complete" if audit["status"] != "fail" else "partial",
        "case_id": plan["case_id"],
        "base_version": baseline_path.stem,
        "output_version": output.stem,
        "software": {"python": sys.version.split()[0], "python_pptx": api["pptx"].__version__},
        "plan": {"path": str(plan_path), "sha256": sha256(plan_path)},
        "baseline": {"path": str(baseline_path), "sha256": sha256(baseline_path), "mode": plan["mode"]},
        "pptx": {"path": str(output), "sha256": sha256(output), "slide_count": len(prs.slides)},
        "artifacts": artifacts,
        "sources": context["source_records"],
        "operations": operations,
        "changes": [{"operation": "versioned_build", "detail": f"Created {output.name} from actual {plan['mode']} baseline; prior files were not overwritten"}],
        "uncertainties": uncertainties,
        "checks": [{"check": "structural_audit", "status": audit["status"]}, {"check": "quote_verification", "status": report["quote_verification"]}],
        "quote_verification": report["quote_verification"],
        "audit_errors": audit["errors"],
        "technical_scope": "A successful build is not a scientific or visual-quality certification.",
    }
    write_json(run_path, run, overwrite=False)
    print(json.dumps({"pptx": str(output), "audit": audit["status"], "run_record": str(run_path)}, ensure_ascii=False))
    return 0 if audit["status"] != "fail" else 5


LEDGER_CONTENT_ACTIONS = {"set_text", "set_notes", "set_cell_text", "replace_source_image", "add_textbox", "add_table", "add_source_image"}
LEDGER_SHAPE_ACTIONS = {"set_text", "move_resize", "set_cell_text", "replace_source_image", "delete_shape", "retain_shape"}
LEDGER_ADD_ACTIONS = {"add_textbox", "add_table", "add_source_image"}
LEDGER_ACTIONS = LEDGER_CONTENT_ACTIONS | LEDGER_SHAPE_ACTIONS | LEDGER_ADD_ACTIONS


def validate_ledger(ledger_path: Path, root: Path | None, verify_quotes: bool, strict: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
    """Preflight a stable-ID edit ledger without changing the base deck."""
    ledger_path = ledger_path.resolve()
    ledger = load_json(ledger_path)
    if not isinstance(ledger, dict):
        raise SkillError("E_LEDGER_ROOT", "Edit ledger root must be an object")
    base = root.resolve() if root else ledger_path.parent
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    quote_records: dict[str, dict[str, Any]] = {}
    resolved_visuals: dict[str, dict[str, Any]] = {}

    def issue(code: str, detail: str, category: str = "input", severity: str = "error", op_id: str | None = None) -> None:
        item = {"code": code, "category": category, "detail": detail}
        if op_id:
            item["op_id"] = op_id
        (errors if severity == "error" else warnings).append(item)

    if ledger.get("schema_version") != "1.0":
        issue("E_SCHEMA_VERSION", "Edit ledger schema_version must be '1.0'")
    case_id = ledger.get("case_id")
    if not isinstance(case_id, str) or not case_id:
        issue("E_CASE_ID", "Ledger case_id must match actual case.json", "contract_issue")
    if not isinstance(ledger.get("output_version"), str) or not ledger.get("output_version", "").strip():
        issue("E_OUTPUT_VERSION", "A new output_version is required")
    if ledger.get("base_version") == ledger.get("output_version"):
        issue("E_OUTPUT_VERSION", "output_version must differ from base_version")
    base_path_value = ledger.get("base_pptx")
    base_path = resolve_path(base_path_value, base) if isinstance(base_path_value, str) and base_path_value else None
    if base_path is None:
        issue("E_BASE_PATH", "base_pptx is required", "missing_template")
    elif not base_path.is_file():
        issue("E_BASE_NOT_FOUND", f"Base PPTX is missing: {base_path}", "missing_template")
    elif ledger.get("base_sha256") != sha256(base_path):
        issue("E_BASE_HASH", f"Wrong-base edit prevented: ledger SHA-256 {ledger.get('base_sha256')} != actual {sha256(base_path)}", "missing_template")

    sources: dict[str, dict[str, Any]] = {}
    source_records: list[dict[str, Any]] = []
    raw_sources = ledger.get("sources", [])
    if not isinstance(raw_sources, list):
        issue("E_SOURCES", "sources must be an array", "missing_source")
        raw_sources = []
    for raw in raw_sources:
        if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
            issue("E_SOURCE_RECORD", "Every source needs a stable string id", "missing_source")
            continue
        source = copy.deepcopy(raw)
        source_id = source["id"]
        if source_id in sources:
            issue("E_SOURCE_ID", f"Duplicate source id: {source_id}", "missing_source")
            continue
        path_value = source.get("path")
        if not isinstance(path_value, str) or not path_value:
            issue("E_SOURCE_PATH", f"Source {source_id} has no path", "missing_source")
            continue
        path = resolve_path(path_value, base)
        source["_resolved_path"] = path
        if not path.is_file():
            issue("E_SOURCE_NOT_FOUND", f"Source {source_id} is missing: {path}", "missing_source")
        else:
            actual = sha256(path)
            source["actual_sha256"] = actual
            if source.get("sha256") != actual:
                issue("E_SOURCE_HASH", f"Source {source_id} SHA-256 differs from ledger", "missing_source")
            source_records.append({k: v for k, v in source.items() if not k.startswith("_")} | {"resolved_path": str(path)})
        sources[source_id] = source

    evidence: dict[str, dict[str, Any]] = {}
    raw_evidence = ledger.get("evidence", [])
    if not isinstance(raw_evidence, list):
        issue("E_EVIDENCE", "evidence must be an array", "missing_source")
        raw_evidence = []
    for ev in raw_evidence:
        if not isinstance(ev, dict) or not isinstance(ev.get("id"), str):
            issue("E_EVIDENCE_RECORD", "Every evidence object needs a stable id", "missing_source")
            continue
        ev_id = ev["id"]
        if ev_id in evidence:
            issue("E_EVIDENCE_ID", f"Duplicate evidence id {ev_id}", "missing_source")
            continue
        evidence[ev_id] = ev
        source = sources.get(ev.get("source_id"))
        if source is None:
            issue("E_SOURCE_REFERENCE", f"Evidence {ev_id} has unknown source_id", "missing_source")
        if not isinstance(ev.get("source_text"), str) or len(ev.get("source_text", "").strip()) < 5:
            issue("E_SOURCE_TEXT", f"Evidence {ev_id} needs contiguous source_text", "missing_source")
        if ev.get("strength") not in STRENGTH:
            issue("E_EVIDENCE_STRENGTH", f"Evidence {ev_id} has invalid strength", "ambiguous_claim")
        locator = ev.get("locator")
        if not isinstance(locator, dict):
            issue("E_LOCATOR", f"Evidence {ev_id} needs locator object", "missing_source")
            locator = {}
        if not any(locator.get(k) for k in ("section", "figure", "table", "equation", "data_cell")):
            issue("E_LOCATOR_GRANULARITY", f"Evidence {ev_id} needs section/figure/table/equation/data_cell detail", "missing_source")
        if source:
            source_path: Path = source["_resolved_path"]
            if (source.get("kind") == "paper_pdf" or source_path.suffix.lower() == ".pdf") and not isinstance(locator.get("pdf_page"), int):
                issue("E_PDF_PAGE", f"Evidence {ev_id} needs exact 1-based pdf_page", "missing_source")
            if source_path.suffix.lower() in TEXT_SUFFIXES and "lines" not in locator:
                issue("E_TEXT_LINES", f"Evidence {ev_id} needs exact source line/range", "missing_source")
            if verify_quotes and source_path.is_file() and isinstance(ev.get("source_text"), str):
                verification = verify_quote(source, locator, ev["source_text"])
                quote_records[ev_id] = verification
                if verification["status"] != "verified":
                    code = "E_QUOTE_MISMATCH" if verification["status"] == "mismatch" else "E_QUOTE_VERIFY"
                    category = "ambiguous_claim" if verification["status"] == "mismatch" else "tool_failure"
                    issue(code, f"Evidence {ev_id}: {verification['detail']}", category)

    base_prs = None
    slide_width_in = slide_height_in = 0.0
    if base_path is not None and base_path.is_file():
        try:
            api = require_pptx()
            base_prs = api["Presentation"](str(base_path))
            slide_width_in = base_prs.slide_width / EMUS_PER_INCH
            slide_height_in = base_prs.slide_height / EMUS_PER_INCH
        except SkillError:
            raise
        except Exception as exc:
            issue("E_BASE_OPEN", f"Cannot open base PPTX: {type(exc).__name__}: {exc}", "tool_failure")
            base_prs = None

    base_evidence = None
    base_evidence_path = ledger.get("base_evidence_map")
    if base_evidence_path:
        resolved_map = resolve_path(base_evidence_path, base)
        if not resolved_map.is_file():
            issue("E_BASE_EVIDENCE_NOT_FOUND", f"Base evidence map is missing: {resolved_map}", "missing_source")
        else:
            try:
                base_evidence = load_json(resolved_map)
                if base_path is not None and base_evidence.get("pptx", {}).get("sha256") != sha256(base_path):
                    issue("E_BASE_EVIDENCE_HASH", "Base evidence map belongs to a different PPTX; wrong-base edit prevented", "missing_template")
                base_evidence["_resolved_path"] = resolved_map
            except SkillError:
                raise
            except Exception as exc:
                issue("E_BASE_EVIDENCE", f"Cannot read base evidence map: {type(exc).__name__}: {exc}", "tool_failure")

    operations = ledger.get("operations")
    if not isinstance(operations, list) or not operations:
        issue("E_OPERATIONS", "operations must be a nonempty array")
        operations = []
    op_ids: set[str] = set()
    addressed_shapes: set[str] = set()
    for op in operations:
        if not isinstance(op, dict):
            issue("E_OPERATION", "Every operation must be an object")
            continue
        op_id = op.get("op_id")
        if not isinstance(op_id, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", op_id):
            issue("E_OP_ID", f"Invalid op_id: {op_id!r}")
            op_id = f"invalid-{len(op_ids) + 1}"
        if op_id in op_ids:
            issue("E_OP_ID", f"Duplicate op_id {op_id}", op_id=op_id)
        op_ids.add(op_id)
        action = op.get("action")
        if action not in LEDGER_ACTIONS:
            issue("E_ACTION", f"Unsupported edit action {action!r}", op_id=op_id)
            continue
        if not isinstance(op.get("reason"), str) or not op.get("reason", "").strip():
            issue("E_REASON", f"{op_id}: reason is required for audit/rollback", op_id=op_id)
        slide = None
        try:
            if base_prs is not None:
                slide = find_slide(base_prs, op.get("slide_uid", ""))
        except SkillError as exc:
            issue(exc.code, str(exc), exc.category, op_id=op_id)
        shape = None
        if action in LEDGER_SHAPE_ACTIONS:
            try:
                if slide is not None:
                    shape = find_shape(slide, op.get("shape_uid", ""))
            except SkillError as exc:
                issue(exc.code, str(exc), exc.category, op_id=op_id)
            shape_key = op.get("shape_uid")
            if isinstance(shape_key, str):
                if shape_key in addressed_shapes:
                    issue("E_DUPLICATE_TARGET", f"{op_id}: shape {shape_key} is addressed more than once; use separate rounds", op_id=op_id)
                addressed_shapes.add(shape_key)
            if shape is not None:
                actual_hash = shape_state(slide, shape)["shape_sha256"]
                if op.get("expected_shape_sha256") != actual_hash:
                    issue("E_SHAPE_PRECONDITION", f"{op_id}: expected_shape_sha256 does not match actual base shape; refresh inspect output", "missing_template", op_id=op_id)
                if action == "set_text" and not getattr(shape, "has_text_frame", False):
                    issue("E_TEXT_TARGET", f"{op_id}: target is not a text-capable shape", op_id=op_id)
                if action == "set_cell_text" and not getattr(shape, "has_table", False):
                    issue("E_TABLE_TARGET", f"{op_id}: target is not a native table", op_id=op_id)
                if action == "replace_source_image" and shape.shape_type != 13:
                    issue("E_IMAGE_TARGET", f"{op_id}: target is not a picture", op_id=op_id)
        if action == "set_notes":
            if slide is not None and op.get("expected_notes_sha256") != notes_sha256(slide):
                issue("E_NOTES_PRECONDITION", f"{op_id}: expected_notes_sha256 does not match base notes", "missing_template", op_id=op_id)
            if not isinstance(op.get("text"), str) or len(op.get("text", "").strip()) < 20:
                issue("E_NOTES", f"{op_id}: substantive notes text (at least 20 characters) is required", op_id=op_id)
        if action in {"set_text", "add_textbox", "set_cell_text"} and (not isinstance(op.get("text"), str) or not op.get("text", "").strip()):
            issue("E_TEXT", f"{op_id}: nonempty text is required", op_id=op_id)
        if action == "set_cell_text" and shape is not None:
            table = shape.table
            row, col = op.get("row"), op.get("column")
            if not isinstance(row, int) or not isinstance(col, int) or row < 0 or col < 0 or row >= len(table.rows) or col >= len(table.columns):
                issue("E_CELL", f"{op_id}: row/column must address an existing zero-based table cell", op_id=op_id)
        if action in {"move_resize", "add_textbox", "add_table"} and not valid_bounds(op.get("bounds_inches"), slide_width_in, slide_height_in):
            issue("E_BOUNDS", f"{op_id}: explicit bounds_inches must fit the actual slide", "layout_issue", op_id=op_id)
        if action == "add_table":
            rows = op.get("rows")
            if not isinstance(rows, list) or not (1 <= len(rows) <= 20) or any(not isinstance(row, list) or not (1 <= len(row) <= 8) for row in rows):
                issue("E_TABLE_ROWS", f"{op_id}: add_table requires 1-20 rows and 1-8 columns", op_id=op_id)
            elif any(len(row) != len(rows[0]) or any(not isinstance(cell, str) for cell in row) for row in rows):
                issue("E_TABLE_CELLS", f"{op_id}: table rows must have equal length and text cells", op_id=op_id)
        links: list[dict[str, Any]] = []
        if action in LEDGER_CONTENT_ACTIONS:
            ids = op.get("evidence_ids")
            if not isinstance(ids, list) or not ids:
                issue("E_EVIDENCE_LINK", f"{op_id}: nonempty evidence_ids required for factual content", "missing_source", op_id=op_id)
                ids = []
            for ev_id in ids:
                if ev_id not in evidence:
                    issue("E_EVIDENCE_LINK", f"{op_id}: unknown evidence id {ev_id!r}", "missing_source", op_id=op_id)
                else:
                    links.append(evidence[ev_id])
            if op.get("strength") not in STRENGTH:
                issue("E_CLAIM_STRENGTH", f"{op_id}: valid strength is required", "ambiguous_claim", op_id=op_id)
            elif max((STRENGTH.get(ev.get("strength"), -1) for ev in links), default=-1) < STRENGTH[op["strength"]]:
                issue("E_OVERCLAIM", f"{op_id}: content strength exceeds linked evidence", "ambiguous_claim", op_id=op_id)
            texts: list[str] = []
            if isinstance(op.get("text"), str):
                texts.append(op["text"])
            if action == "add_table":
                texts.extend(str(cell) for row in op.get("rows", []) for cell in row)
                texts.append(str(op.get("caption", "")))
            if action in {"add_source_image", "replace_source_image"}:
                texts.append(str(op.get("visual", {}).get("caption", "")))
            for text in texts:
                missing = check_numeric_provenance(text, [ev.get("source_text", "") for ev in links])
                if missing:
                    issue("E_NUMERIC_PROVENANCE", f"{op_id}: literal numbers/units absent from linked quotes: {missing}", "ambiguous_claim", op_id=op_id)
        if action in {"add_source_image", "replace_source_image"}:
            visual = op.get("visual")
            if not isinstance(visual, dict):
                issue("E_VISUAL", f"{op_id}: visual object is required", "missing_source", op_id=op_id)
                visual = {}
            if visual.get("kind") != "source_image":
                issue("E_VISUAL_KIND", f"{op_id}: only real source_image visuals are accepted; generated/placeholder charts are forbidden", "ambiguous_claim", op_id=op_id)
            if not isinstance(visual.get("alt_text"), str) or len(visual.get("alt_text", "").strip()) < 3:
                issue("E_ALT_TEXT", f"{op_id}: meaningful source-image alt_text is required", op_id=op_id)
            if not isinstance(visual.get("evidence_ids"), list) or not visual.get("evidence_ids"):
                issue("E_EVIDENCE_LINK", f"{op_id}: visual.evidence_ids must be nonempty", "missing_source", op_id=op_id)
            path_value = visual.get("path")
            visual_path = resolve_path(path_value, base) if isinstance(path_value, str) and path_value else base / "__missing_visual__"
            resolved_visuals[op_id] = {"path": visual_path}
            if not visual_path.is_file():
                issue("E_VISUAL_NOT_FOUND", f"{op_id}: source image missing: {visual_path}", "missing_source", op_id=op_id)
            else:
                actual = sha256(visual_path)
                resolved_visuals[op_id]["actual_sha256"] = actual
                if visual.get("sha256") != actual:
                    issue("E_VISUAL_HASH", f"{op_id}: source image hash differs", "missing_source", op_id=op_id)
                try:
                    Image = require_pillow()
                    with Image.open(visual_path) as image:
                        if getattr(image, "n_frames", 1) != 1:
                            issue("E_ANIMATED_IMAGE", f"{op_id}: multi-frame images are not accepted", op_id=op_id)
                        resolved_visuals[op_id]["pixel_size"] = [image.width, image.height]
                except SkillError:
                    raise
                except Exception as exc:
                    issue("E_IMAGE_DECODE", f"{op_id}: cannot decode source image: {type(exc).__name__}: {exc}", "tool_failure", op_id=op_id)
            if visual.get("source_id") not in sources:
                issue("E_VISUAL_SOURCE", f"{op_id}: visual source_id is unknown", "missing_source", op_id=op_id)
            if not valid_bounds(visual.get("bounds_inches"), slide_width_in, slide_height_in):
                issue("E_BOUNDS", f"{op_id}: visual bounds_inches must fit actual slide", "layout_issue", op_id=op_id)
            if not any(ev.get("locator", {}).get(k) for ev in links for k in ("figure", "table", "data_cell")):
                issue("E_VISUAL_LOCATOR", f"{op_id}: visual evidence must identify figure/table/data_cell", "missing_source", op_id=op_id)
        if action == "add_textbox" and not isinstance(op.get("shape_name", ""), str):
            issue("E_SHAPE_NAME", f"{op_id}: shape_name must be a string", op_id=op_id)
    for raw_issue in ledger.get("issues", []):
        if isinstance(raw_issue, dict) and raw_issue.get("status") == "open" and raw_issue.get("severity") == "error":
            issue("E_OPEN_LEDGER_ISSUE", f"Open error {raw_issue.get('id')}: {raw_issue.get('detail')}", raw_issue.get("type", "other"))
    if strict and warnings:
        issue("E_STRICT_WARNINGS", f"Strict mode rejects {len(warnings)} warning(s)")
    report = {
        "schema_version": LEDGER_SCHEMA,
        "tool_version": TOOL_VERSION,
        "ledger_path": str(ledger_path),
        "ledger_sha256": sha256(ledger_path),
        "status": "fail" if errors else ("warning" if warnings else "pass"),
        "errors": errors,
        "warnings": warnings,
        "quote_verification": {
            "requested": verify_quotes,
            "verified": sum(1 for q in quote_records.values() if q["status"] == "verified"),
            "failed": sum(1 for q in quote_records.values() if q["status"] != "verified"),
            "records": quote_records,
        },
        "base": {"path": str(base_path) if base_path else None, "sha256": sha256(base_path) if base_path and base_path.is_file() else None, "slide_count": len(base_prs.slides) if base_prs is not None else 0},
        "sources": source_records,
        "technical_scope": "Stable-ID, precondition, provenance, and timing-free edit checks only; visual/scientific review remains mandatory.",
    }
    context = {"ledger": ledger, "ledger_path": ledger_path, "base": base, "base_path": base_path, "base_prs": base_prs, "sources": sources, "source_records": source_records, "evidence": evidence, "resolved_visuals": resolved_visuals, "base_evidence": base_evidence, "report": report, "slide_width_in": slide_width_in, "slide_height_in": slide_height_in}
    return report, context


def set_shape_text(shape: Any, text: str, font: dict[str, Any] | None = None) -> None:
    api = require_pptx()
    if not getattr(shape, "has_text_frame", False):
        raise SkillError("E_TEXT_TARGET", f"Shape {shape.name!r} has no editable text frame", "missing_template")
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.auto_size = api["MSO_AUTO_SIZE"].NONE
    for index, line in enumerate(text.split("\n")):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.text = line
        apply_font_to_paragraph(paragraph, {"name": (font or {}).get("name"), "body_size_pt": (font or {}).get("size_pt")}, "body_size_pt", api["Pt"])


def apply_edit_operation(prs: Any, op: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """Apply one preflighted operation and return before/after IDs and hashes."""
    api = require_pptx()
    slide = find_slide(prs, op["slide_uid"])
    action = op["action"]
    before = slide_state(slide)
    record: dict[str, Any] = {"op_id": op["op_id"], "action": action, "slide_uid": op["slide_uid"], "reason": op.get("reason"), "before_slide_sha256": before["slide_sha256"]}
    if action in LEDGER_SHAPE_ACTIONS:
        shape = find_shape(slide, op["shape_uid"])
        record["shape_uid"] = op["shape_uid"]
        record["before_shape_sha256"] = shape_state(slide, shape)["shape_sha256"]
    if action == "set_text":
        set_shape_text(find_shape(slide, op["shape_uid"]), op["text"], op.get("font"))
    elif action == "set_notes":
        frame = slide.notes_slide.notes_text_frame
        if frame is None:
            raise SkillError("E_NOTES_PLACEHOLDER", f"{op['op_id']}: notes text placeholder is unavailable", "missing_template")
        frame.text = op["text"].strip() + f"\n\nEdit ledger key: {op['op_id']}"
    elif action == "move_resize":
        shape = find_shape(slide, op["shape_uid"])
        b = op["bounds_inches"]
        shape.left, shape.top = int(round(b["x"] * EMUS_PER_INCH)), int(round(b["y"] * EMUS_PER_INCH))
        shape.width, shape.height = int(round(b["width"] * EMUS_PER_INCH)), int(round(b["height"] * EMUS_PER_INCH))
    elif action == "set_cell_text":
        shape = find_shape(slide, op["shape_uid"])
        shape.table.cell(op["row"], op["column"]).text = op["text"]
    elif action == "delete_shape":
        shape = find_shape(slide, op["shape_uid"])
        shape._element.getparent().remove(shape._element)
    elif action == "retain_shape":
        pass
    elif action == "add_textbox":
        b = op["bounds_inches"]
        shape = slide.shapes.add_textbox(*[int(round(b[key] * EMUS_PER_INCH)) for key in ("x", "y", "width", "height")])
        shape.name = op.get("shape_name") or f"EDIT_{op['op_id']}_text"
        set_shape_text(shape, op["text"], op.get("font"))
        if op.get("alt_text"):
            shape._element.nvSpPr.cNvPr.set("descr", op["alt_text"])
        record["new_shape_uid"] = shape_uid(slide, shape)
    elif action == "add_table":
        table_item = {"slide_id": op["op_id"], "table": {"rows": op["rows"], "bounds_inches": op["bounds_inches"], "caption": op.get("caption", ""), "evidence_ids": op.get("evidence_ids", [])}, "font": op.get("font", {})}
        record["table"] = add_native_table(slide, table_item)
        record["new_shape_uid"] = record["table"]["shape_uid"]
    elif action in {"add_source_image", "replace_source_image"}:
        visual = copy.deepcopy(op["visual"])
        visual_item = {"slide_id": op["op_id"], "visual": visual, "font": op.get("font", {})}
        visual_record = add_source_picture(slide, visual_item, context["resolved_visuals"][op["op_id"]]["path"])
        new_picture = next(shape for shape in slide.shapes if shape.name == f"SRC_{op['op_id']}_image")
        if action == "replace_source_image":
            old = find_shape(slide, op["shape_uid"])
            new_picture.name = old.name
            new_picture._element.nvPicPr.cNvPr.set("id", str(old.shape_id))
            old._element.addprevious(new_picture._element)
            old._element.getparent().remove(old._element)
            record["shape_uid"] = shape_uid(slide, new_picture)
        else:
            record["new_shape_uid"] = shape_uid(slide, new_picture)
        record["visual"] = visual_record
    else:
        raise SkillError("E_ACTION", f"Unsupported operation {action}", "input")
    after = slide_state(slide)
    record["after_slide_sha256"] = after["slide_sha256"]
    if action == "retain_shape" and record["before_shape_sha256"] != shape_state(slide, find_shape(slide, op["shape_uid"]))["shape_sha256"]:
        raise SkillError("E_RETAIN_SHAPE", f"{op['op_id']}: explicitly retained shape changed unexpectedly", "tool_failure", 3)
    if action in LEDGER_SHAPE_ACTIONS and action != "delete_shape":
        try:
            record["after_shape_sha256"] = shape_state(slide, find_shape(slide, op["shape_uid"]))["shape_sha256"]
        except SkillError:
            record["after_shape_sha256"] = None
    return record


def edited_evidence_map(context: dict[str, Any], output: Path, applied: list[dict[str, Any]], quote_report: dict[str, Any]) -> dict[str, Any]:
    ledger = context["ledger"]
    base_map = context.get("base_evidence") or {}
    inspection = inspect_presentation(output)
    ops_by_slide: dict[str, list[dict[str, Any]]] = {}
    for op, result in zip(ledger.get("operations", []), applied):
        enriched = copy.deepcopy(op)
        enriched["result"] = result
        enriched["evidence_objects"] = [copy.deepcopy(context["evidence"][ev_id]) for ev_id in op.get("evidence_ids", []) if ev_id in context["evidence"]]
        ops_by_slide.setdefault(op["slide_uid"], []).append(enriched)
    prior_slides = base_map.get("slides", []) if isinstance(base_map, dict) else []
    prior_by_uid = {item.get("slide_uid"): item for item in prior_slides if item.get("slide_uid")}
    prior_by_index = {item.get("final_slide"): item for item in prior_slides if isinstance(item.get("final_slide"), int)}
    slides = []
    for actual in inspection["slides"]:
        uid = actual["slide_uid"]
        prior = prior_by_uid.get(uid) or prior_by_index.get(actual["slide"])
        operations = ops_by_slide.get(uid, [])
        record = copy.deepcopy(prior) if prior and not operations else {}
        record.update({"slide_uid": uid, "final_slide": actual["slide"], "layout": actual["layout"], "actual_shape_text": {shape["shape_uid"]: shape.get("text") for shape in actual["shapes"] if shape.get("text")}, "actual_notes": actual["notes"], "actual_slide_sha256": actual["slide_sha256"]})
        if operations:
            record["operations"] = operations
            record["prior_mapping"] = {key: copy.deepcopy(prior[key]) for key in ("slide_id", "slide_uid", "final_slide", "stage", "claim", "evidence", "operations") if prior and key in prior} if prior else None
            previous_evidence = prior.get("evidence", []) if prior and isinstance(prior.get("evidence"), list) else []
            record["evidence"] = unique_dicts(copy.deepcopy(previous_evidence) + [ev for op in operations for ev in op["evidence_objects"]])
            title_shape = next((shape for shape in actual["shapes"] if shape.get("placeholder_type") and "TITLE" in str(shape.get("placeholder_type")) and shape.get("text")), None)
            title_text = title_shape.get("text") if title_shape else None
            title_ops = [op for op in operations if op.get("action") == "set_text" and title_shape and op.get("shape_uid") == title_shape.get("shape_uid")]
            if title_ops:
                record["claim"] = {"text": title_text, "strength": title_ops[-1].get("strength"), "evidence_ids": title_ops[-1].get("evidence_ids", [])}
            elif prior:
                record["claim"] = copy.deepcopy(prior.get("claim"))
            else:
                record["claim"] = None
            record["review_required"] = "Review the edited slide as a whole: one claim, retained context, exact references, and visual quality are not inferred by this operation map."
        elif not prior:
            record.update({"claim": None, "evidence": [], "review_required": "No base evidence mapping was supplied for this retained slide; do not infer scientific content from its filename or shape text."})
        slides.append(record)
    inherited = base_map.get("validation", {}).get("quote_verification", {}) if isinstance(base_map, dict) else {}
    combined_quotes = {
        "requested": bool(quote_report.get("requested") or inherited.get("requested")),
        "verified": int(quote_report.get("verified", 0)) + int(inherited.get("verified", 0)),
        "failed": int(quote_report.get("failed", 0)) + int(inherited.get("failed", 0)),
        "records": dict(inherited.get("records", {})) | dict(quote_report.get("records", {})),
        "inherited_from_base": bool(inherited),
    }
    return {
        "schema_version": PLAN_SCHEMA,
        "case_id": ledger.get("case_id"),
        "synthetic": bool(ledger.get("synthetic", False)),
        "mode": "edit",
        "base_pptx": {"path": str(context["base_path"]), "sha256": sha256(context["base_path"])},
        "pptx": {"path": str(output), "sha256": sha256(output)},
        "base_version": ledger.get("base_version"),
        "output_version": ledger.get("output_version"),
        "sources": unique_dicts((base_map.get("sources", []) if isinstance(base_map, dict) else []) + context["source_records"]),
        "base_evidence_map": {"path": str(base_map.get("_resolved_path")), "sha256": sha256(base_map["_resolved_path"])} if base_map and base_map.get("_resolved_path") else None,
        "slides": slides,
        "edit_ledger": {"path": str(context["ledger_path"]), "sha256": sha256(context["ledger_path"]), "operations": applied},
        "validation": context["report"] | {"quote_verification": combined_quotes},
        "issues": unique_dicts((base_map.get("issues", []) if isinstance(base_map, dict) else []) + copy.deepcopy(ledger.get("issues", []))),
        "scope": "Actual slide/shape text and source-linked edit operations; prior mappings are retained but no scientific or presentation certification is implied.",
    }


def edit_deck(args: argparse.Namespace) -> int:
    ledger_path = Path(args.ledger).resolve()
    output = Path(args.output).resolve()
    ledger_output = Path(args.applied_ledger).resolve()
    evidence_path = Path(args.evidence_map).resolve()
    audit_path = Path(args.audit).resolve()
    run_path = Path(args.run_record).resolve()
    original_copy = Path(args.original_copy).resolve()
    targets = [output, ledger_output, evidence_path, audit_path, run_path, original_copy]
    if len(set(targets)) != len(targets):
        raise SkillError("E_OUTPUT_PATH", "All edit output paths must be distinct")
    for path in targets:
        if path.exists():
            raise SkillError("E_OUTPUT_EXISTS", f"Refusing to overwrite versioned edit output: {path}")
    report, context = validate_ledger(ledger_path, Path(args.root).resolve() if args.root else None, args.verify_quotes, args.strict)
    if report["status"] == "fail":
        failure = {"run_schema": RUN_SCHEMA, "kind": "edit", "tool_version": TOOL_VERSION, "status": "failed", "case_id": context.get("ledger", {}).get("case_id"), "base": report.get("base"), "validation": report, "artifacts": [], "sources": context.get("source_records", []), "operations": [], "changes": [], "uncertainties": [{"type": "edit_validation_failure", "detail": "No edited PPTX was produced; correct the ledger/base preconditions."}], "checks": [{"check": "edit_preflight", "status": "fail"}]}
        write_json(run_path, failure, overwrite=False)
        print(json.dumps({"status": "failed", "run_record": str(run_path), "errors": report["errors"]}, ensure_ascii=False))
        return 2
    base_path = context["base_path"]
    original_copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(base_path, original_copy)
    if sha256(original_copy) != sha256(base_path):
        raise SkillError("E_ORIGINAL_COPY", "Original copy does not hash-match the edit base", "tool_failure", 3)
    prs = context["base_prs"]
    before_states = {slide_uid(slide): slide_state(slide) for slide in prs.slides}
    applied: list[dict[str, Any]] = []
    try:
        for op in context["ledger"]["operations"]:
            applied.append(apply_edit_operation(prs, op, context))
        output.parent.mkdir(parents=True, exist_ok=True)
        prs.save(str(output))
    except SkillError:
        raise
    except Exception as exc:
        raise SkillError("E_EDIT_APPLY", f"Edit application failed: {type(exc).__name__}: {exc}", "tool_failure", 3)
    after_prs = require_pptx()["Presentation"](str(output))
    retention_errors: list[dict[str, Any]] = []
    targeted_shapes = {op.get("shape_uid") for op in context["ledger"]["operations"] if op.get("action") in LEDGER_SHAPE_ACTIONS}
    touched_slides = {op.get("slide_uid") for op in context["ledger"]["operations"]}
    for original_slide in before_states.values():
        uid = original_slide["slide_uid"]
        if uid not in touched_slides:
            continue
        actual_slide = next((slide for slide in after_prs.slides if slide_uid(slide) == uid), None)
        if actual_slide is None:
            retention_errors.append({"slide_uid": uid, "detail": "A slide disappeared during an edit that does not support slide deletion"})
            continue
        actual_shapes = {shape["shape_uid"]: shape for shape in slide_state(actual_slide)["shapes"]}
        for shape in original_slide["shapes"]:
            if shape["shape_uid"] in targeted_shapes:
                continue
            if shape["shape_uid"] not in actual_shapes:
                retention_errors.append({"slide_uid": uid, "shape_uid": shape["shape_uid"], "detail": "Unaddressed shape was removed"})
            elif actual_shapes[shape["shape_uid"]]["shape_sha256"] != shape["shape_sha256"]:
                retention_errors.append({"slide_uid": uid, "shape_uid": shape["shape_uid"], "detail": "Unaddressed shape formatting/content changed"})
    mapping = []
    for index, slide in enumerate(after_prs.slides, 1):
        uid = slide_uid(slide)
        mapping.append({"slide_id": uid, "slide_uid": uid, "action": "edit" if uid in touched_slides else "retain_unlisted", "original_slide": index, "final_slide": index, "plan_slide_id": None})
    audit_context = {"baseline_path": base_path, "plan": {"slide_count": len(after_prs.slides), "slides": []}, "mapping": mapping, "report": report}
    audit = audit_presentation(output, audit_context)
    audit["unaddressed_shape_retention"] = {"status": "pass" if not retention_errors else "fail", "errors": retention_errors, "addressed_shape_uids": sorted(targeted_shapes)}
    if retention_errors:
        audit["errors"].extend({"code": "E_UNADDRESSED_SHAPE", "detail": item} for item in retention_errors)
        audit["status"] = "fail"
    write_json(audit_path, audit, overwrite=False)
    mapping_out = edited_evidence_map(context, output, applied, report["quote_verification"])
    mapping_out["structural_audit"] = {"path": str(audit_path), "status": audit["status"]}
    write_json(evidence_path, mapping_out, overwrite=False)
    applied_ledger = {"schema_version": LEDGER_SCHEMA, "case_id": context["ledger"]["case_id"], "base_pptx": str(base_path), "base_sha256": sha256(base_path), "base_version": context["ledger"].get("base_version"), "output_pptx": str(output), "output_sha256": sha256(output), "output_version": context["ledger"].get("output_version"), "operations": applied, "unaddressed_shape_retention": audit["unaddressed_shape_retention"], "rollback": {"original_copy": str(original_copy), "original_sha256": sha256(original_copy), "instructions": "Use this retained original as base_pptx for a new ledger/output version; never overwrite a prior version."}}
    write_json(ledger_output, applied_ledger, overwrite=False)
    artifacts = [{"kind": "editable_pptx", "path": str(output)}, {"kind": "evidence_map", "path": str(evidence_path)}, {"kind": "structural_audit", "path": str(audit_path)}, {"kind": "operation_ledger", "path": str(ledger_output)}, {"kind": "original_pptx", "path": str(original_copy)}]
    base_map = context.get("base_evidence") or {}
    if base_map.get("_resolved_path"):
        artifacts.append({"kind": "base_evidence_map", "path": str(base_map["_resolved_path"])})
    for artifact in artifacts:
        artifact["sha256"] = sha256(Path(artifact["path"]))
        artifact["bytes"] = Path(artifact["path"]).stat().st_size
    uncertainties = [{"type": "layout_issue" if "FONT" not in item["code"] else "font_issue", "detail": item["detail"]} for item in audit["warnings"]]
    uncertainties.extend({"type": "ambiguous_claim" if item["category"] == "ambiguous_claim" else item["category"], "detail": item["detail"]} for item in report["warnings"])
    all_sources = unique_dicts((base_map.get("sources", []) if isinstance(base_map, dict) else []) + context["source_records"])
    run = {
        "run_schema": RUN_SCHEMA,
        "kind": "edit",
        "tool_version": TOOL_VERSION,
        "status": "complete" if audit["status"] != "fail" else "partial",
        "case_id": context["ledger"]["case_id"],
        "base_version": context["ledger"].get("base_version"),
        "output_version": context["ledger"].get("output_version"),
        "software": {"python": sys.version.split()[0], "python_pptx": require_pptx()["pptx"].__version__},
        "ledger": {"path": str(ledger_path), "sha256": sha256(ledger_path)},
        "base": {"path": str(base_path), "sha256": sha256(base_path)},
        "pptx": {"path": str(output), "sha256": sha256(output), "slide_count": len(after_prs.slides)},
        "artifacts": artifacts,
        "sources": all_sources,
        "operations": applied,
        "changes": [{"operation": "versioned_stable_id_edit", "detail": f"Created {context['ledger'].get('output_version')} from {context['ledger'].get('base_version')}; original and all unaddressed content retained"}],
        "uncertainties": uncertainties,
        "checks": [{"check": "structural_audit", "status": audit["status"]}, {"check": "unaddressed_shape_retention", "status": audit["unaddressed_shape_retention"]["status"]}, {"check": "quote_verification", "status": mapping_out["validation"]["quote_verification"]}],
        "quote_verification": mapping_out["validation"]["quote_verification"],
        "audit_errors": audit["errors"],
        "technical_scope": "A successful edit is not a scientific or visual-quality certification.",
    }
    write_json(run_path, run, overwrite=False)
    print(json.dumps({"pptx": str(output), "audit": audit["status"], "run_record": str(run_path)}, ensure_ascii=False))
    return 0 if audit["status"] != "fail" else 5


def libreoffice_version(executable: str) -> dict[str, Any]:
    try:
        proc = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=15, check=False)
        return {"returncode": proc.returncode, "stdout": proc.stdout.strip(), "stderr": proc.stderr.strip()}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": str(exc)}


def render_with_libreoffice(pptx: Path, pdf: Path, out_dir: Path, executable: str, timeout: int) -> dict[str, Any]:
    profile = out_dir / "lo-profile"
    profile.mkdir(parents=True, exist_ok=True)
    command = [
        executable,
        "--headless",
        "--nologo",
        "--nodefault",
        "--nolockcheck",
        "--norestore",
        f"-env:UserInstallation={profile.resolve().as_uri()}",
        "--convert-to",
        "pdf",
        "--outdir",
        str(out_dir),
        str(pptx),
    ]
    started = time.monotonic()
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
        record = {"renderer": "libreoffice", "executable": executable, "version": libreoffice_version(executable), "command": command, "returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr, "elapsed_seconds": round(time.monotonic() - started, 3)}
    except subprocess.TimeoutExpired as exc:
        record = {"renderer": "libreoffice", "executable": executable, "command": command, "timeout_seconds": timeout, "error": f"Timed out: {exc}"}
    except OSError as exc:
        record = {"renderer": "libreoffice", "executable": executable, "command": command, "error": str(exc)}
    record["pdf_created"] = pdf.is_file()
    return record


def render_with_powerpoint(pptx: Path, pdf: Path) -> dict[str, Any]:
    started = time.monotonic()
    record: dict[str, Any] = {"renderer": "powerpoint_com", "pdf_created": False}
    app = None
    presentation = None
    try:
        import win32com.client
        app = win32com.client.DispatchEx("PowerPoint.Application")
        try:
            app = win32com.client.CastTo(app, "_Application")
            record["binding"] = "early_bound__Application"
        except Exception as exc:
            record["binding"] = "dynamic_fallback"
            record["binding_warning"] = str(exc)
        record["version"] = str(app.Version)
        # PowerPoint 16 can reject a read-only Open when WithWindow=False.
        # A separate local instance is used; no existing user presentation is touched.
        app.Visible = True
        presentation = app.Presentations.Open(str(pptx), True, False, True)
        presentation.SaveAs(str(pdf), 32)  # ppSaveAsPDF; actual Office PDF export.
        record["pdf_created"] = pdf.is_file()
    except Exception as exc:
        record["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if presentation is not None:
            try:
                presentation.Close()
            except Exception as exc:
                record.setdefault("cleanup_warnings", []).append(str(exc))
        if app is not None:
            try:
                app.Quit()
            except Exception as exc:
                record.setdefault("cleanup_warnings", []).append(str(exc))
    record["elapsed_seconds"] = round(time.monotonic() - started, 3)
    return record


def pdf_to_pngs(pdf: Path, out_dir: Path, dpi: int, engine: str) -> tuple[list[Path], dict[str, Any]]:
    paths: list[Path] = []
    if engine in ("auto", "pymupdf"):
        try:
            import fitz
            with fitz.open(pdf) as document:
                for index, page in enumerate(document, 1):
                    target = out_dir / f"slide-{index:03d}.png"
                    page.get_pixmap(dpi=dpi, alpha=False).save(target)
                    paths.append(target)
            return paths, {"engine": "pymupdf", "version": getattr(fitz, "VersionBind", getattr(fitz, "__version__", "unknown")), "dpi": dpi}
        except (ImportError, ModuleNotFoundError) as exc:
            if engine == "pymupdf":
                return [], {"engine": "pymupdf", "error": str(exc)}
        except Exception as exc:
            return [], {"engine": "pymupdf", "error": f"{type(exc).__name__}: {exc}"}
    executable = shutil.which("pdftoppm")
    if not executable:
        return [], {"engine": "pdftoppm", "error": "Neither working PyMuPDF nor pdftoppm is available"}
    prefix = out_dir / "page"
    command = [executable, "-png", "-r", str(dpi), str(pdf), str(prefix)]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
        if proc.returncode != 0:
            return [], {"engine": "pdftoppm", "command": command, "returncode": proc.returncode, "stderr": proc.stderr}
        generated = sorted(out_dir.glob("page-*.png"), key=lambda p: int(re.search(r"(\d+)$", p.stem).group(1)))
        for index, source in enumerate(generated, 1):
            target = out_dir / f"slide-{index:03d}.png"
            source.replace(target)
            paths.append(target)
        return paths, {"engine": "pdftoppm", "executable": executable, "command": command, "dpi": dpi}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], {"engine": "pdftoppm", "command": command, "error": str(exc)}


def render_deck(args: argparse.Namespace) -> int:
    pptx = Path(args.pptx).resolve()
    out_dir = Path(args.out_dir).resolve()
    run_path = Path(args.run_record).resolve()
    if not pptx.is_file():
        raise SkillError("E_INPUT_NOT_FOUND", f"PPTX is missing: {pptx}", "missing_source")
    if run_path.exists():
        raise SkillError("E_OUTPUT_EXISTS", f"Refusing to overwrite render run: {run_path}")
    if out_dir.exists() and any(out_dir.iterdir()):
        raise SkillError("E_OUTPUT_EXISTS", f"Render output directory must be new or empty: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf = out_dir / f"{pptx.stem}.pdf"
    renderer_record: dict[str, Any]
    selected = args.renderer
    if selected == "auto":
        selected = "libreoffice" if (args.renderer_path or shutil.which("soffice") or shutil.which("libreoffice")) else "powerpoint"
    if selected == "libreoffice":
        executable = args.renderer_path or shutil.which("soffice") or shutil.which("libreoffice")
        if not executable:
            renderer_record = {"renderer": "libreoffice", "error": "No soffice/libreoffice executable discovered", "pdf_created": False}
        else:
            renderer_record = render_with_libreoffice(pptx, pdf, out_dir, str(executable), args.timeout)
    elif selected == "powerpoint":
        renderer_record = render_with_powerpoint(pptx, pdf)
    else:
        raise SkillError("E_RENDERER", f"Unsupported renderer {selected}", "tool_failure", 3)
    artifacts: list[dict[str, Any]] = []
    uncertainties: list[dict[str, Any]] = []
    page_count = 0
    pdf_page_count = 0
    if renderer_record.get("error") or renderer_record.get("returncode") not in (None, 0):
        uncertainties.append({"type": "render_failure", "detail": f"Renderer reported failure: {renderer_record.get('error', renderer_record.get('stderr', renderer_record.get('returncode')))}"})
    if pdf.is_file():
        try:
            import fitz
            with fitz.open(pdf) as document:
                pdf_page_count = len(document)
        except Exception as exc:
            uncertainties.append({"type": "tool_failure", "detail": f"Could not count actual PDF pages with PyMuPDF: {type(exc).__name__}: {exc}"})
        artifacts.append({"kind": "rendered_pdf", "path": str(pdf), "sha256": sha256(pdf), "bytes": pdf.stat().st_size})
    else:
        uncertainties.append({"type": "render_failure", "detail": f"Actual PDF was not created: {renderer_record.get('error', renderer_record)}"})
    previews: list[Path] = []
    preview_record: dict[str, Any] = {"status": "not_attempted"}
    if pdf.is_file():
        previews, preview_record = pdf_to_pngs(pdf, out_dir, args.dpi, args.preview_engine)
        preview_record["status"] = "complete" if previews else "failed"
        if not previews:
            uncertainties.append({"type": "render_failure", "detail": f"PDF was created but page PNG rendering failed: {preview_record}"})
        for preview in previews:
            if not preview.is_file() or preview.stat().st_size < 100:
                uncertainties.append({"type": "render_failure", "detail": f"Preview missing or implausibly small: {preview}"})
            else:
                artifacts.append({"kind": "slide_png", "path": str(preview), "sha256": sha256(preview), "bytes": preview.stat().st_size, "slide": len([a for a in artifacts if a["kind"] == "slide_png"]) + 1})
    try:
        api = require_pptx()
        page_count = len(api["Presentation"](str(pptx)).slides)
    except SkillError:
        raise
    if pdf_page_count and pdf_page_count != page_count:
        uncertainties.append({"type": "render_failure", "detail": f"PDF page count {pdf_page_count} != PPTX slide count {page_count}"})
    if previews and len(previews) != page_count:
        uncertainties.append({"type": "render_failure", "detail": f"PNG preview count {len(previews)} != PPTX slide count {page_count}"})
    font_diagnostics: dict[str, Any] = {"status": "unavailable", "detail": "pdffonts not discovered; actual PDF font state not inferred"}
    pdffonts = shutil.which("pdffonts")
    if pdffonts and pdf.is_file():
        try:
            proc = subprocess.run([pdffonts, str(pdf)], capture_output=True, text=True, timeout=30, check=False)
            font_diagnostics = {"status": "available", "command": [pdffonts, str(pdf)], "returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
        except (OSError, subprocess.TimeoutExpired) as exc:
            font_diagnostics = {"status": "failed", "detail": str(exc)}
    if pdf.is_file():
        try:
            import fitz
            actual_fonts: set[str] = set()
            with fitz.open(pdf) as document:
                for page in document:
                    for font in page.get_fonts(full=True):
                        if len(font) > 3 and font[3]:
                            actual_fonts.add(str(font[3]))
            font_diagnostics["actual_pdf_fonts"] = sorted(actual_fonts)
            font_diagnostics["actual_pdf_font_method"] = "PyMuPDF page.get_fonts(full=True); names do not by themselves prove or disprove substitution"
            if font_diagnostics.get("status") == "unavailable":
                font_diagnostics["status"] = "available"
        except Exception as exc:
            font_diagnostics["actual_pdf_font_error"] = f"{type(exc).__name__}: {exc}"
    complete = pdf.is_file() and len(previews) == page_count and not uncertainties
    run = {
        "run_schema": RUN_SCHEMA,
        "kind": "render",
        "tool_version": TOOL_VERSION,
        "status": "complete" if complete else ("partial" if pdf.is_file() or previews else "failed"),
        "case_id": args.case_id,
        "software": {"python": sys.version.split()[0]},
        "pptx": {"path": str(pptx), "sha256": sha256(pptx), "slide_count": page_count},
        "pdf_page_count": pdf_page_count,
        "renderer": renderer_record,
        "preview_renderer": preview_record,
        "font_diagnostics": font_diagnostics,
        "requested_dpi": args.dpi,
        "artifacts": artifacts,
        "sources": [],
        "changes": [{"operation": "render_final_pptx", "detail": "Requested actual Office-compatible PDF export and rendered each PDF page to PNG"}],
        "uncertainties": uncertainties,
        "checks": [
            {"check": "pptx_pdf_page_count", "pptx_slides": page_count, "pdf_pages": pdf_page_count, "png_pages": len(previews), "status": "pass" if pdf_page_count == page_count == len(previews) else "fail"},
            {"check": "agent_visual_review", "status": "required", "detail": "Every slide PNG must be inspected; rendering does not certify science or quality"},
        ],
        "technical_scope": "Actual render/export state only. Fonts may still substitute; visual and scientific reviews remain separate.",
    }
    write_json(run_path, run, overwrite=False)
    print(json.dumps({"status": run["status"], "pdf": str(pdf) if pdf.is_file() else None, "png_previews": len(previews), "run_record": str(run_path)}, ensure_ascii=False))
    return 0 if complete else 4


def contract_keys(contract: Any) -> list[str]:
    if isinstance(contract, dict):
        return [str(key) for key in contract]
    if isinstance(contract, list):
        keys = []
        for item in contract:
            if isinstance(item, str):
                keys.append(item)
            elif isinstance(item, dict):
                key = item.get("field", item.get("name", item.get("key")))
                if isinstance(key, str):
                    keys.append(key)
        return keys
    return []


def initial_result(case: dict[str, Any], case_path: Path, task_path: Path | None) -> dict[str, Any]:
    if "case_id" not in case:
        raise SkillError("E_CASE_ID", "case.json lacks case_id; refusing to invent one", "contract_issue")
    contract = case.get("output_contract", {})
    result: dict[str, Any] = {
        "case_id": case["case_id"],
        "output_contract": copy.deepcopy(contract),
        "status": "partial",
        "artifacts": [],
        "sources": [],
        "uncertainties": [{"type": "incomplete_run", "detail": "Initialized before extraction, deck generation, and rendering; no completion is implied."}],
        "changes": [{"operation": "initialize_result", "tool_version": TOOL_VERSION}],
        "checks": [],
        "input_record": {"case_path": str(case_path), "case_sha256": sha256(case_path), "task_path": str(task_path) if task_path else None, "task_sha256": sha256(task_path) if task_path else None},
        "review": {"agent_rendered_slide_review": False, "scientific_certification": False},
    }
    for key in contract_keys(contract):
        if key == "case_id":
            continue
        descriptor = contract.get(key) if isinstance(contract, dict) else None
        result[key] = copy.deepcopy(descriptor.get("default")) if isinstance(descriptor, dict) and "default" in descriptor else None
    result["placeholder_fields"] = [key for key in contract_keys(contract) if key != "case_id" and result.get(key) is None]
    return result


def artifact_with_verification(artifact: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(artifact)
    path = Path(result.get("path", ""))
    if not path.is_absolute():
        result["verification"] = "invalid_relative_path"
    elif not path.is_file():
        result["verification"] = "missing"
    else:
        result["verification"] = "present"
        result["actual_sha256"] = sha256(path)
        result["bytes"] = path.stat().st_size
        if result.get("sha256") and result["sha256"] != result["actual_sha256"]:
            result["verification"] = "hash_mismatch"
    return result


def bind_contract_artifacts(result: dict[str, Any], keys: list[str], artifacts: list[dict[str, Any]]) -> None:
    single = {
        "pptx": "editable_pptx", "editable_pptx": "editable_pptx", "presentation": "editable_pptx", "deck": "editable_pptx",
        "pdf": "rendered_pdf", "rendered_pdf": "rendered_pdf", "evidence_map": "evidence_map", "audit": "structural_audit",
        "structural_audit": "structural_audit", "original_pptx": "original_pptx", "original_deck": "original_pptx",
        "operation_ledger": "operation_ledger", "applied_ledger": "operation_ledger", "edit_ledger": "operation_ledger",
    }
    for key, kind in single.items():
        if key in keys and result.get(key) is None:
            matches = [a for a in artifacts if a.get("kind") == kind and a.get("verification") == "present"]
            if matches:
                result[key] = matches[-1]["path"]
    for key in ("previews", "png_previews", "page_previews", "slide_previews"):
        if key in keys and result.get(key) is None:
            matches = [a for a in artifacts if a.get("kind") == "slide_png" and a.get("verification") == "present"]
            if matches:
                result[key] = sorted((a["path"] for a in matches))


def finalize_result(args: argparse.Namespace) -> int:
    case_path = Path(args.case).resolve()
    result_path = Path(args.result).resolve()
    case = load_json(case_path)
    if not isinstance(case, dict):
        raise SkillError("E_CASE_ROOT", "case.json must be an object", "contract_issue")
    if not result_path.is_file():
        raise SkillError("E_RESULT_MISSING", "Initialize a valid partial result before finalization", "contract_issue")
    result = load_json(result_path)
    if not isinstance(result, dict):
        raise SkillError("E_RESULT_ROOT", "result.json must be an object", "contract_issue")
    if result.get("case_id") != case.get("case_id"):
        raise SkillError("E_CASE_ID", "result case_id differs from actual case.json", "contract_issue")
    runs = []
    run_paths = []
    deck_seen = False
    render_seen = False
    for value in args.run or []:
        path = Path(value).resolve()
        run = load_json(path)
        if not isinstance(run, dict) or run.get("run_schema") != RUN_SCHEMA:
            raise SkillError("E_RUN_SCHEMA", f"Unsupported run record: {path}", "contract_issue")
        kind = run.get("kind")
        if kind in {"build", "edit"}:
            if deck_seen:
                raise SkillError("E_RUN_DUPLICATE", "Supply at most one final deck-producing run (build or edit)", "contract_issue")
            deck_seen = True
        elif kind == "render":
            if render_seen:
                raise SkillError("E_RUN_DUPLICATE", "Supply at most one final render run", "contract_issue")
            render_seen = True
        else:
            raise SkillError("E_RUN_KIND", f"Unsupported run kind {kind!r}", "contract_issue")
        if kind in {"build", "edit"} and run.get("case_id") != case.get("case_id"):
            raise SkillError("E_CASE_ID", f"Deck run case_id {run.get('case_id')!r} does not match case {case.get('case_id')!r}", "contract_issue")
        if kind == "render" and run.get("case_id") is not None and run.get("case_id") != case.get("case_id"):
            raise SkillError("E_CASE_ID", f"Render run case_id {run.get('case_id')!r} does not match case {case.get('case_id')!r}", "contract_issue")
        runs.append(run)
        run_paths.append(path)
    artifacts = result.get("artifacts", []) if isinstance(result.get("artifacts"), list) else []
    sources = result.get("sources", []) if isinstance(result.get("sources"), list) else []
    uncertainties = result.get("uncertainties", []) if isinstance(result.get("uncertainties"), list) else []
    changes = result.get("changes", []) if isinstance(result.get("changes"), list) else []
    checks = result.get("checks", []) if isinstance(result.get("checks"), list) else []
    for run, run_path in zip(runs, run_paths):
        artifacts.extend(run.get("artifacts", []))
        sources.extend(run.get("sources", []))
        uncertainties.extend(run.get("uncertainties", []))
        changes.extend(run.get("changes", []))
        checks.extend(run.get("checks", []))
        run_artifact = {"kind": f"{run.get('kind')}_run", "path": str(run_path), "sha256": sha256(run_path)}
        artifacts.append(run_artifact)
    artifacts = [artifact_with_verification(a) for a in unique_dicts(artifacts)]
    bad_artifacts = [a for a in artifacts if a.get("verification") != "present"]
    keys = contract_keys(case.get("output_contract", {}))
    result["output_contract"] = copy.deepcopy(case.get("output_contract", {}))
    for key in keys:
        if key != "case_id" and key not in result:
            result[key] = None
    bind_contract_artifacts(result, keys, artifacts)
    if args.note:
        changes.extend({"operation": "agent_note", "detail": note} for note in args.note)
    if args.uncertainty:
        uncertainties.extend({"type": "agent_reported", "detail": note} for note in args.uncertainty)
    build = next((r for r in runs if r.get("kind") in {"build", "edit"}), None)
    render = next((r for r in runs if r.get("kind") == "render"), None)
    blockers: list[str] = []
    if args.status == "complete":
        if "output_contract" not in case or not isinstance(case.get("output_contract"), (dict, list)):
            blockers.append("Actual case.json has no enumerable output_contract")
    for run in runs:
        if run.get("kind") == "render" and args.status == "complete" and run.get("case_id") != case.get("case_id"):
            blockers.append(f"Render run case_id {run.get('case_id')!r} does not match case {case.get('case_id')!r}")
    if bad_artifacts:
        blockers.append(f"Missing/changed artifacts: {[{'path': a.get('path'), 'verification': a.get('verification')} for a in bad_artifacts]}")
    if args.status == "complete":
        if build is None or render is None:
            blockers.append("Complete requires one actual deck-producing run (build or edit) and one actual render run")
        if build is not None:
            build_kinds = {a.get("kind") for a in build.get("artifacts", [])}
            required_kinds = ["editable_pptx", "evidence_map", "structural_audit"]
            if build.get("kind") == "edit":
                required_kinds.extend(["operation_ledger", "original_pptx"])
            for required_kind in required_kinds:
                if required_kind not in build_kinds:
                    blockers.append(f"Deck run lacks required {required_kind} artifact")
            if build.get("status") != "complete":
                blockers.append("Deck build/edit or structural audit is not complete")
            quote = build.get("quote_verification", {})
            if not quote.get("requested") or quote.get("failed") or quote.get("verified", 0) < 1:
                blockers.append("Complete requires requested, successful source quote verification")
            if build.get("pptx", {}).get("sha256") != (render or {}).get("pptx", {}).get("sha256"):
                blockers.append("Rendered PPTX hash differs from final deck PPTX")
        if render is None or render.get("status") != "complete":
            blockers.append("Actual PDF and one PNG per PPTX slide are not all verified")
        if not args.reviewed:
            blockers.append("Agent inspection of every rendered slide and source-to-claim map was not attested")
        unresolved = [key for key in keys if key != "case_id" and result.get(key) is None]
        if unresolved:
            blockers.append(f"Original output_contract fields remain null: {unresolved}")
    status = "partial" if args.status == "complete" and blockers else args.status
    if status == "complete":
        uncertainties = [u for u in uncertainties if u.get("type") != "incomplete_run"]
        changes.append({"operation": "resolve_initialization_placeholder", "detail": "Initial incomplete-run marker removed after all completion checks passed; persistent uncertainties remain listed"})
    result.update({
        "case_id": case["case_id"],
        "status": status,
        "artifacts": unique_dicts(artifacts),
        "sources": unique_dicts(sources),
        "uncertainties": unique_dicts(uncertainties + ([{"type": "contract_issue", "detail": blocker} for blocker in blockers] if blockers else [])),
        "changes": unique_dicts(changes + [{"operation": "finalize_result", "tool_version": TOOL_VERSION, "requested_status": args.status, "actual_status": status}]),
        "checks": unique_dicts(checks + [{"check": "final_contract_and_artifacts", "status": "fail" if blockers else "pass", "blockers": blockers}]),
        "review": {"agent_rendered_slide_review": bool(args.reviewed), "review_note": args.review_note, "scientific_certification": False, "scope": "Attestation of actual inspection only; not independent scientific peer review"},
        "delivery": {"final_deck_run": next((str(path) for run, path in zip(runs, run_paths) if run.get("kind") in {"build", "edit"}), None), "final_pptx": build.get("pptx") if build else None, "final_output_version": build.get("output_version") if build else None, "final_render_run": next((str(path) for run, path in zip(runs, run_paths) if run.get("kind") == "render"), None)},
        "software_runs": [{"kind": run.get("kind"), "software": run.get("software", {}), "renderer": run.get("renderer"), "preview_renderer": run.get("preview_renderer")} for run in runs],
    })
    result["placeholder_fields"] = [key for key in keys if key != "case_id" and result.get(key) is None]
    write_json(result_path, result)
    print(json.dumps({"result": str(result_path), "status": status, "blockers": blockers}, ensure_ascii=False))
    return 5 if blockers and args.status == "complete" else (5 if bad_artifacts else 0)


def check_result(case_path: Path, result_path: Path, output_root: Path) -> tuple[dict[str, Any], bool]:
    case = load_json(case_path)
    result = load_json(result_path)
    problems = []
    if not isinstance(case, dict) or not isinstance(result, dict):
        problems.append("case and result roots must be objects")
        return {"status": "fail", "problems": problems}, False
    if result.get("case_id") != case.get("case_id"):
        problems.append("case_id mismatch")
    contract = case.get("output_contract", {})
    if result.get("output_contract") != contract:
        problems.append("verbatim output_contract was not preserved")
    keys = contract_keys(contract)
    missing = [key for key in keys if key not in result and key != "case_id"]
    if missing:
        problems.append(f"Missing original output_contract fields: {missing}")
    placeholders = [key for key in keys if key != "case_id" and result.get(key) is None]
    if sorted(placeholders) != sorted(result.get("placeholder_fields", [])):
        problems.append(f"placeholder_fields must exactly declare null original fields: {placeholders}")
    if result.get("status") not in ("partial", "complete", "failed"):
        problems.append("status must be partial, complete, or failed")
    if result.get("status") == "complete" and placeholders:
        problems.append(f"Complete result has null contract fields: {placeholders}")
    root = output_root.resolve()
    for artifact in result.get("artifacts", []):
        path = Path(artifact.get("path", ""))
        if not path.is_absolute():
            problems.append(f"Artifact path is not absolute: {path}")
            continue
        try:
            path.resolve().relative_to(root)
        except ValueError:
            problems.append(f"Artifact escapes output root: {path}")
        if not path.is_file():
            problems.append(f"Artifact missing: {path}")
        elif artifact.get("actual_sha256") and sha256(path) != artifact["actual_sha256"]:
            problems.append(f"Artifact hash changed: {path}")
    if result.get("status") == "complete":
        kinds = [a.get("kind") for a in result.get("artifacts", [])]
        for required in ("editable_pptx", "rendered_pdf", "slide_png", "evidence_map", "structural_audit"):
            if required not in kinds:
                problems.append(f"Complete result lacks artifact kind {required}")
        if not result.get("review", {}).get("agent_rendered_slide_review"):
            problems.append("Complete result lacks actual rendered-slide review attestation")
    for field in ("sources", "uncertainties", "changes"):
        if not isinstance(result.get(field), list):
            problems.append(f"{field} must be an array")
    return {"schema_version": "1.0", "tool_version": TOOL_VERSION, "status": "pass" if not problems else "fail", "case_id": result.get("case_id"), "result_status": result.get("status"), "problems": problems, "scope": "Contract/file integrity only; scientific and visual quality are not certified"}, not problems


def make_fixture(args: argparse.Namespace) -> int:
    api = require_pptx()
    skill_root = Path(__file__).resolve().parents[1]
    out_dir = Path(args.out_dir).resolve()
    try:
        out_dir.relative_to(skill_root)
        raise SkillError("E_FIXTURE_LOCATION", "Fixtures must be generated outside the submission directory")
    except ValueError:
        pass
    if out_dir.exists() and any(out_dir.iterdir()):
        raise SkillError("E_OUTPUT_EXISTS", f"Fixture directory must be new or empty: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    examples = skill_root / "examples"
    for name in ("synthetic_plan.json", "synthetic_case.json", "synthetic_source.md"):
        shutil.copy2(examples / name, out_dir / name)
    # A deliberately synthetic source raster, generated only in the temp fixture.
    Image = require_pillow()
    figure_path = out_dir / "synthetic_figure.ppm"
    figure = Image.new("RGB", (12, 8), "white")
    for x in range(1, 4):
        for y in range(2, 8):
            figure.putpixel((x, y), (44, 93, 155))
    for x in range(7, 10):
        for y in range(4, 8):
            figure.putpixel((x, y), (46, 139, 87))
    figure.save(figure_path, format="PPM")
    figure_hash = sha256(figure_path)
    prs = api["Presentation"]()
    for layout in prs.slide_layouts:
        for ph in layout.placeholders:
            if ph.placeholder_format.type == api["PP_PLACEHOLDER"].FOOTER:
                ph.text_frame.text = "SYNTHETIC — NOT OFFICIAL"
    sample = prs.slides.add_slide(prs.slide_layouts[1])
    sample.shapes.title.text = "SYNTHETIC TEMPLATE SAMPLE"
    for ph in sample.placeholders:
        if ph.placeholder_format.idx == 1:
            ph.text = "This sample slide is removed by create mode; layouts and theme remain."
    template = out_dir / "template.pptx"
    prs.save(str(template))
    starting = api["Presentation"](str(template))
    for slide in list(starting.slides):
        delete_slide(starting, slide)
    for index in range(1, 9):
        layout = starting.slide_layouts[0] if index == 1 else starting.slide_layouts[1]
        slide = starting.slides.add_slide(layout)
        clone_latent_placeholders(slide)
        slide.shapes.title.text = "SYNTHETIC UNRELATED APPENDIX" if index == 8 else f"SYNTHETIC OLD SLIDE {index}"
        for ph in slide.placeholders:
            if ph.placeholder_format.idx == 1:
                ph.text = "Retain this unrelated appendix unchanged." if index == 8 else "Replace this synthetic old content during adapt mode."
        if index == 8:
            slide.notes_slide.notes_text_frame.text = "Original synthetic appendix note; must remain unchanged."
    starting_deck = out_dir / "starting-deck.pptx"
    starting.save(str(starting_deck))
    create_plan = load_json(out_dir / "synthetic_plan.json")
    create_plan["template_path"] = "template.pptx"
    create_plan["template_sha256"] = sha256(template)
    create_plan["sources"][0]["path"] = "synthetic_source.md"
    create_plan["sources"][0]["sha256"] = sha256(out_dir / "synthetic_source.md")
    if "visual" in create_plan["slides"][4]:
        create_plan["slides"][4]["visual"]["path"] = "synthetic_figure.ppm"
        create_plan["slides"][4]["visual"]["sha256"] = figure_hash
    write_json(out_dir / "create_plan.json", create_plan)
    adapt_plan = copy.deepcopy(create_plan)
    adapt_plan["mode"] = "adapt"
    adapt_plan.pop("template_path", None)
    adapt_plan.pop("template_sha256", None)
    adapt_plan["starting_deck_path"] = "starting-deck.pptx"
    adapt_plan["starting_deck_sha256"] = sha256(starting_deck)
    adapt_plan["slide_count"] = 8
    for index, item in enumerate(adapt_plan["slides"], 1):
        item["action"] = "replace"
        item["target_slide"] = index
    adapt_plan["slides"].append({"slide_id": "s08-retained-appendix", "action": "retain", "target_slide": 8})
    write_json(out_dir / "adapt_plan.json", adapt_plan)

    # A real, runnable first-round ledger against the generated starting deck.
    # IDs and preconditions are derived from inspection, never guessed.
    inspection = inspect_presentation(starting_deck)
    slide_record = inspection["slides"][1]
    title_record = next(shape for shape in slide_record["shapes"] if shape.get("placeholder_idx") == 0)
    body_record = next(shape for shape in slide_record["shapes"] if shape.get("placeholder_idx") == 1)
    question_evidence = next(ev for slide in create_plan["slides"] if slide["slide_id"] == "s02-question" for ev in slide["evidence"] if ev["id"] == "e-question")
    result_slide = next(slide for slide in create_plan["slides"] if slide["slide_id"] == "s05-result")
    result_evidence = [copy.deepcopy(ev) for ev in result_slide["evidence"]]
    edit_evidence = [copy.deepcopy(question_evidence)] + result_evidence
    edit_ledger = {
        "schema_version": "1.0",
        "case_id": create_plan["case_id"],
        "synthetic": True,
        "base_pptx": "starting-deck.pptx",
        "base_sha256": sha256(starting_deck),
        "base_version": "starting-deck",
        "output_version": "v2",
        "sources": create_plan["sources"],
        "evidence": edit_evidence,
        "operations": [
            {"op_id": "r1-title", "action": "set_text", "slide_uid": slide_record["slide_uid"], "shape_uid": title_record["shape_uid"], "expected_shape_sha256": title_record["shape_sha256"], "text": "Does credit-aware scheduling reduce delay?", "strength": "direct", "evidence_ids": ["e-question"], "reason": "Replace the synthetic old heading with the source-bound research question."},
            {"op_id": "r1-body-layout", "action": "move_resize", "slide_uid": slide_record["slide_uid"], "shape_uid": body_record["shape_uid"], "expected_shape_sha256": body_record["shape_sha256"], "bounds_inches": {"x": 0.7, "y": 1.5, "width": 5.1, "height": 4.5}, "reason": "Reserve a clean panel for the native source-value table."},
            {"op_id": "r1-table", "action": "add_table", "slide_uid": slide_record["slide_uid"], "bounds_inches": {"x": 6.1, "y": 1.6, "width": 3.2, "height": 2.4}, "rows": [["Condition", "Median delay"], ["Fixed priority", "24 ms"], ["Credit-aware", "16 ms"]], "caption": "Table 1 — synthetic delay comparison; not official data.", "strength": "direct", "evidence_ids": ["e-result"], "font": {"body_size_pt": 14, "caption_size_pt": 12}, "reason": "Exercise native editable table insertion while preserving exact synthetic values and units."},
            {"op_id": "r1-notes", "action": "set_notes", "slide_uid": slide_record["slide_uid"], "expected_notes_sha256": slide_record["notes_sha256"], "text": "Explain that this is a deliberately synthetic editing fixture. The table is a source-faithful interface test, not evidence of a real experiment.", "strength": "direct", "evidence_ids": ["e-question", "e-result"], "reason": "Add a meaningful caveat and transition rather than repeating the visible title."}
        ],
        "issues": []
    }
    write_json(out_dir / "edit-round1.json", edit_ledger)
    record = {
        "synthetic": True,
        "official_case": False,
        "template": str(template),
        "template_sha256": sha256(template),
        "starting_deck": str(starting_deck),
        "starting_deck_sha256": sha256(starting_deck),
        "create_plan": str(out_dir / "create_plan.json"),
        "adapt_plan": str(out_dir / "adapt_plan.json"),
        "edit_round1": str(out_dir / "edit-round1.json"),
        "synthetic_figure": str(figure_path),
        "synthetic_figure_sha256": figure_hash,
        "python_pptx": api["pptx"].__version__,
    }
    write_json(out_dir / "fixture.json", record)
    print(json.dumps(record, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=TOOL_VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="Inspect an actual PPTX template or deck")
    p.add_argument("--pptx", required=True)
    p.add_argument("--output", required=True)

    p = sub.add_parser("validate-plan", help="Validate plan, evidence, timing, sources, and quotes")
    p.add_argument("--plan", required=True)
    p.add_argument("--root")
    p.add_argument("--output", required=True)
    p.add_argument("--evidence-map")
    p.add_argument("--verify-quotes", action="store_true")
    p.add_argument("--strict", action="store_true")

    p = sub.add_parser("validate-ledger", help="Validate a stable-ID edit ledger and its base preconditions")
    p.add_argument("--ledger", required=True)
    p.add_argument("--root")
    p.add_argument("--output", required=True)
    p.add_argument("--verify-quotes", action="store_true")
    p.add_argument("--strict", action="store_true")

    p = sub.add_parser("edit", help="Apply a stable-ID operation ledger to a new version of a starting deck")
    p.add_argument("--ledger", required=True)
    p.add_argument("--root")
    p.add_argument("--output", required=True)
    p.add_argument("--applied-ledger", required=True)
    p.add_argument("--evidence-map", required=True)
    p.add_argument("--audit", required=True)
    p.add_argument("--run-record", required=True)
    p.add_argument("--original-copy", required=True)
    p.add_argument("--verify-quotes", action="store_true")
    p.add_argument("--strict", action="store_true")

    p = sub.add_parser("build", help="Create from an actual template or adapt an actual starting deck")
    p.add_argument("--plan", required=True)
    p.add_argument("--root")
    p.add_argument("--output", required=True)
    p.add_argument("--evidence-map", required=True)
    p.add_argument("--audit", required=True)
    p.add_argument("--run-record", required=True)
    p.add_argument("--original-copy")
    p.add_argument("--verify-quotes", action="store_true")
    p.add_argument("--strict", action="store_true")

    p = sub.add_parser("audit", help="Audit an existing output against its plan and baseline")
    p.add_argument("--pptx", required=True)
    p.add_argument("--plan", required=True)
    p.add_argument("--root")
    p.add_argument("--output", required=True)
    p.add_argument("--verify-quotes", action="store_true")

    p = sub.add_parser("render", help="Render PPTX to actual PDF and one PNG per PDF page")
    p.add_argument("--pptx", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--run-record", required=True)
    p.add_argument("--case-id")
    p.add_argument("--renderer", choices=("auto", "libreoffice", "powerpoint"), default="auto")
    p.add_argument("--renderer-path")
    p.add_argument("--preview-engine", choices=("auto", "pymupdf", "pdftoppm"), default="auto")
    p.add_argument("--dpi", type=int, default=144)
    p.add_argument("--timeout", type=int, default=120)

    p = sub.add_parser("init-result", help="Write an honest partial result preserving the original contract")
    p.add_argument("--case", required=True)
    p.add_argument("--task")
    p.add_argument("--output", required=True)
    p.add_argument("--update", action="store_true")

    p = sub.add_parser("finalize-result", help="Merge actual build/render runs without dropping contract fields")
    p.add_argument("--case", required=True)
    p.add_argument("--result", required=True)
    p.add_argument("--run", action="append")
    p.add_argument("--status", choices=("partial", "complete", "failed"), required=True)
    p.add_argument("--reviewed", action="store_true")
    p.add_argument("--review-note")
    p.add_argument("--note", action="append", default=[])
    p.add_argument("--uncertainty", action="append", default=[])

    p = sub.add_parser("check-result", help="Check contract fields, placeholders, and actual output files")
    p.add_argument("--case", required=True)
    p.add_argument("--result", required=True)
    p.add_argument("--output-root", required=True)
    p.add_argument("--report")

    p = sub.add_parser("make-fixture", help="Generate clearly synthetic template/deck fixtures outside the Skill")
    p.add_argument("--out-dir", required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "inspect":
            path = Path(args.pptx).resolve()
            if not path.is_file():
                raise SkillError("E_INPUT_NOT_FOUND", f"PPTX not found: {path}")
            report = inspect_presentation(path)
            write_json(Path(args.output).resolve(), report)
            print(json.dumps({"output": args.output, "slide_count": report["slide_count"]}, ensure_ascii=False))
            return 0
        if args.command == "validate-plan":
            report, context = validate_plan(Path(args.plan), Path(args.root) if args.root else None, args.verify_quotes, args.strict)
            write_json(Path(args.output).resolve(), report)
            if args.evidence_map:
                write_json(Path(args.evidence_map).resolve(), evidence_map(context))
            print(json.dumps({"status": report["status"], "errors": len(report["errors"]), "warnings": len(report["warnings"])}, ensure_ascii=False))
            return 2 if report["status"] == "fail" else 0
        if args.command == "validate-ledger":
            report, context = validate_ledger(Path(args.ledger), Path(args.root) if args.root else None, args.verify_quotes, args.strict)
            write_json(Path(args.output).resolve(), report)
            print(json.dumps({"status": report["status"], "errors": len(report["errors"]), "warnings": len(report["warnings"])}, ensure_ascii=False))
            return 2 if report["status"] == "fail" else 0
        if args.command == "edit":
            return edit_deck(args)
        if args.command == "build":
            return build_deck(args)
        if args.command == "audit":
            report, context = validate_plan(Path(args.plan), Path(args.root) if args.root else None, args.verify_quotes, False)
            if report["status"] == "fail":
                raise SkillError("E_PLAN_INVALID", f"Plan invalid: {report['errors']}")
            audit = audit_presentation(Path(args.pptx).resolve(), context)
            write_json(Path(args.output).resolve(), audit)
            print(json.dumps({"status": audit["status"], "errors": len(audit["errors"]), "warnings": len(audit["warnings"])}, ensure_ascii=False))
            return 5 if audit["status"] == "fail" else 0
        if args.command == "render":
            if not 72 <= args.dpi <= 300:
                raise SkillError("E_DPI", "--dpi must be between 72 and 300")
            if args.timeout < 1:
                raise SkillError("E_TIMEOUT", "--timeout must be positive")
            return render_deck(args)
        if args.command == "init-result":
            case_path = Path(args.case).resolve()
            output = Path(args.output).resolve()
            if output.exists() and not args.update:
                raise SkillError("E_OUTPUT_EXISTS", f"Result exists; use --update to merge missing contract fields without resetting real state: {output}", "contract_issue")
            case = load_json(case_path)
            task_path = Path(args.task).resolve() if args.task else None
            if task_path and not task_path.is_file():
                raise SkillError("E_INPUT_NOT_FOUND", f"task.md not found: {task_path}", "missing_source")
            fresh = initial_result(case, case_path, task_path)
            if output.exists():
                existing = load_json(output)
                if existing.get("case_id") != fresh["case_id"]:
                    raise SkillError("E_CASE_ID", "Existing result case_id differs", "contract_issue")
                merged = existing
                for key, value in fresh.items():
                    if key not in merged:
                        merged[key] = value
                for key in contract_keys(case.get("output_contract", {})):
                    if key != "case_id" and key not in merged:
                        merged[key] = fresh[key]
                merged["output_contract"] = copy.deepcopy(case.get("output_contract", {}))
                merged["placeholder_fields"] = [key for key in contract_keys(case.get("output_contract", {})) if key != "case_id" and merged.get(key) is None]
                fresh = merged
            write_json(output, fresh)
            print(json.dumps({"result": str(output), "status": fresh["status"], "placeholder_fields": fresh["placeholder_fields"]}, ensure_ascii=False))
            return 0
        if args.command == "finalize-result":
            return finalize_result(args)
        if args.command == "check-result":
            report, valid = check_result(Path(args.case).resolve(), Path(args.result).resolve(), Path(args.output_root).resolve())
            if args.report:
                write_json(Path(args.report).resolve(), report)
            print(json.dumps(report, ensure_ascii=False))
            return 0 if valid else 5
        if args.command == "make-fixture":
            return make_fixture(args)
        raise SkillError("E_COMMAND", f"Unknown command: {args.command}")
    except SkillError as exc:
        print(f"ERROR [{exc.code}] [{exc.category}] {exc}", file=sys.stderr)
        return exc.exit_code
    except OSError as exc:
        print(f"ERROR [E_IO] [tool_failure] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"ERROR [E_INTERNAL] [tool_failure] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
