#!/usr/bin/env python3
"""Deterministic, source-bound PPTX planning, building, audit, and rendering.

No network access or package installation is performed.  Technical checks do
not certify scientific correctness or presentation quality; the agent must
inspect every rendered page and the original sources.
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

TOOL_VERSION = "1.1.0"
RUN_SCHEMA = "audience-centered-talks-run-1.0"
EMUS_PER_INCH = 914400
EMUS_PER_POINT = 12700
STRENGTH = {"speculative": 0, "suggested": 1, "supported": 2, "direct": 3}
GENERIC_TITLES = {
    "abstract", "introduction", "background", "method", "methods", "materials and methods",
    "result", "results", "experiments", "discussion", "conclusion", "conclusions", "summary",
    "overview", "outline", "literature review", "related work", "analysis",
}
PAGE_REVIEW_CHECKS = ("audience_time", "claims_sources", "notes", "layout_text", "images_fonts", "export_consistency")
STAGES = {"title", "question", "gap", "method", "progress", "result", "innovation", "limitation", "conclusion", "other"}
STAGE_ORDER = {stage: index for index, stage in enumerate(("title", "question", "gap", "method", "progress", "result", "innovation", "limitation", "conclusion", "other"))}
TALK_TYPES = {"group_meeting", "proposal", "defense", "review"}
REQUIRED_STAGE_ALTERNATIVES = {
    "group_meeting": ({"question"}, {"method"}, {"progress", "result"}, {"limitation"}, {"conclusion"}),
    "proposal": ({"question"}, {"gap"}, {"method"}, {"limitation"}, {"conclusion"}),
    "defense": ({"question"}, {"gap"}, {"method"}, {"result"}, {"limitation"}, {"conclusion"}),
    "review": ({"question"}, {"method"}, {"result"}, {"limitation"}, {"conclusion"}),
}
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


def notes_density(text: str) -> dict[str, int]:
    """Count speech-like units for a density warning, never a delivery-time estimate."""
    latin_words = len(re.findall(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*", text))
    cjk_characters = len(re.findall(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]", text))
    return {"latin_words": latin_words, "cjk_characters": cjk_characters, "speech_units": latin_words + cjk_characters}


def used_evidence_ids(item: dict[str, Any]) -> list[str]:
    ids = list(item.get("claim", {}).get("evidence_ids", []))
    for bullet in item.get("bullets", []):
        ids.extend(bullet.get("evidence_ids", []))
    ids.extend(item.get("visual", {}).get("evidence_ids", []))
    return list(dict.fromkeys(ids))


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


def all_slide_layouts(prs: Any) -> list[Any]:
    """Expose layouts from every actual master, not only the first master."""
    return [layout for master in prs.slide_masters for layout in master.slide_layouts]


def layout_partname(layout: Any) -> str:
    return str(layout.part.partname).lstrip("/")


def layout_matches(layout: Any, requested: str) -> bool:
    return requested in (layout.name, layout_partname(layout))


def select_layout(prs: Any, requested: str) -> Any:
    """Select an unambiguous real layout by name or exact package partname."""
    matches = [layout for layout in all_slide_layouts(prs) if layout_matches(layout, requested)]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        choices = ", ".join(layout_partname(layout) for layout in matches)
        raise SkillError("E_LAYOUT", f"Layout name {requested!r} is ambiguous across masters; use an exact partname: {choices}", "missing_template")
    available = sorted({value for layout in all_slide_layouts(prs) for value in (layout.name, layout_partname(layout))})
    raise SkillError("E_LAYOUT", f"Layout {requested!r} is absent from the actual baseline; available names/partnames: {available}", "missing_template")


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
    slide_evidence: dict[str, dict[str, dict[str, Any]]] = {}
    notes_records: list[dict[str, Any]] = []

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
    talk_type = plan.get("talk_type")
    if talk_type not in TALK_TYPES:
        issue("E_TALK_TYPE", f"talk_type must be one of {sorted(TALK_TYPES)}")
    goal = plan.get("report_goal")
    if not isinstance(goal, dict):
        issue("E_REPORT_GOAL", "report_goal must define statement, decision_or_action, and success_criteria")
    else:
        for key in ("statement", "decision_or_action"):
            if not isinstance(goal.get(key), str) or not goal.get(key, "").strip():
                issue("E_REPORT_GOAL", f"report_goal.{key} must be a nonempty string")
        criteria = goal.get("success_criteria")
        if not isinstance(criteria, list) or not criteria or any(not isinstance(x, str) or not x.strip() for x in criteria):
            issue("E_REPORT_GOAL", "report_goal.success_criteria must be a nonempty string array")
    audience = plan.get("audience")
    if not isinstance(audience, dict):
        issue("E_AUDIENCE", "audience must describe label, prior_knowledge, priorities, likely_concerns, terminology_scope, and evidence_depth")
    else:
        for key in ("label", "prior_knowledge", "terminology_scope", "evidence_depth"):
            if not isinstance(audience.get(key), str) or not audience.get(key, "").strip():
                issue("E_AUDIENCE", f"audience.{key} must be a nonempty string")
        for key in ("priorities", "likely_concerns"):
            values = audience.get(key)
            if not isinstance(values, list) or not values or any(not isinstance(x, str) or not x.strip() for x in values):
                issue("E_AUDIENCE", f"audience.{key} must be a nonempty string array")
    narrative = plan.get("narrative")
    if not isinstance(narrative, dict):
        issue("E_NARRATIVE_STRATEGY", "narrative must explain ordering, audience adaptation, selection, and priority stages")
    else:
        for key in ("ordering_rationale", "adaptation_summary", "selection_rationale"):
            if not isinstance(narrative.get(key), str) or len(narrative.get(key, "").strip()) < 20:
                issue("E_NARRATIVE_STRATEGY", f"narrative.{key} must be a substantive string of at least 20 characters")
        priorities = narrative.get("priority_stages")
        if not isinstance(priorities, list) or not priorities or any(stage not in STAGES for stage in priorities):
            issue("E_NARRATIVE_STRATEGY", "narrative.priority_stages must be a nonempty array of valid stages")
    duration = plan.get("duration_minutes")
    if not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0:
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
    layout_name_counts: dict[str, int] = {}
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
            try:
                api = require_pptx()
                baseline_prs = api["Presentation"](str(baseline_path))
                original_count = len(baseline_prs.slides)
                baseline_layouts = all_slide_layouts(baseline_prs)
                layout_names = {value for layout in baseline_layouts for value in (layout.name, layout_partname(layout))}
                layout_name_counts = {name: sum(1 for layout in baseline_layouts if layout.name == name) for name in {layout.name for layout in baseline_layouts}}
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
    stage_seconds: dict[str, int] = {}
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
                issue("E_LAYOUT", f"{slide_id}: layout {layout!r} is absent from the actual baseline; available names/partnames include: {sorted(layout_names)}", "missing_template", slide_id=slide_id)
            elif layout_name_counts.get(str(layout), 0) > 1:
                issue("W_LAYOUT_AMBIGUOUS", f"{slide_id}: layout name {layout!r} occurs on {layout_name_counts[str(layout)]} masters; select it by exact package partname to remove the ambiguity", "missing_template", "warning", slide_id=slide_id)
        if action not in CONTENT_ACTIONS:
            continue
        if not isinstance(item.get("audience_purpose"), str) or len(item.get("audience_purpose", "").strip()) < 10:
            issue("E_AUDIENCE_PURPOSE", f"{slide_id}: audience_purpose must explain why this slide serves the fixed audience", slide_id=slide_id)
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
            if stage in STAGES:
                stage_seconds[stage] = stage_seconds.get(stage, 0) + seconds
        claim = item.get("claim")
        if not isinstance(claim, dict) or not isinstance(claim.get("text"), str) or not claim.get("text", "").strip():
            issue("E_CLAIM", f"{slide_id}: one explicit claim object is required", "ambiguous_claim", slide_id=slide_id)
            claim = {"text": "", "strength": "direct", "evidence_ids": []}
        if claim.get("strength") not in STRENGTH:
            issue("E_CLAIM_STRENGTH", f"{slide_id}: invalid claim strength", "ambiguous_claim", slide_id=slide_id)
        if stage != "title":
            normalized_title = norm(claim.get("text", "")).lower().strip(" :.-")
            if normalized_title in GENERIC_TITLES or len(normalized_title) < 8:
                issue("E_ACTION_TITLE", f"{slide_id}: content-slide claim/title must be a specific source-bounded assertion, not a paper-section label or fragment: {claim.get('text')!r}", "ambiguous_claim", slide_id=slide_id)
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
            if not isinstance(ev.get("short_citation"), str) or len(ev.get("short_citation", "").strip()) < 3:
                issue("E_SHORT_CITATION", f"{slide_id}/{ev_id}: short_citation is required for the visible evidence band", "missing_source", slide_id=slide_id)
            if ev.get("strength") not in STRENGTH:
                issue("E_EVIDENCE_STRENGTH", f"{slide_id}/{ev_id}: invalid evidence strength", "ambiguous_claim", slide_id=slide_id)
            locator = ev.get("locator")
            if not isinstance(locator, dict):
                issue("E_LOCATOR", f"{slide_id}/{ev_id}: locator object is required", "missing_source", slide_id=slide_id)
                locator = {}
            if not any(locator.get(k) for k in ("section", "figure", "table", "equation", "data_cell", "citation")):
                issue("E_LOCATOR_GRANULARITY", f"{slide_id}/{ev_id}: require section, figure, table, equation, data_cell, or citation in addition to page/line", "missing_source", slide_id=slide_id)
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
        slide_evidence[slide_id] = evidence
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
            issue("E_NOTES", f"{slide_id}: speaker_notes with audience_cue, talk_track, transition, and caveats required", slide_id=slide_id)
        else:
            audience_cue = notes.get("audience_cue", "")
            talk = notes.get("talk_track", "")
            transition = notes.get("transition", "")
            caveats = notes.get("caveats", "")
            if not isinstance(audience_cue, str) or len(audience_cue.strip()) < 10:
                issue("E_NOTES", f"{slide_id}: substantive audience_cue is required", slide_id=slide_id)
            if not isinstance(talk, str) or len(talk.strip()) < 20:
                issue("E_NOTES", f"{slide_id}: substantive talk_track is required", slide_id=slide_id)
            if not isinstance(transition, str) or len(transition.strip()) < 5:
                issue("E_NOTES", f"{slide_id}: an explicit transition/closing cue is required", slide_id=slide_id)
            if not isinstance(caveats, (str, list)) or not caveats:
                issue("E_NOTES", f"{slide_id}: caveats must be a nonempty string or list", slide_id=slide_id)
            if not isinstance(talk, str):
                talk = ""
            slide_lines = [claim.get("text", "")] + [b.get("text", "") for b in bullets if isinstance(b, dict)]
            if any(norm(talk).lower() == norm(line).lower() for line in slide_lines):
                issue("E_NOTES_DUPLICATE", f"{slide_id}: talk_track duplicates a slide line", slide_id=slide_id)
            tokens = lambda s: set(re.findall(r"[^\W_]+", s.lower(), re.UNICODE))
            talk_tokens = tokens(talk)
            slide_tokens = tokens(" ".join(slide_lines))
            if talk_tokens and slide_tokens:
                containment = len(talk_tokens & slide_tokens) / len(talk_tokens)
                if containment > 0.85:
                    issue("W_NOTES_DUPLICATIVE", f"{slide_id}: talk_track token containment in slide text is {containment:.2f}; add explanation rather than reading the slide", "layout_issue", "warning", slide_id)
            if isinstance(talk, str) and isinstance(seconds, int):
                density = notes_density(talk)
                density.update({"slide_id": slide_id, "planned_seconds": seconds, "method": "Density heuristic only; planned seconds are an allocation, not measured speaking time"})
                notes_records.append(density)
                if density["speech_units"] > seconds * 4:
                    issue("W_NOTES_DENSITY", f"{slide_id}: {density['speech_units']} speech-like units for {seconds} planned seconds; rehearse and shorten without dropping caveats", "layout_issue", "warning", slide_id)
        visual = item.get("visual")
        if visual is not None:
            if not isinstance(visual, dict) or visual.get("kind") != "source_image":
                issue("E_VISUAL_KIND", f"{slide_id}: only source_image visuals are accepted; generated/placeholder charts are forbidden", "ambiguous_claim", slide_id=slide_id)
            else:
                for key in ("caption", "alt_text"):
                    if not isinstance(visual.get(key), str) or not visual.get(key, "").strip():
                        issue("E_VISUAL_TEXT", f"{slide_id}: visual {key} must be a nonempty source-faithful string", slide_id=slide_id)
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
        for bounds_key in ("body_bounds_inches", "evidence_band_bounds_inches"):
            bounds = item.get(bounds_key)
            if bounds is not None and not isinstance(bounds, dict):
                issue("E_BODY_BOUNDS", f"{slide_id}: {bounds_key} must be an object", "layout_issue", slide_id=slide_id)
        for bounds_key in ("body_bounds_inches", "evidence_band_bounds_inches"):
            bounds = item.get(bounds_key)
            if isinstance(bounds, dict) and slide_width_in and slide_height_in:
                values = [bounds.get(k) for k in ("x", "y", "width", "height")]
                if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values):
                    issue("E_BOUNDS", f"{slide_id}: {bounds_key} requires finite numeric x/y/width/height", "layout_issue", slide_id=slide_id)
                elif bounds["x"] < 0 or bounds["y"] < 0 or bounds["width"] <= 0 or bounds["height"] <= 0 or bounds["x"] + bounds["width"] > slide_width_in or bounds["y"] + bounds["height"] > slide_height_in:
                    issue("E_BOUNDS", f"{slide_id}: {bounds_key} exceeds actual slide dimensions {slide_width_in:.3f} x {slide_height_in:.3f} in", "layout_issue", slide_id=slide_id)
        if isinstance(visual, dict) and isinstance(visual.get("bounds_inches"), dict) and slide_width_in and slide_height_in:
            b = visual["bounds_inches"]
            values = [b.get(k) for k in ("x", "y", "width", "height")]
            if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values) or b["x"] < 0 or b["y"] < 0 or b["width"] <= 0 or b["height"] <= 0 or b["x"] + b["width"] > slide_width_in or b["y"] + b["height"] > slide_height_in:
                issue("E_BOUNDS", f"{slide_id}: visual bounds are invalid or outside actual slide dimensions", "layout_issue", slide_id=slide_id)
    if plan.get("mode") == "create":
        expected_count = sum(1 for item in slides if isinstance(item, dict) and item.get("action") == "create")
    else:
        expected_count = original_count
        expected_count -= sum(1 for item in slides if isinstance(item, dict) and item.get("action") == "delete")
        expected_count += sum(1 for item in slides if isinstance(item, dict) and item.get("action") == "append")
    if plan.get("slide_count") != expected_count:
        issue("E_SLIDE_COUNT", f"Declared slide_count {plan.get('slide_count')} but actions/baseline imply {expected_count}", "contract_issue")
    reserved = plan.get("reserved_qa_seconds") if isinstance(plan.get("reserved_qa_seconds"), int) else 0
    if isinstance(duration, (int, float)) and math.isfinite(duration) and total_talk_seconds + reserved != round(duration * 60):
        issue("E_TIMING_BUDGET", f"Talk seconds ({total_talk_seconds}) + reserved Q&A ({reserved}) must equal fixed duration ({round(duration * 60)})", "contract_issue")
    mapping = final_slide_map(plan, original_count) if plan.get("mode") in ("create", "adapt") else []
    missing_stage_groups = [sorted(group) for group in REQUIRED_STAGE_ALTERNATIVES.get(talk_type, ()) if not stages_seen.intersection(group)]
    if missing_stage_groups:
        message = f"Narrative stage alternatives absent for {talk_type}: {missing_stage_groups}"
        if plan.get("mode") == "create":
            issue("E_NARRATIVE", message, "ambiguous_claim")
        else:
            issue("W_ADAPT_NARRATIVE", message + "; retained slides require full-deck native review", "ambiguous_claim", "warning")
    if isinstance(narrative, dict) and isinstance(narrative.get("priority_stages"), list):
        missing_priorities = [stage for stage in narrative["priority_stages"] if stage not in stages_seen]
        if missing_priorities:
            issue("E_NARRATIVE_PRIORITY", f"Declared priority stages have no modified slide/time allocation: {missing_priorities}", "contract_issue")
    by_slide_id = {item.get("slide_id"): item for item in slides if isinstance(item, dict)}
    ordered_content = [by_slide_id.get(entry.get("plan_slide_id")) for entry in mapping]
    ordered_content = [item for item in ordered_content if item and item.get("action") in CONTENT_ACTIONS]
    stage_sequence = [item.get("stage") for item in ordered_content if item.get("stage") in STAGE_ORDER]
    if stage_sequence != sorted(stage_sequence, key=lambda stage: STAGE_ORDER[stage]):
        issue("E_NARRATIVE_ORDER", f"Modified content stages are not in coherent narrative order: {stage_sequence}; expected nondecreasing {list(STAGE_ORDER)}", "ambiguous_claim")
    qa_entries = plan.get("anticipated_qa")
    if not isinstance(qa_entries, list) or not qa_entries:
        issue("E_QA_REQUIRED", "anticipated_qa must contain source-bound questions and concise answers")
        qa_entries = []
    qa_ids: set[str] = set()
    for qa in qa_entries:
        if not isinstance(qa, dict):
            issue("E_QA_RECORD", "Every anticipated_qa entry must be an object")
            continue
        qa_id = qa.get("id")
        if not isinstance(qa_id, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", qa_id):
            issue("E_QA_ID", f"Invalid Q&A id: {qa_id!r}")
            continue
        if qa_id in qa_ids:
            issue("E_QA_ID", f"Duplicate Q&A id: {qa_id}")
        qa_ids.add(qa_id)
        if qa.get("category") not in {"mechanism", "data", "control", "limitation", "interpretation", "method", "other"}:
            issue("E_QA_CATEGORY", f"{qa_id}: invalid anticipated-Q&A category")
        for key, minimum in (("question", 5), ("answer", 10), ("caveat", 3)):
            if not isinstance(qa.get(key), str) or len(qa.get(key, "").strip()) < minimum:
                issue("E_QA_TEXT", f"{qa_id}: {key} must be a substantive string")
        if isinstance(qa.get("answer"), str) and len(qa["answer"]) > 600:
            issue("E_QA_LENGTH", f"{qa_id}: answer exceeds 600 characters; move detail to source-bound backup material")
        refs = qa.get("evidence_refs")
        linked: list[dict[str, Any]] = []
        referenced_slides: set[str] = set()
        if not isinstance(refs, list) or not refs:
            issue("E_QA_EVIDENCE", f"{qa_id}: evidence_refs must cite slide_id/evidence_id", "missing_source")
            refs = []
        for ref in refs:
            if not isinstance(ref, str) or "/" not in ref:
                issue("E_QA_EVIDENCE", f"{qa_id}: invalid evidence reference {ref!r}", "missing_source")
                continue
            slide_id, ev_id = ref.rsplit("/", 1)
            ev = slide_evidence.get(slide_id, {}).get(ev_id)
            if ev is None:
                issue("E_QA_EVIDENCE", f"{qa_id}: evidence reference does not exist: {ref}", "missing_source")
                continue
            referenced_slides.add(slide_id)
            linked.append(ev)
        backups = qa.get("backup_slide_ids", [])
        if not isinstance(backups, list) or any(not isinstance(x, str) for x in backups):
            issue("E_QA_BACKUP", f"{qa_id}: backup_slide_ids must be a string array")
            backups = []
        for backup in backups:
            if backup not in referenced_slides:
                issue("E_QA_BACKUP", f"{qa_id}: backup slide {backup!r} must contribute at least one evidence_ref; unsupported pointers are forbidden", "missing_source")
        strength = qa.get("answer_strength")
        if strength not in STRENGTH:
            issue("E_QA_STRENGTH", f"{qa_id}: invalid answer_strength", "ambiguous_claim")
        elif linked:
            strongest = max(STRENGTH.get(ev.get("strength"), -1) for ev in linked)
            if strongest < STRENGTH[strength]:
                issue("E_QA_OVERCLAIM", f"{qa_id}: answer_strength exceeds linked evidence", "ambiguous_claim")
        if isinstance(qa.get("answer"), str):
            missing = check_numeric_provenance(qa["answer"], [ev.get("source_text", "") for ev in linked])
            if missing:
                issue("E_QA_NUMERIC_PROVENANCE", f"{qa_id}: answer numbers/units absent from linked quotes: {missing}", "ambiguous_claim")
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
        "talk_type": talk_type,
        "stages_seen": sorted(stages_seen),
        "stage_seconds": stage_seconds,
        "notes_density": notes_records,
        "anticipated_qa_count": len(qa_entries),
        "final_slide_map": mapping,
        "sources": source_records,
        "technical_scope": "Schema, provenance mechanics, audience/time allocation, Q&A references, and source quotation checks only; scientific, narrative, and visual quality require native agent review.",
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
        "slide_evidence": slide_evidence,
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
        if item is None or item.get("action") not in CONTENT_ACTIONS:
            slides.append(mapped | {
                "stage": "other",
                "claim": None,
                "evidence": [],
                "review_required": "Original slide retained and structurally/textually compared; its scientific role was not inferred and no source evidence was assigned.",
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
        "talk_type": plan.get("talk_type"),
        "report_goal": copy.deepcopy(plan.get("report_goal")),
        "audience": copy.deepcopy(plan.get("audience")),
        "narrative": copy.deepcopy(plan.get("narrative")),
        "duration_minutes": plan.get("duration_minutes"),
        "reserved_qa_seconds": plan.get("reserved_qa_seconds"),
        "slide_count": plan.get("slide_count"),
        "sources": context["source_records"],
        "slides": slides,
        "anticipated_qa": copy.deepcopy(plan.get("anticipated_qa", [])),
        "issues": copy.deepcopy(plan.get("issues", [])),
        "validation": context["report"],
        "scope": "Claim-to-source map and technical validation, not scientific certification. Retained unrelated slides have no inferred source evidence.",
    }


def qa_map(context: dict[str, Any]) -> dict[str, Any]:
    plan = context["plan"]
    final_numbers = {entry.get("plan_slide_id"): entry.get("final_slide") for entry in context["mapping"]}
    questions = []
    for raw in plan.get("anticipated_qa", []):
        item = copy.deepcopy(raw)
        resolved = []
        for ref in raw.get("evidence_refs", []):
            slide_id, ev_id = ref.rsplit("/", 1)
            evidence = copy.deepcopy(context["slide_evidence"].get(slide_id, {}).get(ev_id, {}))
            evidence.update({
                "evidence_ref": ref,
                "slide_id": slide_id,
                "final_slide": final_numbers.get(slide_id),
                "quote_verification": context["quote_records"].get(ref, {"status": "not_requested" if not context["report"]["quote_verification"]["requested"] else "not_checked"}),
            })
            resolved.append(evidence)
        item["resolved_evidence"] = resolved
        item["backup_final_slides"] = [final_numbers.get(slide_id) for slide_id in raw.get("backup_slide_ids", [])]
        questions.append(item)
    return {
        "schema_version": "1.0",
        "case_id": plan.get("case_id"),
        "synthetic": bool(plan.get("synthetic", False)),
        "plan_sha256": sha256(context["plan_path"]),
        "talk_type": plan.get("talk_type"),
        "audience": copy.deepcopy(plan.get("audience")),
        "questions": questions,
        "sources": context["source_records"],
        "validation": {"status": context["report"]["status"], "quote_verification": context["report"]["quote_verification"]},
        "scope": "Only prepared answers explicitly linked to existing source evidence; no claim of completeness or scientific certification.",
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


def slide_fingerprint(slide: Any) -> dict[str, Any]:
    shapes = []
    for shape in slide.shapes:
        shapes.append({
            "name": shape.name,
            "shape_type": str(shape.shape_type),
            "placeholder": str(shape.placeholder_format.type) if getattr(shape, "is_placeholder", False) else None,
            "text": shape.text if getattr(shape, "has_text_frame", False) else None,
            "bounds": shape_bounds(slide, shape),
        })
    notes = ""
    try:
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = slide.notes_slide.notes_text_frame.text
    except Exception:
        notes = "<unavailable>"
    return {"layout": slide.slide_layout.name, "shapes": shapes, "notes": notes}


def inspect_presentation(path: Path) -> dict[str, Any]:
    api = require_pptx()
    prs = api["Presentation"](str(path))
    report: dict[str, Any] = {
        "schema_version": "1.0",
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
    }
    for master_index, master in enumerate(prs.slide_masters, 1):
        report["masters"].append({
            "master_index": master_index,
            "layout_count": len(master.slide_layouts),
            "layouts": [{
                "name": layout.name,
                "partname": layout_partname(layout),
                "placeholders": [{
                    "idx": ph.placeholder_format.idx,
                    "type": str(ph.placeholder_format.type),
                    "name": ph.name,
                    "bounds_emu": shape_bounds(layout, ph),
                } for ph in layout.placeholders],
            } for layout in master.slide_layouts],
        })
    for index, slide in enumerate(prs.slides, 1):
        shapes = []
        for shape in slide.shapes:
            shapes.append({
                "name": shape.name,
                "shape_type": str(shape.shape_type),
                "placeholder_idx": shape.placeholder_format.idx if getattr(shape, "is_placeholder", False) else None,
                "placeholder_type": str(shape.placeholder_format.type) if getattr(shape, "is_placeholder", False) else None,
                "bounds_emu": shape_bounds(slide, shape),
                "text": shape.text if getattr(shape, "has_text_frame", False) else None,
            })
        notes = None
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = slide.notes_slide.notes_text_frame.text
        report["slides"].append({"slide": index, "layout": slide.slide_layout.name, "shapes": shapes, "notes": notes})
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
    report["scope"] = "Actual PPTX structure only; not a rendering, scientific, or aesthetic certification."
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


def default_evidence_bounds(slide: Any, context: dict[str, Any]) -> dict[str, float]:
    api = require_pptx()
    latent = {api["PP_PLACEHOLDER"].DATE, api["PP_PLACEHOLDER"].FOOTER, api["PP_PLACEHOLDER"].SLIDE_NUMBER}
    footer_tops = []
    for shape in slide.shapes:
        if getattr(shape, "is_placeholder", False) and shape.placeholder_format.type in latent:
            bounds = shape_bounds(slide, shape)
            if bounds:
                footer_tops.append(bounds[1] / EMUS_PER_INCH)
    anchor = min(footer_tops) if footer_tops else context["slide_height_in"] - 0.10
    return {
        "x": 0.55,
        "y": max(0.0, anchor - 0.46),
        "width": max(0.1, context["slide_width_in"] - 1.10),
        "height": 0.34,
    }


def add_evidence_band(slide: Any, item: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    api = require_pptx()
    evidence_by_id = {ev.get("id"): ev for ev in item.get("evidence", [])}
    citations = []
    for ev_id in used_evidence_ids(item):
        ev = evidence_by_id.get(ev_id)
        if ev and ev.get("short_citation") and ev["short_citation"] not in citations:
            citations.append(ev["short_citation"])
    if not citations:
        raise SkillError("E_SHORT_CITATION", f"{item['slide_id']}: no used evidence citation is available for the visible evidence band", "missing_source")
    text = f"Evidence: {item['claim']['strength']} | " + "; ".join(citations)
    bounds = item.get("evidence_band_bounds_inches", default_evidence_bounds(slide, context))
    x, y = (int(round(bounds[k] * EMUS_PER_INCH)) for k in ("x", "y"))
    width, height = (int(round(bounds[k] * EMUS_PER_INCH)) for k in ("width", "height"))
    box = slide.shapes.add_textbox(x, y, width, height)
    box.name = f"EVD_{item['slide_id']}"
    frame = box.text_frame
    frame.clear()
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
    frame.word_wrap = True
    frame.auto_size = api["MSO_AUTO_SIZE"].NONE
    frame.paragraphs[0].text = text
    font = item.get("font", {})
    for paragraph in frame.paragraphs:
        apply_font_to_paragraph(paragraph, {"name": font.get("name"), "evidence_size_pt": font.get("evidence_size_pt", 12)}, "evidence_size_pt", api["Pt"])
    return {"shape": box.name, "text": text, "bounds_emu": [x, y, width, height], "citation_count": len(citations)}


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
        else:
            effective_body = shape_bounds(slide, body)
            if not effective_body:
                raise SkillError("E_BODY_BOUNDS", f"{item['slide_id']}: effective inherited body geometry is unavailable; set explicit body_bounds_inches", "missing_template")
            body.left, body.top, body.width, body.height = effective_body
            band = item.get("evidence_band_bounds_inches", default_evidence_bounds(slide, context))
            max_body_bottom = int(round((band["y"] - 0.08) * EMUS_PER_INCH))
            if body.top + body.height > max_body_bottom:
                new_height = max_body_bottom - body.top
                if new_height < int(round(0.5 * EMUS_PER_INCH)):
                    raise SkillError("E_BODY_BOUNDS", f"{item['slide_id']}: evidence band leaves less than 0.5 inch for the body; set explicit compatible bounds", "layout_issue")
                body.height = new_height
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
    evidence_band_record = add_evidence_band(slide, item, context)
    notes = item["speaker_notes"]
    caveats = notes["caveats"]
    if isinstance(caveats, list):
        caveats = "\n".join(f"- {entry}" for entry in caveats)
    related_qa = [qa["id"] for qa in context["plan"].get("anticipated_qa", []) if any(ref.startswith(item["slide_id"] + "/") for ref in qa.get("evidence_refs", []))]
    qa_line = ", ".join(related_qa) if related_qa else "none linked"
    notes_text = (
        f"Timing: {item['time_seconds']} seconds planned (allocation, not measured delivery)\n\n"
        f"Audience cue: {notes['audience_cue'].strip()}\n\n"
        f"{notes['talk_track'].strip()}\n\nTransition: {notes['transition'].strip()}\n\n"
        f"Caveats:\n{caveats}\n\nQ&A map keys: {qa_line}\n\nEvidence map key: {item['slide_id']}"
    )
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
        "layout_partname": layout_partname(slide.slide_layout),
        "cloned_footer_placeholders": cloned_footer,
        "replaced_existing_shapes": replace,
        "preserved_shape_names": sorted(preserve_names),
        "visual": visual_record,
        "evidence_band": evidence_band_record,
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
            if item.get("action") in ("create", "append") and not layout_matches(slide.slide_layout, str(item.get("layout"))):
                add("E_LAYOUT", f"Slide uses {slide.slide_layout.name!r} ({layout_partname(slide.slide_layout)}), plan requires {item.get('layout')!r}", slide=final_index)
            if item.get("action") == "replace" and item.get("layout") and not layout_matches(slide.slide_layout, str(item["layout"])):
                add("E_LAYOUT", f"Replacement slide layout changed unexpectedly to {slide.slide_layout.name!r}", slide=final_index)
            if not slide.has_notes_slide or slide.notes_slide.notes_text_frame is None or not slide.notes_slide.notes_text_frame.text.strip():
                add("E_NOTES_MISSING", "Generated slide has no speaker notes", slide=final_index)
            else:
                notes_text = slide.notes_slide.notes_text_frame.text
                required_notes = (f"Timing: {item['time_seconds']} seconds planned", "Audience cue:", "Transition:", "Caveats:", f"Evidence map key: {item['slide_id']}")
                for marker in required_notes:
                    if marker not in notes_text:
                        add("E_NOTES_CONTENT", f"Generated slide notes lack {marker!r}", slide=final_index)
            evidence_shape = next((shape for shape in slide.shapes if shape.name == f"EVD_{item['slide_id']}"), None)
            if evidence_shape is None or not getattr(evidence_shape, "has_text_frame", False) or f"Evidence: {item['claim']['strength']}" not in evidence_shape.text:
                add("E_EVIDENCE_VISIBILITY", "Generated slide lacks its visible evidence-strength/citation band", slide=final_index)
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
        evidence_bands = [s for s in text_shapes if s.name.startswith("EVD_")]
        for band in evidence_bands:
            a = shape_bounds(slide, band)
            for other in text_shapes:
                if other is band:
                    continue
                b = shape_bounds(slide, other)
                ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
                iy = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
                if ix * iy > 0.02 * min(a[2] * a[3], b[2] * b[3]):
                    add("W_EVIDENCE_BAND_OVERLAP", f"Evidence band {band.name!r} overlaps text {other.name!r}; adjust actual placeholder/band bounds", "warning", final_index)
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
        "explicit_fonts": sorted(explicit_fonts),
        "font_discovery": {k: v for k, v in font_report.items() if k != "families"},
        "final_slide_map": context["mapping"],
        "technical_scope": "Structural and deterministic risk checks only. Passing does not certify source fidelity, scientific correctness, visual quality, or renderer fidelity; inspect every rendered slide.",
    }


def build_deck(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan).resolve()
    output = Path(args.output).resolve()
    evidence_path = Path(args.evidence_map).resolve()
    qa_path = Path(args.qa_map).resolve()
    audit_path = Path(args.audit).resolve()
    run_path = Path(args.run_record).resolve()
    original_copy = Path(args.original_copy).resolve() if args.original_copy else None
    targets = [output, evidence_path, qa_path, audit_path, run_path] + ([original_copy] if original_copy else [])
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
            layout = select_layout(prs, item["layout"])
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
                    if item.get("layout") and not layout_matches(slide.slide_layout, str(item["layout"])):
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
                layout = select_layout(prs, item["layout"])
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
    mapping["structural_audit"] = {"path": str(audit_path), "status": audit["status"]}
    mapping["qa_map"] = {"path": str(qa_path)}
    write_json(evidence_path, mapping, overwrite=False)
    questions = qa_map(context)
    questions["pptx"] = {"path": str(output), "sha256": sha256(output)}
    write_json(qa_path, questions, overwrite=False)
    artifacts = [
        {"kind": "editable_pptx", "path": str(output)},
        {"kind": "evidence_map", "path": str(evidence_path)},
        {"kind": "qa_map", "path": str(qa_path)},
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


def initial_result(case: dict[str, Any], case_path: Path, task_path: Path | None, resources_path: Path | None = None) -> dict[str, Any]:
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
        "input_record": {"case_path": str(case_path), "case_sha256": sha256(case_path), "task_path": str(task_path) if task_path else None, "task_sha256": sha256(task_path) if task_path else None, "resources_path": str(resources_path) if resources_path else None, "resources_sha256": sha256(resources_path) if resources_path else None},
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
        "structural_audit": "structural_audit", "qa_map": "qa_map", "anticipated_qa": "qa_map", "original_pptx": "original_pptx", "original_deck": "original_pptx",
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


def load_review_record(path: Path, expected_slides: int) -> list[dict[str, Any]]:
    """Validate an actual ordered per-page review; never invent observations."""
    data = load_json(path)
    entries = data.get("slides") if isinstance(data, dict) else None
    if not isinstance(entries, list) or [e.get("slide") if isinstance(e, dict) else None for e in entries] != list(range(1, expected_slides + 1)):
        raise SkillError("E_REVIEW_RECORD", f"Review record must contain exactly one ordered entry per final slide 1..{expected_slides}", "contract_issue")
    normalized: list[dict[str, Any]] = []
    for index, entry in enumerate(entries, 1):
        if entry.get("status") not in {"pass", "fail", "unknown"}:
            raise SkillError("E_REVIEW_RECORD", f"Review slide {index} has invalid status", "contract_issue")
        observations = entry.get("observations")
        if not isinstance(observations, str) or len(observations.strip()) < 10:
            raise SkillError("E_REVIEW_RECORD", f"Review slide {index} lacks page-specific observations", "contract_issue")
        checks = entry.get("checks")
        if not isinstance(checks, dict) or set(checks) != set(PAGE_REVIEW_CHECKS):
            raise SkillError("E_REVIEW_RECORD", f"Review slide {index} must provide exactly the checks {list(PAGE_REVIEW_CHECKS)}", "contract_issue")
        if any(value not in {"pass", "fail", "unknown", "not_applicable"} for value in checks.values()):
            raise SkillError("E_REVIEW_RECORD", f"Review slide {index} has an invalid check value", "contract_issue")
        if entry["status"] == "pass" and any(value not in {"pass", "not_applicable"} for value in checks.values()):
            raise SkillError("E_REVIEW_RECORD", f"Review slide {index} claims pass despite unresolved checks", "contract_issue")
        normalized.append({"slide": index, "status": entry["status"], "observations": observations.strip(), "checks": checks})
    return normalized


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
    kinds: set[str] = set()
    for value in args.run or []:
        path = Path(value).resolve()
        run = load_json(path)
        if not isinstance(run, dict) or run.get("run_schema") != RUN_SCHEMA:
            raise SkillError("E_RUN_SCHEMA", f"Unsupported run record: {path}", "contract_issue")
        if run.get("kind") in kinds:
            raise SkillError("E_RUN_DUPLICATE", "Supply at most one final build and one final render run", "contract_issue")
        if run.get("kind") == "build" and run.get("case_id") != case.get("case_id"):
            raise SkillError("E_CASE_ID", f"Build run case_id {run.get('case_id')!r} does not match case {case.get('case_id')!r}", "contract_issue")
        if run.get("kind") == "render" and run.get("case_id") is not None and run.get("case_id") != case.get("case_id"):
            raise SkillError("E_CASE_ID", f"Render run case_id {run.get('case_id')!r} does not match case {case.get('case_id')!r}", "contract_issue")
        kinds.add(run.get("kind"))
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
    build = next((r for r in runs if r.get("kind") == "build"), None)
    render = next((r for r in runs if r.get("kind") == "render"), None)
    blockers: list[str] = []
    page_reviews: list[dict[str, Any]] = []
    page_review_path: Path | None = None
    if args.page_review:
        page_review_path = Path(args.page_review).resolve()
        render_count = (render or {}).get("pptx", {}).get("slide_count")
        if not isinstance(render_count, int) or render_count < 1:
            blockers.append("A page-review record needs a render run with a measured PPTX slide count")
        else:
            try:
                page_reviews = load_review_record(page_review_path, render_count)
            except SkillError as exc:
                blockers.append(f"Page-review record rejected: [{exc.code}] {exc}")
        if page_reviews:
            failed = [entry["slide"] for entry in page_reviews if entry["status"] != "pass"]
            if failed:
                blockers.append(f"Page-review records for slides {failed} are not pass; revise and rerender instead of certifying")
    if args.status == "complete":
        if "output_contract" not in case or not isinstance(case.get("output_contract"), (dict, list)):
            blockers.append("Actual case.json has no enumerable output_contract")
        if args.page_review is None:
            blockers.append("Complete requires --page-review with actual per-slide observations/checks; a bare attestation is not enough")
    for run in runs:
        if run.get("kind") == "render" and args.status == "complete" and run.get("case_id") != case.get("case_id"):
            blockers.append(f"Render run case_id {run.get('case_id')!r} does not match case {case.get('case_id')!r}")
    if bad_artifacts:
        blockers.append(f"Missing/changed artifacts: {[{'path': a.get('path'), 'verification': a.get('verification')} for a in bad_artifacts]}")
    if args.status == "complete":
        if build is None or render is None:
            blockers.append("Complete requires one actual build run and one actual render run")
        if build is not None:
            build_kinds = {a.get("kind") for a in build.get("artifacts", [])}
            for required_kind in ("editable_pptx", "evidence_map", "qa_map", "structural_audit"):
                if required_kind not in build_kinds:
                    blockers.append(f"Build run lacks required {required_kind} artifact")
            if build.get("status") != "complete":
                blockers.append("Build/structural audit is not complete")
            quote = build.get("quote_verification", {})
            if not quote.get("requested") or quote.get("failed") or quote.get("verified", 0) < 1:
                blockers.append("Complete requires requested, successful source quote verification")
            if build.get("pptx", {}).get("sha256") != (render or {}).get("pptx", {}).get("sha256"):
                blockers.append("Rendered PPTX hash differs from final build PPTX")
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
        "review": {
            "agent_rendered_slide_review": bool(args.reviewed),
            "review_note": args.review_note,
            "page_review_record": str(page_review_path) if page_review_path else None,
            "page_reviews": page_reviews,
            "scientific_certification": False,
            "scope": "Attestation of actual inspection plus per-page observations/checks; not independent scientific peer review",
        },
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
        for required in ("editable_pptx", "rendered_pdf", "slide_png", "evidence_map", "qa_map", "structural_audit"):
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
    for name in ("synthetic_plan.json", "synthetic_case.json", "synthetic_material.md", "synthetic_figure.txt"):
        shutil.copy2(examples / name, out_dir / name)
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
    write_json(out_dir / "create_plan.json", create_plan)
    adapt_plan = copy.deepcopy(create_plan)
    adapt_plan["mode"] = "adapt"
    adapt_plan.pop("template_path", None)
    adapt_plan["starting_deck_path"] = "starting-deck.pptx"
    adapt_plan["slide_count"] = 8
    for index, item in enumerate(adapt_plan["slides"], 1):
        item["action"] = "replace"
        item["target_slide"] = index
    adapt_plan["slides"].append({"slide_id": "s08-retained-appendix", "action": "retain", "target_slide": 8})
    write_json(out_dir / "adapt_plan.json", adapt_plan)
    record = {
        "synthetic": True,
        "official_case": False,
        "template": str(template),
        "template_sha256": sha256(template),
        "starting_deck": str(starting_deck),
        "starting_deck_sha256": sha256(starting_deck),
        "create_plan": str(out_dir / "create_plan.json"),
        "adapt_plan": str(out_dir / "adapt_plan.json"),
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

    p = sub.add_parser("build", help="Create from an actual template or adapt an actual starting deck")
    p.add_argument("--plan", required=True)
    p.add_argument("--root")
    p.add_argument("--output", required=True)
    p.add_argument("--evidence-map", required=True)
    p.add_argument("--qa-map", required=True)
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
    p.add_argument("--resources", help="Explicit path to the harness-exposed environment/resources.yaml")
    p.add_argument("--output", required=True)
    p.add_argument("--update", action="store_true")

    p = sub.add_parser("finalize-result", help="Merge actual build/render runs without dropping contract fields")
    p.add_argument("--case", required=True)
    p.add_argument("--result", required=True)
    p.add_argument("--run", action="append")
    p.add_argument("--status", choices=("partial", "complete", "failed"), required=True)
    p.add_argument("--reviewed", action="store_true")
    p.add_argument("--page-review", help="JSON with one ordered actual observation/check record per final rendered slide")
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
            resources_path = Path(args.resources).resolve() if args.resources else None
            if resources_path and not resources_path.is_file():
                raise SkillError("E_INPUT_NOT_FOUND", f"environment/resources.yaml not found at explicit path: {resources_path}", "tool_failure")
            fresh = initial_result(case, case_path, task_path, resources_path)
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
