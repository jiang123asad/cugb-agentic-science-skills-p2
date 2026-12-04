#!/usr/bin/env python3
"""Academic PPTX template and format adaptation: real whole-deck adaptation.

Engine: direct OOXML editing of the actual PPTX package.  Master, layout and
theme parts are never rewritten, so inheritance of slide size, masters,
layouts, placeholders, theme fonts/colors, footers and page numbers is a
verifiable property of the produced file rather than repainted default slides.

Commands: detect, inspect, fingerprint, compare, map-layouts, validate, build,
audit, evidence-map, render, make-fixture, selftest, init-result,
finalize-result, check-result.

No network access and no package installation are performed.  Technical checks
never certify scientific content, aesthetic quality, or render state; the agent
must inspect every rendered slide.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import uuid
import zipfile
from pathlib import Path
from typing import Any, Iterable
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pptx_forensics as fx  # noqa: E402

TOOL_VERSION = "1.1.0"
RUN_SCHEMA = "academic-template-adapter-run-1.0"
PLAN_SCHEMA = "1.0"
CT_SLIDE = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
CT_NOTES_SLIDE = "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"
OVERRIDABLE_EXT = ("xml", "rels")
ROLES = ("title", "section", "agenda", "content", "figure", "table", "comparison", "mixed", "closing", "other")
ACTIONS = ("retain", "adapt", "delete", "append", "create")
CONTENT_ACTIONS = ("adapt", "append", "create")
NUMBER_UNIT_RE = re.compile(
    r"(?<![\w.])\d+(?:\.\d+)?\s*(?:%|ms|s|min|h|Hz|kHz|MHz|KB|MB|GB|mM|µM|μM|nM|mol|mL|µL|μL|L|mg|kg|cm|mm|nm|µm|μm|°C|K|bp|kb|fold|x)\b",
    re.IGNORECASE,
)
STRENGTH = {"unverified": 0, "speculative": 1, "suggested": 2, "supported": 3, "direct": 4}


class SkillError(Exception):
    def __init__(self, code: str, message: str, category: str = "input", exit_code: int = 2):
        super().__init__(message)
        self.code = code
        self.category = category
        self.exit_code = exit_code


# --------------------------------------------------------------------------- #
# generic helpers
# --------------------------------------------------------------------------- #
def no_duplicate_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON key: {key}")
        out[key] = value
    return out


def load_json(path: Path) -> Any:
    if not path.is_file():
        raise SkillError("E_INPUT_NOT_FOUND", f"Required JSON file is missing: {path}", "missing_source")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise SkillError("E_INPUT_UNREADABLE", f"Cannot read {path}: {exc}")
    try:
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=no_duplicate_pairs)
    except UnicodeDecodeError as exc:
        raise SkillError("E_UTF8", f"Not valid UTF-8: {path}: {exc}")
    except (json.JSONDecodeError, ValueError) as exc:
        raise SkillError("E_JSON", f"Invalid JSON at {path}: {exc}")


def write_json(path: Path, value: Any, *, overwrite: bool = True) -> None:
    if path.exists() and not overwrite:
        raise SkillError("E_OUTPUT_EXISTS", f"Refusing to overwrite versioned output: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{time.time_ns()}.tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def resolve_path(value: str | Path, base: Path) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = base / path
    return path.resolve()


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text or "")).strip()


def norm_tight(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", text or ""))


def unique_dicts(values: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for value in values:
        key = fx.canonical_hash(value)
        if key not in seen:
            seen.add(key)
            out.append(value)
    return out


def artifact(path: Path, kind: str, **extra: Any) -> dict[str, Any]:
    record = {"kind": kind, "path": str(Path(path).resolve()), "sha256": fx.sha256_file(Path(path)), "bytes": Path(path).stat().st_size}
    record.update({k: v for k, v in extra.items() if v is not None})
    return record


def tool_versions() -> dict[str, Any]:
    info: dict[str, Any] = {"tool_version": TOOL_VERSION, "python": sys.version.split()[0], "platform": sys.platform}
    try:
        import pptx  # type: ignore
        info["python_pptx"] = pptx.__version__
    except Exception as exc:
        info["python_pptx"] = None
        info["python_pptx_error"] = type(exc).__name__
    try:
        import pymupdf  # type: ignore
        info["pymupdf"] = getattr(pymupdf, "__version__", "unknown")
    except Exception:
        info["pymupdf"] = None
    try:
        from PIL import Image  # type: ignore
        import PIL  # type: ignore
        info["pillow"] = PIL.__version__
    except Exception:
        info["pillow"] = None
    try:
        from importlib.metadata import version as package_version
        info["pywin32"] = package_version("pywin32")
    except Exception:
        info["pywin32"] = None
    for name in ("soffice", "libreoffice", "pdftoppm", "pdftotext", "pdffonts", "fc-list"):
        info[name] = shutil.which(name)
    info["powerpoint_exe"] = find_powerpoint()
    return info


def find_powerpoint() -> str | None:
    if not sys.platform.startswith("win"):
        return None
    candidates = [
        r"C:\Program Files\Microsoft Office\root\Office16\POWERPNT.EXE",
        r"C:\Program Files (x86)\Microsoft Office\root\Office16\POWERPNT.EXE",
        r"C:\Program Files\Microsoft Office\Office16\POWERPNT.EXE",
        r"C:\Program Files\Microsoft Office\Office15\POWERPNT.EXE",
    ]
    for item in candidates:
        if Path(item).is_file():
            return item
    return None


def xml_register_ct() -> None:
    for prefix, uri in fx.NS.items():
        ET.register_namespace("" if prefix == "ct" or prefix == "pr" else prefix, uri)


# --------------------------------------------------------------------------- #
# OPC package layer (stdlib only)
# --------------------------------------------------------------------------- #
class Package:
    """A writable PPTX package that preserves untouched parts byte-for-byte."""

    def __init__(self, path: Path):
        self.path = Path(path).resolve()
        if not self.path.is_file():
            raise SkillError("E_BASELINE_NOT_FOUND", f"PPTX not found: {self.path}", "missing_template")
        try:
            with zipfile.ZipFile(self.path) as zf:
                bad = zf.testzip()
                if bad:
                    raise SkillError("E_PPTX_CORRUPT", f"Corrupt ZIP member {bad}: {self.path}", "missing_template")
                self.parts: dict[str, bytes] = {}
                self.order: list[str] = []
                for name in zf.namelist():
                    if name.endswith("/"):
                        continue
                    self.parts[name] = zf.read(name)
                    self.order.append(name)
        except zipfile.BadZipFile as exc:
            raise SkillError("E_PPTX_NOT_ZIP", f"Not a PPTX ZIP package: {self.path}: {exc}", "missing_template")
        if "ppt/presentation.xml" not in self.parts:
            raise SkillError("E_PPTX_NOT_PRESENTATION", f"Missing ppt/presentation.xml: {self.path}", "missing_template")
        xml_register_ct()
        self.original_hashes = {name: fx.sha256_bytes(blob) for name, blob in self.parts.items()}
        self.added: list[str] = []
        self.removed: list[str] = []
        self.changed: list[str] = []

    # -- access ------------------------------------------------------------ #
    def root(self, partname: str) -> ET.Element:
        if partname not in self.parts:
            raise SkillError("E_PART_MISSING", f"Referenced part missing: {partname} in {self.path}", "missing_template")
        return fx.parse_xml(self.parts[partname], partname)

    def set_root(self, partname: str, element: ET.Element) -> None:
        blob = ET.tostring(element, encoding="utf-8", xml_declaration=True)
        self.write_part(partname, blob)

    def write_part(self, partname: str, blob: bytes) -> None:
        if partname not in self.parts:
            self.added.append(partname)
            self.order.append(partname)
        elif partname not in self.changed and self.parts[partname] != blob:
            self.changed.append(partname)
        self.parts[partname] = blob

    def drop_part(self, partname: str) -> None:
        if partname in self.parts:
            self.parts.pop(partname)
            if partname in self.order:
                self.order.remove(partname)
            self.removed.append(partname)
        rels = fx.rels_name(partname)
        if rels in self.parts:
            self.parts.pop(rels)
            if rels in self.order:
                self.order.remove(rels)
            self.removed.append(rels)

    def rels(self, partname: str) -> list[dict[str, Any]]:
        return fx.read_rels(self.parts, partname)

    def set_rels(self, partname: str, rels: Iterable[dict[str, Any]]) -> None:
        self.write_part(fx.rels_name(partname), rels_to_xml(list(rels)))

    def rel_for(self, partname: str, reltype: str) -> dict[str, Any] | None:
        return fx.relationship(self.rels(partname), reltype)

    def add_rel(self, source_part: str, reltype: str, target_part: str, *, external: bool = False) -> str:
        rels = self.rels(source_part)
        used = {r["id"] for r in rels}
        index = 1
        while f"rId{index}" in used:
            index += 1
        rid = f"rId{index}"
        rels.append({
            "id": rid,
            "type": reltype,
            "target": target_part if external else fx.relative_target(source_part, target_part),
            "external": external,
            "resolved_part": None if external else target_part,
        })
        self.set_rels(source_part, rels)
        return rid

    def next_partname(self, prefix: str, suffix: str = ".xml") -> str:
        pattern = re.compile(rf"^{re.escape(prefix)}(\d+){re.escape(suffix)}$")
        highest = 0
        for name in self.parts:
            match = pattern.match(name)
            if match:
                highest = max(highest, int(match.group(1)))
        return f"{prefix}{highest + 1}{suffix}"

    # -- content types ----------------------------------------------------- #
    def content_types(self) -> ET.Element:
        if "[Content_Types].xml" not in self.parts:
            raise SkillError("E_CONTENT_TYPES", "Missing [Content_Types].xml", "missing_template")
        return fx.parse_xml(self.parts["[Content_Types].xml"], "[Content_Types].xml")

    def ensure_override(self, partname: str, content_type: str) -> None:
        original = self.parts["[Content_Types].xml"]
        root = self.content_types()
        target = "/" + partname.lstrip("/")
        for item in root.findall(fx.qn("ct:Override")):
            if item.get("PartName") == target:
                return
        ET.SubElement(root, fx.qn("ct:Override"), {"PartName": target, "ContentType": content_type})
        self.write_part("[Content_Types].xml", roundtrip_part(original, root))

    def drop_override(self, partname: str) -> None:
        if "[Content_Types].xml" not in self.parts:
            return
        original = self.parts["[Content_Types].xml"]
        root = self.content_types()
        target = "/" + partname.lstrip("/")
        found = False
        for item in list(root.findall(fx.qn("ct:Override"))):
            if item.get("PartName") == target:
                root.remove(item)
                found = True
        if found:
            self.write_part("[Content_Types].xml", roundtrip_part(original, root))

    def ensure_default(self, extension: str, content_type: str) -> None:
        original = self.parts["[Content_Types].xml"]
        root = self.content_types()
        for item in root.findall(fx.qn("ct:Default")):
            if (item.get("Extension") or "").lower() == extension.lower():
                return
        ET.SubElement(root, fx.qn("ct:Default"), {"Extension": extension, "ContentType": content_type})
        self.write_part("[Content_Types].xml", roundtrip_part(original, root))

    # -- presentation ------------------------------------------------------ #
    @property
    def presentation(self) -> ET.Element:
        return self.root("ppt/presentation.xml")

    def slide_part_sequence(self) -> list[str]:
        pres = self.presentation
        rels = self.rels("ppt/presentation.xml")
        out = []
        container = pres.find(qn := fx.qn("p:sldIdLst"))
        if container is None:
            return out
        for node in container.findall(fx.qn("p:sldId")):
            rid = node.get(fx.qn("r:id"))
            rel = next((r for r in rels if r["id"] == rid), None)
            if rel:
                out.append(rel["resolved_part"])
        return out

    def save(self, destination: Path) -> None:
        destination = Path(destination).resolve()
        if destination.exists():
            raise SkillError("E_OUTPUT_EXISTS", f"Refusing to overwrite existing PPTX: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        tmp = destination.with_name(destination.name + f".{time.time_ns()}.tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            for name in self.order:
                if name in self.parts:
                    zf.writestr(name, self.parts[name])
            for name in self.added:
                if name in self.parts and name not in self.order:
                    zf.writestr(name, self.parts[name])
        tmp.replace(destination)
        self.path = destination

    def structure_report(self) -> dict[str, Any]:
        return {
            "unchanged_parts": len([n for n in self.original_hashes if n not in self.changed and n not in self.removed and n in self.parts]),
            "changed_parts": sorted(set(self.changed)),
            "added_parts": sorted(set(self.added)),
            "removed_parts": sorted(set(self.removed)),
            "masters_untouched": all(n not in self.changed and n not in self.removed for n in self.original_hashes if n.startswith("ppt/slideMasters/")),
            "layouts_untouched": all(n not in self.changed and n not in self.removed for n in self.original_hashes if n.startswith("ppt/slideLayouts/")),
            "themes_untouched": all(n not in self.changed and n not in self.removed for n in self.original_hashes if n.startswith("ppt/theme/")),
        }


# --------------------------------------------------------------------------- #
# template model, layout catalog and role inference
# --------------------------------------------------------------------------- #
def placeholder_signature(shape: dict[str, Any]) -> str:
    ph = shape.get("placeholder") or {}
    return f"{ph.get('type')}:{ph.get('idx')}"


def placeholder_signature_compatible(left: str, right: str) -> bool:
    """OOXML inheritance matching, including latent footers and default bodies."""
    ltype, _, lidx = left.partition(":")
    rtype, _, ridx = right.partition(":")
    if ltype in fx.LATENT_PH or rtype in fx.LATENT_PH:
        return ltype == rtype
    if lidx != ridx:
        return False
    body_types = {"body", "obj", "body-default", "txBody"}
    title_types = {"title", "ctrTitle"}
    return (ltype in body_types and rtype in body_types) or (ltype in title_types and rtype in title_types) or ltype == rtype


def infer_role(layout: dict[str, Any], deck: dict[str, Any]) -> str:
    name = (layout.get("name") or "").lower()
    phs = [s.get("placeholder") or {} for s in layout.get("placeholders", [])]
    types = {p.get("type") for p in phs}
    idxs = {p.get("idx") for p in phs}
    picture = any(t in types for t in ("pic", "picture")) or "pic" in name or "picture" in name or "image" in name
    table_like = "tbl" in types
    centered_title = "ctrTitle" in types
    title = "title" in types or centered_title
    # python-pptx and many real templates omit @type on object placeholders;
    # pptx_forensics calls these body-default.  Treating them as non-body made
    # ordinary content pages look like title-only/section pages.
    body = bool(types.intersection({"body", "obj", "body-default", "txBody"}))
    secondary = len({i for i in idxs if i not in (0, 10, 11, 12)}) >= 2 or "two" in name or "comparison" in name
    if "closing" in name or "thank" in name or "contact" in name:
        return "closing"
    if "section" in name or "divider" in name:
        return "section"
    if "agenda" in name or "toc" in name or "contents" in name:
        return "agenda"
    if centered_title or "title slide" in name:
        return "title"
    if picture:
        return "figure"
    if table_like:
        return "table"
    if secondary and body:
        return "comparison"
    if title and body:
        return "content"
    if "title only" in name or (title and not body):
        return "section"
    return "other" if not layout.get("placeholders") else "mixed"


def geometry_area(shape: dict[str, Any]) -> float:
    bounds = (shape.get("bounds_emu") or {}).get("inches") or {}
    return float(bounds.get("cx") or 0) * float(bounds.get("cy") or 0)


def layout_catalog(inspection: dict[str, Any]) -> list[dict[str, Any]]:
    catalog = []
    for partname, layout in inspection.get("layouts", {}).items():
        master_part = layout.get("master_part")
        theme_part = (inspection.get("masters", {}).get(master_part, {}) or {}).get("theme_part")
        phs = []
        for shape in layout.get("placeholders", []):
            ph = shape.get("placeholder") or {}
            phs.append({
                "signature": placeholder_signature(shape),
                "type": ph.get("type"),
                "idx": ph.get("idx"),
                "name": shape.get("name"),
                "orient": ph.get("orient"),
                "bounds_inches": (shape.get("bounds_emu") or {}).get("inches"),
                "size_inherited_from": "layout" if shape.get("bounds_emu") else "master",
                "level_styles": shape.get("list_style_levels"),
            })
        title = next((p for p in phs if p["type"] in ("title", "ctrTitle")), None)
        body = [p for p in phs if p["type"] in ("body", "obj") or (p["idx"] not in (0, None) and p["idx"] not in (10, 11, 12))]
        usable_bounds = None
        if body:
            left = min((p["bounds_inches"] or {}).get("x", 0) for p in body)
            top = min((p["bounds_inches"] or {}).get("y", 0) for p in body)
            right = max((p["bounds_inches"] or {}).get("x", 0) + (p["bounds_inches"] or {}).get("cx", 0) for p in body)
            bottom = max((p["bounds_inches"] or {}).get("y", 0) + (p["bounds_inches"] or {}).get("cy", 0) for p in body)
            usable_bounds = {"x": round(left, 3), "y": round(top, 3), "width": round(right - left, 3), "height": round(bottom - top, 3)}
        catalog.append({
            "part": partname,
            "name": layout.get("name"),
            "master_part": master_part,
            "theme_part": theme_part,
            "placeholders": phs,
            "has_title": title is not None,
            "body_count": len({p["idx"] for p in body}),
            "has_picture_placeholder": any(p["type"] in ("pic", "picture") for p in phs),
            "has_footer": any(p["type"] in ("ftr", "dt", "sldNum") for p in phs),
            "body_usable_bounds": usable_bounds,
            "inferred_role": infer_role(layout, inspection),
            "sha256": layout.get("sha256"),
        })
    return sorted(catalog, key=lambda item: item["part"])


def inherited_placeholder(deck: dict[str, Any], layout_part: str, signature: str) -> dict[str, Any] | None:
    layout = deck.get("layouts", {}).get(layout_part, {})
    for shape in layout.get("placeholders", []):
        if placeholder_signature_compatible(placeholder_signature(shape), signature):
            return shape
    master_part = layout.get("master_part")
    master = deck.get("masters", {}).get(master_part, {})
    for shape in master.get("shapes", []):
        if shape.get("placeholder") and placeholder_signature_compatible(placeholder_signature(shape), signature):
            return shape
    return None


def effective_sizes(deck: dict[str, Any], layout_part: str, signature: str) -> dict[str, Any]:
    """Conservatively resolve inherited font size for a placeholder."""
    chain: list[dict[str, Any]] = []
    layout = deck.get("layouts", {}).get(layout_part, {})
    master_part = layout.get("master_part")
    master = deck.get("masters", {}).get(master_part, {})
    for source, node in (("slide", None), ("layout", inherited_placeholder(deck, layout_part, signature)), ("master", None)):
        if source == "layout":
            if node is not None:
                chain.append({"level": "layout", "body": node.get("body", {}), "levels": node.get("list_style_levels", {})})
            ph_type = (node or {}).get("placeholder", {}).get("type") if node else None
            styles = master.get("text_styles", {}) or {}
            bucket = "titleStyle" if ph_type in ("title", "ctrTitle") else "bodyStyle" if ph_type in ("body", "obj") else "otherStyle"
            chain.append({"level": "master", "bucket": bucket, "levels": styles.get(bucket, {})})
            theme = deck.get("themes", {}).get(master.get("theme_part"), {})
            fonts = theme.get("fonts", {})
            chain.append({"level": "theme", "major": fonts.get("majorFont"), "minor": fonts.get("minorFont")})
    resolved: dict[str, Any] = {"chain": chain, "layout_explicit": None, "master_level1": None, "theme_fonts": chain[-1] if chain else {}}
    for entry in chain:
        if entry.get("level") == "layout":
            sizes = {k: v.get("size_pt") for k, v in (entry.get("levels") or {}).items() if v.get("size_pt")}
            if sizes:
                resolved["layout_explicit"] = sizes
        if entry.get("level") == "master":
            sizes = {k: v.get("size_pt") for k, v in (entry.get("levels") or {}).items() if v.get("size_pt")}
            if sizes and resolved["master_level1"] is None:
                resolved["master_level1"] = sizes
    return resolved


# --------------------------------------------------------------------------- #
# source reading and quote verification
# --------------------------------------------------------------------------- #
def source_text(source: dict[str, Any]) -> tuple[str, str]:
    """Return (extracted text, method) for an inventoried source."""
    path = Path(source["_resolved_path"])
    kind = (source.get("kind") or path.suffix.lstrip(".")).lower()
    if kind in ("md", "txt", "csv", "tsv", "json", "html", "xml", "yaml", "yml", "tex", "rst"):
        try:
            return path.read_text(encoding="utf-8"), "utf8_text"
        except UnicodeDecodeError as exc:
            raise SkillError("E_SOURCE_ENCODING", f"Source {path} is not UTF-8 text: {exc}", "missing_source")
    if kind == "pdf":
        text, method = pdf_text(path)
        return text, method
    raise SkillError("E_SOURCE_KIND", f"Unsupported source kind {kind!r} for {path}; declare a text or PDF source", "missing_source")


def pdf_text(path: Path) -> tuple[str, str]:
    pages = pdf_pages(path)
    return "\n".join(f"@@PAGE {i}@@\n{t}" for i, (t) in enumerate(pages, 1)), "pymupdf_or_pdftotext_paged"


def pdf_pages(path: Path) -> list[str]:
    cache_key = f"__pdfpages__:{path}"
    store = getattr(pdf_pages, "_cache", None)
    if store is None:
        store = pdf_pages._cache = {}  # type: ignore[attr-defined]
    if cache_key in store:
        return store[cache_key]
    try:
        import pymupdf  # type: ignore
    except Exception:
        try:
            import fitz as pymupdf  # type: ignore
        except Exception:
            pymupdf = None  # type: ignore
    pages: list[str] = []
    if pymupdf is not None:
        try:
            with pymupdf.open(str(path)) as doc:
                pages = [page.get_text("text") or "" for page in doc]
        except Exception as exc:
            raise SkillError("E_PDF_PARSE", f"PyMuPDF failed on {path}: {exc}", "tool_failure", 3)
    else:
        exe = shutil.which("pdftotext")
        if not exe:
            raise SkillError("E_PDF_TOOL", f"Neither PyMuPDF nor pdftotext is available to read {path}", "tool_failure", 3)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "pages.txt"
            cmd = [exe, "-layout", "-enc", "UTF-8", str(path), str(out)]
            log = Path(tmp) / "pdftotext.log"
            with log.open("wb") as handle:
                proc = subprocess.run(cmd, stdout=handle, stderr=subprocess.STDOUT, timeout=180, check=False)
            if proc.returncode != 0 or not out.is_file():
                raise SkillError("E_PDF_PARSE", f"pdftotext failed (rc={proc.returncode}) on {path}: {log.read_text(errors='replace')[-400:]}", "tool_failure", 3)
            pages = out.read_text(encoding="utf-8", errors="replace").split("\f")
    store[cache_key] = pages
    return pages


def verify_quote(source: dict[str, Any], locator: dict[str, Any], quote: str) -> dict[str, Any]:
    path = Path(source["_resolved_path"])
    kind = (source.get("kind") or path.suffix.lstrip(".")).lower()
    haystack = ""
    scope = ""
    if kind == "pdf":
        pages = pdf_pages(path)
        page = locator.get("pdf_page")
        if not isinstance(page, int) or page < 1 or page > len(pages):
            return {"verified": False, "reason": f"pdf_page {page} out of range 1..{len(pages)}", "method": "pdf_page"}
        haystack = pages[page - 1]
        scope = f"pdf_page:{page}"
    else:
        text = source_text(source)[0]
        lines = text.splitlines()
        raw = locator.get("lines")
        if not raw:
            return {"verified": False, "reason": "text evidence requires a lines locator", "method": "text_lines"}
        try:
            start, end = fx.parse_line_range(raw) if hasattr(fx, "parse_line_range") else _line_range(raw)
        except ValueError as exc:
            return {"verified": False, "reason": str(exc), "method": "text_lines"}
        if end > len(lines):
            return {"verified": False, "reason": f"lines locator beyond file length {len(lines)}", "method": "text_lines"}
        haystack = "\n".join(lines[start - 1:end])
        scope = f"lines:{raw}"
    needle = norm_tight(quote)
    if not needle:
        return {"verified": False, "reason": "empty quote", "method": scope}
    ok = needle in norm_tight(haystack)
    return {"verified": ok, "method": scope, "reason": None if ok else "quote not found in declared locator scope"}


def _line_range(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d+)(?:-(\d+))?", str(value))
    if not match:
        raise ValueError("lines must look like N or N-M")
    start = int(match.group(1))
    end = int(match.group(2) or start)
    if start < 1 or end < start:
        raise ValueError("invalid line range")
    return start, end


def literal_numbers(text: str) -> list[str]:
    """Return every numeric claim token, not only values carrying units.

    Figure/table numbers and unitless measurements are claims too.  The source
    quote must contain each token after whitespace normalization; this is a
    provenance check, not a decision about whether the source itself is right.
    """
    pattern = re.compile(
        r"(?<![\w.])[-+]?\d+(?:\.\d+)?\s*(?:%|ms|min|s|h|Hz|kHz|MHz|KB|MB|GB|mM|µM|μM|nM|mol|mL|µL|μL|L|mg|kg|cm|mm|nm|µm|μm|°C|K|bp|kb|fold|x)?(?![\w.])",
        re.IGNORECASE,
    )
    return [m.group(0) for m in pattern.finditer(text or "")]


def check_numeric_provenance(text: str, quotes: list[str]) -> list[str]:
    pool = norm_tight(" ".join(quotes))
    missing = []
    for token in literal_numbers(text):
        if norm_tight(token) not in pool:
            missing.append(token)
    return missing


def figure_reference_in_source(refs: list[str], source_blob: str) -> dict[str, bool]:
    blob = norm_tight(source_blob)
    return {ref: norm_tight(ref) in blob for ref in refs}


# --------------------------------------------------------------------------- #
# plan validation
# --------------------------------------------------------------------------- #
def plan_issue(bucket: list[dict[str, Any]], severity: str, code: str, message: str, category: str, where: str = "") -> None:
    bucket.append({"severity": severity, "code": code, "message": message, "category": category, "where": where})


def validate_plan(plan_path: Path, root: Path | None, *, verify_quotes: bool, strict: bool, inventory_only: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
    plan = load_json(plan_path)
    base = plan_path.parent if root is None else Path(root).resolve()
    issues: list[dict[str, Any]] = []
    if not isinstance(plan, dict):
        raise SkillError("E_PLAN_ROOT", "Plan root must be an object", "contract_issue")
    if plan.get("schema_version") != PLAN_SCHEMA:
        plan_issue(issues, "error", "E_PLAN_SCHEMA", f"schema_version must be {PLAN_SCHEMA!r}", "contract_issue")
    if not plan.get("case_id"):
        plan_issue(issues, "error", "E_CASE_ID", "plan.case_id is required (copy from actual case.json)", "contract_issue")
    mode = plan.get("mode")
    if mode not in ("create", "adapt"):
        plan_issue(issues, "error", "E_MODE", "mode must be create or adapt", "contract_issue")

    sources: dict[str, dict[str, Any]] = {}
    for source in plan.get("sources", []) or []:
        sid = source.get("id")
        path = resolve_path(source.get("path", ""), base)
        entry = dict(source)
        entry["_resolved_path"] = path
        if not sid:
            plan_issue(issues, "error", "E_SOURCE_ID", "source records need stable ids", "missing_source")
            continue
        if sid in sources:
            plan_issue(issues, "error", "E_SOURCE_ID", f"duplicate source id {sid}", "missing_source")
            continue
        if not path.is_file():
            plan_issue(issues, "error", "E_SOURCE_NOT_FOUND", f"declared source missing: {path}", "missing_source", sid)
            sources[sid] = entry
            continue
        actual = fx.sha256_file(path)
        if source.get("sha256") and source["sha256"].lower() != actual:
            plan_issue(issues, "error", "E_SOURCE_HASH", f"hash mismatch for {path}: declared {source['sha256']} actual {actual}", "missing_source", sid)
        sources[sid] = entry

    template_entry: dict[str, Any] = {}
    deck_entry: dict[str, Any] = {}
    baseline_kind = None
    baseline_path = None
    if mode == "create":
        if not plan.get("template", {}).get("path"):
            plan_issue(issues, "error", "E_TEMPLATE_MISSING", "create mode requires template.path", "missing_template")
        else:
            baseline_path = resolve_path(plan["template"]["path"], base)
            baseline_kind = "template"
    else:
        if not plan.get("starting_deck", {}).get("path"):
            plan_issue(issues, "error", "E_STARTING_DECK_MISSING", "adapt mode requires starting_deck.path", "missing_template")
        else:
            baseline_path = resolve_path(plan["starting_deck"]["path"], base)
            baseline_kind = "starting_deck"
        if plan.get("template", {}).get("path"):
            template_entry = {"path": str(resolve_path(plan["template"]["path"], base))}
    if baseline_path is not None:
        if not baseline_path.is_file():
            plan_issue(issues, "error", "E_BASELINE_NOT_FOUND", f"{baseline_kind} file missing: {baseline_path}", "missing_template")
        elif baseline_path.suffix.lower() not in (".pptx", ".potx", ".ppsx", ".pptm"):
            plan_issue(issues, "error", "E_BASELINE_TYPE", f"{baseline_kind} must be a PPTX-family file: {baseline_path}", "missing_template")

    catalog: list[dict[str, Any]] = []
    source_inspection: dict[str, Any] = {}
    target_inspection: dict[str, Any] = {}
    template_path: Path | None = None
    if mode == "create" and baseline_path:
        template_path = baseline_path
    elif mode == "adapt" and plan.get("template", {}).get("path"):
        template_path = resolve_path(plan["template"]["path"], base)
        if not template_path.is_file():
            plan_issue(issues, "error", "E_TEMPLATE_MISSING", f"target template missing: {template_path}", "missing_template")
        elif template_path.suffix.lower() not in (".pptx", ".potx", ".ppsx", ".pptm"):
            plan_issue(issues, "error", "E_BASELINE_TYPE", f"template must be PPTX-family: {template_path}", "missing_template")
    if baseline_path and baseline_path.is_file() and not inventory_only:
        try:
            source_inspection = fx.inspect_deck(baseline_path, pixels=True)
        except Exception as exc:
            plan_issue(issues, "error", "E_BASELINE_UNREADABLE", f"cannot inspect {baseline_path}: {exc}", "missing_template")
            source_inspection = {}
        if source_inspection and not plan.get(baseline_kind, {}).get("sha256"):
            plan_issue(issues, "error", "E_BASE_PRECONDITION", f"{baseline_kind}.sha256 is required; hash the actual accepted baseline before planning", "contract_issue")
        elif source_inspection and plan[baseline_kind]["sha256"].lower() != source_inspection["sha256"]:
            plan_issue(issues, "error", "E_BASELINE_HASH", f"{baseline_kind} hash differs from plan declaration", "missing_template")
    target_path = template_path or baseline_path
    if target_path and target_path.is_file() and not inventory_only:
        if template_path and template_path == baseline_path:
            target_inspection = source_inspection
        else:
            try:
                target_inspection = fx.inspect_deck(target_path, pixels=True)
            except Exception as exc:
                plan_issue(issues, "error", "E_BASELINE_UNREADABLE", f"cannot inspect target template {target_path}: {exc}", "missing_template")
                target_inspection = {}
        if target_inspection and not plan.get("template", {}).get("sha256"):
            plan_issue(issues, "error", "E_BASE_PRECONDITION", "template.sha256 is required for a reproducible template binding", "contract_issue")
        elif target_inspection and plan["template"]["sha256"].lower() != target_inspection["sha256"]:
            plan_issue(issues, "error", "E_BASELINE_HASH", "template hash differs from plan declaration", "missing_template")
        catalog = layout_catalog(target_inspection) if target_inspection else []
    inspection = target_inspection

    names = {c["name"] for c in catalog if c.get("name")}
    parts = {c["part"] for c in catalog}
    for entry in plan.get("layout_map", []) or []:
        ref = entry.get("layout", {}) or {}
        target = ref.get("name") or ref.get("part")
        if target not in names and target not in parts:
            plan_issue(issues, "error", "E_LAYOUT", f"layout_map target {target!r} is not an existing layout in the {baseline_kind}", "missing_template", entry.get("slide_id", ""))
        if not entry.get("reason"):
            plan_issue(issues, "error", "E_LAYOUT_REASON", "every layout mapping needs a documented reason", "layout_issue", entry.get("slide_id", ""))

    slides = plan.get("slides", []) or []
    if not slides:
        plan_issue(issues, "error", "E_SLIDES", "plan.slides is empty", "contract_issue")
    seen_ids: set[str] = set()
    targets: dict[int, dict[str, Any]] = {}
    for slide in slides:
        sid = slide.get("slide_id")
        if not sid or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", str(sid)):
            plan_issue(issues, "error", "E_SLIDE_ID", f"invalid slide_id {sid!r}", "contract_issue")
        if sid in seen_ids:
            plan_issue(issues, "error", "E_SLIDE_ID", f"duplicate slide_id {sid!r}", "contract_issue")
        seen_ids.add(sid)
        action = slide.get("action")
        if action not in ACTIONS:
            plan_issue(issues, "error", "E_ACTION", f"{sid}: unknown action {action!r}", "contract_issue")
            continue
        if mode == "adapt":
            if action in ("adapt", "retain", "delete"):
                target = slide.get("target_slide")
                if not isinstance(target, int) or target < 1:
                    plan_issue(issues, "error", "E_TARGET", f"{sid}: action {action} needs integer target_slide >= 1", "contract_issue")
                elif target in targets:
                    plan_issue(issues, "error", "E_TARGET", f"{sid}: duplicate target_slide {target}", "contract_issue")
                else:
                    targets[target] = slide
            if action == "create":
                plan_issue(issues, "error", "E_ACTION", f"{sid}: use append (not create) in adapt mode", "contract_issue")
        else:
            if action != "create":
                plan_issue(issues, "error", "E_ACTION", f"{sid}: create mode requires action=create", "contract_issue")
        if mode == "adapt" and action in ("adapt", "retain", "delete") and source_inspection:
            target_slide = slide.get("target_slide")
            original_slide = next((s for s in source_inspection.get("slides", []) if s.get("position") == target_slide), None)
            if original_slide is None:
                plan_issue(issues, "error", "E_TARGET", f"{sid}: target_slide {target_slide} is outside the actual starting deck", "contract_issue")
            else:
                pre = slide.get("base_preconditions")
                if not isinstance(pre, dict) or not pre.get("slide_sha256"):
                    plan_issue(issues, "error", "E_BASE_PRECONDITION", f"{sid}: base_preconditions.slide_sha256 is required; copy it from inspection of the exact starting deck", "contract_issue")
                else:
                    if pre.get("slide_sha256") != original_slide.get("sha256"):
                        plan_issue(issues, "error", "E_BASE_PRECONDITION", f"{sid}: source slide hash differs; re-inspect the accepted base instead of editing a stale slide", "contract_issue")
                    if pre.get("notes_sha256") is not None and pre.get("notes_sha256") != original_slide.get("notes_sha256"):
                        plan_issue(issues, "error", "E_BASE_PRECONDITION", f"{sid}: notes hash precondition differs", "contract_issue")
                    declared_shapes = pre.get("shape_sha256", {}) or {}
                    actual_shapes = {str(sh.get("shape_id")): sh.get("shape_sha256") for sh in original_slide.get("shapes", [])}
                    for shape_id, digest in declared_shapes.items():
                        if actual_shapes.get(str(shape_id)) != digest:
                            plan_issue(issues, "error", "E_BASE_PRECONDITION", f"{sid}: shape {shape_id} hash precondition differs or shape is absent", "contract_issue")
                    needed_ids = [str(item.get("shape_id")) for item in slide.get("image_fit", []) or []]
                    needed_ids += [str(item.get("replace_shape_id")) for item in slide.get("figures", []) or [] if item.get("replace_shape_id") is not None]
                    for shape_id in needed_ids:
                        if shape_id not in declared_shapes:
                            plan_issue(issues, "error", "E_BASE_PRECONDITION", f"{sid}: shape-targeted operation on {shape_id} requires base_preconditions.shape_sha256[{shape_id!r}]", "contract_issue")
        if action in CONTENT_ACTIONS:
            if slide.get("role") not in ROLES:
                plan_issue(issues, "error", "E_ROLE", f"{sid}: role must be one of {', '.join(ROLES)}", "layout_issue")
            if not slide.get("layout"):
                plan_issue(issues, "error", "E_LAYOUT", f"{sid}: layout selection is required", "missing_template")
            else:
                ref = slide["layout"]
                target = (ref or {}).get("name") or (ref or {}).get("part")
                if catalog and target not in names and target not in parts:
                    plan_issue(issues, "error", "E_LAYOUT", f"{sid}: layout {target!r} does not exist in the {baseline_kind}", "missing_template")
                mapped = next((e for e in plan.get("layout_map", []) or [] if e.get("slide_id") == sid), None)
                if not mapped:
                    plan_issue(issues, "error", "E_LAYOUT_REASON", f"{sid}: no layout_map entry documents the mapping reason", "layout_issue")
                elif mapped.get("layout") and (mapped["layout"].get("name") or mapped["layout"].get("part")) != target:
                    plan_issue(issues, "error", "E_LAYOUT_REASON", f"{sid}: layout_map target disagrees with slide.layout", "layout_issue")

    # ---- content, evidence, typography, figures --------------------------- #
    constraints = plan.get("constraints", {}) or {}
    typography = plan.get("typography", {}) or {}
    min_title = float(constraints.get("min_title_pt", 18))
    min_body = float(constraints.get("min_body_pt", 12))
    max_bullets = int(constraints.get("max_bullets_per_slide", 8))
    forbid_shrink = bool(constraints.get("forbid_autofit_shrink", True))
    ladder = {k: v for k, v in typography.items() if isinstance(v, (int, float))}
    if ladder:
        order = [k for k in ("title_pt", "subtitle_pt", "body_pt", "caption_pt", "footer_pt") if k in ladder]
        sizes = [ladder[k] for k in order]
        if any(a < b for a, b in zip(sizes, sizes[1:])):
            plan_issue(issues, "error", "E_TYPOGRAPHY_LADDER", f"typography ladder must not increase downwards: {order}={sizes}", "layout_issue")
    for slide in slides:
        if slide.get("action") not in CONTENT_ACTIONS:
            continue
        sid = slide["slide_id"]
        evidence = {e.get("id"): e for e in slide.get("evidence", []) or []}
        for e in evidence.values():
            source = sources.get(e.get("source_id"))
            if source is None:
                plan_issue(issues, "error", "E_SOURCE_REFERENCE", f"{sid}: evidence {e.get('id')} references unknown source {e.get('source_id')!r}", "missing_source")
                continue
            if not e.get("source_text"):
                plan_issue(issues, "error", "E_QUOTE_EMPTY", f"{sid}: evidence {e.get('id')} has no contiguous source_text", "missing_source")
            loc = e.get("locator", {}) or {}
            detail = [key for key in ("section", "figure", "table", "equation", "data_cell", "page_block") if loc.get(key)]
            if not detail:
                plan_issue(issues, "error", "E_LOCATOR", f"{sid}: evidence {e.get('id')} needs section/figure/table/equation/data_cell detail", "missing_source")
            if verify_quotes and source.get("_resolved_path") and Path(source["_resolved_path"]).is_file():
                try:
                    result = verify_quote(source, loc, e.get("source_text", ""))
                except SkillError as exc:
                    plan_issue(issues, "error", "E_QUOTE_VERIFY", f"{sid}: evidence {e.get('id')}: {exc}", "tool_failure")
                    result = {"verified": False, "reason": str(exc)}
                if not result.get("verified"):
                    plan_issue(issues, "error", "E_QUOTE_MISMATCH", f"{sid}: evidence {e.get('id')} quote not verified ({result.get('reason')})", "ambiguous_claim")
                e["_verification"] = result
        title = slide.get("title") or {}
        if mode == "adapt" and not title and not slide.get("bullets") and not slide.get("figures") and not slide.get("format") and not slide.get("image_fit") and not slide.get("table"):
            plan_issue(issues, "error", "E_ADAPT_EMPTY", f"{sid}: adapt action changes nothing (no title/bullets/figure/format/image_fit request)", "layout_issue")
        texts: list[tuple[str, str, list[str]]] = []
        if title.get("text"):
            texts.append(("title", title["text"], title.get("evidence_ids", []) or []))
        bullets = slide.get("bullets", []) or []
        if len(bullets) > max_bullets:
            plan_issue(issues, "error", "E_BULLET_COUNT", f"{sid}: {len(bullets)} bullets exceed template limit {max_bullets}", "layout_issue")
        for index, bullet in enumerate(bullets, 1):
            if bullet.get("text"):
                texts.append((f"bullet{index}", bullet["text"], bullet.get("evidence_ids", []) or []))
        for name, text, refs in texts:
            if not refs:
                plan_issue(issues, "error", "E_EVIDENCE_LINK", f"{sid}: {name} has no evidence_ids", "ambiguous_claim")
                continue
            unknown = [r for r in refs if r not in evidence]
            if unknown:
                plan_issue(issues, "error", "E_EVIDENCE_LINK", f"{sid}: {name} references unknown evidence {unknown}", "ambiguous_claim")
                continue
            quotes = [evidence[r].get("source_text", "") for r in refs]
            missing = check_numeric_provenance(text, quotes)
            if missing:
                plan_issue(issues, "error", "E_NUMERIC_PROVENANCE", f"{sid}: {name} numbers {missing} are absent from linked source quotes", "ambiguous_claim")
            refs_in_text = sorted(set(fx.FIGREF_RE.findall(text)))
            blob = "\n".join(quotes)
            state = figure_reference_in_source(refs_in_text, blob)
            broken = [ref for ref, ok in state.items() if not ok]
            if broken:
                plan_issue(issues, "error", "E_FIGURE_REF", f"{sid}: {name} cites {broken} which do not appear in linked source quotes", "ambiguous_claim")
            strongest = max((STRENGTH.get(evidence[r].get("strength", "unverified"), 0) for r in refs), default=0)
            claimed = STRENGTH.get(title.get("strength", "supported"), 3) if name == "title" else 4
            if claimed > strongest:
                plan_issue(issues, "error", "E_OVERCLAIM", f"{sid}: {name} strength {title.get('strength') if name == 'title' else 'asserted'} exceeds linked evidence", "ambiguous_claim")
        for figure in slide.get("figures", []) or []:
            img = figure.get("source_image", {}) or {}
            path = resolve_path(img.get("path", ""), base) if img.get("path") else None
            if not path or not path.is_file():
                plan_issue(issues, "error", "E_FIGURE_MISSING", f"{sid}: figure image missing: {path}", "missing_source")
            else:
                if img.get("sha256") and img["sha256"].lower() != fx.sha256_file(path):
                    plan_issue(issues, "error", "E_FIGURE_HASH", f"{sid}: figure hash mismatch for {path}", "missing_source")
                try:
                    from PIL import Image  # type: ignore
                    import io
                    with Image.open(io.BytesIO(path.read_bytes())) as image:
                        if image.width < 8 or image.height < 8:
                            plan_issue(issues, "error", "E_FIGURE_SIZE", f"{sid}: figure {path.name} is too small to be a real source image", "missing_source")
                except SkillError:
                    raise
                except Exception as exc:
                    plan_issue(issues, "error", "E_IMAGE_DECODE", f"{sid}: cannot decode {path.name}: {exc}", "tool_failure", 3)
            if not figure.get("caption"):
                plan_issue(issues, "error", "E_FIGURE_CAPTION", f"{sid}: figure needs the source caption (number preserved)", "ambiguous_claim")
            else:
                refs = sorted(set(fx.FIGREF_RE.findall(figure["caption"])))
                if not refs:
                    plan_issue(issues, "error", "E_FIGURE_REF", f"{sid}: caption lacks a source figure/table number", "ambiguous_claim")
            if figure.get("fit") not in ("contain", "crop", "inherited"):
                plan_issue(issues, "error", "E_FIGURE_FIT", f"{sid}: figure.fit must be contain, crop or inherited", "layout_issue")
            if figure.get("fit") == "crop" and not figure.get("crop_reason"):
                plan_issue(issues, "error", "E_FIGURE_FIT", f"{sid}: crop requires a documented crop_reason", "layout_issue")
            if not figure.get("evidence_ids"):
                plan_issue(issues, "error", "E_EVIDENCE_LINK", f"{sid}: figure has no evidence_ids", "ambiguous_claim")
            else:
                unknown = [ref for ref in figure.get("evidence_ids", []) if ref not in evidence]
                if unknown:
                    plan_issue(issues, "error", "E_EVIDENCE_LINK", f"{sid}: figure references unknown evidence {unknown}", "ambiguous_claim")
                elif figure.get("caption"):
                    quotes = [evidence[ref].get("source_text", "") for ref in figure["evidence_ids"]]
                    missing = check_numeric_provenance(figure["caption"], quotes)
                    if missing:
                        plan_issue(issues, "error", "E_NUMERIC_PROVENANCE", f"{sid}: figure caption numbers {missing} are absent from linked source quotes", "ambiguous_claim")
                    refs_in_caption = sorted(set(fx.FIGREF_RE.findall(figure["caption"])))
                    broken = [ref for ref, ok in figure_reference_in_source(refs_in_caption, "\n".join(quotes)).items() if not ok]
                    if broken:
                        plan_issue(issues, "error", "E_FIGURE_REF", f"{sid}: caption cites {broken} absent from linked source quotes", "ambiguous_claim")
        layout_ref = slide.get("layout", {}) or {}
        sizes = (slide.get("format", {}) or {}).get("sizes", {}) or {}
        for key, value in sizes.items():
            if value is None:
                continue
            if "title" in key and float(value) < min_title:
                plan_issue(issues, "error", "E_FONT_FLOOR", f"{sid}: {key}={value}pt is below readable floor {min_title}pt", "layout_issue")
            if key in ("body", "caption", "bullet", "bullets") and float(value) < min_body:
                plan_issue(issues, "error", "E_FONT_FLOOR", f"{sid}: {key}={value}pt is below readable floor {min_body}pt", "layout_issue")
        if forbid_shrink and (slide.get("format", {}) or {}).get("allow_autofit_shrink"):
            plan_issue(issues, "error", "E_AUTOFIT_FORBIDDEN", f"{sid}: autofit shrinking requested but constraints.forbid_autofit_shrink is true", "layout_issue")
        if strict and not slide.get("notes"):
            plan_issue(issues, "warning", "W_NOTES", f"{sid}: no notes text", "contract_issue")
        for token in ((slide.get("format", {}) or {}).get("fonts", {}) or {}).values():
            if isinstance(token, str) and token.startswith("+"):
                continue
            if isinstance(token, str) and token not in (fx.font_families().get("families") or []):
                plan_issue(issues, "warning", "W_FONT_NOT_INSTALLED", f"{sid}: font {token!r} not found in the installed inventory (substitution risk)", "font_risk")

    conflicts = plan.get("conflicts", []) or []
    for conflict in conflicts:
        if not conflict.get("resolution") or not conflict.get("reason"):
            plan_issue(issues, "error", "E_CONFLICT_DOC", "each source/template conflict needs resolution + reason", "contract_issue")
        if conflict.get("kind") in ("slide_size", "layout", "fit", "font", "readability") and not conflict.get("readable_alternative"):
            plan_issue(issues, "error", "E_CONFLICT_DOC", "layout/font/fit conflicts need an explicit readable_alternative; constraints must not be silently concealed", "layout_issue")
    counts = plan.get("expected", {}) or {}
    original_count = source_inspection.get("slide_count") if source_inspection else None
    if mode == "adapt":
        declared = counts.get("final_slide_count")
        if source_inspection and isinstance(declared, int):
            explicit = {s.get("target_slide") for s in slides if isinstance(s.get("target_slide"), int)}
            untouched = max(0, (original_count or 0) - len(explicit))
            appended = len([s for s in slides if s.get("action") == "append"])
            deleted = len([s for s in slides if s.get("action") == "delete"])
            actual = (original_count or 0) - deleted + appended
            if declared != actual:
                plan_issue(issues, "error", "E_SLIDE_COUNT", f"expected.final_slide_count={declared} but operations give {actual} (original {original_count}, unaddressed {untouched})", "contract_issue")
        for target in sorted(set(range(1, (original_count or 0) + 1)) - set(targets)):
            plan_issue(issues, "info", "I_RETAINED_SLIDE", f"original slide {target} is unaddressed and must be retained verbatim (auto-mapped during build)", "contract_issue")
        if target_path and source_inspection and original_count:
            if source_inspection.get("slide_size_emu") and target_inspection.get("slide_size_emu") and source_inspection["slide_size_emu"] != target_inspection["slide_size_emu"]:
                plan_issue(issues, "warning", "W_SLIDE_SIZE_CONFLICT", f"starting deck slide size {source_inspection['slide_size_emu']} differs from template size {target_inspection['slide_size_emu']}; the template size wins because masters/layouts are inherited, so residual shapes must be re-audited for bounds", "layout_issue")
            source_layout_names = {s.get("layout_name") for s in source_inspection.get("slides", [])}
            target_names = {c.get("name") for c in catalog}
            missing = sorted(n for n in source_layout_names if n and n not in target_names)
            if missing:
                plan_issue(issues, "info", "I_LAYOUT_REMAP_REQUIRED", f"starting-deck layout names absent from the template and will be remapped with documented reasons: {missing}", "layout_issue")
    else:
        declared = counts.get("final_slide_count")
        if isinstance(declared, int) and declared != len([s for s in slides if s.get("action") == "create"]):
            plan_issue(issues, "error", "E_SLIDE_COUNT", f"expected.final_slide_count={declared} != planned create slides {len([s for s in slides if s.get('action') == 'create'])}", "contract_issue")

    # A documented source/template conflict may legitimately explain a warning.
    documented = {str(c.get("kind")) for c in conflicts if c.get("kind")}
    code_to_kind = {"W_SLIDE_SIZE_CONFLICT": "slide_size", "W_FONT_NOT_INSTALLED": "font", "W_FONT_SUBSTITUTION": "font", "W_TEXT_OVERFLOW": "fit"}
    for item in issues:
        kind = code_to_kind.get(item["code"])
        # Documentation can explain a residual risk; it can never turn an
        # unreadable font, broken evidence link, or other error into a pass.
        if item["severity"] == "warning" and kind and kind in documented:
            item["severity"] = "info"
            item["message"] += " [documented in plan.conflicts; uncertainty remains visible]"
    errors = [i for i in issues if i["severity"] == "error"]
    warnings = [i for i in issues if i["severity"] == "warning"]
    if strict and warnings and not errors:
        errors = list(warnings)
    report = {
        "schema": "template-adapter-validation-1.0",
        "tool_version": TOOL_VERSION,
        "plan_sha256": fx.sha256_file(plan_path),
        "case_id": plan.get("case_id"),
        "mode": mode,
        "baseline": {"kind": baseline_kind, "path": str(baseline_path) if baseline_path else None, "sha256": source_inspection.get("sha256"), "slide_count": source_inspection.get("slide_count"), "slide_size_emu": [source_inspection.get("slide_width_emu"), source_inspection.get("slide_height_emu")], "template_fingerprint": source_inspection.get("template_fingerprint"), "layout_names": sorted({s.get("layout_name") for s in source_inspection.get("slides", []) if s.get("layout_name")})},
        "target_template": {"path": str(target_path) if target_path else None, "sha256": target_inspection.get("sha256"), "template_fingerprint": target_inspection.get("template_fingerprint"), "deck_fingerprint": target_inspection.get("deck_fingerprint"), "layout_count": len(catalog), "slide_size_emu": [target_inspection.get("slide_width_emu"), target_inspection.get("slide_height_emu")], "master_count": len(target_inspection.get("masters", {})), "theme_count": len(target_inspection.get("themes", {}))},
        "layout_catalog": [{"part": c["part"], "name": c["name"], "inferred_role": c["inferred_role"], "placeholders": [p["signature"] for p in c["placeholders"]], "has_picture_placeholder": c["has_picture_placeholder"], "has_footer": c["has_footer"], "body_usable_bounds": c["body_usable_bounds"], "sha256": c["sha256"]} for c in catalog],
        "sources": [{"id": sid, "path": str(s["_resolved_path"]), "sha256": fx.sha256_file(Path(s["_resolved_path"])) if Path(s["_resolved_path"]).is_file() else None, "kind": s.get("kind")} for sid, s in sources.items()],
        "issues": issues,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "status": "fail" if errors else "pass",
        "scope": "Deterministic plan/contract checks; scientific and aesthetic judgement stay with the agent",
    }
    context = {
        "plan": plan,
        "plan_path": plan_path,
        "base": base,
        "sources": sources,
        "inspection": target_inspection,
        "source_inspection": source_inspection,
        "catalog": catalog,
        "report": report,
        "baseline_path": baseline_path,
        "baseline_kind": baseline_kind,
        "template_path": target_path,
    }
    if errors:
        report["failure_codes"] = sorted({i["code"] for i in errors})
    return report, context


def require_valid(report: dict[str, Any]) -> None:
    if report.get("status") == "fail":
        codes = ", ".join(report.get("failure_codes", []))
        raise SkillError("E_PLAN_INVALID", f"Plan validation failed: {codes}. Read the validation report's issues for each slide/field and recover the specific item.", "contract_issue")


def layout_candidates(context: dict[str, Any], slide: dict[str, Any], limit: int = 5) -> list[dict[str, Any]]:
    """Deterministic scoring of existing layouts for a planned slide role."""
    catalog = context["catalog"]
    role = slide.get("role", "content")
    need_figure = bool(slide.get("figures"))
    need_table = bool(slide.get("table"))
    bullets = len(slide.get("bullets", []) or [])
    scored: list[dict[str, Any]] = []
    for entry in catalog:
        score = 0
        reasons: list[str] = []
        if entry["inferred_role"] == role:
            score += 3
            reasons.append(f"inferred role {role}")
        if entry["has_title"]:
            score += 2
            reasons.append("has title placeholder")
        else:
            score -= 2
            reasons.append("no title placeholder")
        if need_figure:
            if entry["has_picture_placeholder"]:
                score += 4
                reasons.append("native picture placeholder")
            elif entry["body_count"]:
                score += 1
                reasons.append("body placeholder can host picture with explicit bounds")
            else:
                score -= 3
                reasons.append("no place for a figure")
        if need_table and entry["body_count"]:
            score += 1
            reasons.append("body placeholder can host table")
        if entry["body_count"] == 0 and bullets:
            score -= 4
            reasons.append("no body placeholder for bullets")
        elif entry["body_count"] == 1 and bullets <= 8:
            score += 2
            reasons.append("single body placeholder matches bullet volume")
        elif entry["body_count"] >= 2 and bullets:
            score += 1
            reasons.append("multi-body layout available")
        if entry["has_footer"]:
            score += 1
            reasons.append("footer/page-number placeholders present")
        vertical = "vertical" in (entry.get("name") or "").lower() or any(p.get("orient") == "vert" for p in entry.get("placeholders", []))
        if vertical and slide.get("text_direction") != "vertical":
            score -= 8
            reasons.append("vertical-text layout rejected for a non-vertical source slide")
        if name := entry.get("name"):
            if role in ("figure", "table", "content") and ("blank" in name.lower() or "empty" in name.lower()):
                score -= 2
                reasons.append("blank-like layout would break template structure")
        scored.append({
            "layout": {"name": entry["name"], "part": entry["part"]},
            "score": score,
            "reasons": reasons,
            "placeholders": [{"signature": p["signature"], "type": p["type"], "idx": p["idx"], "bounds_inches": p["bounds_inches"]} for p in entry["placeholders"]],
            "body_usable_bounds": entry["body_usable_bounds"],
        })
    scored.sort(key=lambda item: (-item["score"], item["layout"]["part"]))
    return scored[:limit]


# --------------------------------------------------------------------------- #
# builder primitives
# --------------------------------------------------------------------------- #
def qn(tag: str) -> str:
    return fx.qn(tag)


def make_sp(shape_id: int, name: str, ph_type: str | None, ph_idx: int | None, runs_per_para: list[list[dict[str, Any]]], *, body: dict[str, Any] | None = None, orient: str | None = None, xfrm: dict[str, Any] | None = None, descr: str | None = None) -> ET.Element:
    sp = ET.Element(qn("p:sp"))
    nv = ET.SubElement(sp, qn("p:nvSpPr"))
    cnv = ET.SubElement(nv, qn("p:cNvPr"), {"id": str(shape_id), "name": name})
    if descr:
        cnv.set("descr", descr)
    cnvsp = ET.SubElement(nv, qn("p:cNvSpPr"))
    ET.SubElement(cnvsp, qn("a:spLocks"), {"noGrp": "1", "noChangeArrowheads": "1"})
    nvpr = ET.SubElement(nv, qn("p:nvPr"))
    if ph_type is not None:
        attrs: dict[str, str] = {"type": ph_type}
        if ph_idx is not None:
            attrs["idx"] = str(ph_idx)
        if orient == "vert":
            attrs["orient"] = "vert"
        ET.SubElement(nvpr, qn("p:ph"), attrs)
    if xfrm:
        sppr = ET.SubElement(sp, qn("p:spPr"))
        node = ET.SubElement(sppr, qn("a:xfrm"))
        ET.SubElement(node, qn("a:off"), {"x": str(int(xfrm.get("x", 0))), "y": str(int(xfrm.get("y", 0)))})
        ET.SubElement(node, qn("a:ext"), {"cx": str(int(xfrm.get("cx", 0))), "cy": str(int(xfrm.get("cy", 0)))})
    else:
        ET.SubElement(sp, qn("p:spPr"))
    tx = ET.SubElement(sp, qn("p:txBody"))
    bodypr = ET.SubElement(tx, qn("a:bodyPr"))
    if body and body.get("anchor"):
        bodypr.set("anchor", body["anchor"])
    if body and body.get("wrap") is False:
        bodypr.set("wrap", "none")
    if body and body.get("autofit", "none") == "none":
        ET.SubElement(bodypr, qn("a:noAutofit"))
    ET.SubElement(tx, qn("a:lstStyle"))
    for para in runs_per_para:
        p = ET.SubElement(tx, qn("a:p"))
        level = int(para[0].get("level", 1)) if para else 1
        if level != 1 or (body and body.get("aligns")):
            ppr = ET.SubElement(p, qn("a:pPr"))
            if level != 1:
                ppr.set("lvl", str(level - 1))
            if body and body.get("aligns", {}).get(str(level)):
                ppr.set("algn", body["aligns"][str(level)])
        for run in para:
            r = ET.SubElement(p, qn("a:r"))
            rpr = ET.SubElement(r, qn("a:rPr"))
            rpr.set("lang", run.get("lang", "en-US"))
            if run.get("size_pt"):
                rpr.set("sz", str(int(round(float(run["size_pt"]) * 100))))
            if run.get("bold"):
                rpr.set("b", "1")
            if run.get("italic"):
                rpr.set("i", "1")
            color = run.get("color")
            if color:
                fill = ET.SubElement(rpr, qn("a:solidFill"))
                if isinstance(color, dict) and color.get("scheme"):
                    ET.SubElement(fill, qn("a:schemeClr"), {"val": color["scheme"]})
                else:
                    ET.SubElement(fill, qn("a:srgbClr"), {"val": str(color).lstrip("#").upper()})
            if run.get("latin"):
                ET.SubElement(rpr, qn("a:latin"), {"typeface": run["latin"]})
            if run.get("ea"):
                ET.SubElement(rpr, qn("a:ea"), {"typeface": run["ea"]})
            t = ET.SubElement(r, qn("a:t"))
            t.text = run.get("text", "")
    return sp


def field_paragraph(field_type: str, text: str, lang: str = "en-US") -> ET.Element:
    p = ET.Element(qn("a:p"))
    fld = ET.SubElement(p, qn("a:fld"), {"id": "{" + str(uuid.uuid4()).upper() + "}", "type": field_type})
    ET.SubElement(fld, qn("a:rPr"), {"lang": lang})
    node = ET.SubElement(fld, qn("a:t"))
    node.text = text
    return p


def sp_from_layout_clone(layout_shape: dict[str, Any], shape_id: int, name: str, paragraphs: list[list[dict[str, Any]]] | None = None, *, keep_geometry: bool = False, descr: str | None = None) -> ET.Element:
    """Create a slide placeholder that inherits geometry from layout/master."""
    ph = layout_shape.get("placeholder") or {}
    xfrm = None
    if keep_geometry and layout_shape.get("bounds_emu"):
        bounds = layout_shape["bounds_emu"]
        xfrm = {"x": bounds.get("x", 0), "y": bounds.get("y", 0), "cx": bounds.get("cx", 0), "cy": bounds.get("cy", 0)}
    return make_sp(
        shape_id,
        name or layout_shape.get("name") or f"Placeholder {shape_id}",
        ph.get("type") or "body",
        ph.get("idx"),
        paragraphs or [[{"text": ""}]],
        xfrm=xfrm,
        orient=ph.get("orient"),
        descr=descr,
    )


def add_image_part(pkg: Package, image_path: Path) -> tuple[str, str]:
    blob = image_path.read_bytes()
    digest = fx.sha256_bytes(blob)
    suffix = image_path.suffix.lower().lstrip(".") or "png"
    existing: list[str] = []
    for slide_part in pkg.slide_part_sequence():
        for rel in pkg.rels(slide_part):
            if rel.get("type") == fx.REL_IMAGE and rel.get("resolved_part"):
                existing.append(rel["resolved_part"])
    for name in existing:
        if name in pkg.parts and fx.sha256_bytes(pkg.parts[name]) == digest:
            return name, digest
    ctype_map = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "bmp": "image/bmp", "tif": "image/tiff", "tiff": "image/tiff", "emf": "image/x-emf", "wmf": "image/x-wmf", "svg": "image/svg+xml"}
    extension = "png" if suffix not in ctype_map else suffix
    target = pkg.next_partname("ppt/media/image", f".{extension}")
    pkg.write_part(target, blob)
    pkg.ensure_default(extension, ctype_map.get(extension, "application/octet-stream"))
    return target, digest


def picture_element(pkg: Package, slide_part: str, shape_id: int, name: str, image_path: Path, bounds: dict[str, float], descr: str, alt: str | None) -> dict[str, Any]:
    partname, digest = add_image_part(pkg, image_path)
    rid = pkg.add_rel(slide_part, fx.REL_IMAGE, partname)
    from_px, to_px = pixel_aspect(image_path)
    pic = ET.Element(qn("p:pic"))
    nv = ET.SubElement(pic, qn("p:nvPicPr"))
    cnv = ET.SubElement(nv, qn("p:cNvPr"), {"id": str(shape_id), "name": name})
    if descr:
        cnv.set("descr", descr)
    ET.SubElement(nv, qn("p:cNvPicPr"))
    ET.SubElement(nv, qn("p:nvPr"))
    blipfill = ET.SubElement(pic, qn("p:blipFill"))
    blip = ET.SubElement(blipfill, qn("a:blip"))
    blip.set(qn("r:embed"), rid)
    stretch = ET.SubElement(blipfill, qn("a:stretch"))
    ET.SubElement(stretch, qn("a:fillRect"))
    sppr = ET.SubElement(pic, qn("p:spPr"))
    xfrm = ET.SubElement(sppr, qn("a:xfrm"))
    ET.SubElement(xfrm, qn("a:off"), {"x": str(fx.emu_from_inches(bounds["x"])), "y": str(fx.emu_from_inches(bounds["y"]))})
    ET.SubElement(xfrm, qn("a:ext"), {"cx": str(fx.emu_from_inches(bounds["width"])), "cy": str(fx.emu_from_inches(bounds["height"]))})
    pg = ET.SubElement(sppr, qn("a:prstGeom"), {"prst": "rect"})
    ET.SubElement(pg, qn("a:avLst"))
    if alt:
        cnvpr = pic.find(".//" + qn("p:cNvPr"))
        cnvpr.set("descr", alt)
    return {
        "element": pic,
        "image_part": partname,
        "sha256": digest,
        "native_aspect": round(from_px / to_px, 6) if to_px else None,
        "placed_aspect": round(bounds["width"] / bounds["height"], 6) if bounds.get("height") else None,
        "bounds_inches": bounds,
    }


def pixel_aspect(image_path: Path) -> tuple[int, int]:
    try:
        from PIL import Image  # type: ignore
        import io
        with Image.open(io.BytesIO(image_path.read_bytes())) as image:
            return image.width, image.height
    except Exception as exc:
        raise SkillError("E_IMAGE_DECODE", f"Cannot decode image {image_path}: {exc}", "tool_failure", 3)


def contain_fit(bounds: dict[str, float], from_px: int, to_px: int) -> tuple[dict[str, float], float]:
    box_w, box_h = float(bounds["width"]), float(bounds["height"])
    native = from_px / to_px
    if native >= box_w / box_h:
        width = box_w
        height = box_w / native
    else:
        height = box_h
        width = box_h * native
    x = bounds["x"] + (box_w - width) / 2
    y = bounds["y"] + (box_h - height) / 2
    return {"x": round(x, 4), "y": round(y, 4), "width": round(width, 4), "height": round(height, 4)}, (width / box_w if box_w else 1.0)


def crop_fit(bounds: dict[str, float], from_px: int, to_px: int) -> tuple[dict[str, float], dict[str, float]]:
    box_w, box_h = float(bounds["width"]), float(bounds["height"])
    native = from_px / to_px
    box_aspect = box_w / box_h
    if native > box_aspect:
        fraction = (1 - box_aspect / native) / 2
        crop = {"l": round(fraction, 4), "r": round(fraction, 4), "t": 0.0, "b": 0.0}
    else:
        fraction = (1 - native / box_aspect) / 2
        crop = {"l": 0.0, "r": 0.0, "t": round(fraction, 4), "b": round(fraction, 4)}
    return bounds, crop


def insert_crop(pic: ET.Element, crop: dict[str, float]) -> None:
    if not any(crop.get(k) for k in ("l", "t", "r", "b")):
        return
    blipfill = pic.find(qn("p:blipFill"))
    src = ET.Element(qn("a:srcRect"))
    for key in ("l", "t", "r", "b"):
        if crop.get(key):
            src.set(key, str(int(round(crop[key] * 100000))))
    stretch = blipfill.find(qn("a:stretch"))
    if stretch is not None:
        blipfill.remove(stretch)
    blipfill.append(src)
    # Some valid pictures omit a:stretch.  Preserve that valid sparse form
    # instead of passing None to ElementTree.append during crop normalization.
    if stretch is not None:
        blipfill.append(stretch)


def next_shape_id(slide_root: ET.Element) -> int:
    ids = [int(el.get("id", "1")) for el in slide_root.iter(qn("p:cNvPr")) if el.get("id", "").isdigit()]
    return (max(ids) + 1) if ids else 2


# --------------------------------------------------------------------------- #
# XML round-trip that preserves original namespace declarations
# --------------------------------------------------------------------------- #
CANONICAL_PREFIXES = {
    "http://schemas.openxmlformats.org/drawingml/2006/main": "a",
    "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing": "wp",
    "http://schemas.openxmlformats.org/drawingml/2006/chart": "c",
    "http://schemas.openxmlformats.org/drawingml/2006/diagram": "dgm",
    "http://schemas.openxmlformats.org/drawingml/2006/picture": "pic",
    "http://schemas.openxmlformats.org/drawingml/2006/SpreadsheetML": "xdr",
    "http://schemas.openxmlformats.org/spreadsheetml/2006/main": "sp",
    "http://schemas.openxmlformats.org/presentationml/2006/main": "p",
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships": "r",
    "http://schemas.openxmlformats.org/markup-compatibility/2006": "mc",
    "http://schemas.microsoft.com/office/powerpoint/2010/main": "p14",
    "http://schemas.microsoft.com/office/powerpoint/2012/main": "p15",
    "http://schemas.microsoft.com/office/powerpoint/2015/main": "p151",
    "http://schemas.microsoft.com/office/drawing/2010/main": "a14",
    "http://schemas.microsoft.com/office/drawing/2014/main": "a14x",
    "http://schemas.microsoft.com/office/drawing/2016/main": "a16",
    "http://schemas.openxmlformats.org/officeDocument/2006/math": "m",
    "http://schemas.openxmlformats.org/wordprocessingml/2006/main": "w",
}
for _uri, _prefix in CANONICAL_PREFIXES.items():
    ET.register_namespace(_prefix, _uri)

DECL_RE = re.compile(rb"xmlns:([A-Za-z0-9_.-]+)=\"([^\"]+)\"")


def _root_tag_bytes(blob: bytes) -> bytes:
    start = 0
    while True:
        index = blob.find(b"<", start)
        if index < 0:
            return b""
        if blob[index + 1 : index + 2] not in (b"?", b"!"):
            break
        start = index + 1
    end = blob.find(b">", index)
    return blob[index:end]


def validate_xml_bytes(blob: bytes, where: str) -> None:
    try:
        ET.fromstring(blob)
    except ET.ParseError as exc:
        raise SkillError("E_XML_INVALID", f"Produced invalid XML while writing {where}: {exc}", "tool_failure", 3)
    head = _root_tag_bytes(blob)
    declared = {p.decode() for p, _ in DECL_RE.findall(head)}
    ignorable = re.search(rb'Ignorable="([^"]+)"', head)
    if ignorable:
        for token in ignorable.group(1).decode().split():
            if token not in declared:
                raise SkillError("E_XML_IGNORABLE", f"mc:Ignorable prefix {token!r} is not declared in {where}; refusing to emit a package PowerPoint would reject", "tool_failure", 3)


def roundtrip_part(original: bytes, root: ET.Element) -> bytes:
    """Serialize `root` while preserving every namespace declaration of `original`.

    Unused namespace declarations matter: `mc:Ignorable="p14"` stays invalid if the
    p14 declaration is dropped by ElementTree, so declarations are read from the
    original root tag and re-emitted.
    """
    start = 0
    while True:
        index = original.find(b"<", start)
        if index < 0:
            raise SkillError("E_XML_INVALID", "No root element found in the original part", "tool_failure", 3)
        if original[index + 1 : index + 2] not in (b"?", b"!"):
            break
        start = index + 1
    end = original.find(b">", index)
    original_tag = original[index:end]
    keep = DECL_RE.findall(original_tag)
    body = ET.tostring(root, encoding="utf-8")
    tag_end = body.index(b">")
    tag = body[:tag_end]
    emitted = [(prefix.decode(), uri.decode()) for prefix, uri in DECL_RE.findall(tag)]
    cleaned = re.sub(rb"\s+", b" ", DECL_RE.sub(b"", tag)).strip()
    additions: list[bytes] = []
    seen: set[bytes] = set()
    used_prefixes: set[bytes] = set()
    for prefix, uri in keep:
        if uri in seen:
            continue
        seen.add(uri)
        used_prefixes.add(prefix)
        additions.append(b'xmlns:%s="%s"' % (prefix, uri))
    for prefix, uri in emitted:
        value = uri.encode()
        if value in seen or prefix.encode() in used_prefixes:
            continue
        seen.add(value)
        used_prefixes.add(prefix.encode())
        additions.append(b'xmlns:%s="%s"' % (prefix.encode(), value))
    new_tag = cleaned + (b" " if additions else b"")
    out = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n' + new_tag + b" ".join(additions) + b">" + body[tag_end + 1 :]
    validate_xml_bytes(out, "roundtrip")
    return out


# --------------------------------------------------------------------------- #
# slide part helpers
# --------------------------------------------------------------------------- #
SLIDE_SKELETON = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
    '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
    "<p:cSld><p:spTree>"
    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
    "</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>"
)
NOTES_SKELETON = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
    '<p:notes xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
    "<p:cSld><p:spTree>"
    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
    '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide Image Placeholder 1"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
    '<p:nvPr><p:ph type="sldImg" idx="2"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp>'
    '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder 2"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
    '<p:nvPr><p:ph type="body" idx="3" sz="quarter"/></p:nvPr></p:nvSpPr><p:spPr/>'
    '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:endParaRPr lang="en-US"/></a:p></p:txBody></p:sp>'
    '<p:sp><p:nvSpPr><p:cNvPr id="4" name="Slide Number Placeholder 3"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
    '<p:nvPr><p:ph type="sldNum" idx="5" sz="quarter"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp>'
    "</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>"
)


def sp_tree(root: ET.Element) -> ET.Element:
    csld = root.find(qn("p:cSld"))
    if csld is None:
        raise SkillError("E_SLIDE_SHAPE", "Slide part has no p:cSld element", "missing_template")
    tree = csld.find(qn("p:spTree"))
    if tree is None:
        tree = ET.SubElement(csld, qn("p:spTree"))
        ET.SubElement(tree, qn("p:nvGrpSpPr"))
        ET.SubElement(tree, qn("p:grpSpPr"))
    return tree


def ph_of(element: ET.Element) -> dict[str, Any] | None:
    node = element.find(".//" + qn("p:ph"))
    if node is None:
        return None
    return {"type": node.get("type") or "body-default", "idx": int(node.get("idx", "0")), "orient": node.get("orient")}


def slide_placeholders(root: ET.Element) -> dict[str, ET.Element]:
    out: dict[str, ET.Element] = {}
    for element in sp_tree(root):
        if element.tag not in (qn("p:sp"), qn("p:pic")):
            continue
        ph = ph_of(element)
        if ph:
            out[f"{ph['type']}:{ph['idx']}"] = element
    return out


def txbody_of(element: ET.Element) -> ET.Element:
    body = element.find(qn("p:txBody"))
    if body is None:
        body = ET.SubElement(element, qn("p:txBody"))
        ET.SubElement(body, qn("a:bodyPr"))
        ET.SubElement(body, qn("a:lstStyle"))
    return body


def clear_paragraphs(body: ET.Element) -> None:
    for para in list(body.findall(qn("a:p"))):
        body.remove(para)


def append_paragraph(body: ET.Element, runs: list[dict[str, Any]], *, level: int = 1, style: dict[str, Any] | None = None) -> ET.Element:
    para = ET.SubElement(body, qn("a:p"))
    style = style or {}
    ppr: ET.Element | None = None
    needs_ppr = level > 1 or any(key in style for key in ("align", "marL", "indent", "line_spacing_pct", "space_after_pt", "bu_char", "bu_none"))
    if needs_ppr:
        ppr = ET.SubElement(para, qn("a:pPr"))
        if level > 1:
            ppr.set("lvl", str(level - 1))
        if style.get("align"):
            ppr.set("algn", style["align"])
        if style.get("marL") is not None:
            ppr.set("marL", str(int(fx.emu_from_inches(style["marL"]))))
        if style.get("indent") is not None:
            ppr.set("indent", str(int(fx.emu_from_inches(style["indent"]))))
        if style.get("line_spacing_pct"):
            node = ET.SubElement(ppr, qn("a:lnSpc"))
            ET.SubElement(node, qn("a:spcPct"), {"val": str(int(float(style["line_spacing_pct"]) * 1000))})
        if style.get("space_after_pt"):
            node = ET.SubElement(ppr, qn("a:spcAft"))
            ET.SubElement(node, qn("a:spcPts"), {"val": str(int(float(style["space_after_pt"]) * 100))})
        if style.get("bu_none"):
            ET.SubElement(ppr, qn("a:buNone"))
        elif style.get("bu_char"):
            ET.SubElement(ppr, qn("a:buFont"), {"typeface": style.get("bu_font", "Arial")})
            ET.SubElement(ppr, qn("a:buChar"), {"char": style["bu_char"]})
    for run in runs:
        r = ET.SubElement(para, qn("a:r"))
        rpr = ET.SubElement(r, qn("a:rPr"))
        rpr.set("lang", run.get("lang", "en-US"))
        if run.get("size_pt"):
            rpr.set("sz", str(int(round(float(run["size_pt"]) * 100))))
        if run.get("bold"):
            rpr.set("b", "1")
        if run.get("italic"):
            rpr.set("i", "1")
        color = run.get("color")
        if color:
            fill = ET.SubElement(rpr, qn("a:solidFill"))
            if isinstance(color, dict) and color.get("scheme"):
                ET.SubElement(fill, qn("a:schemeClr"), {"val": color["scheme"]})
            else:
                ET.SubElement(fill, qn("a:srgbClr"), {"val": str(color).lstrip("#").upper()})
        if run.get("latin"):
            ET.SubElement(rpr, qn("a:latin"), {"typeface": run["latin"]})
        if run.get("ea"):
            ET.SubElement(rpr, qn("a:ea"), {"typeface": run["ea"]})
        node = ET.SubElement(r, qn("a:t"))
        node.text = run.get("text", "")
    if not runs:
        ET.SubElement(para, qn("a:endParaRPr"), {"lang": "en-US"})
    return para


def set_shape_position(element: ET.Element, bounds: dict[str, float]) -> None:
    sppr = element.find(qn("p:spPr"))
    if sppr is None:
        sppr = ET.Element(qn("p:spPr"))
        element.insert(1 if element.find(qn("p:nvSpPr")) is not None else 0, sppr)
    xfrm = sppr.find(qn("a:xfrm"))
    if xfrm is None:
        xfrm = ET.Element(qn("a:xfrm"))
        sppr.insert(0, xfrm)
    for tag, attrs in (("a:off", {"x": str(fx.emu_from_inches(bounds["x"])), "y": str(fx.emu_from_inches(bounds["y"]))}),
                       ("a:ext", {"cx": str(fx.emu_from_inches(bounds["width"])), "cy": str(fx.emu_from_inches(bounds["height"]))})):
        node = xfrm.find(qn(tag))
        if node is None:
            node = ET.SubElement(xfrm, qn(tag))
        for key, value in attrs.items():
            node.set(key, value)


def autoshape_element(shape_id: int, name: str, bounds: dict[str, float], prst: str = "rect") -> ET.Element:
    sp = ET.Element(qn("p:sp"))
    nv = ET.SubElement(sp, qn("p:nvSpPr"))
    ET.SubElement(nv, qn("p:cNvPr"), {"id": str(shape_id), "name": name})
    ET.SubElement(nv, qn("p:cNvSpPr"))
    ET.SubElement(nv, qn("p:nvPr"))
    sppr = ET.SubElement(sp, qn("p:spPr"))
    xfrm = ET.SubElement(sppr, qn("a:xfrm"))
    ET.SubElement(xfrm, qn("a:off"), {"x": str(fx.emu_from_inches(bounds["x"])), "y": str(fx.emu_from_inches(bounds["y"]))})
    ET.SubElement(xfrm, qn("a:ext"), {"cx": str(fx.emu_from_inches(bounds["width"])), "cy": str(fx.emu_from_inches(bounds["height"]))})
    geom = ET.SubElement(sppr, qn("a:prstGeom"), {"prst": prst})
    ET.SubElement(geom, qn("a:avLst"))
    tx = ET.SubElement(sp, qn("p:txBody"))
    ET.SubElement(tx, qn("a:bodyPr"), {"wrap": "square", "lIns": "91440", "tIns": "45720", "rIns": "91440", "bIns": "45720"})
    ET.SubElement(tx, qn("a:lstStyle"))
    return sp


def resolve_font_token(token: Any, theme: dict[str, Any]) -> str | None:
    if not isinstance(token, str) or not token:
        return None
    if token.startswith("+theme:"):
        parts = token.split(":")
        if len(parts) == 3:
            _, role, kind = parts
            return ((theme.get("fonts", {}).get(role) or {}).get(kind)) or None
        return None
    return token or None


def theme_of(inspection: dict[str, Any], part: str | None) -> dict[str, Any]:
    themes = inspection.get("themes", {})
    if part and part in themes:
        return themes[part]
    used = inspection.get("used_theme_parts") or []
    for item in used:
        if item in themes:
            return themes[item]
    return next(iter(themes.values()), {})


def image_dims(path: Path) -> tuple[int, int, str]:
    """Return (width, height, format): Pillow first, then stdlib header parsing."""
    try:
        from PIL import Image  # type: ignore
        import io
        with Image.open(io.BytesIO(path.read_bytes())) as image:
            return int(image.width), int(image.height), (image.format or path.suffix.lstrip(".").upper())
    except ImportError:
        pass
    except Exception as exc:
        raise SkillError("E_IMAGE_DECODE", f"Cannot decode image {path}: {exc}", "tool_failure", 3)
    blob = path.read_bytes()
    if blob[:8] == b"\x89PNG\r\n\x1a\n":
        return int.from_bytes(blob[16:20], "big"), int.from_bytes(blob[20:24], "big"), "PNG"
    if blob[:3] == b"\xff\xd8\xff":
        index = 2
        while index < len(blob) - 9:
            if blob[index] != 0xFF:
                index += 1
                continue
            marker = blob[index + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                return int.from_bytes(blob[index + 7 : index + 9], "big"), int.from_bytes(blob[index + 5 : index + 7], "big"), "JPEG"
            index += 2 + int.from_bytes(blob[index + 2 : index + 4], "big")
        raise SkillError("E_IMAGE_DECODE", f"Cannot read JPEG dimensions: {path}", "tool_failure", 3)
    if blob[:6] in (b"GIF87a", b"GIF89a"):
        return int.from_bytes(blob[6:8], "little"), int.from_bytes(blob[8:10], "little"), "GIF"
    if blob[:2] == b"BM":
        return int.from_bytes(blob[18:22], "little"), int.from_bytes(blob[22:26], "little"), "BMP"
    raise SkillError("E_IMAGE_DECODE", f"Unsupported image header (install Pillow to read {path.suffix}): {path}", "tool_failure", 3)


def estimate_layout(text: str, size_pt: float, width_in: float, height_in: float) -> dict[str, Any]:
    """Deterministic, deliberately conservative fit estimate (never autofit)."""
    if not text:
        return {"fits": True, "estimated_height_in": 0.0, "lines": 0, "ratio": 0.0}
    lines = 0
    per_line = max(1.0, (width_in * 72.0) / max(size_pt * 0.55, 1.0))
    for raw_line in text.split("\n"):
        units = sum(2.0 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in raw_line) or 1.0
        lines += max(1, int(units / per_line) + (1 if units % per_line else 0))
    height = lines * size_pt * 1.25 / 72.0
    return {"fits": height <= height_in, "estimated_height_in": round(height, 3), "lines": lines, "ratio": round(height / max(height_in, 0.01), 3)}


# --------------------------------------------------------------------------- #
# package construction / template-based whole-deck adaptation
# --------------------------------------------------------------------------- #
def rels_to_xml(rels: list[dict[str, Any]]) -> bytes:
    ET.register_namespace("", fx.NS["pr"])
    root = ET.Element(qn("pr:Relationships"))
    for rel in rels:
        attrs = {"Id": rel["id"], "Type": rel["type"], "Target": rel["target"]}
        if rel.get("external"):
            attrs["TargetMode"] = "External"
        ET.SubElement(root, qn("pr:Relationship"), attrs)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def set_package_rels(pkg: Package, partname: str, rels: list[dict[str, Any]]) -> None:
    pkg.write_part(fx.rels_name(partname), rels_to_xml(rels))


def content_types_xml(root: ET.Element) -> bytes:
    ET.register_namespace("", fx.NS["ct"])
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def layout_part_for(context: dict[str, Any], ref: dict[str, Any]) -> str:
    target = (ref or {}).get("part") or (ref or {}).get("name")
    for entry in context["catalog"]:
        if target in (entry["part"], entry["name"]):
            return entry["part"]
    raise SkillError("E_LAYOUT", f"Layout {target!r} does not exist in the actual baseline", "missing_template")


def layout_element(pkg: Package, layout_part: str, signature: str) -> ET.Element | None:
    root = pkg.root(layout_part)
    for shape in sp_tree(root):
        ph = ph_of(shape)
        if ph and f"{ph['type']}:{ph['idx']}" == signature:
            return shape
    return None


def clone_placeholder(pkg: Package, layout_part: str, signature: str, shape_id: int, *, name: str | None = None, bounds: dict[str, float] | None = None) -> ET.Element:
    source = layout_element(pkg, layout_part, signature)
    if source is None:
        raise SkillError("E_LAYOUT_PLACEHOLDER", f"Layout {layout_part} has no placeholder {signature}", "missing_template")
    element = copy.deepcopy(source)
    cnvpr = element.find(".//" + qn("p:cNvPr"))
    if cnvpr is not None:
        cnvpr.set("id", str(shape_id))
        if name:
            cnvpr.set("name", name)
    if bounds is not None:
        set_shape_position(element, bounds)
    else:
        sppr = element.find(qn("p:spPr"))
        if sppr is not None:
            xfrm = sppr.find(qn("a:xfrm"))
            if xfrm is not None:
                sppr.remove(xfrm)
    return element


def strip_autofit(element: ET.Element) -> list[str]:
    changes = []
    for bodypr in element.findall(".//" + qn("a:bodyPr")):
        for tag in ("a:normAutofit", "a:spAutoFit"):
            node = bodypr.find(qn(tag))
            if node is not None:
                bodypr.remove(node)
                changes.append(f"removed {tag.split(':')[1]}")
        if bodypr.find(qn("a:noAutofit")) is None:
            ET.SubElement(bodypr, qn("a:noAutofit"))
    return changes


def clear_shape_text(element: ET.Element) -> None:
    body = txbody_of(element)
    clear_paragraphs(body)


def apply_run_format(rpr: ET.Element, fmt: dict[str, Any], theme: dict[str, Any]) -> None:
    if fmt.get("size_pt"):
        rpr.set("sz", str(int(round(float(fmt["size_pt"]) * 100))))
    if fmt.get("bold") is not None:
        rpr.set("b", "1" if fmt["bold"] else "0")
    if fmt.get("italic") is not None:
        rpr.set("i", "1" if fmt["italic"] else "0")
    color = fmt.get("color")
    if color:
        old = rpr.find(qn("a:solidFill"))
        if old is not None:
            rpr.remove(old)
        fill = ET.SubElement(rpr, qn("a:solidFill"))
        if isinstance(color, dict) and color.get("scheme"):
            ET.SubElement(fill, qn("a:schemeClr"), {"val": color["scheme"]})
        else:
            ET.SubElement(fill, qn("a:srgbClr"), {"val": str(color).lstrip("#").upper()})
    latin = resolve_font_token(fmt.get("latin"), theme)
    ea = resolve_font_token(fmt.get("ea"), theme)
    if latin:
        node = rpr.find(qn("a:latin"))
        if node is None:
            node = ET.SubElement(rpr, qn("a:latin"))
        node.set("typeface", latin)
    if ea:
        node = rpr.find(qn("a:ea"))
        if node is None:
            node = ET.SubElement(rpr, qn("a:ea"))
        node.set("typeface", ea)


def set_shape_text(element: ET.Element, paragraphs: list[dict[str, Any]], *, theme: dict[str, Any], default_size: float | None = None, font: dict[str, Any] | None = None, spacing: dict[str, Any] | None = None) -> None:
    body = txbody_of(element)
    clear_paragraphs(body)
    for item in paragraphs:
        runs = item.get("runs") or [{"text": item.get("text", "")}]
        for run in runs:
            fmt = dict(font or {})
            if run.get("size_pt"):
                fmt["size_pt"] = run["size_pt"]
            elif default_size:
                fmt["size_pt"] = default_size
            apply_run_format_to_run(run, fmt)
        append_paragraph(body, runs, level=int(item.get("level", 1)), style=spacing or item.get("style"))


def apply_run_format_to_run(run: dict[str, Any], fmt: dict[str, Any]) -> None:
    for key in ("size_pt", "bold", "italic", "color", "latin", "ea"):
        if fmt.get(key) is not None:
            run[key] = fmt[key]


def paragraphs_from_bullets(bullets: list[dict[str, Any]], size: float | None, fmt: dict[str, Any] | None, spacing: dict[str, Any] | None) -> list[dict[str, Any]]:
    out = []
    for bullet in bullets:
        run = {"text": bullet.get("text", "")}
        apply_run_format_to_run(run, dict(fmt or {}, size_pt=size or (fmt or {}).get("size_pt")))
        out.append({"text": bullet.get("text", ""), "level": int(bullet.get("level", 0)) + 1, "runs": [run], "style": spacing})
    return out


def shape_signature_map(pkg: Package, layout_part: str) -> dict[str, dict[str, Any]]:
    out = {}
    root = pkg.root(layout_part)
    for shape in sp_tree(root):
        ph = ph_of(shape)
        if ph:
            bounds = fx.xfrm_info(shape.find(qn("p:spPr") + "/" + qn("a:xfrm")) if shape.find(qn("p:spPr")) is not None else None)
            out[f"{ph['type']}:{ph['idx']}"] = {"element": shape, "ph": ph, "bounds": bounds}
    return out


def choose_body_signature(layout_shapes: dict[str, dict[str, Any]], preferred_idx: int | None = None) -> str | None:
    candidates = []
    for signature, item in layout_shapes.items():
        ph = item["ph"]
        if ph["type"] in ("dt", "ftr", "sldNum", "title", "ctrTitle", "subTitle", "pic"):
            continue
        if ph["type"] in ("body", "obj", "txBody", "body-default") or ph["idx"] not in (0, 10, 11, 12):
            candidates.append((signature, item))
    if preferred_idx is not None:
        for signature, item in candidates:
            if item["ph"]["idx"] == preferred_idx:
                return signature
    if not candidates:
        return None
    candidates.sort(key=lambda pair: (-((pair[1]["bounds"] or {}).get("cx", 0) * (pair[1]["bounds"] or {}).get("cy", 0)), pair[0]))
    return candidates[0][0]


def picture_bounds_for_slide(context: dict[str, Any], pkg: Package, layout_part: str, figure: dict[str, Any], *, bullets_present: bool) -> tuple[dict[str, float], str]:
    if figure.get("bounds_inches"):
        return {k: float(figure["bounds_inches"][k]) for k in ("x", "y", "width", "height")}, "explicit_plan_bounds"
    shapes = shape_signature_map(pkg, layout_part)
    for signature, item in shapes.items():
        if item["ph"]["type"] == "pic" and item.get("bounds") and item["bounds"].get("inches"):
            b = item["bounds"]["inches"]
            return {"x": b["x"], "y": b["y"], "width": b["cx"], "height": b["cy"]}, f"layout picture placeholder {signature}"
    entry = next(e for e in context["catalog"] if e["part"] == layout_part)
    usable = entry.get("body_usable_bounds")
    if usable:
        if bullets_present:
            width = usable["width"] * 0.44
            return {"x": round(usable["x"] + usable["width"] - width, 4), "y": usable["y"], "width": round(width, 4), "height": usable["height"]}, "right 44% of actual layout body region because bullets coexist"
        return dict(usable), "actual layout body usable region"
    width_in = context["inspection"]["slide_size_inches"][0]
    height_in = context["inspection"]["slide_size_inches"][1]
    return {"x": round(width_in * 0.45, 4), "y": round(height_in * 0.25, 4), "width": round(width_in * 0.5, 4), "height": round(height_in * 0.55, 4)}, "documented fallback: layout has no body/picture placeholder; centered right region"


def caption_below(image_bounds: dict[str, float], box: dict[str, float], slide_height: float) -> dict[str, float]:
    height = 0.34
    y = image_bounds["y"] + image_bounds["height"] + 0.04
    if y + height > slide_height - 0.08:
        y = max(0.08, slide_height - height - 0.08)
    return {"x": box["x"], "y": round(y, 4), "width": box["width"], "height": height}


def notes_text_paragraphs(notes: Any) -> list[str]:
    if notes is None:
        return []
    if isinstance(notes, list):
        return [str(x) for x in notes]
    return [x for x in str(notes).split("\n") if x.strip()]


def add_notes_slide(pkg: Package, slide_part: str, notes: Any, *, existing_part: str | None = None, notes_master: str | None = None, fallback_pkg: Package | None = None) -> tuple[str | None, list[str]]:
    paragraphs = notes_text_paragraphs(notes)
    if not paragraphs:
        return existing_part, []
    if notes_master is None:
        notes_master, _ = ensure_notes_master(pkg, fallback_pkg)
    if notes_master is None:
        raise SkillError("E_NOTES_MASTER", "Baseline has no notes master; cannot create standards-compliant notes", "missing_template")
    if existing_part and existing_part in pkg.parts:
        partname = existing_part
        original = pkg.parts[partname]
        root = fx.parse_xml(original, partname)
    else:
        partname = pkg.next_partname("ppt/notesSlides/notesSlide", ".xml")
        original = NOTES_SKELETON.encode("utf-8")
        root = fx.parse_xml(original, partname)
        pkg.ensure_override(partname, CT_NOTES_SLIDE)
    target = None
    for shape in sp_tree(root):
        ph = ph_of(shape)
        if ph and ph["type"] == "body":
            target = shape
            break
    if target is None:
        target = make_sp(3, "Notes Placeholder 2", "body", 3, [[{"text": ""}]])
        sp_tree(root).append(target)
    body = txbody_of(target)
    clear_paragraphs(body)
    for line in paragraphs:
        append_paragraph(body, [{"text": line}])
    pkg.write_part(partname, roundtrip_part(original, root))
    rels = [r for r in pkg.rels(partname) if not r["type"].endswith("/notesMaster") and not r["type"].endswith("/slide")]
    master_rid = next_rid(rels)
    rels.append({"id": master_rid, "type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster", "target": fx.relative_target(partname, notes_master), "external": False, "resolved_part": notes_master})
    slide_rid = next_rid(rels)
    rels.append({"id": slide_rid, "type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide", "target": fx.relative_target(partname, slide_part), "external": False, "resolved_part": slide_part})
    set_package_rels(pkg, partname, rels)
    return partname, paragraphs


def drop_slide(pkg: Package, slide_part: str) -> list[str]:
    removed = []
    rels = pkg.rels(slide_part)
    for rel in rels:
        if rel["type"] == fx.REL_NOTES_SLIDE and rel.get("resolved_part"):
            pkg.drop_part(rel["resolved_part"])
            pkg.drop_override(rel["resolved_part"])
            removed.append(rel["resolved_part"])
    pkg.drop_part(slide_part)
    pkg.drop_override(slide_part)
    removed.append(slide_part)
    pres_original = pkg.parts["ppt/presentation.xml"]
    pres = pkg.root("ppt/presentation.xml")
    container = pres.find(qn("p:sldIdLst"))
    pres_rels = pkg.rels("ppt/presentation.xml")
    if container is not None:
        for node in list(container.findall(qn("p:sldId"))):
            rid = node.get(qn("r:id"))
            rel = next((r for r in pres_rels if r["id"] == rid), None)
            if rel and rel["resolved_part"] == slide_part:
                container.remove(node)
                pkg.write_part("ppt/presentation.xml", roundtrip_part(pres_original, pres))
                pres_rels = [r for r in pres_rels if r["id"] != rid]
                set_package_rels(pkg, "ppt/presentation.xml", pres_rels)
                break
    return removed


def add_slide_to_presentation(pkg: Package, slide_part: str) -> tuple[int, str]:
    pres_original = pkg.parts["ppt/presentation.xml"]
    pres = pkg.root("ppt/presentation.xml")
    container = pres.find(qn("p:sldIdLst"))
    if container is None:
        container = ET.Element(qn("p:sldIdLst"))
        sldsz = pres.find(qn("p:sldSz"))
        index = list(pres).index(sldsz) if sldsz is not None else len(list(pres))
        pres.insert(index, container)
    rid = pkg.add_rel("ppt/presentation.xml", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide", slide_part)
    used = {int(node.get("id", "255")) for node in container.findall(qn("p:sldId"))}
    new_id = max(used | {255}) + 1
    ET.SubElement(container, qn("p:sldId"), {"id": str(new_id), qn("r:id"): rid})
    pkg.write_part("ppt/presentation.xml", roundtrip_part(pres_original, pres))
    return new_id, rid


def remove_all_slides(pkg: Package) -> list[str]:
    removed = []
    for part in list(pkg.slide_part_sequence()):
        removed.extend(drop_slide(pkg, part))
    return removed


def allocate_partname(pkg: Package, source_part: str) -> str:
    directory = fx.parent_dir(source_part)
    base = source_part.rsplit("/", 1)[-1]
    match = re.fullmatch(r"(.*?)(\d+)(\.[^.]+)", base)
    if match:
        prefix, _, suffix = match.groups()
        return pkg.next_partname(f"{directory}/{prefix}", suffix)
    stem, dot, suffix = base.partition(".")
    candidate = f"{directory}/{stem}-imported{dot}{suffix}"
    index = 2
    while candidate in pkg.parts:
        candidate = f"{directory}/{stem}-imported{index}{dot}{suffix}"
        index += 1
    return candidate


def copy_content_type(src: Package, dst: Package, source_part: str, target_part: str) -> None:
    src_root = src.content_types()
    target_name = "/" + source_part
    for item in src_root.findall(qn("ct:Override")):
        if item.get("PartName") == target_name:
            dst.ensure_override(target_part, item.get("ContentType", "application/xml"))
            return
    extension = target_part.rsplit(".", 1)[-1]
    for item in src_root.findall(qn("ct:Default")):
        if (item.get("Extension") or "").lower() == extension.lower():
            dst.ensure_default(extension, item.get("ContentType", "application/octet-stream"))
            return
    dst.ensure_default(extension, "application/octet-stream")


def import_part(src: Package, dst: Package, source_part: str, *, target_part: str | None = None, cache: dict[str, str], skip_types: tuple[str, ...] = (), rel_overrides: dict[str, str] | None = None) -> str:
    """Recursively copy a part and its internal relationships, preserving r:ids."""
    rel_overrides = rel_overrides or {}
    if source_part in cache:
        return cache[source_part]
    target_part = target_part or allocate_partname(dst, source_part)
    cache[source_part] = target_part
    if source_part not in src.parts:
        raise SkillError("E_PART_MISSING", f"Source part missing during import: {source_part}", "missing_template")
    dst.write_part(target_part, src.parts[source_part])
    copy_content_type(src, dst, source_part, target_part)
    new_rels = []
    for rel in src.rels(source_part):
        reltype = rel["type"]
        if reltype in skip_types:
            continue
        item = dict(rel)
        if rel.get("external"):
            new_rels.append(item)
            continue
        if reltype in rel_overrides:
            item["resolved_part"] = rel_overrides[reltype]
            item["target"] = fx.relative_target(target_part, rel_overrides[reltype])
            new_rels.append(item)
            continue
        child = import_part(src, dst, rel["resolved_part"], cache=cache, skip_types=(), rel_overrides={})
        item["resolved_part"] = child
        item["target"] = fx.relative_target(target_part, child)
        new_rels.append(item)
    if new_rels or fx.rels_name(target_part) in dst.parts:
        set_package_rels(dst, target_part, new_rels)
    return target_part


def find_notes_master(pkg: Package) -> str | None:
    for rel in pkg.rels("ppt/presentation.xml"):
        if rel["type"].endswith("/notesMaster"):
            return rel["resolved_part"]
    candidates = [n for n in pkg.parts if re.fullmatch(r"ppt/notesMasters/notesMaster\d+\.xml", n)]
    return sorted(candidates)[0] if candidates else None


NOTES_MASTER_SKELETON = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
    '<p:notesMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
    '<p:cSld><p:bg><p:bgRef idx="1001"><a:schemeClr val="bg1"/></p:bgRef></p:bg><p:spTree>'
    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
    '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide Image Placeholder 1"/><p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr>'
    '<p:nvPr><p:ph type="sldImg" idx="2"/></p:nvPr></p:nvSpPr><p:spPr><a:xfrm><a:off x="1143000" y="685800"/><a:ext cx="4572000" cy="3429000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
    '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:endParaRPr lang="en-US"/></a:p></p:txBody></p:sp>'
    '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder 2"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
    '<p:nvPr><p:ph type="body" sz="quarter" idx="3"/></p:nvPr></p:nvSpPr><p:spPr><a:xfrm><a:off x="685800" y="4343400"/><a:ext cx="5486400" cy="4114800"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
    '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:endParaRPr lang="en-US"/></a:p></p:txBody></p:sp>'
    '<p:sp><p:nvSpPr><p:cNvPr id="4" name="Slide Number Placeholder 3"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
    '<p:nvPr><p:ph type="sldNum" sz="quarter" idx="5"/></p:nvPr></p:nvSpPr><p:spPr><a:xfrm><a:off x="3884613" y="8685213"/><a:ext cx="2971800" cy="457200"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
    '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:endParaRPr lang="en-US"/></a:p></p:txBody></p:sp>'
    "</p:spTree></p:cSld>"
    '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
    '<p:notesStyle><a:lvl1pPr marL="0" algn="l"><a:defRPr sz="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr></a:lvl1pPr></p:notesStyle>'
    "</p:notesMaster>"
)


def ensure_notes_master(pkg: Package, fallback: Package | None = None) -> tuple[str | None, dict[str, Any]]:
    """Return a real notes master, importing or synthesizing only when necessary."""
    existing = find_notes_master(pkg)
    if existing:
        return existing, {"notes_master": existing, "action": "reused_template_notes_master"}
    if fallback is not None:
        source = find_notes_master(fallback)
        if source:
            imported = import_part(fallback, pkg, source, cache={})
            pres_original = pkg.parts["ppt/presentation.xml"]
            pres = pkg.root("ppt/presentation.xml")
            container = pres.find(qn("p:notesMasterIdLst"))
            if container is None:
                container = ET.Element(qn("p:notesMasterIdLst"))
                master_lst = pres.find(qn("p:sldMasterIdLst"))
                pres.insert(list(pres).index(master_lst) + 1 if master_lst is not None else 0, container)
            rid = pkg.add_rel("ppt/presentation.xml", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster", imported)
            for node in list(container):
                container.remove(node)
            ET.SubElement(container, qn("p:notesMasterId"), {qn("r:id"): rid})
            pkg.write_part("ppt/presentation.xml", roundtrip_part(pres_original, pres))
            return imported, {"notes_master": imported, "action": "imported_from_starting_deck", "source": source}
    partname = pkg.next_partname("ppt/notesMasters/notesMaster", ".xml")
    pkg.write_part(partname, NOTES_MASTER_SKELETON.encode("utf-8"))
    pkg.ensure_override(partname, "application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml")
    # Bind notes to a copy of the actual slide-master theme, never the old
    # deck's theme.  A separate auxiliary notes theme matches PowerPoint's own
    # packages; slide-template fingerprints intentionally exclude notes themes.
    slide_master_parts = sorted(n for n in pkg.parts if re.fullmatch(r"ppt/slideMasters/slideMaster\d+\.xml", n))
    theme_target = None
    for master_part in slide_master_parts:
        rel = pkg.rel_for(master_part, fx.REL_THEME)
        if rel and rel.get("resolved_part") in pkg.parts:
            theme_target = rel["resolved_part"]
            break
    if theme_target is None:
        raise SkillError("E_NOTES_MASTER", "Package has no slide-master theme to bind a notes master to", "missing_template")
    theme_source = theme_target
    theme_target = pkg.next_partname("ppt/theme/theme", ".xml")
    pkg.write_part(theme_target, pkg.parts[theme_source])
    pkg.ensure_override(theme_target, "application/vnd.openxmlformats-officedocument.theme+xml")
    set_package_rels(pkg, partname, [{"id": "rId1", "type": fx.REL_THEME, "target": fx.relative_target(partname, theme_target), "external": False, "resolved_part": theme_target}])
    pres_original = pkg.parts["ppt/presentation.xml"]
    pres = pkg.root("ppt/presentation.xml")
    container = pres.find(qn("p:notesMasterIdLst"))
    if container is None:
        container = ET.Element(qn("p:notesMasterIdLst"))
        master_lst = pres.find(qn("p:sldMasterIdLst"))
        pres.insert(list(pres).index(master_lst) + 1 if master_lst is not None else 0, container)
    for node in list(container):
        container.remove(node)
    rid = pkg.add_rel("ppt/presentation.xml", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster", partname)
    ET.SubElement(container, qn("p:notesMasterId"), {qn("r:id"): rid})
    pkg.write_part("ppt/presentation.xml", roundtrip_part(pres_original, pres))
    return partname, {"notes_master": partname, "action": "synthesized_minimal_notes_master", "theme_part": theme_target, "warning": "Template lacked a notes master; a minimal one was created and must be visually checked in the real renderer"}


def auto_layout_for_source(context: dict[str, Any], source_slide: dict[str, Any], source_deck: dict[str, Any]) -> tuple[str, str]:
    source_layout = source_slide.get("layout_part")
    source_name = source_slide.get("layout_name")
    exact = [e for e in context["catalog"] if e["name"] == source_name]
    if exact:
        return exact[0]["part"], f"same existing layout name {source_name!r}"
    phs = [s for s in source_slide.get("shapes", []) if s.get("placeholder")]
    title = any((s.get("placeholder") or {}).get("type") in ("title", "ctrTitle") for s in phs)
    pics = [s for s in source_slide.get("shapes", []) if s.get("element") == "pic"]
    bodies = [s for s in phs if (s.get("placeholder") or {}).get("type") not in ("title", "ctrTitle", "subTitle", "dt", "ftr", "sldNum", "pic")]
    role = "figure" if pics else "content" if title and bodies else "title" if title and source_slide["position"] == 1 else "section" if title else "other"
    source_layout = source_deck.get("layouts", {}).get(source_slide.get("layout_part"), {})
    source_vertical = "vertical" in (source_name or "").lower() or any((s.get("placeholder") or {}).get("orient") == "vert" or (s.get("body") or {}).get("vert") in ("vert", "vert270", "eaVert") for s in source_layout.get("placeholders", []))
    pseudo = {"role": role, "figures": pics, "bullets": [{"text": "x"}] * min(4, max(1, sum(len(s.get("paragraphs", [])) for s in bodies))), "text_direction": "vertical" if source_vertical else "horizontal"}
    candidates = layout_candidates(context, pseudo, limit=1)
    if not candidates:
        raise SkillError("E_LAYOUT", f"No existing template layout can host source slide {source_slide['position']}", "missing_template")
    return candidates[0]["layout"]["part"], f"automatic whole-deck mapping for unaddressed source layout {source_name!r}: role={role}, score={candidates[0]['score']}, reasons={'; '.join(candidates[0]['reasons'])}"


def remap_slide_placeholders(root: ET.Element, pkg: Package, target_layout: str) -> list[dict[str, Any]]:
    target_shapes = shape_signature_map(pkg, target_layout)
    by_type: dict[str, list[str]] = {}
    for signature, item in target_shapes.items():
        by_type.setdefault(item["ph"]["type"], []).append(signature)
    changes = []
    for element in sp_tree(root):
        if element.tag not in (qn("p:sp"), qn("p:pic")):
            continue
        ph_node = element.find(".//" + qn("p:ph"))
        if ph_node is None:
            continue
        ph_type = ph_node.get("type") or "body-default"
        old_idx = int(ph_node.get("idx", "0"))
        signature = f"{ph_type}:{old_idx}"
        if signature in target_shapes:
            continue
        candidates = by_type.get(ph_type, [])
        if ph_type in ("body-default", "obj") and not candidates:
            candidates = by_type.get("body", [])
        if len(candidates) == 1:
            new_idx = target_shapes[candidates[0]]["ph"]["idx"]
            ph_node.set("idx", str(new_idx))
            if ph_type == "body-default" and target_shapes[candidates[0]]["ph"]["type"] != "body-default":
                ph_node.set("type", target_shapes[candidates[0]]["ph"]["type"])
            changes.append({"shape_id": int(element.find(".//" + qn("p:cNvPr")).get("id", "0")), "from": signature, "to": f"{ph_node.get('type')}:{new_idx}", "reason": "match same placeholder type in actual target layout"})
        elif ph_type not in ("dt", "ftr", "sldNum"):
            changes.append({"shape_id": int(element.find(".//" + qn("p:cNvPr")).get("id", "0")), "from": signature, "to": None, "reason": "no same-type placeholder in target layout; explicit geometry retained and audit flags orphan inheritance"})
    return changes


def ensure_layout_latent_placeholders(root: ET.Element, pkg: Package, target_layout: str) -> list[dict[str, Any]]:
    """Clone missing date/footer/slide-number placeholders from the real layout."""
    existing_types = {(ph_of(element) or {}).get("type") for element in sp_tree(root) if ph_of(element)}
    added = []
    for signature, item in shape_signature_map(pkg, target_layout).items():
        ph_type = item["ph"]["type"]
        if ph_type not in fx.LATENT_PH or ph_type in existing_types:
            continue
        shape_id = next_shape_id(root)
        element = clone_placeholder(pkg, target_layout, signature, shape_id)
        sp_tree(root).append(element)
        added.append({"shape_id": shape_id, "placeholder": signature, "reason": "missing template footer/date/slide-number placeholder cloned from the actual target layout"})
        existing_types.add(ph_type)
    return added


def set_existing_shape_text(element: ET.Element, paragraphs: list[dict[str, Any]]) -> None:
    body = txbody_of(element)
    clear_paragraphs(body)
    for item in paragraphs:
        append_paragraph(body, item.get("runs") or [{"text": item.get("text", "")}], level=int(item.get("level", 1)), style=item.get("style"))


def find_shape_by_id(root: ET.Element, shape_id: int) -> ET.Element | None:
    for element in sp_tree(root):
        cnvpr = element.find(".//" + qn("p:cNvPr"))
        if cnvpr is not None and cnvpr.get("id") == str(shape_id):
            return element
    return None


def apply_format_to_shape(element: ET.Element, fmt: dict[str, Any], theme: dict[str, Any], spacing: dict[str, Any] | None = None) -> int:
    count = 0
    for para in element.findall(".//" + qn("a:p")):
        ppr = para.find(qn("a:pPr"))
        if spacing and any(k in spacing for k in ("marL", "indent", "line_spacing_pct", "space_after_pt", "bu_char", "bu_none")):
            if ppr is None:
                ppr = ET.Element(qn("a:pPr"))
                para.insert(0, ppr)
            if spacing.get("marL") is not None:
                ppr.set("marL", str(fx.emu_from_inches(spacing["marL"])))
            if spacing.get("indent") is not None:
                ppr.set("indent", str(fx.emu_from_inches(spacing["indent"])))
            if spacing.get("line_spacing_pct"):
                for old in ppr.findall(qn("a:lnSpc")):
                    ppr.remove(old)
                node = ET.Element(qn("a:lnSpc"))
                ET.SubElement(node, qn("a:spcPct"), {"val": str(int(float(spacing["line_spacing_pct"]) * 1000))})
                ppr.insert(0, node)
            if spacing.get("space_after_pt") is not None:
                for old in ppr.findall(qn("a:spcAft")):
                    ppr.remove(old)
                node = ET.SubElement(ppr, qn("a:spcAft"))
                ET.SubElement(node, qn("a:spcPts"), {"val": str(int(float(spacing["space_after_pt"]) * 100))})
        for run in para.findall(qn("a:r")):
            rpr = run.find(qn("a:rPr"))
            if rpr is None:
                rpr = ET.Element(qn("a:rPr"))
                run.insert(0, rpr)
            apply_run_format(rpr, fmt, theme)
            count += 1
    return count


def strip_theme_overrides(element: ET.Element) -> int:
    count = 0
    for rpr in element.findall(".//" + qn("a:rPr")) + element.findall(".//" + qn("a:defRPr")) + element.findall(".//" + qn("a:endParaRPr")):
        for tag in ("a:latin", "a:ea", "a:cs"):
            for node in list(rpr.findall(qn(tag))):
                rpr.remove(node)
                count += 1
        for node in list(rpr.findall(qn("a:solidFill"))):
            rpr.remove(node)
            count += 1
    return count


def normalize_picture(root: ET.Element, pkg: Package, slide_part: str, pic: ET.Element, fit: str, bounds: dict[str, float] | None, crop_reason: str | None) -> dict[str, Any]:
    blip = pic.find(".//" + qn("a:blip"))
    rid = blip.get(qn("r:embed")) if blip is not None else None
    rel = next((r for r in pkg.rels(slide_part) if r["id"] == rid), None)
    if not rel or not rel.get("resolved_part") or rel["resolved_part"] not in pkg.parts:
        raise SkillError("E_IMAGE_REL", f"Picture on {slide_part} has no readable embedded image", "missing_source")
    partname = rel["resolved_part"]
    import tempfile as _tempfile
    with _tempfile.TemporaryDirectory() as tmp:
        suffix = "." + partname.rsplit(".", 1)[-1]
        image_path = Path(tmp) / ("image" + suffix)
        image_path.write_bytes(pkg.parts[partname])
        width_px, height_px, _ = image_dims(image_path)
    sppr = pic.find(qn("p:spPr"))
    xfrm = sppr.find(qn("a:xfrm")) if sppr is not None else None
    current = fx.xfrm_info(xfrm)
    if bounds is None:
        if current and current.get("inches") and current["inches"].get("cx"):
            b = current["inches"]
            bounds = {"x": b["x"], "y": b["y"], "width": b["cx"], "height": b["cy"]}
        else:
            raise SkillError("E_IMAGE_BOUNDS", f"Picture {rid} has no explicit or supplied bounds; supply image_fit.bounds_inches", "layout_issue")
    if fit == "crop":
        if not crop_reason:
            raise SkillError("E_FIGURE_FIT", "Cropping requires a documented crop_reason", "layout_issue")
        new_bounds, crop = crop_fit(bounds, width_px, height_px)
    elif fit == "inherited":
        new_bounds, crop = bounds, {"l": 0, "t": 0, "r": 0, "b": 0}
    else:
        new_bounds, _ = contain_fit(bounds, width_px, height_px)
        crop = {"l": 0, "t": 0, "r": 0, "b": 0}
    set_shape_position(pic, new_bounds)
    blipfill = pic.find(qn("p:blipFill"))
    old_src = blipfill.find(qn("a:srcRect"))
    if old_src is not None:
        blipfill.remove(old_src)
    if any(crop.values()):
        insert_crop(pic, crop)
    return {"shape_id": int(pic.find(".//" + qn("p:cNvPr")).get("id", "0")), "image_part": partname, "native_pixels": [width_px, height_px], "fit": fit, "bounds_inches": new_bounds, "crop_fraction": crop, "native_aspect": round(width_px / height_px, 6), "placed_aspect": round(new_bounds["width"] / new_bounds["height"], 6)}


def add_caption(root: ET.Element, caption: str, bounds: dict[str, float], *, size_pt: float | None, color: Any = None) -> dict[str, Any]:
    shape_id = next_shape_id(root)
    shape = autoshape_element(shape_id, f"Source Caption {shape_id}", bounds)
    body = txbody_of(shape)
    clear_paragraphs(body)
    append_paragraph(body, [{"text": caption, "size_pt": size_pt, "color": color}])
    sp_tree(root).append(shape)
    return {"shape_id": shape_id, "bounds_inches": bounds, "text": caption}


def add_figure_to_slide(pkg: Package, context: dict[str, Any], root: ET.Element, slide_part: str, layout_part: str, figure: dict[str, Any], base: Path, *, bullets_present: bool) -> dict[str, Any]:
    image_path = resolve_path(figure.get("source_image", {}).get("path", ""), base)
    if not image_path.is_file():
        raise SkillError("E_FIGURE_MISSING", f"Figure source image missing: {image_path}", "missing_source")
    if figure.get("source_image", {}).get("sha256") and figure["source_image"]["sha256"].lower() != fx.sha256_file(image_path):
        raise SkillError("E_FIGURE_HASH", f"Figure hash mismatch: {image_path}", "missing_source")
    box, box_reason = picture_bounds_for_slide(context, pkg, layout_part, figure, bullets_present=bullets_present)
    width_px, height_px, image_format = image_dims(image_path)
    fit = figure.get("fit", "contain")
    if fit == "crop":
        bounds, crop = crop_fit(box, width_px, height_px)
    elif fit == "inherited":
        bounds, crop = box, {"l": 0, "t": 0, "r": 0, "b": 0}
    else:
        bounds, _ = contain_fit(box, width_px, height_px)
        crop = {"l": 0, "t": 0, "r": 0, "b": 0}
    shape_id = next_shape_id(root)
    record = picture_element(pkg, slide_part, shape_id, f"Source Figure {shape_id}", image_path, bounds, figure.get("caption", ""), figure.get("alt_text"))
    pic = record.pop("element")
    nvpr = pic.find(".//" + qn("p:nvPr"))
    if figure.get("placeholder_signature"):
        sig_type, sig_idx = figure["placeholder_signature"].split(":")
        ET.SubElement(nvpr, qn("p:ph"), {"type": sig_type, "idx": sig_idx})
    sp_tree(root).append(pic)
    if any(crop.values()):
        insert_crop(pic, crop)
    record.update({"shape_id": shape_id, "fit": fit, "requested_box_inches": box, "box_reason": box_reason, "crop_fraction": crop, "native_pixels": [width_px, height_px], "format": image_format, "caption": figure.get("caption"), "evidence_ids": figure.get("evidence_ids", [])})
    if figure.get("caption"):
        caption_bounds = caption_below(bounds, box, context["inspection"]["slide_size_inches"][1])
        record["caption_shape"] = add_caption(root, figure["caption"], caption_bounds, size_pt=(context["plan"].get("typography", {}) or {}).get("caption_pt", 12))
    return record


def create_slide_from_plan(pkg: Package, context: dict[str, Any], slide: dict[str, Any], layout_part: str) -> tuple[str, dict[str, Any]]:
    partname = pkg.next_partname("ppt/slides/slide", ".xml")
    original = SLIDE_SKELETON.encode("utf-8")
    root = fx.parse_xml(original, partname)
    tree = sp_tree(root)
    layout_shapes = shape_signature_map(pkg, layout_part)
    theme = theme_of(context["inspection"], next(e for e in context["catalog"] if e["part"] == layout_part)["theme_part"])
    typography = context["plan"].get("typography", {}) or {}
    fmt = slide.get("format", {}) or {}
    sizes = fmt.get("sizes", {}) or {}
    fonts = fmt.get("fonts", {}) or {}
    operations = []
    title_sig = next((s for s, item in layout_shapes.items() if item["ph"]["type"] in ("title", "ctrTitle")), None)
    title_text = (slide.get("title") or {}).get("text")
    if title_sig:
        element = clone_placeholder(pkg, layout_part, title_sig, next_shape_id(root))
        tree.append(element)
        if title_text:
            set_shape_text(element, [{"text": title_text, "runs": [{"text": title_text, "size_pt": sizes.get("title", typography.get("title_pt")), "latin": fonts.get("title"), "ea": fonts.get("title_ea")}]}], theme=theme)
            operations.append("title written into inherited title placeholder")
    elif title_text:
        raise SkillError("E_TARGET_NO_TITLE", f"Planned slide {slide['slide_id']} has a title but layout {layout_part} has no title placeholder", "layout_issue")
    subtitle_sig = next((s for s, item in layout_shapes.items() if item["ph"]["type"] == "subTitle"), None)
    if subtitle_sig and slide.get("subtitle"):
        element = clone_placeholder(pkg, layout_part, subtitle_sig, next_shape_id(root))
        tree.append(element)
        set_shape_text(element, [{"text": slide["subtitle"], "runs": [{"text": slide["subtitle"], "size_pt": sizes.get("subtitle", typography.get("subtitle_pt"))}]}], theme=theme)
        operations.append("subtitle written")
    bullets = slide.get("bullets", []) or []
    figures = slide.get("figures", []) or []
    body_sig = choose_body_signature(layout_shapes, slide.get("body_placeholder_idx"))
    if body_sig and bullets:
        element = clone_placeholder(pkg, layout_part, body_sig, next_shape_id(root))
        if figures:
            entry = next(e for e in context["catalog"] if e["part"] == layout_part)
            usable = entry.get("body_usable_bounds")
            if usable and not layout_shapes[body_sig]["ph"]["type"] == "pic":
                set_shape_position(element, {"x": usable["x"], "y": usable["y"], "width": round(usable["width"] * 0.52, 4), "height": usable["height"]})
        tree.append(element)
        paragraphs = paragraphs_from_bullets(bullets, sizes.get("body", typography.get("body_pt")), {"latin": fonts.get("body"), "ea": fonts.get("body_ea"), "color": (fmt.get("colors", {}) or {}).get("body")}, (fmt.get("spacing", {}) or {}).get("body"))
        set_shape_text(element, paragraphs, theme=theme)
        if (context["plan"].get("constraints", {}) or {}).get("forbid_autofit_shrink", True):
            strip_autofit(element)
        operations.append(f"{len(bullets)} bullets written into {body_sig}")
    elif bullets:
        raise SkillError("E_BODY_PLACEHOLDER", f"Slide {slide['slide_id']} has bullets but layout {layout_part} has no usable body placeholder", "layout_issue")
    for signature, item in layout_shapes.items():
        if item["ph"]["type"] in ("dt", "ftr", "sldNum"):
            element = clone_placeholder(pkg, layout_part, signature, next_shape_id(root))
            tree.append(element)
            operations.append(f"latent {signature} cloned from layout")
    pkg.ensure_override(partname, CT_SLIDE)
    pkg.write_part(partname, roundtrip_part(original, root))
    set_package_rels(pkg, partname, [{"id": "rId1", "type": fx.REL_SLIDE_LAYOUT, "target": fx.relative_target(partname, layout_part), "external": False, "resolved_part": layout_part}])
    figure_records = []
    for figure in figures:
        root = pkg.root(partname)
        original_slide = pkg.parts[partname]
        record = add_figure_to_slide(pkg, context, root, partname, layout_part, figure, context["base"], bullets_present=bool(bullets))
        pkg.write_part(partname, roundtrip_part(original_slide, root))
        figure_records.append(record)
    notes_part, notes_lines = add_notes_slide(pkg, partname, slide.get("notes"), notes_master=context.get("notes_master"), fallback_pkg=context.get("source_pkg"))
    if notes_part:
        rels = pkg.rels(partname)
        rels.append({"id": f"rId{len(rels) + 1}", "type": fx.REL_NOTES_SLIDE, "target": fx.relative_target(partname, notes_part), "external": False, "resolved_part": notes_part})
        set_package_rels(pkg, partname, rels)
    return partname, {"operations": operations, "figures": figure_records, "notes_part": notes_part, "notes_lines": notes_lines, "layout_part": layout_part}


def adapt_existing_slide(pkg: Package, context: dict[str, Any], slide: dict[str, Any], slide_part: str, layout_part: str) -> dict[str, Any]:
    original = pkg.parts[slide_part]
    root = fx.parse_xml(original, slide_part)
    theme = theme_of(context["inspection"], next(e for e in context["catalog"] if e["part"] == layout_part)["theme_part"])
    fmt = slide.get("format", {}) or {}
    sizes = fmt.get("sizes", {}) or {}
    fonts = fmt.get("fonts", {}) or {}
    colors = fmt.get("colors", {}) or {}
    spacing = fmt.get("spacing", {}) or {}
    changes = remap_slide_placeholders(root, pkg, layout_part)
    changes.extend({"operation": "template_latent_placeholder_added", **item} for item in ensure_layout_latent_placeholders(root, pkg, layout_part))
    placeholders = slide_placeholders(root)
    title_text = (slide.get("title") or {}).get("text")
    if title_text:
        title_sig = next((s for s in placeholders if s.split(":")[0] in ("title", "ctrTitle")), None)
        if title_sig is None:
            layout_shapes = shape_signature_map(pkg, layout_part)
            target_sig = next((s for s, item in layout_shapes.items() if item["ph"]["type"] in ("title", "ctrTitle")), None)
            if target_sig is None:
                raise SkillError("E_TARGET_NO_TITLE", f"Target layout {layout_part} has no title placeholder for {slide['slide_id']}", "layout_issue")
            element = clone_placeholder(pkg, layout_part, target_sig, next_shape_id(root))
            sp_tree(root).append(element)
        else:
            element = placeholders[title_sig]
        set_existing_shape_text(element, [{"text": title_text, "runs": [{"text": title_text, "size_pt": sizes.get("title"), "latin": fonts.get("title"), "ea": fonts.get("title_ea"), "color": colors.get("title")}]}])
        changes.append({"operation": "title_text_replaced", "shape_id": int(element.find(".//" + qn("p:cNvPr")).get("id", "0"))})
    bullets = slide.get("bullets", []) or []
    if bullets:
        body_sig = next((s for s in placeholders if s.split(":")[0] not in ("title", "ctrTitle", "subTitle", "dt", "ftr", "sldNum", "pic") and int(s.split(":")[1]) == slide.get("body_placeholder_idx")), None) if slide.get("body_placeholder_idx") is not None else None
        if body_sig is None:
            body_sig = next((s for s in placeholders if s.split(":")[0] in ("body", "obj", "body-default")), None)
        if body_sig is None:
            layout_shapes = shape_signature_map(pkg, layout_part)
            target_sig = choose_body_signature(layout_shapes, slide.get("body_placeholder_idx"))
            if target_sig is None:
                raise SkillError("E_BODY_PLACEHOLDER", f"No body placeholder for bullets on {slide['slide_id']}", "layout_issue")
            element = clone_placeholder(pkg, layout_part, target_sig, next_shape_id(root))
            sp_tree(root).append(element)
        else:
            element = placeholders[body_sig]
        paragraphs = paragraphs_from_bullets(bullets, sizes.get("body"), {"latin": fonts.get("body"), "ea": fonts.get("body_ea"), "color": colors.get("body")}, spacing.get("body"))
        set_existing_shape_text(element, paragraphs)
        changes.append({"operation": "body_bullets_replaced", "shape_id": int(element.find(".//" + qn("p:cNvPr")).get("id", "0")), "count": len(bullets)})
    for role in ("title", "body", "caption", "footer", "all"):
        role_fmt = {}
        if sizes.get(role):
            role_fmt["size_pt"] = sizes[role]
        if fonts.get(role):
            role_fmt["latin"] = fonts[role]
        if fonts.get(role + "_ea"):
            role_fmt["ea"] = fonts[role + "_ea"]
        if colors.get(role):
            role_fmt["color"] = colors[role]
        if not role_fmt and role not in spacing:
            continue
        for element in sp_tree(root):
            ph = ph_of(element) or {}
            kind = ph.get("type")
            match = role == "all" or (role == "title" and kind in ("title", "ctrTitle")) or (role == "body" and kind not in ("title", "ctrTitle", "subTitle", "dt", "ftr", "sldNum", "pic")) or (role == "footer" and kind in ("dt", "ftr", "sldNum")) or (role == "caption" and "caption" in (element.find(".//" + qn("p:cNvPr")).get("name", "").lower() if element.find(".//" + qn("p:cNvPr")) is not None else ""))
            if match:
                count = apply_format_to_shape(element, role_fmt, theme, spacing.get(role))
                if count:
                    changes.append({"operation": "format_normalized", "role": role, "shape_id": int(element.find(".//" + qn("p:cNvPr")).get("id", "0")), "runs": count})
    if fmt.get("strip_theme_overrides"):
        count = 0
        for element in sp_tree(root):
            count += strip_theme_overrides(element)
        changes.append({"operation": "explicit_old_theme_font_and_color_overrides_removed", "count": count})
    if (context["plan"].get("constraints", {}) or {}).get("forbid_autofit_shrink", True):
        for element in sp_tree(root):
            removed = strip_autofit(element)
            if removed:
                changes.append({"operation": "autofit_shrink_disabled_for_readable_reflow", "shape_id": int(element.find(".//" + qn("p:cNvPr")).get("id", "0")), "detail": removed})
    for item in slide.get("image_fit", []) or []:
        element = find_shape_by_id(root, int(item["shape_id"]))
        if element is None or element.tag != qn("p:pic"):
            raise SkillError("E_IMAGE_SHAPE", f"image_fit shape_id {item.get('shape_id')} is not an existing picture on {slide_part}", "layout_issue")
        changes.append({"operation": "image_fit", **normalize_picture(root, pkg, slide_part, element, item.get("fit", "contain"), item.get("bounds_inches"), item.get("crop_reason"))})
    figure_records = []
    for figure in slide.get("figures", []) or []:
        if figure.get("replace_shape_id"):
            element = find_shape_by_id(root, int(figure["replace_shape_id"]))
            if element is None or element.tag != qn("p:pic"):
                raise SkillError("E_IMAGE_SHAPE", f"replace_shape_id {figure['replace_shape_id']} is not an existing picture", "layout_issue")
            cnvpr = element.find(".//" + qn("p:cNvPr"))
            if cnvpr is not None and (figure.get("alt_text") or figure.get("caption")):
                cnvpr.set("descr", figure.get("alt_text") or figure.get("caption"))
            changes.append({"operation": "existing_picture_normalized", **normalize_picture(root, pkg, slide_part, element, figure.get("fit", "contain"), figure.get("bounds_inches"), figure.get("crop_reason"))})
        else:
            figure_records.append(add_figure_to_slide(pkg, context, root, slide_part, layout_part, figure, context["base"], bullets_present=bool(bullets)))
    if slide.get("table"):
        changes.append({"operation": "table_preserved_as_source_graphicFrame", "note": "No table reconstruction is performed; source table XML remains editable and is audited for bounds/text"})
    layout_rels = pkg.rels(slide_part)
    existing_layout = next((r for r in layout_rels if r.get("type") == fx.REL_SLIDE_LAYOUT), None)
    if existing_layout is None:
        layout_rels.append({"id": next_rid(layout_rels), "type": fx.REL_SLIDE_LAYOUT, "target": fx.relative_target(slide_part, layout_part), "external": False, "resolved_part": layout_part})
    else:
        existing_layout["target"] = fx.relative_target(slide_part, layout_part)
        existing_layout["resolved_part"] = layout_part
    set_package_rels(pkg, slide_part, layout_rels)
    pkg.write_part(slide_part, roundtrip_part(original, root))
    notes_part, notes_lines = add_notes_slide(pkg, slide_part, slide.get("notes"), existing_part=(pkg.rel_for(slide_part, fx.REL_NOTES_SLIDE) or {}).get("resolved_part"), notes_master=context.get("notes_master"), fallback_pkg=context.get("source_pkg"))
    if notes_part:
        rels = pkg.rels(slide_part)
        if not any(r["type"] == fx.REL_NOTES_SLIDE for r in rels):
            rels.append({"id": next_rid(rels), "type": fx.REL_NOTES_SLIDE, "target": fx.relative_target(slide_part, notes_part), "external": False, "resolved_part": notes_part})
            set_package_rels(pkg, slide_part, rels)
    return {"changes": changes, "figures": figure_records, "notes_part": notes_part, "notes_lines": notes_lines, "layout_part": layout_part}



# --------------------------------------------------------------------------- #
# build: template-based creation and real whole-deck adaptation
# --------------------------------------------------------------------------- #
def import_media_unique(src: Package, dst: Package, source_part: str, cache: dict[str, str]) -> str:
    if source_part in cache:
        return cache[source_part]
    blob = src.parts[source_part]
    if source_part.startswith("ppt/media/"):
        digest = fx.sha256_bytes(blob)
        for name, existing in dst.parts.items():
            if name.startswith("ppt/media/") and fx.sha256_bytes(existing) == digest:
                cache[source_part] = name
                return name
    return import_part(src, dst, source_part, cache=cache)


def import_source_slide(pkg: Package, src: Package, slide_part: str, target_layout: str, notes_master: str | None) -> tuple[str, str | None, list[str]]:
    """Copy a real slide (and its media/objects) into the template package."""
    cache: dict[str, str] = {}
    new_part = pkg.next_partname("ppt/slides/slide", ".xml")
    pkg.write_part(new_part, src.parts[slide_part])
    pkg.ensure_override(new_part, CT_SLIDE)
    rels: list[dict[str, Any]] = []
    for rel in src.rels(slide_part):
        if rel["type"] in (fx.REL_SLIDE_LAYOUT, fx.REL_NOTES_SLIDE):
            continue
        item = dict(rel)
        # Keep every original rId: a:blip, chart, hyperlink and OLE references
        # in the copied slide XML still use those IDs.  Renumbering only .rels
        # silently points pictures at layouts or other unrelated parts.
        if not rel.get("external"):
            child = import_media_unique(src, pkg, rel["resolved_part"], cache)
            item["resolved_part"] = child
            item["target"] = fx.relative_target(new_part, child)
        rels.append(item)
    layout_rid = next_rid(rels)
    rels.append({"id": layout_rid, "type": fx.REL_SLIDE_LAYOUT, "target": fx.relative_target(new_part, target_layout), "external": False, "resolved_part": target_layout})
    notes_rel = fx.relationship(src.rels(slide_part), fx.REL_NOTES_SLIDE)
    notes_part = None
    notes_source = (notes_rel or {}).get("resolved_part")
    if notes_source and notes_source in src.parts:
        notes_part = pkg.next_partname("ppt/notesSlides/notesSlide", ".xml")
        import_part(
            src, pkg, notes_source, target_part=notes_part, cache=cache,
            rel_overrides={
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster": notes_master,
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide": new_part,
            },
        )
        rels.append({"id": next_rid(rels), "type": fx.REL_NOTES_SLIDE, "target": fx.relative_target(new_part, notes_part), "external": False, "resolved_part": notes_part})
    set_package_rels(pkg, new_part, rels)
    return new_part, notes_part, sorted(cache)


def scale_part(blob: bytes, sx: float, sy: float, partname: str) -> bytes:
    if abs(sx - 1.0) < 1e-9 and abs(sy - 1.0) < 1e-9:
        return blob
    root = fx.parse_xml(blob, partname)
    for node in root.iter():
        if node.tag == qn("a:off"):
            node.set("x", str(int(round(int(node.get("x", "0")) * sx))))
            node.set("y", str(int(round(int(node.get("y", "0")) * sy))))
        elif node.tag == qn("a:ext"):
            node.set("cx", str(int(round(int(node.get("cx", "0")) * sx))))
            node.set("cy", str(int(round(int(node.get("cy", "0")) * sy))))
        elif node.tag == qn("a:chOff"):
            node.set("x", str(int(round(int(node.get("x", "0")) * sx))))
            node.set("y", str(int(round(int(node.get("y", "0")) * sy))))
        elif node.tag == qn("a:chExt"):
            node.set("cx", str(int(round(int(node.get("cx", "0")) * sx))))
            node.set("cy", str(int(round(int(node.get("cy", "0")) * sy))))
        elif node.tag == qn("a:pPr"):
            for key, factor in (("marL", sx), ("indent", sx)):
                if node.get(key):
                    node.set(key, str(int(round(int(node.get(key)) * factor))))
        elif node.tag == qn("a:bodyPr"):
            for key in ("lIns", "rIns"):
                if node.get(key):
                    node.set(key, str(int(round(int(node.get(key)) * sx))))
            for key in ("tIns", "bIns"):
                if node.get(key):
                    node.set(key, str(int(round(int(node.get(key)) * sy))))
    return roundtrip_part(blob, root)


def rewrite_sequence(pkg: Package, sequence: list[str], *, presentation_ids: dict[str, int] | None = None) -> None:
    pres_original = pkg.parts["ppt/presentation.xml"]
    pres = pkg.root("ppt/presentation.xml")
    container = pres.find(qn("p:sldIdLst"))
    if container is None:
        container = ET.Element(qn("p:sldIdLst"))
        sldmaster = pres.find(qn("p:sldMasterIdLst"))
        pres.insert(list(pres).index(sldmaster) + 1 if sldmaster is not None else 0, container)
    for node in list(container):
        container.remove(node)
    pres_rels = [r for r in pkg.rels("ppt/presentation.xml") if r["type"] != "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"]
    used = {r["id"] for r in pres_rels}
    presentation_ids = presentation_ids or {}
    reserved = [presentation_ids[p] for p in sequence if p in presentation_ids]
    if len(reserved) != len(set(reserved)) or any(value < 256 for value in reserved):
        raise SkillError("E_SLIDE_ID", f"Starting deck has duplicate/invalid presentation slide IDs: {reserved}", "missing_template")
    assigned = set(reserved)
    next_id = 256
    for index, partname in enumerate(sequence, 1):
        rid = f"rIdSlide{index}"
        while rid in used:
            rid = f"rIdSlide{index}_{len(sequence)}"
        used.add(rid)
        pres_rels.append({"id": rid, "type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide", "target": fx.relative_target("ppt/presentation.xml", partname), "external": False, "resolved_part": partname})
        if partname in presentation_ids:
            slide_id = presentation_ids[partname]
        else:
            while next_id in assigned:
                next_id += 1
            slide_id = next_id
            assigned.add(slide_id)
        ET.SubElement(container, qn("p:sldId"), {"id": str(slide_id), qn("r:id"): rid})
    set_package_rels(pkg, "ppt/presentation.xml", pres_rels)
    pkg.write_part("ppt/presentation.xml", roundtrip_part(pres_original, pres))
    for partname in sequence:
        for rel in pkg.rels(partname):
            if rel.get("external"):
                continue
            target = rel.get("resolved_part")
            if target and target not in pkg.parts:
                raise SkillError("E_REL_TARGET", f"{partname}: relationship {rel['id']} ({rel['type']}) points at missing part {target}", "tool_failure", 3)


def next_rid(rels: list[dict[str, Any]]) -> str:
    used = {r["id"] for r in rels}
    index = 1
    while f"rId{index}" in used:
        index += 1
    return f"rId{index}"


def build_deck(context: dict[str, Any], output: Path, *, evidence_map: Path | None, audit_path: Path | None, run_record: Path | None, copy_original: Path | None, verified_by: str = "plan-validation+build", reviewed: bool = False) -> dict[str, Any]:
    plan = context["plan"]
    mode = plan["mode"]
    if mode == "adapt" and copy_original is None:
        raise SkillError("E_ORIGINAL_COPY", "Adapt mode requires --original-copy to preserve the exact accepted starting deck before any edit", "contract_issue")
    catalog = context["catalog"]
    if not catalog:
        raise SkillError("E_LAYOUT", "The actual target template exposes no slide layouts; nothing can be inherited", "missing_template")
    baseline_path = Path(context["baseline_path"])
    template_path = Path(context["template_path"])
    cross_template = mode == "adapt" and template_path != baseline_path
    pkg = Package(template_path if mode == "create" or cross_template else baseline_path)
    inspection = context["inspection"]
    baseline = context["source_inspection"] or inspection
    operations: list[dict[str, Any]] = []
    layout_map = {e.get("slide_id"): e for e in plan.get("layout_map", []) or [] if e.get("slide_id")}
    slides = plan.get("slides", []) or []
    sequence: list[str] = []
    presentation_ids: dict[str, int] = {}

    if mode == "create":
        removed = remove_all_slides(pkg)
        structure = pkg.structure_report()
        operations.append({"operation": "remove_template_sample_slides", "parts": removed, "masters_kept": structure["masters_untouched"], "layouts_kept": structure["layouts_untouched"], "themes_kept": structure["themes_untouched"]})
        if any(s.get("notes") for s in slides):
            _, note_action = ensure_notes_master(pkg)
            operations.append({"operation": "notes_master", **note_action})
        for slide in slides:
            layout_part = layout_part_for(context, slide["layout"])
            entry = layout_map.get(slide["slide_id"], {})
            partname, record = create_slide_from_plan(pkg, context, slide, layout_part)
            operations.append({"operation": "create", "slide_id": slide["slide_id"], "role": slide.get("role"), "layout": layout_part, "layout_name": next(c["name"] for c in catalog if c["part"] == layout_part), "reason": entry.get("reason", "explicit plan mapping"), "candidate_rank": entry.get("candidate_rank", 1), "alternatives": entry.get("alternatives", []), "part": partname, **record})
            sequence.append(partname)
    else:
        src = pkg if not cross_template else Package(baseline_path)
        source_slides = {s["position"]: s for s in baseline.get("slides", [])}
        if not source_slides:
            raise SkillError("E_STARTING_DECK_EMPTY", f"Starting deck has no slides: {baseline_path}", "missing_template")
        if cross_template:
            removed_samples = remove_all_slides(pkg)
            operations.append({"operation": "remove_template_sample_slides", "parts": removed_samples, "reason": "the actual template package supplies masters/layouts/themes; its sample slides are not source content"})
        addressed = {s.get("target_slide"): s for s in slides if isinstance(s.get("target_slide"), int)}
        sx = sy = 1.0
        if cross_template and baseline.get("slide_size_emu") and inspection.get("slide_size_emu"):
            sx = inspection["slide_size_emu"][0] / baseline["slide_size_emu"][0]
            sy = inspection["slide_size_emu"][1] / baseline["slide_size_emu"][1]
        notes_master = find_notes_master(pkg)
        needs_notes = any(s.get("notes_text") for s in source_slides.values()) or any(s.get("notes") for s in slides)
        if notes_master is None and needs_notes:
            notes_master, note_action = ensure_notes_master(pkg)
            operations.append({"operation": "notes_master", **note_action})
        for position in sorted(source_slides):
            info = source_slides[position]
            slide_part = info["partname"]
            entry = addressed.get(position)
            # An unlisted slide is content-retained, not adapted with a null
            # plan.  Cross-template import still remaps its inheritance and
            # records an automatic layout rationale for every source slide.
            action = (entry or {}).get("action", "retain") if entry else "retain"
            if action == "delete":
                if not cross_template:
                    drop_slide(pkg, slide_part)
                operations.append({"operation": "delete", "target_slide": position, "source_part": slide_part, "reason": (entry or {}).get("reason", "explicit plan deletion"), "content_lost": {"title": (info.get("shapes") or [{}])[0].get("text") if info.get("shapes") else None, "notes_chars": len(info.get("notes_text") or "")}})
                continue
            if entry and entry.get("layout"):
                target_layout = layout_part_for(context, entry["layout"])
                reason = layout_map.get(entry["slide_id"], {}).get("reason", "explicit plan mapping")
                declared_action = action
            elif cross_template:
                exact = [c for c in catalog if c["name"] == info.get("layout_name")]
                if exact:
                    target_layout = exact[0]["part"]
                    reason = f"source layout name {info.get('layout_name')!r} exists in the template, so inheritance is preserved"
                else:
                    target_layout, reason = auto_layout_for_source(context, info, baseline)
                    reason = f"auto whole-deck mapping for unaddressed slide {position}: {reason}"
                declared_action = "retain" if action == "retain" else "import"
            else:
                target_layout = info.get("layout_part")
                reason = "in-place edit keeps the slide's existing layout inside the same package"
                declared_action = action
            if cross_template:
                new_part, notes_part, imported = import_source_slide(pkg, src, slide_part, target_layout, notes_master)
                imported_original = pkg.parts[new_part]
                imported_root = fx.parse_xml(imported_original, new_part)
                placeholder_remap = remap_slide_placeholders(imported_root, pkg, target_layout)
                latent_added = ensure_layout_latent_placeholders(imported_root, pkg, target_layout)
                if placeholder_remap or latent_added:
                    pkg.write_part(new_part, roundtrip_part(imported_original, imported_root))
                if abs(sx - 1.0) > 1e-9 or abs(sy - 1.0) > 1e-9:
                    pkg.write_part(new_part, scale_part(pkg.parts[new_part], sx, sy, new_part))
                record = {"operation": declared_action, "target_slide": position, "slide_id": (entry or {}).get("slide_id"), "source_part": slide_part, "new_part": new_part, "source_layout": info.get("layout_part"), "source_layout_name": info.get("layout_name"), "layout": target_layout, "layout_name": next(c["name"] for c in catalog if c["part"] == target_layout), "reason": reason, "scale_emu": [round(sx, 6), round(sy, 6)], "imported_parts": imported, "placeholder_remap": placeholder_remap, "template_latent_added": latent_added, "notes_preserved": bool(notes_part)}
                working_part, working_pkg = new_part, pkg
            else:
                working_part, working_pkg = slide_part, pkg
                record = {"operation": declared_action, "target_slide": position, "slide_id": (entry or {}).get("slide_id"), "source_part": slide_part, "layout": target_layout, "layout_name": next((c["name"] for c in catalog if c["part"] == target_layout), None), "reason": reason, "notes_preserved": bool(info.get("notes_part"))}
            if action == "adapt":
                detail = adapt_existing_slide(working_pkg, context, entry, working_part, target_layout)
                record["adapt"] = detail
            elif action == "retain":
                record["source_content_preserved"] = True
                record["template_chrome_added"] = record.get("template_latent_added", [])
            if str(info.get("presentation_id", "")).isdigit():
                presentation_ids[working_part] = int(info["presentation_id"])
            sequence.append(working_part)
            record["final_index"] = len(sequence)
            operations.append(record)
        for slide in [s for s in slides if s.get("action") == "append"]:
            layout_part = layout_part_for(context, slide["layout"])
            partname, record = create_slide_from_plan(pkg, context, slide, layout_part)
            operations.append({"operation": "append", "slide_id": slide["slide_id"], "role": slide.get("role"), "layout": layout_part, "layout_name": next(c["name"] for c in catalog if c["part"] == layout_part), "reason": layout_map.get(slide["slide_id"], {}).get("reason", "appended at end using an existing template layout"), **record})
            sequence.append(partname)
    rewrite_sequence(pkg, sequence, presentation_ids=presentation_ids)
    output = Path(output).resolve()
    if output == baseline_path or output == template_path:
        raise SkillError("E_OUTPUT_EXISTS", "Refusing to overwrite the supplied template or starting deck")
    structure = pkg.structure_report()
    pkg.save(output)
    final = fx.inspect_deck(output, pixels=True)
    context["build_operations"] = operations
    audit = audit_deck(output, context, final, structure=structure)
    mapping = evidence_map_document(context, final, operations, audit, verified_by=verified_by, reviewed=reviewed)
    record = {
        "run_schema": RUN_SCHEMA,
        "kind": "build",
        "tool_version": TOOL_VERSION,
        "case_id": plan.get("case_id"),
        "mode": mode,
        "status": "complete" if audit["status"] == "pass" else "partial",
        "software": tool_versions(),
        "template": {"path": str(template_path), "sha256": fx.sha256_file(template_path), "template_fingerprint": inspection.get("template_fingerprint"), "master_parts": inspection.get("used_master_parts"), "theme_parts": inspection.get("used_theme_parts")},
        "baseline": {"kind": context["baseline_kind"], "path": str(baseline_path), "sha256": baseline.get("sha256"), "slide_count": baseline.get("slide_count"), "cross_template_import": cross_template},
        "pptx": {"path": str(output), "sha256": final["sha256"], "bytes": final["bytes"], "slide_count": final["slide_count"], "slide_size_emu": final["slide_size_emu"]},
        "final_template_fingerprint": final["template_fingerprint"],
        "template_fingerprint_preserved": final["template_fingerprint"] == inspection.get("template_fingerprint"),
        "package_structure": structure,
        "inheritance": audit["inheritance"],
        "audit_summary": {"status": audit["status"], "error_count": audit["error_count"], "warning_count": audit["warning_count"], "report": str(audit_path) if audit_path else None},
        "artifacts": [artifact(output, "editable_pptx", slides=final["slide_count"])],
        "sources": mapping["sources"],
        "uncertainties": mapping["uncertainties"],
        "changes": operations,
        "checks": mapping["checks"],
        "scope": "Actual OOXML construction; structural audit only. Scientific and aesthetic quality are not certified.",
    }
    if evidence_map:
        write_json(Path(evidence_map), mapping)
        record["artifacts"].append(artifact(Path(evidence_map), "evidence_map", pages=mapping["page_count"]))
    if audit_path:
        write_json(Path(audit_path), audit)
        record["artifacts"].append(artifact(Path(audit_path), "structural_audit"))
    if copy_original:
        if mode != "adapt":
            raise SkillError("E_ORIGINAL_COPY", "--original-copy only applies to adapt mode")
        copy_original = Path(copy_original).resolve()
        if copy_original.exists():
            raise SkillError("E_OUTPUT_EXISTS", f"Refusing to overwrite {copy_original}")
        copy_original.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(baseline_path, copy_original)
        if fx.sha256_file(copy_original) != fx.sha256_file(baseline_path):
            raise SkillError("E_ORIGINAL_COPY", "Original copy hash differs from the actual starting deck")
        record["artifacts"].append(artifact(copy_original, "original_pptx", note="byte-identical copy of the actual starting deck"))
        record["changes"].append({"operation": "preserve_original_version", "path": str(copy_original), "sha256": fx.sha256_file(copy_original)})
    if run_record:
        write_json(Path(run_record), record)
    return record


# --------------------------------------------------------------------------- #
# whole-deck audit
# --------------------------------------------------------------------------- #
def theme_palette(inspection: dict[str, Any]) -> dict[str, Any]:
    fonts: set[str] = set()
    colors: set[str] = set()
    for theme in inspection.get("themes", {}).values():
        for role in ("majorFont", "minorFont"):
            for kind in ("latin", "ea", "cs"):
                value = (theme.get("fonts", {}).get(role) or {}).get(kind)
                if value:
                    fonts.add(value)
            for value in (theme.get("fonts", {}).get(role) or {}).get("supplemental", {}).values():
                if value:
                    fonts.add(value)
        for value in theme.get("colors", {}).values():
            if value:
                colors.add(str(value).upper())
    return {"fonts": fonts, "colors": colors}


def slide_layout_ok(final: dict[str, Any], shape: dict[str, Any], catalog_by_part: dict[str, dict[str, Any]]) -> dict[str, Any]:
    layout = catalog_by_part.get(shape_layout_of(final, shape), {})
    sigs = {p["signature"] for p in layout.get("placeholders", [])}
    missing = []
    for element in shape.get("shapes", []):
        ph = element.get("placeholder")
        if ph and f"{ph['type']}:{ph['idx']}" not in sigs:
            missing.append(f"{ph['type']}:{ph['idx']}")
    return {"placeholders_without_layout_match": sorted(set(missing))}


def shape_layout_of(final: dict[str, Any], slide: dict[str, Any]) -> str | None:
    return slide.get("layout_part")


def layout_is_vertical(deck: dict[str, Any], layout_part: str | None) -> bool:
    layout = deck.get("layouts", {}).get(layout_part, {})
    if "vertical" in (layout.get("name") or "").lower():
        return True
    return any((s.get("placeholder") or {}).get("orient") == "vert" or (s.get("body") or {}).get("vert") in ("vert", "vert270", "eaVert") for s in layout.get("placeholders", []))


def effective_shape_bounds(deck: dict[str, Any], slide: dict[str, Any], shape: dict[str, Any]) -> dict[str, Any] | None:
    """Resolve slide-local, layout, then master geometry without inventing a box."""
    bounds = (shape.get("bounds_emu") or {}).get("inches")
    if bounds:
        return bounds
    ph = shape.get("placeholder")
    if not ph:
        return None
    signature = f"{ph.get('type')}:{ph.get('idx')}"
    layout = deck.get("layouts", {}).get(slide.get("layout_part"), {})
    for candidate in layout.get("placeholders", []):
        if placeholder_signature_compatible(placeholder_signature(candidate), signature) and (candidate.get("bounds_emu") or {}).get("inches"):
            return candidate["bounds_emu"]["inches"]
    master = deck.get("masters", {}).get(layout.get("master_part"), {})
    for candidate in master.get("shapes", []):
        if candidate.get("placeholder") and placeholder_signature_compatible(placeholder_signature(candidate), signature) and (candidate.get("bounds_emu") or {}).get("inches"):
            return candidate["bounds_emu"]["inches"]
    return None


def effective_text_size(deck: dict[str, Any], slide: dict[str, Any], shape: dict[str, Any], fallback: float) -> float:
    explicit = [float(r["size_pt"]) for r in shape.get("runs", []) if r.get("size_pt")]
    if explicit:
        return max(explicit)
    ph = shape.get("placeholder") or {}
    signature = f"{ph.get('type')}:{ph.get('idx')}"
    layout = deck.get("layouts", {}).get(slide.get("layout_part"), {})
    for candidate in layout.get("placeholders", []):
        if placeholder_signature_compatible(placeholder_signature(candidate), signature):
            levels = candidate.get("list_style_levels", {}) or {}
            value = (levels.get("1") or {}).get("size_pt")
            if value:
                return float(value)
    master = deck.get("masters", {}).get(layout.get("master_part"), {})
    bucket = "titleStyle" if ph.get("type") in ("title", "ctrTitle") else "bodyStyle" if ph.get("type") in ("body", "obj", "body-default", "txBody") else "otherStyle"
    value = ((master.get("text_styles", {}).get(bucket, {}) or {}).get("1") or {}).get("size_pt")
    return float(value or fallback)


def audit_deck(output: Path, context: dict[str, Any], final: dict[str, Any], *, structure: dict[str, Any] | None = None) -> dict[str, Any]:
    plan = context["plan"]
    inspection = context["inspection"]
    baseline = context["source_inspection"] or inspection
    catalog_by_part = {c["part"]: c for c in context["catalog"]}
    palette = theme_palette(inspection)
    typography = plan.get("typography", {}) or {}
    constraints = plan.get("constraints", {}) or {}
    min_title = float(constraints.get("min_title_pt", 18))
    min_body = float(constraints.get("min_body_pt", 12))
    issues: list[dict[str, Any]] = []
    pages: list[dict[str, Any]] = []
    slide_width, slide_height = (final.get("slide_size_emu") or [0, 0])
    inherited_themes = {name: info for name, info in inspection.get("themes", {}).items()}

    def issue(severity: str, code: str, message: str, category: str, slide_no: int | None = None) -> None:
        issues.append({"severity": severity, "code": code, "message": message, "category": category, "slide": slide_no})

    if final.get("slide_size_emu") != [inspection.get("slide_width_emu"), inspection.get("slide_height_emu")]:
        issue("error", "E_SLIDE_SIZE", f"final slide size {final.get('slide_size_emu')} differs from template size {[inspection.get('slide_width_emu'), inspection.get('slide_height_emu')]}", "master_loss")
    for part in final.get("used_master_parts", []):
        if part not in inspection.get("masters", {}):
            issue("error", "E_MASTER_LOSS", f"final deck uses a master {part} that is not the template's master", "master_loss")
        elif final.get("masters", {}).get(part, {}).get("sha256") != inspection["masters"][part]["sha256"]:
            issue("error", "E_MASTER_MODIFIED", f"template master {part} was modified", "master_loss")
    for part in final.get("used_layout_parts", []):
        if part not in catalog_by_part:
            issue("error", "E_LAYOUT_LOSS", f"final deck uses layout {part} which does not exist in the template", "master_loss")
        elif final["layouts"][part]["sha256"] != catalog_by_part[part]["sha256"]:
            issue("error", "E_LAYOUT_MODIFIED", f"template layout {part} was modified", "master_loss")
    for part in final.get("used_theme_parts", []):
        if part not in inherited_themes:
            issue("error", "E_THEME_LOSS", f"final deck uses theme {part} not present in the template", "master_loss")
        elif final["themes"][part]["sha256"] != inherited_themes[part]["sha256"]:
            issue("error", "E_THEME_MODIFIED", f"template theme {part} was modified", "master_loss")
    if structure and not structure.get("masters_untouched"):
        issue("error", "E_MASTER_TOUCHED", f"slide master parts changed: {structure.get('changed_parts')}", "master_loss")
    if final.get("template_fingerprint") != inspection.get("template_fingerprint"):
        issue("error", "E_TEMPLATE_FINGERPRINT", "template fingerprint (masters+layouts+themes+slide size) is not identical between template and final deck", "master_loss")
    retained_positions = {op.get("final_index") for op in context.get("build_operations", []) if op.get("operation") == "retain"}
    residual = []
    plan_slides = {s.get("slide_id"): s for s in plan.get("slides", []) or []}
    for slide in final.get("slides", []):
        number = slide["position"]
        layout = catalog_by_part.get(slide.get("layout_part"), {})
        vertical_layout = layout_is_vertical(final, slide.get("layout_part"))
        page_op = next((op for op in context.get("build_operations", []) if op.get("final_index") == number), {})
        page_plan = plan_slides.get(page_op.get("slide_id"), {})
        original_position = page_op.get("target_slide", number)
        original_slide = next((s for s in baseline.get("slides", []) if s.get("position") == original_position), {})
        source_vertical = layout_is_vertical(baseline, original_slide.get("layout_part"))
        explicit_vertical = page_plan.get("text_direction") == "vertical" or any(s.get("text_direction") == "vertical" and (s.get("layout") or {}).get("part") == slide.get("layout_part") or s.get("text_direction") == "vertical" and (s.get("layout") or {}).get("name") == slide.get("layout_name") for s in plan.get("slides", []) or [])
        if vertical_layout and not (source_vertical or explicit_vertical):
            issue("error", "E_TEXT_DIRECTION_MISMATCH", f"slide {number}: non-vertical source was mapped to vertical-text layout {slide.get('layout_name')!r}; choose a horizontal actual layout or document an intentional vertical alternative", "layout_issue", number)
        placeholders = {f"{(s.get('placeholder') or {}).get('type')}:{(s.get('placeholder') or {}).get('idx')}": s for s in slide.get("shapes", []) if s.get("placeholder")}
        orphan = [sig for sig in placeholders if sig not in {p["signature"] for p in layout.get("placeholders", [])}]
        texts = [s.get("text", "") for s in slide.get("shapes", [])]
        visible = "\n".join(texts)
        title_shape = next((placeholders[s] for s in placeholders if s.split(":")[0] in ("title", "ctrTitle")), None)
        sizes = {"title": None, "body": [], "caption": [], "footer": []}
        autofit = []
        explicit_fonts: dict[str, list[str]] = {}
        explicit_colors: dict[str, list[int]] = {}
        out_of_bounds = []
        overlaps = []
        images = []
        for shape in slide.get("shapes", []):
            ph = shape.get("placeholder") or {}
            body = shape.get("body", {})
            if body.get("autofit") == "shrink_text":
                autofit.append({"shape_id": shape.get("shape_id"), "font_scale": body.get("font_scale")})
            bounds = effective_shape_bounds(final, slide, shape)
            if bounds:
                right = bounds["x"] + bounds["cx"]
                bottom = bounds["y"] + bounds["cy"]
                if bounds["x"] < -0.01 or bounds["y"] < -0.01 or right > (slide_width or 0) / fx.EMUS_PER_INCH + 0.01 or bottom > (slide_height or 0) / fx.EMUS_PER_INCH + 0.01:
                    detail = {"shape_id": shape.get("shape_id"), "name": shape.get("name"), "bounds": bounds, "slide_inches": [round((slide_width or 0) / fx.EMUS_PER_INCH, 3), round((slide_height or 0) / fx.EMUS_PER_INCH, 3)]}
                    out_of_bounds.append(detail)
                    severity = "warning" if number in retained_positions or not shape.get("text", "").strip() else "error"
                    issue(severity, "E_OUT_OF_BOUNDS" if severity == "error" else "W_OUT_OF_BOUNDS", f"slide {number}: shape {shape.get('shape_id')} extends beyond the slide and may be clipped: {detail}", "layout_issue", number)
            for run in shape.get("runs", []):
                size = run.get("size_pt")
                if size:
                    if ph.get("type") in ("title", "ctrTitle"):
                        sizes["title"] = size
                    elif ph.get("type") in ("dt", "ftr", "sldNum"):
                        sizes["footer"].append(size)
                    elif "caption" in (shape.get("name") or "").lower():
                        sizes["caption"].append(size)
                    else:
                        sizes["body"].append(size)
                for key in ("latin", "ea"):
                    if run.get(key):
                        explicit_fonts.setdefault(run[key], []).append(f"{shape.get('shape_id')}:{key}")
                color = run.get("color")
                if isinstance(color, dict) and color.get("kind") == "srgb" and color.get("value"):
                    explicit_colors.setdefault(str(color["value"]).upper(), []).append(shape.get("shape_id"))
            if shape.get("element") == "pic":
                info = shape.get("image", {}) or {}
                native = info.get("width_px") and info.get("height_px")
                placed = bounds or {}
                item = {"shape_id": shape.get("shape_id"), "image_part": info.get("partname"), "native_pixels": [info.get("width_px"), info.get("height_px")], "native_aspect": round(info["width_px"] / info["height_px"], 4) if native else None, "placed_aspect": round(placed.get("cx", 0) / placed.get("cy", 1), 4) if placed else None, "crop_fraction": info.get("crop_fraction")}
                if item["native_aspect"] and item["placed_aspect"]:
                    if abs(item["native_aspect"] - item["placed_aspect"]) / item["native_aspect"] > 0.02:
                        if not any(item["crop_fraction"].values()):
                            issue("error", "E_IMAGE_STRETCH", f"slide {number} picture {shape.get('shape_id')} aspect {item['placed_aspect']} != native {item['native_aspect']} and is not cropped: distorted figure", "layout_issue", number)
                        else:
                            residual.append({"slide": number, "kind": "intentional_crop", "shape_id": shape.get("shape_id"), "crop_fraction": item["crop_fraction"]})
                    elif any(item["crop_fraction"].values()):
                        residual.append({"slide": number, "kind": "unrequested_crop", "shape_id": shape.get("shape_id"), "crop_fraction": item["crop_fraction"]})
                else:
                    issue("warning", "W_IMAGE_METRICS", f"slide {number}: picture {shape.get('shape_id')} has no decodable pixel size; aspect cannot be verified mechanically", "layout_issue", number)
                images.append(item)
        picture_shapes = [s for s in slide.get("shapes", []) if s.get("element") == "pic"]
        text_shapes = [s for s in slide.get("shapes", []) if s.get("element") == "sp" and s.get("text", "").strip()]
        for pic in picture_shapes:
            pb = effective_shape_bounds(final, slide, pic)
            if not pb:
                continue
            for txt in text_shapes:
                tb = effective_shape_bounds(final, slide, txt)
                if not tb:
                    continue
                overlap_w = min(pb["x"] + pb["cx"], tb["x"] + tb["cx"]) - max(pb["x"], tb["x"])
                overlap_h = min(pb["y"] + pb["cy"], tb["y"] + tb["cy"]) - max(pb["y"], tb["y"])
                if overlap_w > 0.08 and overlap_h > 0.08:
                    overlaps.append({"picture": pic.get("shape_id"), "text": txt.get("shape_id"), "overlap_inches": [round(overlap_w, 3), round(overlap_h, 3)]})
        allowed_fonts = set(palette["fonts"]) | {str(v) for v in constraints.get("allowed_fonts", []) or []}
        off_theme_fonts = {token: where for token, where in explicit_fonts.items() if token not in allowed_fonts}
        font_risk = {token: where for token, where in off_theme_fonts.items() if not _font_installed(token)}
        color_risk = {value: ids for value, ids in explicit_colors.items() if value not in palette["colors"]}
        for token, where in off_theme_fonts.items():
            issue("warning", "W_OFF_THEME_FONT", f"slide {number}: explicit font {token!r} at {where} is outside the inherited theme/allowed font set; possible old-theme residual", "old_theme_residual", number)
            residual.append({"slide": number, "kind": "off_theme_font", "value": token, "where": where, "installed": _font_installed(token)})
        for token, where in font_risk.items():
            issue("warning", "W_FONT_SUBSTITUTION", f"slide {number}: explicit font {token!r} is not detected as installed at {where}; actual renderer substitution remains unknown until export", "font_risk", number)
        for value, ids in color_risk.items():
            issue("warning", "W_OFF_THEME_COLOR", f"slide {number}: hard-coded color #{value} is outside the inherited theme palette on shapes {ids}", "old_theme_residual", number)
            residual.append({"slide": number, "kind": "off_theme_color", "value": value, "shape_ids": ids})
        if sizes["title"] and sizes["title"] < min_title:
            issue("error", "E_FONT_FLOOR", f"slide {number}: rendered title size {sizes['title']}pt < {min_title}pt readable floor", "layout_issue", number)
        for value in sizes["body"]:
            if value < min_body:
                issue("error", "E_FONT_FLOOR", f"slide {number}: body text {value}pt < {min_body}pt readable floor", "layout_issue", number)
        if autofit:
            severity = "warning" if number in retained_positions else ("error" if constraints.get("forbid_autofit_shrink", True) else "warning")
            issue(severity, "W_AUTOFIT_SHRINK", f"slide {number}: autofit shrinking present {autofit}; readability must come from layout choice or wording, not compression" + (" (retained slide: reported, not blocked)" if number in retained_positions else ""), "layout_issue", number)
        for orphan_sig in orphan:
            issue("warning", "W_ORPHAN_PLACEHOLDER", f"slide {number}: placeholder {orphan_sig} has no matching placeholder in inherited layout {slide.get('layout_name')!r}; geometry is slide-local, not master-inherited", "master_loss", number)
        if title_shape is not None:
            title_bounds = effective_shape_bounds(final, slide, title_shape)
            if title_bounds:
                title_size = effective_text_size(final, slide, title_shape, float(typography.get("title_pt", 28)))
                fit = estimate_layout(title_shape.get("text", ""), title_size, title_bounds.get("cx", 0), title_bounds.get("cy", 0))
                if not fit["fits"]:
                    issue("warning", "W_TEXT_OVERFLOW", f"slide {number}: title estimate {fit['estimated_height_in']}in exceeds inherited/local box {title_bounds.get('cy')}in (ratio {fit['ratio']}); no autofit applied", "layout_issue", number)
            else:
                issue("warning", "W_GEOMETRY_UNKNOWN", f"slide {number}: title placeholder geometry cannot be resolved from slide/layout/master; inspect the rendered page", "layout_issue", number)
        for shape in slide.get("shapes", []):
            if shape.get("element") == "sp" and (shape.get("placeholder") or {}).get("type") not in ("title", "ctrTitle") and shape.get("text"):
                box = effective_shape_bounds(final, slide, shape)
                if not box:
                    issue("warning", "W_GEOMETRY_UNKNOWN", f"slide {number}: body shape {shape.get('shape_id')} geometry cannot be resolved from slide/layout/master", "layout_issue", number)
                    continue
                size = effective_text_size(final, slide, shape, float(typography.get("body_pt", 18)))
                fit = estimate_layout(shape["text"], size, box.get("cx", 0), box.get("cy", 0))
                if not fit["fits"]:
                    issue("warning", "W_TEXT_OVERFLOW", f"slide {number}: shape {shape.get('shape_id')} body estimate {fit['estimated_height_in']}in vs inherited/local box {box.get('cy')}in (ratio {fit['ratio']})", "layout_issue", number)
        for overlap in overlaps:
            issue("warning", "W_TEXT_IMAGE_OVERLAP", f"slide {number}: picture {overlap['picture']} overlaps text {overlap['text']} by {overlap['overlap_inches']}in", "layout_issue", number)
        refs = sorted(set(fx.FIGREF_RE.findall(visible)))
        missing_refs = []
        for ref in refs:
            found = False
            for source in context["sources"].values():
                path = Path(source["_resolved_path"])
                if not path.is_file():
                    continue
                try:
                    blob = source_text(source)[0] if path.suffix.lower() != ".pdf" else "\n".join(pdf_pages(path))
                except SkillError:
                    blob = ""
                if norm_tight(ref) in norm_tight(blob):
                    found = True
                    break
            if not found:
                missing_refs.append(ref)
        if missing_refs:
            issue("error", "E_FIGURE_REF", f"slide {number}: on-slide references {missing_refs} do not exist in the inventoried source material", "ambiguous_claim", number)
        pages.append({
            "slide": number,
            "part": slide.get("partname"),
            "presentation_id": slide.get("presentation_id"),
            "layout_part": slide.get("layout_part"),
            "layout_name": slide.get("layout_name"),
            "vertical_text_layout": vertical_layout,
            "layout_inherited": bool(layout),
            "master_part": layout.get("master_part"),
            "theme_part": layout.get("theme_part"),
            "placeholder_signatures": sorted(placeholders),
            "orphan_placeholders": orphan,
            "title_text": (title_shape or {}).get("text"),
            "sizes_pt": {"title": sizes["title"], "body_min": min(sizes["body"]) if sizes["body"] else None, "body_max": max(sizes["body"]) if sizes["body"] else None, "caption_min": min(sizes["caption"]) if sizes["caption"] else None, "footer": sorted(set(sizes["footer"]))},
            "autofit": autofit,
            "out_of_bounds": out_of_bounds,
            "picture_text_overlaps": overlaps,
            "pictures": images,
            "explicit_font_tokens": sorted(explicit_fonts),
            "off_theme_colors": sorted(color_risk),
            "figure_table_references": refs,
            "notes_chars": len(slide.get("notes_text") or ""),
            "shape_ids": slide.get("shape_ids"),
            "shape_sha256": {str(s.get("shape_id")): s.get("shape_sha256") for s in slide.get("shapes", [])},
            "slide_sha256": slide.get("sha256"),
        })
    # whole-deck consistency across every page
    footer_positions = {}
    for page in pages:
        slide = final["slides"][page["slide"] - 1]
        for shape in slide.get("shapes", []):
            ph = shape.get("placeholder") or {}
            if ph.get("type") in ("ftr", "dt", "sldNum"):
                bounds = (shape.get("bounds_emu") or {}).get("inches")
                footer_positions.setdefault(ph["type"], []).append((page["slide"], json.dumps(bounds, sort_keys=True)))
    consistency = []
    for kind, values in footer_positions.items():
        distinct = {v for _, v in values}
        if len(distinct) > 1:
            consistency.append({"kind": kind, "distinct_geometries": sorted(distinct), "slides": [s for s, _ in values]})
    for item in consistency:
        issue("warning", "W_FOOTER_INCONSISTENT", f"footer placeholder type {item['kind']} has {len(item['distinct_geometries'])} different geometries across slides {item['slides']}; batch consistency broken", "layout_issue")
    title_sizes = sorted({p["sizes_pt"]["title"] for p in pages if p["sizes_pt"]["title"]})
    if len(title_sizes) > 2:
        issue("warning", "W_TITLE_SIZE_DRIFT", f"title sizes vary across the deck: {title_sizes}; verify against the template ladder", "layout_issue")
    # retained-slide preservation (adapt mode)
    retained = [op for op in context["build_operations"] if op.get("operation") == "retain"]
    for op in retained:
        source_slide = next((s for s in baseline.get("slides", []) if s["partname"] == op.get("source_part")), None)
        target_slide = final["slides"][op.get("final_index") - 1] if op.get("final_index") else None
        if not source_slide or not target_slide:
            issue("error", "E_RETAIN_UNVERIFIED", f"cannot verify retained original slide {op.get('target_slide')}", "contract_issue", (target_slide or {}).get("position"))
            continue
        target_by_id = {s.get("shape_id"): s for s in target_slide.get("shapes", [])}
        same_ids = all(s.get("shape_id") in target_by_id for s in source_slide.get("shapes", [])) and len(target_slide.get("shape_ids", [])) == len(set(target_slide.get("shape_ids", [])))
        same_slide_id = source_slide.get("presentation_id") == target_slide.get("presentation_id")
        same_text = all(norm(s.get("text", "")) == norm((target_by_id.get(s.get("shape_id")) or {}).get("text", "")) for s in source_slide.get("shapes", []))
        same_notes = norm(source_slide.get("notes_text") or "") == norm(target_slide.get("notes_text") or "")
        source_media = sorted((s.get("image") or {}).get("sha256") for s in source_slide.get("shapes", []) if (s.get("image") or {}).get("sha256"))
        target_media = sorted((s.get("image") or {}).get("sha256") for s in target_slide.get("shapes", []) if (s.get("image") or {}).get("sha256"))
        same_media = source_media == target_media
        if not (same_ids and same_slide_id and same_text and same_notes and same_media):
            issue("error", "E_RETAIN_MODIFIED", f"retained original slide {op.get('target_slide')} changed: shape_ids={same_ids} presentation_id={same_slide_id} text={same_text} notes={same_notes} media={same_media}", "layout_issue", target_slide["position"])
        if source_slide.get("layout_name") != target_slide.get("layout_name"):
            issue("warning", "W_RETAIN_LAYOUT_REMAP", f"retained slide {op.get('target_slide')} moved from layout {source_slide.get('layout_name')!r} to {target_slide.get('layout_name')!r} to inherit the required template", "master_loss", target_slide["position"])
    expected_removed = {part for op in context["build_operations"] if op.get("operation") in ("delete", "remove_template_sample_slides") for part in ((op.get("parts") or []) + ([op.get("source_part")] if op.get("source_part") else []))}
    for part in structure.get("removed_parts", []) if structure else []:
        if re.fullmatch(r"ppt/slides/slide\d+\.xml", part) and part not in [p["part"] for p in pages] and part not in expected_removed:
            issue("error", "E_UNINTENDED_REMOVAL", f"part {part} removed without an explicit delete/template-sample operation", "layout_issue")
    errors = [i for i in issues if i["severity"] == "error"]
    warnings = [i for i in issues if i["severity"] == "warning"]
    return {
        "schema": "template-adapter-audit-1.0",
        "tool_version": TOOL_VERSION,
        "case_id": plan.get("case_id"),
        "pptx": {"path": str(output), "sha256": final["sha256"], "slide_count": final["slide_count"], "slide_size_emu": final["slide_size_emu"], "template_fingerprint": final["template_fingerprint"]},
        "inheritance": {
            "template_fingerprint": inspection.get("template_fingerprint"),
            "final_fingerprint": final["template_fingerprint"],
            "preserved": final["template_fingerprint"] == inspection.get("template_fingerprint"),
            "masters": {p: {"template_sha256": inspection.get("masters", {}).get(p, {}).get("sha256"), "final_sha256": final.get("masters", {}).get(p, {}).get("sha256")} for p in sorted(set(inspection.get("masters", {})) | set(final.get("masters", {})))},
            "themes": {p: {"template_sha256": inherited_themes.get(p, {}).get("sha256"), "final_sha256": final.get("themes", {}).get(p, {}).get("sha256")} for p in sorted(set(inherited_themes) | set(final.get("themes", {})))},
            "layout_count": len(final.get("layouts", {})),
            "used_layouts": [{"part": p, "name": final["layouts"][p]["name"], "from_template": p in catalog_by_part, "sha256_matches_template": p in catalog_by_part and final["layouts"][p]["sha256"] == catalog_by_part[p]["sha256"]} for p in final.get("used_layout_parts", [])],
            "auxiliary_parts_added": sorted(structure.get("added_parts", []) if structure else []),
            "theme_font_names": sorted(palette["fonts"]),
            "theme_color_names": {name: info.get("colors") for name, info in inspection.get("themes", {}).items()},
        },
        "pages": pages,
        "residual_old_theme": residual,
        "issues": issues,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "status": "pass" if not errors else "fail",
        "scope": "Structural, typography, image-fit and inheritance checks on the produced file. Overflow estimates are heuristic and never certify that rendered pages look right or that the science is correct: the agent must inspect every rendered PNG.",
    }


_INSTALLED_CACHE: dict[str, bool] = {}


def _font_installed(token: str) -> bool:
    if token in _INSTALLED_CACHE:
        return _INSTALLED_CACHE[token]
    families = set(fx.font_families().get("families") or [])
    value = any(token.casefold() == family.casefold() or token.casefold() in family.casefold() for family in families)
    _INSTALLED_CACHE[token] = value
    return value


def evidence_map_document(context: dict[str, Any], final: dict[str, Any], operations: list[dict[str, Any]], audit: dict[str, Any], *, verified_by: str, reviewed: bool) -> dict[str, Any]:
    plan = context["plan"]
    slides = plan.get("slides", []) or []
    by_id = {s.get("slide_id"): s for s in slides}
    op_by_part: dict[str, dict[str, Any]] = {}
    for op in operations:
        for key in ("part", "new_part", "source_part"):
            if op.get(key):
                op_by_part.setdefault(op[key], op)
    pages = []
    uncertainties = []
    checks = []
    for index, slide in enumerate(final.get("slides", []), 1):
        matched = op_by_part.get(slide.get("partname"))
        slide_plan = by_id.get((matched or {}).get("slide_id")) if matched else None
        evidence_rows = []
        for item in (slide_plan or {}).get("evidence", []) or []:
            source = context["sources"].get(item.get("source_id"), {})
            verification = item.get("_verification") or {}
            evidence_rows.append({
                "evidence_id": item.get("id"),
                "source_id": item.get("source_id"),
                "source_path": str(source.get("_resolved_path")),
                "source_sha256": fx.sha256_file(Path(source["_resolved_path"])) if Path(source.get("_resolved_path", "")).is_file() else None,
                "locator": item.get("locator"),
                "quote": item.get("source_text"),
                "strength": item.get("strength"),
                "quote_verified": bool(verification.get("verified")),
                "verified_by": verified_by if verification.get("verified") else None,
                "verification_detail": verification.get("reason"),
            })
        page_audit = next((p for p in audit.get("pages", []) if p["slide"] == index), {})
        pages.append({
            "slide": index,
            "part": slide.get("partname"),
            "presentation_id": slide.get("presentation_id"),
            "action": (matched or {}).get("operation"),
            "slide_id": (slide_plan or {}).get("slide_id"),
            "origin": {"starting_deck_slide": (matched or {}).get("target_slide"), "created_from_template": (matched or {}).get("operation") in ("create", "append"), "source_part": (matched or {}).get("source_part")},
            "role": (slide_plan or {}).get("role"),
            "layout": {"part": slide.get("layout_part"), "name": slide.get("layout_name"), "mapping_reason": (matched or {}).get("reason"), "master_part": (page_audit or {}).get("master_part"), "theme_part": (page_audit or {}).get("theme_part")},
            "title": (page_audit or {}).get("title_text"),
            "planned_title": (slide_plan or {}).get("title"),
            "bullets": (slide_plan or {}).get("bullets", []),
            "visible_text": [{"shape_id": s.get("shape_id"), "shape_sha256": s.get("shape_sha256"), "placeholder": s.get("placeholder"), "text": s.get("text", "")} for s in slide.get("shapes", []) if s.get("text", "")],
            "figures": (page_audit or {}).get("pictures", []),
            "figure_table_references_on_slide": (page_audit or {}).get("figure_table_references", []),
            "notes": slide.get("notes_text"),
            "evidence": evidence_rows,
            "formatting": {"sizes_pt": (page_audit or {}).get("sizes_pt"), "autofit": (page_audit or {}).get("autofit"), "orphan_placeholders": (page_audit or {}).get("orphan_placeholders"), "explicit_font_tokens": (page_audit or {}).get("explicit_font_tokens"), "off_theme_colors": (page_audit or {}).get("off_theme_colors")},
            "unaddressed_content": "source text/shape IDs/notes/media are retained; cross-template layout inheritance and geometry may change; no evidence was invented" if (not slide_plan or (matched or {}).get("operation") in ("retain", "import")) else None,
            "audit_findings": [i for i in audit.get("issues", []) if i.get("slide") == index],
            "no_inference_note": "Reviewer must read retained content against the starting deck; the Skill did not summarise or reinterpret it." if (not slide_plan or (matched or {}).get("operation") in ("retain", "import")) else None,
        })
        for row in evidence_rows:
            if not row["quote_verified"]:
                uncertainties.append({"type": "ambiguous_claim", "detail": f"slide {index}: quote {row['evidence_id']} was not verified ({row['verification_detail']})"})
        if not slide_plan or (matched or {}).get("operation") in ("retain", "import"):
            uncertainties.append({"type": "unaddressed_content", "detail": f"slide {index}: source content/notes/media retained without new plan-level evidence; template inheritance may have changed"})
    for item in audit.get("issues", []):
        if item["severity"] == "error":
            uncertainties.append({"type": item["category"], "detail": f"audit {item['code']} on slide {item.get('slide')}: {item['message']}"})
    for source in context["sources"].values():
        path = Path(source["_resolved_path"])
        checks.append({"check": "source_inventory", "path": str(path), "present": path.is_file(), "sha256": fx.sha256_file(path) if path.is_file() else None})
    checks.append({"check": "template_fingerprint_preserved", "status": "pass" if audit["inheritance"]["preserved"] else "fail", "template": audit["inheritance"]["template_fingerprint"], "final": audit["inheritance"]["final_fingerprint"]})
    checks.append({"check": "all_slides_inherit_template_layouts", "status": "pass" if all(p.get("layout_inherited") for p in audit.get("pages", [])) else "fail", "count": len(audit.get("pages", []))})
    return {
        "schema": "template-adapter-evidence-map-1.0",
        "tool_version": TOOL_VERSION,
        "case_id": plan.get("case_id"),
        "plan_sha256": fx.sha256_file(context["plan_path"]),
        "deck_sha256": final["sha256"],
        "page_count": len(pages),
        "sources": [{"id": sid, "path": str(s["_resolved_path"]), "sha256": fx.sha256_file(Path(s["_resolved_path"])) if Path(s["_resolved_path"]).is_file() else None, "kind": s.get("kind"), "note": s.get("note")} for sid, s in context["sources"].items()],
        "pages": pages,
        "checks": checks,
        "uncertainties": unique_dicts(uncertainties),
        "review": {"agent_rendered_slide_review": reviewed, "note": "Mechanical mapping only. Set true only after the agent actually opened every rendered page and compared it with the source."},
        "scope": "Page-level source/locator map produced from the plan; not a scientific verification of the underlying claims.",
    }


# --------------------------------------------------------------------------- #
# real rendering: PPTX -> PDF -> per-page PNG previews
# --------------------------------------------------------------------------- #
def _command_log(path: Path, command: list[str], returncode: int, output: str) -> None:
    path.write_text(json.dumps({"command": command, "returncode": returncode, "output": output[-12000:]}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _run_logged(command: list[str], log_path: Path, timeout: int, env: dict[str, str] | None = None) -> tuple[int, str]:
    import subprocess
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("wb") as handle:
        try:
            proc = subprocess.run(command, stdout=handle, stderr=subprocess.STDOUT, timeout=timeout, check=False, env=env)
            code = proc.returncode
        except subprocess.TimeoutExpired:
            code = -1
        except OSError as exc:
            _command_log(log_path, command, -2, str(exc))
            raise SkillError("E_RENDER_TOOL", f"Cannot launch {command[0]}: {exc}", "tool_failure", 3)
    output = log_path.read_text(encoding="utf-8", errors="replace")
    _command_log(log_path.with_suffix(".json"), command, code, output)
    return code, output


def libreoffice_version(executable: str) -> dict[str, Any]:
    try:
        proc = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=30, check=False)
        return {"version": (proc.stdout or proc.stderr).strip(), "returncode": proc.returncode}
    except Exception as exc:
        return {"error": str(exc)}


def render_with_libreoffice(pptx: Path, pdf: Path, out_dir: Path, executable: str, timeout: int) -> dict[str, Any]:
    profile = out_dir / ".lo-profile"
    profile.mkdir(parents=True, exist_ok=True)
    uri = profile.resolve().as_uri()
    command = [executable, "--headless", "--norestore", "--nolockcheck", f"-env:UserInstallation={uri}", "--convert-to", "pdf", "--outdir", str(out_dir), str(pptx)]
    code, output = _run_logged(command, out_dir / "libreoffice.log", timeout)
    generated = out_dir / (pptx.stem + ".pdf")
    if code == 0 and generated.exists() and generated != pdf:
        generated.replace(pdf)
    return {"renderer": "libreoffice", "executable": executable, "command": command, "returncode": code, "log_tail": output[-2000:], "version": libreoffice_version(executable), "profile": str(profile)}


def render_with_powerpoint(pptx: Path, pdf: Path) -> dict[str, Any]:
    try:
        import win32com.client  # type: ignore
        import pythoncom  # type: ignore
    except ImportError as exc:
        raise SkillError("E_RENDER_DEPENDENCY", f"PowerPoint COM export requires pywin32 and installed PowerPoint: {exc}", "tool_failure", 3)
    pythoncom.CoInitialize()
    app = None
    pres = None
    try:
        app = win32com.client.DispatchEx("PowerPoint.Application")
        app.Visible = True
        pres = app.Presentations.Open(str(pptx), ReadOnly=True, WithWindow=False)
        pres.SaveAs(str(pdf), 32)  # ppSaveAsPDF
        version = getattr(app, "Version", None)
        return {"renderer": "powerpoint_com", "version": version, "application": "Microsoft PowerPoint", "mode": "SaveAs(ppSaveAsPDF=32)"}
    except Exception as exc:
        raise SkillError("E_RENDER_COM", f"PowerPoint COM export failed for {pptx}: {exc}", "render_failure", 4)
    finally:
        try:
            if pres is not None:
                pres.Close()
        except Exception:
            pass
        try:
            if app is not None:
                app.Quit()
        except Exception:
            pass
        pythoncom.CoUninitialize()


def pdf_page_count(pdf: Path) -> int | None:
    try:
        import pymupdf  # type: ignore
        with pymupdf.open(str(pdf)) as doc:
            return doc.page_count
    except ImportError:
        try:
            import fitz  # type: ignore
            with fitz.open(str(pdf)) as doc:
                return doc.page_count
        except Exception:
            return None
    except Exception:
        return None


def pdf_font_report(pdf: Path) -> dict[str, Any]:
    exe = shutil.which("pdffonts")
    if exe:
        code, output = _run_logged([exe, str(pdf)], pdf.with_suffix(".pdffonts.log"), 60)
        return {"status": "available" if code == 0 else "failed", "tool": "pdffonts", "output": output[-4000:]}
    return {"status": "unavailable", "note": "pdffonts not on PATH; actual embedded/substituted fonts are unknown and must be judged visually"}


def page_numbered_pngs(out_dir: Path) -> list[Path]:
    """Sort Poppler's variable-width page suffixes by number, never lexically."""
    def page_number(path: Path) -> tuple[int, str]:
        match = re.search(r"-(\d+)$", path.stem)
        return (int(match.group(1)) if match else 2**63 - 1, path.name)
    return sorted(out_dir.glob("slide-*.png"), key=page_number)


def pdf_to_pngs(pdf: Path, out_dir: Path, dpi: int, engine: str) -> tuple[list[Path], dict[str, Any]]:
    if engine in ("auto", "pymupdf"):
        try:
            import pymupdf  # type: ignore
        except ImportError:
            try:
                import fitz as pymupdf  # type: ignore
            except ImportError:
                pymupdf = None  # type: ignore
        if pymupdf is not None:
            paths = []
            with pymupdf.open(str(pdf)) as doc:
                for index, page in enumerate(doc, 1):
                    target = out_dir / f"slide-{index:03d}.png"
                    pix = page.get_pixmap(dpi=dpi)
                    pix.save(str(target))
                    paths.append(target)
            return paths, {"engine": "pymupdf", "dpi": dpi}
        if engine == "pymupdf":
            raise SkillError("E_PREVIEW_TOOL", "PyMuPDF/fitz is not importable; choose --preview-engine pdftoppm", "tool_failure", 3)
    exe = shutil.which("pdftoppm")
    if not exe:
        raise SkillError("E_PREVIEW_TOOL", "Neither PyMuPDF nor pdftoppm is available for PDF->PNG previews", "tool_failure", 3)
    code, output = _run_logged([exe, "-png", "-r", str(dpi), str(pdf), str(out_dir / "slide")], out_dir / "pdftoppm.log", 300)
    generated = page_numbered_pngs(out_dir)
    if code != 0 or not generated:
        raise SkillError("E_PREVIEW_FAILED", f"pdftoppm failed (rc={code}): {output[-1000:]}", "render_failure", 4)
    paths = []
    for index, path in enumerate(generated, 1):
        target = out_dir / f"slide-{index:03d}.png"
        if path != target:
            path.replace(target)
        paths.append(target)
    return paths, {"engine": "pdftoppm", "dpi": dpi}


def render_deck(args: argparse.Namespace) -> int:
    pptx = Path(args.pptx).resolve()
    if not pptx.is_file():
        raise SkillError("E_INPUT_NOT_FOUND", f"PPTX to render is missing: {pptx}")
    out_dir = Path(args.out_dir).resolve()
    if out_dir.exists() and any(out_dir.iterdir()):
        raise SkillError("E_OUTPUT_EXISTS", f"Render directory must be new/empty: {out_dir}")
    if not 72 <= int(args.dpi) <= 300:
        raise SkillError("E_DPI", "--dpi must be between 72 and 300")
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf = out_dir / (pptx.stem + ".pdf")
    inspection = fx.inspect_deck(pptx, pixels=False)
    started = time.time()
    result: dict[str, Any] = {}
    attempts: list[dict[str, Any]] = []
    failure: SkillError | None = None
    if args.renderer in ("auto", "libreoffice"):
        exe = args.renderer_path or shutil.which("soffice") or shutil.which("libreoffice")
        if exe:
            try:
                result = render_with_libreoffice(pptx, pdf, out_dir, exe, int(args.timeout))
                attempts.append(dict(result))
            except SkillError as exc:
                failure = exc
                attempts.append({"renderer": "libreoffice", "error": str(exc)})
        else:
            failure = SkillError("E_RENDER_TOOL", "No soffice/libreoffice on PATH (and --renderer-path not supplied)", "tool_failure", 3)
            attempts.append({"renderer": "libreoffice", "error": str(failure)})
    if (not pdf.is_file()) and args.renderer in ("auto", "powerpoint"):
        try:
            result = render_with_powerpoint(pptx, pdf)
            attempts.append(dict(result))
            failure = None
        except SkillError as exc:
            detail = str(exc) if failure is None else f"{failure}; PowerPoint fallback: {exc}"
            failure = SkillError("E_RENDER_FAILED", detail, "render_failure", 4)
            result = {"renderer": "powerpoint_com", "error": str(exc)}
            attempts.append(dict(result))
    if args.renderer not in ("auto", "libreoffice", "powerpoint"):
        raise SkillError("E_RENDERER", "--renderer must be auto, libreoffice, or powerpoint")
    if not pdf.is_file():
        record = {
            "run_schema": RUN_SCHEMA, "kind": "render", "tool_version": TOOL_VERSION, "case_id": args.case_id,
            "status": "failed", "software": tool_versions(), "renderer": result or {"attempted": args.renderer}, "render_attempts": attempts,
            "pptx": {"path": str(pptx), "sha256": fx.sha256_file(pptx)},
            "artifacts": [], "sources": [], "changes": [],
            "uncertainties": [{"type": "render_failure", "detail": str(failure) if failure else "no PDF produced"}],
            "checks": [{"check": "pdf_exists", "status": "fail", "path": str(pdf)}],
        }
        if args.run_record:
            write_json(Path(args.run_record), record)
        raise SkillError("E_RENDER_FAILED", f"No real PDF was exported from {pptx}: {failure}; valid PPTX/map/audit artifacts are retained and status must stay partial", "render_failure", 4)
    try:
        previews, preview_info = pdf_to_pngs(pdf, out_dir, int(args.dpi), args.preview_engine)
    except SkillError as exc:
        # A real PDF may already exist when preview generation fails.  Preserve
        # that artifact and a machine-readable failed run instead of losing the
        # renderer/preview evidence by raising before run_record is written.
        pages = pdf_page_count(pdf)
        record = {
            "run_schema": RUN_SCHEMA, "kind": "render", "tool_version": TOOL_VERSION, "case_id": args.case_id,
            "status": "failed", "software": tool_versions(), "renderer": result, "render_attempts": attempts,
            "pptx": {"path": str(pptx), "sha256": fx.sha256_file(pptx), "bytes": pptx.stat().st_size, "slide_count": inspection["slide_count"]},
            "pdf": {"path": str(pdf), "sha256": fx.sha256_file(pdf), "pages": pages},
            "artifacts": [artifact(pdf, "rendered_pdf", pages=pages)],
            "sources": [], "changes": [{"operation": "export_pdf", "from": str(pptx), "to": str(pdf), "renderer": result.get("renderer") if isinstance(result, dict) else None}],
            "uncertainties": [{"type": exc.category, "detail": str(exc)}],
            "checks": [{"check": "pdf_exists", "status": "pass", "path": str(pdf)}, {"check": "page_png_previews", "status": "fail", "error": exc.code}],
            "elapsed_seconds": round(time.time() - started, 2),
        }
        if args.run_record:
            write_json(Path(args.run_record), record)
        raise
    pages = pdf_page_count(pdf)
    checks = []
    expected = inspection["slide_count"]
    if pages != expected:
        checks.append({"check": "pdf_page_count_matches_slides", "status": "fail", "pdf_pages": pages, "pptx_slides": expected})
    if len(previews) != expected:
        checks.append({"check": "png_count_matches_slides", "status": "fail", "pngs": len(previews), "pptx_slides": expected})
    if pages is None:
        checks.append({"check": "pdf_page_count_matches_slides", "status": "unknown", "note": "no PDF parser available for page counting"})
    if not checks or all(c["status"] != "fail" for c in checks):
        checks.append({"check": "real_rendered_artifacts", "status": "pass", "pdf_pages": pages, "pngs": len(previews), "pptx_slides": expected})
    status = "complete" if all(c["status"] in ("pass", "unknown") for c in checks) else "partial"
    artifacts = [artifact(pdf, "rendered_pdf", pages=pages)] + [artifact(p, "slide_png", page=index) for index, p in enumerate(previews, 1)]
    record = {
        "run_schema": RUN_SCHEMA,
        "kind": "render",
        "tool_version": TOOL_VERSION,
        "case_id": args.case_id,
        "status": status,
        "software": tool_versions(),
        "renderer": result,
        "render_attempts": attempts,
        "preview_renderer": preview_info,
        "pptx": {"path": str(pptx), "sha256": fx.sha256_file(pptx), "bytes": pptx.stat().st_size, "slide_count": expected},
        "pdf": {"path": str(pdf), "sha256": fx.sha256_file(pdf), "pages": pages},
        "font_report": pdf_font_report(pdf),
        "artifacts": artifacts,
        "sources": [],
        "uncertainties": [] if status == "complete" else [{"type": "render_failure", "detail": "PDF or PNG count did not match the PPTX slide count; previews are partial"}],
        "changes": [{"operation": "export_pdf", "from": str(pptx), "to": str(pdf), "renderer": result.get("renderer") if isinstance(result, dict) else None}],
        "checks": checks,
        "elapsed_seconds": round(time.time() - started, 2),
        "scope": "Actual PDF and PNG files produced from this exact PPTX hash. Exit 0 does not certify fonts, legibility, fidelity, or scientific content: inspect every PNG.",
    }
    if args.run_record:
        write_json(Path(args.run_record), record)
    print(json.dumps({"pdf": str(pdf), "pngs": len(previews), "status": status, "renderer": result.get("renderer") if isinstance(result, dict) else None, "checks": checks}, ensure_ascii=False))
    return 0 if status == "complete" else 4


# --------------------------------------------------------------------------- #
# result.json contract handling
# --------------------------------------------------------------------------- #
def contract_keys(contract: Any) -> list[str]:
    if isinstance(contract, dict):
        return [str(k) for k in contract]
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
        "uncertainties": [{"type": "incomplete_run", "detail": "Initialized before template inspection, whole-deck adaptation, audit, and rendering; no completion is implied."}],
        "changes": [{"operation": "initialize_result", "tool_version": TOOL_VERSION}],
        "checks": [],
        "input_record": {"case_path": str(case_path), "case_sha256": fx.sha256_file(case_path), "task_path": str(task_path) if task_path else None, "task_sha256": fx.sha256_file(task_path) if task_path and task_path.is_file() else None},
        "review": {"agent_rendered_slide_review": False, "scientific_certification": False},
    }
    for key in contract_keys(contract):
        if key == "case_id" or key in result:
            # Core bookkeeping fields (notably status) may also be named by the
            # original contract.  Their initialized honest values satisfy the
            # field; never overwrite partial with null merely because it is a
            # contract key.
            continue
        descriptor = contract.get(key) if isinstance(contract, dict) else None
        result[key] = copy.deepcopy(descriptor.get("default")) if isinstance(descriptor, dict) and "default" in descriptor else None
    result["placeholder_fields"] = [key for key in contract_keys(contract) if key != "case_id" and result.get(key) is None]
    return result


def artifact_with_verification(item: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(item)
    path = Path(out.get("path", ""))
    if not path.is_absolute():
        out["verification"] = "invalid_relative_path"
    elif not path.is_file():
        out["verification"] = "missing"
    else:
        out["verification"] = "present"
        out["actual_sha256"] = fx.sha256_file(path)
        out["bytes"] = path.stat().st_size
        if out.get("sha256") and out["sha256"] != out["actual_sha256"]:
            out["verification"] = "hash_mismatch"
    return out


def bind_contract_artifacts(result: dict[str, Any], keys: list[str], artifacts: list[dict[str, Any]]) -> None:
    single = {
        "pptx": "editable_pptx", "editable_pptx": "editable_pptx", "presentation": "editable_pptx", "deck": "editable_pptx", "adapted_pptx": "editable_pptx",
        "pdf": "rendered_pdf", "rendered_pdf": "rendered_pdf", "evidence_map": "evidence_map", "audit": "structural_audit",
        "structural_audit": "structural_audit", "original_pptx": "original_pptx", "original_deck": "original_pptx", "starting_deck_copy": "original_pptx",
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
                result[key] = sorted(a["path"] for a in matches)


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
    runs, run_paths, kinds = [], [], set()
    for value in args.run or []:
        path = Path(value).resolve()
        run = load_json(path)
        if not isinstance(run, dict) or run.get("run_schema") != RUN_SCHEMA:
            raise SkillError("E_RUN_SCHEMA", f"Unsupported run record: {path}", "contract_issue")
        if run.get("kind") in kinds:
            raise SkillError("E_RUN_DUPLICATE", "Supply at most one final build and one final render run", "contract_issue")
        if run.get("case_id") is not None and run.get("case_id") != case.get("case_id"):
            raise SkillError("E_CASE_ID", f"Run case_id {run.get('case_id')!r} does not match case {case.get('case_id')!r}", "contract_issue")
        kinds.add(run.get("kind"))
        runs.append(run)
        run_paths.append(path)
    artifacts = list(result.get("artifacts") or [])
    sources = list(result.get("sources") or [])
    uncertainties = list(result.get("uncertainties") or [])
    changes = list(result.get("changes") or [])
    checks = list(result.get("checks") or [])
    for run, run_path in zip(runs, run_paths):
        artifacts.extend(run.get("artifacts", []))
        sources.extend(run.get("sources", []))
        uncertainties.extend(run.get("uncertainties", []))
        changes.extend(run.get("changes", []))
        checks.extend(run.get("checks", []))
        artifacts.append({"kind": f"{run.get('kind')}_run", "path": str(run_path), "sha256": fx.sha256_file(run_path)})
    artifacts = [artifact_with_verification(a) for a in unique_dicts(artifacts)]
    bad = [a for a in artifacts if a.get("verification") != "present"]
    keys = contract_keys(case.get("output_contract", {}))
    result["output_contract"] = copy.deepcopy(case.get("output_contract", {}))
    for key in keys:
        if key != "case_id" and key not in result:
            result[key] = None
    bind_contract_artifacts(result, keys, artifacts)
    if args.note:
        changes.extend({"operation": "agent_note", "detail": n} for n in args.note)
    if args.uncertainty:
        uncertainties.extend({"type": "agent_reported", "detail": n} for n in args.uncertainty)
    build = next((r for r in runs if r.get("kind") == "build"), None)
    render = next((r for r in runs if r.get("kind") == "render"), None)
    blockers: list[str] = []
    if bad:
        blockers.append(f"Missing/changed artifacts: {[{'path': a.get('path'), 'verification': a.get('verification')} for a in bad]}")
    if args.status == "complete":
        if not isinstance(case.get("output_contract"), (dict, list)):
            blockers.append("Actual case.json has no enumerable output_contract")
        if build is None or render is None:
            blockers.append("Complete requires one actual build run and one actual render run")
        if build is not None:
            kinds_found = {a.get("kind") for a in build.get("artifacts", [])}
            for required in ("editable_pptx", "evidence_map", "structural_audit"):
                if required not in kinds_found:
                    blockers.append(f"Build run lacks required {required} artifact")
            if build.get("baseline", {}).get("kind") == "starting_deck" and "original_pptx" not in kinds_found:
                blockers.append("Adaptation build lacks the hash-identical original_pptx version")
            if build.get("status") != "complete":
                blockers.append("Whole-deck audit is not clean (status != complete); resolve errors or report partial")
            if not build.get("template_fingerprint_preserved"):
                blockers.append("Template masters/layouts/themes/slide size are not verifiably inherited")
        if render is None or render.get("status") != "complete":
            blockers.append("Actual PDF plus one PNG per PPTX slide are not all verified")
        elif build is not None and build.get("pptx", {}).get("sha256") != render.get("pptx", {}).get("sha256"):
            blockers.append("Rendered PPTX hash differs from the final build PPTX")
        if not args.reviewed:
            blockers.append("Agent inspection of every rendered slide and its source evidence was not attested")
        unresolved = [k for k in keys if k != "case_id" and result.get(k) is None]
        if unresolved:
            blockers.append(f"Original output_contract fields remain null: {unresolved}")
    status = "partial" if args.status == "complete" and blockers else args.status
    if status == "complete":
        uncertainties = [u for u in uncertainties if u.get("type") != "incomplete_run"]
        changes.append({"operation": "resolve_initialization_placeholder", "detail": "Initialization marker removed only after all completion checks passed; persistent uncertainties remain listed"})
    result.update({
        "case_id": case["case_id"],
        "status": status,
        "artifacts": unique_dicts(artifacts),
        "sources": unique_dicts(sources),
        "uncertainties": unique_dicts(uncertainties + ([{"type": "contract_issue", "detail": b} for b in blockers] if blockers else [])),
        "changes": unique_dicts(changes + [{"operation": "finalize_result", "tool_version": TOOL_VERSION, "requested_status": args.status, "actual_status": status}]),
        "checks": unique_dicts(checks + [{"check": "final_contract_and_artifacts", "status": "fail" if blockers else "pass", "blockers": blockers}]),
        "review": {"agent_rendered_slide_review": bool(args.reviewed), "review_note": args.review_note, "scientific_certification": False, "scope": "Attestation of actual inspection only; not scientific peer review"},
        "software_runs": [{"kind": r.get("kind"), "software": r.get("software", {}), "renderer": r.get("renderer"), "preview_renderer": r.get("preview_renderer")} for r in runs],
    })
    result["placeholder_fields"] = [k for k in keys if k != "case_id" and result.get(k) is None]
    write_json(result_path, result)
    print(json.dumps({"result": str(result_path), "status": status, "blockers": blockers}, ensure_ascii=False))
    return 5 if (blockers and args.status == "complete") or bad else 0


def check_result(case_path: Path, result_path: Path, output_root: Path) -> tuple[dict[str, Any], bool]:
    case = load_json(case_path)
    result = load_json(result_path)
    problems = []
    if not isinstance(case, dict) or not isinstance(result, dict):
        return {"status": "fail", "problems": ["case and result roots must be objects"]}, False
    if result.get("case_id") != case.get("case_id"):
        problems.append("case_id mismatch")
    contract = case.get("output_contract", {})
    if result.get("output_contract") != contract:
        problems.append("verbatim output_contract was not preserved")
    keys = contract_keys(contract)
    missing = [k for k in keys if k not in result and k != "case_id"]
    if missing:
        problems.append(f"Missing original output_contract fields: {missing}")
    placeholders = [k for k in keys if k != "case_id" and result.get(k) is None]
    if sorted(placeholders) != sorted(result.get("placeholder_fields", [])):
        problems.append(f"placeholder_fields must exactly declare null original fields: {placeholders}")
    if result.get("status") not in ("partial", "complete", "failed"):
        problems.append("status must be partial, complete, or failed")
    if result.get("status") == "complete" and placeholders:
        problems.append(f"Complete result has null contract fields: {placeholders}")
    root = output_root.resolve()
    for item in result.get("artifacts", []):
        path = Path(item.get("path", ""))
        if not path.is_absolute():
            problems.append(f"Artifact path is not absolute: {path}")
            continue
        try:
            path.resolve().relative_to(root)
        except ValueError:
            problems.append(f"Artifact escapes output root: {path}")
        if not path.is_file():
            problems.append(f"Artifact missing: {path}")
        elif item.get("actual_sha256") and fx.sha256_file(path) != item["actual_sha256"]:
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
    return {"schema_version": "1.0", "tool_version": TOOL_VERSION, "status": "pass" if not problems else "fail", "case_id": result.get("case_id"), "result_status": result.get("status"), "problems": problems, "scope": "Contract/file integrity only; scientific, aesthetic and render-fidelity quality are not certified"}, not problems


# --------------------------------------------------------------------------- #
# synthetic, non-official fixture (never an organizer case or prepared answer)
# --------------------------------------------------------------------------- #
def png_bytes(width: int, height: int, bars: list[tuple[int, int, int, int, tuple[int, int, int]]]) -> bytes:
    """Deterministic RGB PNG writer (stdlib only) for synthetic test figures."""
    import struct
    import zlib
    rows = []
    for y in range(height):
        row = bytearray([0])
        for x in range(width):
            color = (255, 255, 255)
            if x < 3 or y < 3 or x >= width - 3 or y >= height - 3:
                color = (60, 60, 60)
            for bx, by, bw, bh, rgb in bars:
                if bx <= x < bx + bw and by <= y < by + bh:
                    color = rgb
            row.extend(color)
        rows.append(bytes(row))
    def chunk(tag: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b"")


def make_fixture(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir).resolve()
    skill_root = Path(__file__).resolve().parents[1]
    try:
        out_dir.relative_to(skill_root)
        raise SkillError("E_FIXTURE_LOCATION", "Fixtures must be generated outside the submission directory")
    except ValueError:
        pass
    if out_dir.exists() and any(out_dir.iterdir()):
        raise SkillError("E_OUTPUT_EXISTS", f"Fixture directory must be new or empty: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        from pptx import Presentation  # type: ignore
        from pptx.util import Inches, Pt  # type: ignore
    except ImportError as exc:
        raise SkillError("E_FIXTURE_DEPENDENCY", f"Fixture generation needs python-pptx (inspection/build/render themselves do not): {exc}", "tool_failure", 3)

    # 1. actual template with its own theme, layouts and footer placeholders
    prs = Presentation()
    prs.slide_width = fx.emu_from_inches(13.333)
    prs.slide_height = fx.emu_from_inches(7.5)
    sample = prs.slides.add_slide(prs.slide_layouts[1])
    sample.shapes.title.text = "TEMPLATE SAMPLE SLIDE — removed by create mode"
    template_raw = out_dir / "template.pptx"
    prs.save(str(template_raw))
    pkg = Package(template_raw)
    theme_part = sorted(n for n in pkg.parts if n.startswith("ppt/theme/"))[0]
    theme = pkg.root(theme_part)
    scheme = theme.find(".//" + qn("a:clrScheme"))
    palette = {"dk1": "101828", "lt1": "FFFFFF", "dk2": "1F3864", "lt2": "F2F5FA", "accent1": "1F4E79", "accent2": "2E7D32", "accent3": "8C5A00", "accent4": "6B21A8", "accent5": "0F766E", "accent6": "9F1239", "hlink": "1F4E79", "folHlink": "6B21A8"}
    for child in list(scheme):
        name = child.tag.split("}")[-1]
        for node in list(child):
            child.remove(node)
        ET.SubElement(child, qn("a:srgbClr"), {"val": palette.get(name, "1F4E79")})
    for role, latin, ea in (("majorFont", "Georgia", "SimSun"), ("minorFont", "Calibri", "Microsoft YaHei")):
        node = theme.find(".//" + qn("a:" + role))
        for kind, value in (("latin", latin), ("ea", ea), ("cs", "Calibri")):
            item = node.find(qn("a:" + kind))
            if item is None:
                item = ET.SubElement(node, qn("a:" + kind))
            item.set("typeface", value)
    pkg.write_part(theme_part, roundtrip_part(pkg.parts[theme_part], theme))
    rename = {0: "Academic Title", 1: "Academic Body", 2: "Academic Section", 3: "Academic Two Column", 5: "Academic Title Only", 7: "Academic Caption Body", 8: "Academic Figure"}
    for index, layout in enumerate(sorted([n for n in pkg.parts if re.fullmatch(r"ppt/slideLayouts/slideLayout\d+\.xml", n)], key=lambda n: int(re.search(r"(\d+)", n).group(1)))):
        root = pkg.root(layout)
        csld = root.find(qn("p:cSld"))
        if index in rename and csld is not None:
            csld.set("name", rename[index])
        for shape in sp_tree(root):
            ph = ph_of(shape)
            if ph and ph["type"] == "ftr":
                body = txbody_of(shape)
                clear_paragraphs(body)
                append_paragraph(body, [{"text": "SYNTHETIC TEMPLATE FOOTER — NOT AN OFFICIAL TEMPLATE"}], level=1)
        pkg.write_part(layout, roundtrip_part(pkg.parts[layout], root))
    pkg.path = template_raw
    blob = out_dir / "template-themed.pptx"
    pkg.save(blob)
    blob.replace(template_raw)

    # 2. actual starting deck on a DIFFERENT (old) theme, 5 slides
    old = Presentation()
    old.slide_width = fx.emu_from_inches(10.0)
    old.slide_height = fx.emu_from_inches(7.5)
    figure = out_dir / "synthetic-figure.png"
    figure.write_bytes(png_bytes(320, 200, [(40, 60, 70, 110, (31, 78, 121)), (150, 30, 70, 140, (46, 125, 50))]))
    titles = ["Synthetic study of a made-up adapter", "Synthetic method", "Synthetic result", "Synthetic old appendix", "Synthetic table notes"]
    for index, title in enumerate(titles):
        layout = old.slide_layouts[1] if index != 0 else old.slide_layouts[0]
        slide = old.slides.add_slide(layout)
        slide.shapes.title.text = title
        body = next((s for s in slide.placeholders if s.placeholder_format.idx == 1), None)
        if body is not None:
            body.text = "Synthetic statement with 42% and 7.5 mM, both traceable to the toy source."
            if index == 2:
                body.text = "Synthetic result mentions Figure 1 and 42%."
            for paragraph in body.text_frame.paragraphs:
                for run in paragraph.runs:
                    run.font.size = Pt(11 if index == 4 else 20)
                    run.font.name = "Comic Sans MS"
        if index == 2:
            slide.shapes.add_picture(str(figure), Inches(5.4), Inches(2.0), width=Inches(3.6), height=Inches(3.0))
        if index == 3:
            slide.notes_slide.notes_text_frame.text = "Synthetic appendix note that must survive adaptation verbatim."
    starting = out_dir / "starting-deck.pptx"
    old.save(str(starting))
    oldpkg = Package(starting)
    old_theme_part = sorted(n for n in oldpkg.parts if n.startswith("ppt/theme/"))[0]
    old_theme = oldpkg.root(old_theme_part)
    old_scheme = old_theme.find(".//" + qn("a:clrScheme"))
    for child in list(old_scheme):
        name = child.tag.split("}")[-1]
        for node in list(child):
            child.remove(node)
        ET.SubElement(child, qn("a:srgbClr"), {"val": "C00000" if name == "accent1" else "404040" if name.startswith("dk") else "FFFFFF"})
    oldpkg.write_part(old_theme_part, roundtrip_part(oldpkg.parts[old_theme_part], old_theme))
    themed = out_dir / "starting-old.pptx"
    oldpkg.path = starting
    oldpkg.save(themed)
    themed.replace(starting)

    source_md = out_dir / "synthetic-source.md"
    source_md.write_text(
        "# SYNTHETIC toy source — not a paper, not an official case\n\n"
        "## 1 Method\n"
        "The synthetic adapter maps every source slide onto an existing template layout.\n"
        "The toy method uses 7.5 mM of an imaginary buffer.\n\n"
        "## 2 Results\n"
        "Figure 1 shows two synthetic bars.\n"
        "The synthetic improvement is 42% in this invented example.\n"
        "No real experiment, measurement, or scientific claim is present here.\n",
        encoding="utf-8",
    )
    case = {
        "case_id": "synthetic-template-adapter-001",
        "synthetic": True,
        "official_case": False,
        "output_contract": {"editable_pptx": {"type": "file"}, "rendered_pdf": {"type": "file"}, "previews": {"type": "list"}, "evidence_map": {"type": "file"}, "structural_audit": {"type": "file"}, "original_pptx": {"type": "file"}, "status": {"type": "string"}},
    }
    write_json(out_dir / "synthetic_case.json", case)
    evidence = [
        {"id": "e-method", "source_id": "toy", "locator": {"lines": "4-5", "section": "1 Method"}, "source_text": "The synthetic adapter maps every source slide onto an existing template layout. The toy method uses 7.5 mM of an imaginary buffer.", "strength": "direct"},
        {"id": "e-result", "source_id": "toy", "locator": {"lines": "7-9", "section": "2 Results", "figure": "Figure 1"}, "source_text": "Figure 1 shows two synthetic bars. The synthetic improvement is 42% in this invented example.", "strength": "direct"},
    ]
    plan = {
        "schema_version": "1.0",
        "case_id": case["case_id"],
        "synthetic": True,
        "mode": "adapt",
        "template": {"path": "template.pptx"},
        "starting_deck": {"path": "starting-deck.pptx"},
        "sources": [{"id": "toy", "path": "synthetic-source.md", "kind": "md"}],
        "typography": {"title_pt": 28, "subtitle_pt": 20, "body_pt": 18, "caption_pt": 12, "footer_pt": 10},
        "constraints": {"min_title_pt": 20, "min_body_pt": 14, "max_bullets_per_slide": 8, "forbid_autofit_shrink": True},
        "expected": {"final_slide_count": 5},
        "layout_map": [
            {"slide_id": "s01-title", "layout": {"name": "Academic Title"}, "reason": "title slide needs the template's ctrTitle+subTitle inheritance"},
            {"slide_id": "s02-method", "layout": {"name": "Academic Body"}, "reason": "single body of prose maps to the standard title+object layout"},
            {"slide_id": "s03-result", "layout": {"name": "Academic Figure"}, "reason": "result slide carries a source picture, so the picture+caption layout is the documented readable choice"},
            {"slide_id": "s05-notes", "layout": {"name": "Academic Body"}, "reason": "body-heavy synthetic notes page; typography is normalized instead of shrinking 11pt text"},
        ],
        "slides": [
            {"slide_id": "s01-title", "action": "adapt", "target_slide": 1, "role": "title", "layout": {"name": "Academic Title"}, "title": {"text": "Synthetic study of a made-up adapter", "evidence_ids": ["e-method"]}, "format": {"strip_theme_overrides": True}, "evidence": evidence, "notes": "Synthetic title page."},
            {"slide_id": "s02-method", "action": "adapt", "target_slide": 2, "role": "content", "layout": {"name": "Academic Body"}, "bullets": [{"text": "The synthetic adapter maps every source slide onto an existing template layout.", "level": 0, "evidence_ids": ["e-method"]}, {"text": "The toy method uses 7.5 mM of an imaginary buffer.", "level": 0, "evidence_ids": ["e-method"]}], "evidence": evidence, "notes": "Synthetic method page."},
            {"slide_id": "s03-result", "action": "adapt", "target_slide": 3, "role": "figure", "layout": {"name": "Academic Figure"}, "bullets": [{"text": "Figure 1: the synthetic improvement is 42% in this invented example.", "level": 0, "evidence_ids": ["e-result"]}], "figures": [{"replace_shape_id": 4, "source_image": {"path": "synthetic-figure.png"}, "caption": "Figure 1 — two synthetic bars (toy fixture).", "alt_text": "Two synthetic bars", "fit": "contain", "bounds_inches": {"x": 1.9601, "y": 0.6701, "width": 6.0, "height": 4.5}, "evidence_ids": ["e-result"]}], "evidence": evidence, "notes": "Synthetic result page; aspect ratio must be preserved."},
            # Source slide 4 is deliberately unlisted: build must retain its
            # content/notes/media, auto-map the layout, and record uncertainty.
            {"slide_id": "s05-notes", "action": "adapt", "target_slide": 5, "role": "content", "layout": {"name": "Academic Body"}, "format": {"sizes": {"body": 18}, "strip_theme_overrides": True}, "evidence": evidence, "notes": "Synthetic typography normalization page."},
        ],
        "conflicts": [{"kind": "slide_size", "detail": "starting deck is 10x7.5in while the template is 13.333x7.5in", "resolution": "import into the template package and scale imported shape geometry once by the recorded EMU ratio", "readable_alternative": "retain source text and contain-fit the figure inside the actual picture placeholder; audit every page rather than shrinking text", "reason": "master/layout/theme inheritance must come from the actual template, not from repainting the old deck"}],
    }
    template_sha = fx.sha256_file(template_raw)
    starting_sha = fx.sha256_file(starting)
    source_sha = fx.sha256_file(source_md)
    starting_inspection = fx.inspect_deck(starting, pixels=False)
    plan["template"]["sha256"] = template_sha
    plan["starting_deck"]["sha256"] = starting_sha
    plan["sources"][0]["sha256"] = source_sha
    for planned in plan["slides"]:
        target = planned.get("target_slide")
        if not isinstance(target, int):
            continue
        actual = starting_inspection["slides"][target - 1]
        planned["base_preconditions"] = {
            "slide_sha256": actual["sha256"],
            "shape_sha256": {str(shape["shape_id"]): shape["shape_sha256"] for shape in actual.get("shapes", [])},
        }
        if actual.get("notes_sha256") is not None:
            planned["base_preconditions"]["notes_sha256"] = actual["notes_sha256"]
    write_json(out_dir / "synthetic_plan.json", plan)
    create_plan = {
        "schema_version": "1.0",
        "case_id": case["case_id"],
        "synthetic": True,
        "mode": "create",
        "template": {"path": "template.pptx"},
        "sources": [{"id": "toy", "path": "synthetic-source.md", "kind": "md"}],
        "typography": {"title_pt": 28, "subtitle_pt": 20, "body_pt": 18, "caption_pt": 12},
        "constraints": {"min_title_pt": 20, "min_body_pt": 14, "forbid_autofit_shrink": True},
        "expected": {"final_slide_count": 2},
        "layout_map": [{"slide_id": "c01", "layout": {"name": "Academic Title"}, "reason": "title layout"}, {"slide_id": "c02", "layout": {"name": "Academic Body"}, "reason": "two source bullets fit a standard body"}],
        "slides": [
            {"slide_id": "c01", "action": "create", "role": "title", "layout": {"name": "Academic Title"}, "title": {"text": "Synthetic create-mode title", "evidence_ids": ["e-method"]}, "subtitle": "Toy fixture only", "evidence": evidence, "notes": "Synthetic created title."},
            {"slide_id": "c02", "action": "create", "role": "content", "layout": {"name": "Academic Body"}, "title": {"text": "Synthetic method", "evidence_ids": ["e-method"]}, "bullets": [{"text": "The synthetic adapter maps every source slide onto an existing template layout.", "level": 0, "evidence_ids": ["e-method"]}, {"text": "The toy method uses 7.5 mM of an imaginary buffer.", "level": 0, "evidence_ids": ["e-method"]}], "evidence": evidence, "notes": "Synthetic created body."},
        ],
    }
    create_plan["template"]["sha256"] = template_sha
    create_plan["sources"][0]["sha256"] = source_sha
    write_json(out_dir / "synthetic_create_plan.json", create_plan)
    print(json.dumps({"fixture": str(out_dir), "template": str(template_raw), "starting_deck": str(starting), "synthetic": True, "official_case": False}, ensure_ascii=False))
    return 0


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="template_adapter.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, help_text: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, help=help_text, description=help_text)

    p = add("detect", "Report detected libraries, renderers and font-inventory capability")
    p.add_argument("--output")

    p = add("inspect", "Deep PPTX/ZIP inspection: masters, layouts, placeholders, theme, media, notes")
    p.add_argument("--pptx", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--no-pixels", action="store_true")

    p = add("fingerprint", "Compute template/deck fingerprints without full inspection dump")
    p.add_argument("--pptx", required=True)
    p.add_argument("--output")

    p = add("compare", "Compare template/deck fingerprints and used master/layout/theme parts")
    p.add_argument("--before", required=True)
    p.add_argument("--after", required=True)
    p.add_argument("--output", required=True)

    p = add("map-layouts", "Rank existing template layouts for each planned slide and record reasons")
    p.add_argument("--plan", required=True)
    p.add_argument("--root")
    p.add_argument("--output", required=True)

    p = add("validate", "Validate plan, sources, evidence, layout mappings and format constraints")
    p.add_argument("--plan", required=True)
    p.add_argument("--root")
    p.add_argument("--output", required=True)
    p.add_argument("--verify-quotes", action="store_true")
    p.add_argument("--strict", action="store_true")

    p = add("build", "Actually create from the template or adapt the whole starting deck (direct OOXML)")
    p.add_argument("--plan", required=True)
    p.add_argument("--root")
    p.add_argument("--output", required=True)
    p.add_argument("--evidence-map", required=True)
    p.add_argument("--audit", required=True)
    p.add_argument("--run-record", required=True)
    p.add_argument("--original-copy")
    p.add_argument("--verify-quotes", action="store_true")
    p.add_argument("--strict", action="store_true")
    p.add_argument("--reviewed", action="store_true")

    p = add("audit", "Re-audit an existing output PPTX against the actual template and plan")
    p.add_argument("--pptx", required=True)
    p.add_argument("--plan", required=True)
    p.add_argument("--root")
    p.add_argument("--output", required=True)
    p.add_argument("--verify-quotes", action="store_true")

    p = add("render", "Real PPTX->PDF export and PDF->per-page PNG previews (no fabricated previews)")
    p.add_argument("--pptx", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--run-record", required=True)
    p.add_argument("--case-id")
    p.add_argument("--renderer", default="auto", choices=["auto", "libreoffice", "powerpoint"])
    p.add_argument("--renderer-path")
    p.add_argument("--preview-engine", default="auto", choices=["auto", "pymupdf", "pdftoppm"])
    p.add_argument("--dpi", type=int, default=144)
    p.add_argument("--timeout", type=int, default=180)

    p = add("init-result", "Write an honest partial result.json preserving case_id and every contract field")
    p.add_argument("--case", required=True)
    p.add_argument("--task")
    p.add_argument("--output", required=True)
    p.add_argument("--update", action="store_true")

    p = add("finalize-result", "Merge actual build/render runs, bind artifacts, record honest status")
    p.add_argument("--case", required=True)
    p.add_argument("--result", required=True)
    p.add_argument("--run", action="append")
    p.add_argument("--status", required=True, choices=["partial", "complete", "failed"])
    p.add_argument("--reviewed", action="store_true")
    p.add_argument("--review-note")
    p.add_argument("--note", action="append")
    p.add_argument("--uncertainty", action="append")

    p = add("check-result", "Verify result.json against case.json and the real artifact files")
    p.add_argument("--case", required=True)
    p.add_argument("--result", required=True)
    p.add_argument("--output-root", required=True)
    p.add_argument("--report")

    p = add("make-fixture", "Generate a SYNTHETIC non-official template/starting deck/source outside the package")
    p.add_argument("--out-dir", required=True)

    p = add("selftest", "Run realistic synthetic whole-deck adaptation plus failure cases in a temp dir")
    p.add_argument("--out-dir", required=True)
    p.add_argument("--render", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    command = args.command
    if command == "detect":
        info = tool_versions()
        info["font_inventory"] = {k: v for k, v in fx.font_families().items() if k != "families"}
        info["font_family_count"] = len(fx.font_families().get("families") or [])
        text = json.dumps(info, ensure_ascii=False, indent=2)
        if args.output:
            Path(args.output).write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0
    if command == "inspect":
        report = fx.inspect_deck(args.pptx, pixels=not args.no_pixels)
        report["layout_catalog"] = layout_catalog(report)
        report["font_inventory"] = {k: v for k, v in fx.font_families().items() if k != "families"}
        write_json(Path(args.output), report)
        print(json.dumps({"output": args.output, "slides": report["slide_count"], "layouts": len(report["layouts"]), "masters": len(report["masters"]), "template_fingerprint": report["template_fingerprint"]}, ensure_ascii=False))
        return 0
    if command == "fingerprint":
        report = fx.inspect_deck(args.pptx, pixels=False)
        out = {"path": report["path"], "sha256": report["sha256"], "slide_count": report["slide_count"], "slide_size_emu": report["slide_size_emu"], "template_fingerprint": report["template_fingerprint"], "deck_fingerprint": report["deck_fingerprint"], "used_layout_parts": report["used_layout_parts"], "used_master_parts": report["used_master_parts"], "used_theme_parts": report["used_theme_parts"], "layout_names": sorted({l["name"] for l in report["layouts"].values()}), "themes": {k: {"colors": v["colors"], "fonts": v["fonts"], "sha256": v["sha256"]} for k, v in report["themes"].items()}}
        text = json.dumps(out, ensure_ascii=False, indent=2)
        if args.output:
            Path(args.output).write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0
    if command == "compare":
        before = fx.inspect_deck(args.before, pixels=False)
        after = fx.inspect_deck(args.after, pixels=False)
        report = fx.compare_template_fingerprints(before, after)
        report["status"] = "pass" if report["template_fingerprint_equal"] else "fail"
        write_json(Path(args.output), report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["status"] == "pass" else 5
    if command in ("map-layouts", "validate"):
        report, context = validate_plan(Path(args.plan).resolve(), Path(args.root).resolve() if args.root else None, verify_quotes=getattr(args, "verify_quotes", False), strict=getattr(args, "strict", False))
        if command == "validate":
            write_json(Path(args.output), report)
            print(json.dumps({"status": report["status"], "errors": report["error_count"], "warnings": report["warning_count"], "failure_codes": report.get("failure_codes", []), "output": args.output}, ensure_ascii=False))
            return 0 if report["status"] == "pass" else 2
        require_valid(report)
        mappings = []
        for slide in context["plan"].get("slides", []) or []:
            if slide.get("action") not in CONTENT_ACTIONS:
                continue
            candidates = layout_candidates(context, slide)
            chosen = next((c for c in candidates if slide.get("layout") and (slide["layout"].get("name") == c["layout"]["name"] or slide["layout"].get("part") == c["layout"]["part"])), candidates[0] if candidates else None)
            mappings.append({"slide_id": slide["slide_id"], "role": slide.get("role"), "requested": slide.get("layout"), "recommended": chosen["layout"] if chosen else None, "score": chosen["score"] if chosen else None, "reason": f"{'; '.join(chosen['reasons'])}" if chosen else "no candidate layout", "alternatives": [{"layout": c["layout"], "score": c["score"], "reasons": c["reasons"]} for c in candidates]})
        out = {"schema": "template-adapter-layout-map-1.0", "case_id": context["plan"].get("case_id"), "template_fingerprint": context["inspection"].get("template_fingerprint"), "mappings": mappings, "note": "Copy the recommended mapping into layout_map and add a human/agent reason. These are deterministic candidate scores, not aesthetic certification."}
        write_json(Path(args.output), out)
        print(json.dumps({"output": args.output, "mapped": len(mappings)}, ensure_ascii=False))
        return 0
    if command == "build":
        report, context = validate_plan(Path(args.plan).resolve(), Path(args.root).resolve() if args.root else None, verify_quotes=args.verify_quotes, strict=args.strict)
        require_valid(report)
        record = build_deck(context, Path(args.output), evidence_map=Path(args.evidence_map), audit_path=Path(args.audit), run_record=Path(args.run_record), copy_original=Path(args.original_copy) if args.original_copy else None, reviewed=args.reviewed)
        print(json.dumps({"pptx": record["pptx"]["path"], "status": record["status"], "slides": record["pptx"]["slide_count"], "template_fingerprint_preserved": record["template_fingerprint_preserved"], "audit": record["audit_summary"]}, ensure_ascii=False))
        return 0 if record["status"] == "complete" else 5
    if command == "audit":
        report, context = validate_plan(Path(args.plan).resolve(), Path(args.root).resolve() if args.root else None, verify_quotes=args.verify_quotes, strict=False)
        final = fx.inspect_deck(args.pptx, pixels=True)
        context["build_operations"] = []
        audit = audit_deck(Path(args.pptx).resolve(), context, final)
        write_json(Path(args.output), audit)
        print(json.dumps({"status": audit["status"], "errors": audit["error_count"], "warnings": audit["warning_count"], "output": args.output}, ensure_ascii=False))
        return 0 if audit["status"] == "pass" else 5
    if command == "render":
        return render_deck(args)
    if command == "init-result":
        case_path = Path(args.case).resolve()
        case = load_json(case_path)
        output = Path(args.output).resolve()
        if output.exists() and not args.update:
            raise SkillError("E_OUTPUT_EXISTS", f"result.json already exists; use --update only to merge newly missing contract fields: {output}")
        fresh = initial_result(case, case_path, Path(args.task).resolve() if args.task else None)
        if args.update and output.exists():
            existing = load_json(output)
            merged = dict(existing)
            for key in fresh:
                merged.setdefault(key, fresh[key])
            for key in contract_keys(case.get("output_contract", {})):
                if key != "case_id" and key not in merged:
                    merged[key] = None
            merged["output_contract"] = copy.deepcopy(case.get("output_contract", {}))
            merged["placeholder_fields"] = [k for k in contract_keys(case.get("output_contract", {})) if k != "case_id" and merged.get(k) is None]
            fresh = merged
        write_json(output, fresh)
        print(json.dumps({"result": str(output), "status": fresh["status"], "placeholder_fields": fresh["placeholder_fields"]}, ensure_ascii=False))
        return 0
    if command == "finalize-result":
        return finalize_result(args)
    if command == "check-result":
        report, ok = check_result(Path(args.case).resolve(), Path(args.result).resolve(), Path(args.output_root).resolve())
        if args.report:
            write_json(Path(args.report), report)
        print(json.dumps(report, ensure_ascii=False))
        return 0 if ok else 5
    if command == "make-fixture":
        return make_fixture(args)
    if command == "selftest":
        return run_selftest(args)


# --------------------------------------------------------------------------- #
# self-test: real synthetic whole-deck adaptation plus actionable failure cases
# --------------------------------------------------------------------------- #
def _invoke(argv: list[str]) -> tuple[int, Any]:
    """Invoke the CLI in-process, capturing its JSON stdout/stderr."""
    import contextlib
    import io
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, {"stdout": out.getvalue(), "stderr": err.getvalue()}
    except SystemExit as exc:
        return int(exc.code or 0), {"stdout": out.getvalue(), "stderr": err.getvalue()}
    except SkillError as exc:
        payload = json.dumps({"error": exc.code, "category": exc.category, "message": str(exc), "exit_code": exc.exit_code}, ensure_ascii=False)
        return exc.exit_code, {"stdout": out.getvalue(), "stderr": err.getvalue() + payload}
    except Exception as exc:
        payload = json.dumps({"error": "E_UNEXPECTED_TEST_EXCEPTION", "type": type(exc).__name__, "message": str(exc)}, ensure_ascii=False)
        return 99, {"stdout": out.getvalue(), "stderr": err.getvalue() + payload}


def run_selftest(args: argparse.Namespace) -> int:
    root = Path(args.out_dir).resolve()
    if root.exists() and any(root.iterdir()):
        raise SkillError("E_OUTPUT_EXISTS", f"Self-test directory must be new/empty: {root}")
    fixture = root / "fixture"
    work = root / "work"
    output = root / "output"
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []

    def record(name: str, ok: bool, detail: Any) -> None:
        results.append({"test": name, "passed": bool(ok), "detail": detail})

    code, log = _invoke(["make-fixture", "--out-dir", str(fixture)])
    record("fixture_generated", code == 0, log)
    if code != 0:
        write_json(root / "selftest-report.json", {"passed": False, "results": results})
        return 1
    template = fixture / "template.pptx"
    starting = fixture / "starting-deck.pptx"
    plan = fixture / "synthetic_plan.json"
    case = fixture / "synthetic_case.json"
    code, log = _invoke(["inspect", "--pptx", str(template), "--output", str(work / "template.json")])
    inspection = load_json(work / "template.json") if (work / "template.json").is_file() else {}
    record("inspect_template", code == 0 and len(inspection.get("layouts", {})) >= 5, {"code": code, "layouts": len(inspection.get("layouts", {})), "slide_size_inches": inspection.get("slide_size_inches")})
    sparse_pic = ET.fromstring(f'<p:pic xmlns:p="{fx.P}" xmlns:a="{fx.A}"><p:blipFill><a:blip/></p:blipFill></p:pic>')
    try:
        insert_crop(sparse_pic, {"l": 0.1, "r": 0.1, "t": 0.0, "b": 0.0})
        sparse_ok = sparse_pic.find(qn("p:blipFill") + "/" + qn("a:srcRect")) is not None and sparse_pic.find(qn("p:blipFill") + "/" + qn("a:stretch")) is None
        sparse_detail = ET.tostring(sparse_pic, encoding="unicode")
    except Exception as exc:
        sparse_ok, sparse_detail = False, str(exc)
    record("crop_without_stretch_preserves_valid_sparse_xml", sparse_ok, sparse_detail)
    poppler_dir = work / "poppler-order"
    poppler_dir.mkdir(exist_ok=True)
    for name in ("slide-10.png", "slide-2.png", "slide-1.png"):
        (poppler_dir / name).write_bytes(b"")  # filename-only unit fixture; never rendered or delivered
    ordered_names = [p.name for p in page_numbered_pngs(poppler_dir)]
    record("poppler_preview_names_use_numeric_page_order", ordered_names == ["slide-1.png", "slide-2.png", "slide-10.png"], ordered_names)
    code, log = _invoke(["validate", "--plan", str(plan), "--output", str(work / "validation.json"), "--verify-quotes", "--strict"])
    record("validate_adapt_plan", code == 0, log)
    code, log = _invoke(["map-layouts", "--plan", str(plan), "--output", str(work / "layout-map.json")])
    mapping = load_json(work / "layout-map.json") if (work / "layout-map.json").is_file() else {}
    record("map_layouts_all_slides", code == 0 and len(mapping.get("mappings", [])) == 4, {"code": code, "mapped": len(mapping.get("mappings", []))})
    code, log = _invoke([
        "build", "--plan", str(plan), "--output", str(output / "adapted-v1.pptx"),
        "--evidence-map", str(output / "evidence-map-v1.json"), "--audit", str(output / "audit-v1.json"),
        "--run-record", str(output / "build-v1.json"), "--original-copy", str(output / "original-v1.pptx"),
        "--verify-quotes", "--strict",
    ])
    record("build_whole_deck_adaptation", code == 0, log)
    code, log = _invoke([
        "build", "--plan", str(plan), "--output", str(output / "must-not-exist-no-original.pptx"),
        "--evidence-map", str(output / "must-not-exist-no-original-evidence.json"), "--audit", str(output / "must-not-exist-no-original-audit.json"),
        "--run-record", str(output / "must-not-exist-no-original-build.json"), "--verify-quotes", "--strict",
    ])
    record("adapt_without_original_copy_fails_before_output", code != 0 and not (output / "must-not-exist-no-original.pptx").exists() and "E_ORIGINAL_COPY" in str(log), log)
    adapted = output / "adapted-v1.pptx"
    if adapted.is_file():
        before = fx.inspect_deck(starting, pixels=True)
        after = fx.inspect_deck(adapted, pixels=True)
        record("slide_count_preserved", after["slide_count"] == 5, {"before": before["slide_count"], "after": after["slide_count"]})
        record("template_masters_layouts_theme_inherited", after["template_fingerprint"] == inspection["template_fingerprint"], {"template": inspection["template_fingerprint"], "after": after["template_fingerprint"]})
        record("all_slides_use_template_layouts", all(s["layout_part"] in inspection["layouts"] for s in after["slides"]), [s["layout_name"] for s in after["slides"]])
        record("slide_size_matches_template", after["slide_size_emu"] == inspection["slide_size_emu"], after["slide_size_emu"])
        record("presentation_and_shape_ids_stable", [s["presentation_id"] for s in after["slides"]] == [s["presentation_id"] for s in before["slides"]] and all(set(b["shape_ids"]).issubset(set(a["shape_ids"])) and len(a["shape_ids"]) == len(set(a["shape_ids"])) for a, b in zip(after["slides"], before["slides"])), {"before": [s["presentation_id"] for s in before["slides"]], "after": [s["presentation_id"] for s in after["slides"]]})
        record("original_copy_byte_identical", fx.sha256_file(output / "original-v1.pptx") == fx.sha256_file(starting), fx.sha256_file(output / "original-v1.pptx"))
        appendix_before = before["slides"][3]
        appendix_after = after["slides"][3]
        appendix_after_by_id = {s.get("shape_id"): s for s in appendix_after["shapes"]}
        same_text = all((appendix_after_by_id.get(s.get("shape_id")) or {}).get("text") == s.get("text") for s in appendix_before["shapes"])
        record("unaddressed_appendix_preserved", same_text and norm(appendix_before.get("notes_text") or "") == norm(appendix_after.get("notes_text") or ""), {"same_text": same_text, "notes_after": appendix_after.get("notes_text"), "added_template_shape_ids": sorted(set(appendix_after["shape_ids"]) - set(appendix_before["shape_ids"]))})
        pictures = [s for slide in after["slides"] for s in slide["shapes"] if s.get("element") == "pic"]
        aspect_ok = all(
            p.get("image", {}).get("width_px") and abs(p["image"]["width_px"] / p["image"]["height_px"] - p["bounds_emu"]["inches"]["cx"] / p["bounds_emu"]["inches"]["cy"]) / (p["image"]["width_px"] / p["image"]["height_px"]) < 0.02
            for p in pictures if p.get("bounds_emu")
        )
        record("pictures_not_stretched", bool(pictures) and aspect_ok, [{"native": [p["image"].get("width_px"), p["image"].get("height_px")], "bounds": p.get("bounds_emu", {}).get("inches")} for p in pictures])
        normalized = after["slides"][4]
        tokens = [r.get("latin") for s in normalized["shapes"] for r in s.get("runs", []) if r.get("latin")]
        sizes = [r.get("size_pt") for s in normalized["shapes"] for r in s.get("runs", []) if r.get("size_pt")]
        record("old_theme_typography_normalized", "Comic Sans MS" not in tokens and all(v >= 18 for v in sizes if v), {"tokens": tokens, "sizes": sizes})
        audit = load_json(output / "audit-v1.json")
        record("audit_every_page", len(audit["pages"]) == 5 and audit["status"] == "pass", {"status": audit["status"], "errors": audit["error_count"], "warnings": [i["code"] for i in audit["issues"] if i["severity"] == "warning"]})
        record("unlisted_slide_uses_horizontal_layout", after["slides"][3]["layout_name"] == "Academic Body" and not any(i["code"] == "E_TEXT_DIRECTION_MISMATCH" for i in audit["issues"]), after["slides"][3]["layout_name"])
        record("template_footer_inheritance_on_every_slide", all(any((sh.get("placeholder") or {}).get("type") == "ftr" for sh in s["shapes"]) and any((sh.get("placeholder") or {}).get("type") == "sldNum" for sh in s["shapes"]) for s in after["slides"]), [{"slide": s["position"], "placeholders": [(sh.get("placeholder") or {}).get("type") for sh in s["shapes"] if sh.get("placeholder")]} for s in after["slides"]])
        record("old_theme_residual_detected_on_retained_slide", any(i["code"] == "W_OFF_THEME_FONT" and i.get("slide") == 4 for i in audit["issues"]), [i for i in audit["issues"] if i["code"] in ("W_OFF_THEME_FONT", "W_AUTOFIT_SHRINK")])
    code, log = _invoke(["build", "--plan", str(fixture / "synthetic_create_plan.json"), "--output", str(output / "created-v1.pptx"), "--evidence-map", str(output / "create-evidence.json"), "--audit", str(output / "create-audit.json"), "--run-record", str(output / "create-build.json"), "--verify-quotes", "--strict"])
    record("build_from_template_create_mode", code == 0, log)
    if (output / "created-v1.pptx").is_file():
        created = fx.inspect_deck(output / "created-v1.pptx", pixels=False)
        record("create_mode_inherits_template", created["template_fingerprint"] == inspection["template_fingerprint"] and created["slide_count"] == 2, {"slides": created["slide_count"], "layouts": [s["layout_name"] for s in created["slides"]]})
        record("template_sample_slide_removed", all("TEMPLATE SAMPLE" not in (s.get("text") or "") for slide in created["slides"] for s in slide["shapes"]), True)
    code, log = _invoke(["init-result", "--case", str(case), "--output", str(output / "result.json")])
    record("init_partial_result", code == 0 and (output / "result.json").is_file(), log)
    code, log = _invoke(["check-result", "--case", str(case), "--result", str(output / "result.json"), "--output-root", str(output)])
    record("partial_result_passes_contract_check", code == 0, log)
    code, log = _invoke(["finalize-result", "--case", str(case), "--result", str(output / "result.json"), "--run", str(output / "build-v1.json"), "--status", "complete"])
    record("complete_blocked_without_render_and_review", code != 0 and load_json(output / "result.json")["status"] == "partial", log)
    if args.render:
        code, log = _invoke(["render", "--pptx", str(adapted), "--out-dir", str(output / "render-v1"), "--run-record", str(output / "render-v1.json"), "--case-id", "synthetic-template-adapter-001", "--dpi", "96"])
        record("real_pdf_and_png_previews", code == 0, log)
        if (output / "render-v1").is_dir():
            pngs = sorted((output / "render-v1").glob("slide-*.png"))
            record("one_png_per_slide", len(pngs) == 5, [p.name for p in pngs])
    # --- meaningful failure cases ------------------------------------------- #
    bad = load_json(plan)
    bad["template"]["path"] = "does-not-exist.pptx"
    write_json(work / "bad-template-plan.json", bad)
    code, log = _invoke(["validate", "--plan", str(work / "bad-template-plan.json"), "--root", str(fixture), "--output", str(work / "bad-template.json")])
    record("missing_template_fails_actionably", code != 0 and "E_TEMPLATE_MISSING" in str(log), log)
    bad = load_json(plan)
    bad["slides"][0]["layout"] = {"name": "No Such Layout"}
    bad["layout_map"][0]["layout"] = {"name": "No Such Layout"}
    write_json(work / "bad-layout-plan.json", bad)
    code, log = _invoke(["validate", "--plan", str(work / "bad-layout-plan.json"), "--root", str(fixture), "--output", str(work / "bad-layout.json")])
    record("nonexistent_layout_rejected", code != 0 and "E_LAYOUT" in str(log), log)
    bad = load_json(plan)
    bad["slides"][1]["bullets"][0]["text"] = "Fabricated claim citing Figure 99 and 42%."
    write_json(work / "bad-reference-plan.json", bad)
    code, log = _invoke(["validate", "--plan", str(work / "bad-reference-plan.json"), "--root", str(fixture), "--output", str(work / "bad-reference.json"), "--verify-quotes"])
    record("fabricated_figure_reference_rejected", code != 0 and "E_FIGURE_REF" in str(log), log)
    bad = load_json(plan)
    bad["slides"][2]["figures"][0]["caption"] = "Figure 99 — invented 43% synthetic change."
    write_json(work / "bad-caption-plan.json", bad)
    code, log = _invoke(["validate", "--plan", str(work / "bad-caption-plan.json"), "--root", str(fixture), "--output", str(work / "bad-caption.json"), "--verify-quotes"])
    caption_report = load_json(work / "bad-caption.json") if (work / "bad-caption.json").is_file() else {}
    caption_codes = set(caption_report.get("failure_codes", []))
    record("fabricated_figure_caption_provenance_rejected", code != 0 and {"E_FIGURE_REF", "E_NUMERIC_PROVENANCE"}.issubset(caption_codes), {"code": code, "failure_codes": sorted(caption_codes), "log": log})
    bad = load_json(plan)
    bad["slides"][1]["evidence"][0]["source_text"] = "This quote was never present in the toy source."
    write_json(work / "bad-quote-plan.json", bad)
    code, log = _invoke(["validate", "--plan", str(work / "bad-quote-plan.json"), "--root", str(fixture), "--output", str(work / "bad-quote.json"), "--verify-quotes"])
    record("unverified_quote_rejected", code != 0 and "E_QUOTE_MISMATCH" in str(log), log)
    bad = load_json(plan)
    bad["slides"][1]["format"] = {"sizes": {"body": 6}}
    write_json(work / "bad-font-plan.json", bad)
    code, log = _invoke(["validate", "--plan", str(work / "bad-font-plan.json"), "--root", str(fixture), "--output", str(work / "bad-font.json")])
    record("unreadable_font_floor_enforced", code != 0 and "E_FONT_FLOOR" in str(log), log)
    bad = load_json(plan)
    bad["slides"][1]["base_preconditions"]["slide_sha256"] = "0" * 64
    write_json(work / "stale-base-plan.json", bad)
    code, log = _invoke(["validate", "--plan", str(work / "stale-base-plan.json"), "--root", str(fixture), "--output", str(work / "stale-base.json")])
    record("stale_slide_base_hash_rejected", code != 0 and "E_BASE_PRECONDITION" in str(log), log)
    bad = load_json(plan)
    bad["sources"][0]["path"] = "missing-source.md"
    write_json(work / "missing-source-plan.json", bad)
    code, log = _invoke(["validate", "--plan", str(work / "missing-source-plan.json"), "--root", str(fixture), "--output", str(work / "missing-source.json")])
    record("missing_source_distinct_from_template_failure", code != 0 and "E_SOURCE_NOT_FOUND" in str(log), log)
    code, log = _invoke(["render", "--pptx", str(adapted), "--out-dir", str(root / "render-missing"), "--run-record", str(root / "render-missing.json"), "--renderer", "libreoffice", "--renderer-path", str(root / "no-such-renderer.exe")])
    record("missing_renderer_is_explicit_failure", code != 0 and (root / "render-missing.json").is_file(), {"code": code, "status": load_json(root / "render-missing.json").get("status") if (root / "render-missing.json").is_file() else None})
    passed = all(r["passed"] for r in results)
    report = {"tool_version": TOOL_VERSION, "passed": passed, "tests": len(results), "results": results, "root": str(root), "synthetic": True, "official_case": False, "note": "Fixtures and outputs are synthetic and outside the submission package; no organizer case, answer, score, or official deck is included."}
    write_json(root / "selftest-report.json", report)
    print(json.dumps({"passed": passed, "tests": len(results), "failed": [r["test"] for r in results if not r["passed"]], "report": str(root / "selftest-report.json")}, ensure_ascii=False))
    return 0 if passed else 1
    raise SkillError("E_COMMAND", f"Unknown command {command}")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SkillError as exc:
        print(json.dumps({"error": exc.code, "category": exc.category, "message": str(exc), "exit_code": exc.exit_code}, ensure_ascii=False), file=sys.stderr)
        sys.exit(exc.exit_code)
    except KeyboardInterrupt:
        print(json.dumps({"error": "E_INTERRUPTED", "message": "Interrupted by user or timeout"}, ensure_ascii=False), file=sys.stderr)
        sys.exit(130)
