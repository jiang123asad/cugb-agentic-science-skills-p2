#!/usr/bin/env python3
"""Export a graphical-abstract SVG to real PNG/PDF and audit actual files.

CairoSVG, Inkscape, rsvg-convert, or PyMuPDF is used only when genuinely present.
No placeholder image/PDF is created. PNG structure, CRCs, pixels, pHYs DPI and color
are checked directly. PDF single-page geometry is checked directly and cross-checked
with pdfinfo when available; font embedding is checked with pdffonts or PyMuPDF font
extraction, otherwise it remains unverified. Optional thumbnail metrics are only
observations. Technical success never certifies science or visual legibility.
"""
from __future__ import annotations

import argparse
import binascii
import hashlib
import importlib
import importlib.metadata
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
import tempfile
from typing import Any, Dict, List, Optional, Sequence, Tuple
import xml.etree.ElementTree as ET
import zlib

TOOL_VERSION = "1.1"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
FONT_NAME_RE = re.compile(r"\s+(yes|no)\s+(yes|no)\s+(yes|no)\s+\d+\s+\d+\s*$", re.IGNORECASE)


class ExportError(Exception):
    def __init__(self, code: str, message: str, kind: str = "tool_failure", exit_code: int = 4):
        super().__init__(message)
        self.code = code
        self.kind = kind
        self.exit_code = exit_code


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def sha256(data: bytes) -> str:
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


def command_output(command: List[str], timeout: int) -> Dict[str, Any]:
    try:
        completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, errors="replace", timeout=timeout, check=False)
        return {"command": command, "returncode": completed.returncode,
                "stdout": completed.stdout[-4000:], "stderr": completed.stderr[-4000:]}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"command": command, "returncode": None, "error": str(exc)}


def detect_tools(timeout: int) -> Dict[str, Any]:
    tools: Dict[str, Any] = {}
    cairo_spec = importlib.util.find_spec("cairosvg")
    cairo: Dict[str, Any] = {"available": cairo_spec is not None, "path": None, "version": None}
    if cairo_spec is not None:
        try:
            cairo["version"] = importlib.metadata.version("CairoSVG")
        except importlib.metadata.PackageNotFoundError:
            cairo["version"] = "unknown_distribution_version"
        cairo["module_origin"] = getattr(cairo_spec, "origin", None)
    tools["cairosvg"] = cairo
    pymupdf_spec = importlib.util.find_spec("pymupdf")
    module_name = "pymupdf"
    if pymupdf_spec is None:
        pymupdf_spec = importlib.util.find_spec("fitz")
        module_name = "fitz"
    pymupdf: Dict[str, Any] = {"available": pymupdf_spec is not None, "path": None,
                               "version": None, "module": module_name}
    if pymupdf_spec is not None:
        pymupdf["module_origin"] = getattr(pymupdf_spec, "origin", None)
        try:
            pymupdf["version"] = importlib.metadata.version("pymupdf")
        except importlib.metadata.PackageNotFoundError:
            pymupdf["version"] = "unknown_distribution_version"
    tools["pymupdf"] = pymupdf
    for name in ("inkscape", "rsvg-convert", "pdffonts", "pdfinfo", "fc-list"):
        executable = shutil.which(name)
        record: Dict[str, Any] = {"available": executable is not None, "path": executable, "version": None}
        if executable and name in ("inkscape", "rsvg-convert"):
            probe = command_output([executable, "--version"], min(timeout, 20))
            record["version_output"] = (probe.get("stdout") or probe.get("stderr") or probe.get("error") or "").strip()
        tools[name] = record
    return tools


def length_px(value: Optional[str]) -> float:
    if value is None:
        raise ExportError("SVG_SIZE_MISSING", "SVG root needs numeric width and height.")
    match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*(px|mm|cm|in|pt|)?\s*", value)
    if not match:
        raise ExportError("SVG_SIZE_UNSUPPORTED", "Unsupported SVG length %r; use absolute px/mm/cm/in/pt, not percentages." % value)
    number = float(match.group(1))
    unit = match.group(2) or "px"
    factor = {"px": 1.0, "in": 96.0, "mm": 96.0 / 25.4, "cm": 96.0 / 2.54, "pt": 96.0 / 72.0}[unit]
    result = number * factor
    if result <= 0 or not math.isfinite(result):
        raise ExportError("SVG_SIZE_INVALID", "SVG dimensions must be finite and positive.")
    return result


def style_map(element: ET.Element) -> Dict[str, str]:
    result: Dict[str, str] = {}
    for item in element.get("style", "").split(";"):
        if ":" in item:
            key, value = item.split(":", 1)
            result[key.strip()] = value.strip()
    return result


def presentation(element: ET.Element, name: str, inherited: Optional[str] = None) -> Optional[str]:
    if name in element.attrib:
        return element.attrib[name]
    style = style_map(element)
    if name in style:
        return style[name]
    return inherited


def inspect_svg(path: Path, requested_width_mm: Optional[float], requested_height_mm: Optional[float]) -> Dict[str, Any]:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise ExportError("SVG_MISSING", "Editable source SVG is missing: " + str(path), "missing_source")
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, UnicodeError) as exc:
        raise ExportError("SVG_INVALID", "Cannot parse source SVG as XML: " + str(exc))
    if not root.tag.endswith("svg"):
        raise ExportError("NOT_SVG", "Input root is not SVG.")
    if re.search(br"<!\s*(?:DOCTYPE|ENTITY)|@import", data, re.IGNORECASE):
        raise ExportError("EXTERNAL_REFERENCE_PROHIBITED", "DTD/entity/CSS-import constructs are not accepted by the network-free exporter; provide self-contained plain SVG.")
    for match in re.finditer(rb"url\(\s*[\"']?([^\)\"']+)", data, re.IGNORECASE):
        if not match.group(1).strip().startswith(b"#"):
            raise ExportError("EXTERNAL_REFERENCE_PROHIBITED", "Only internal url(#id) paint/marker references are allowed; no external or data URL is fetched.")
    width_px = length_px(root.get("width"))
    height_px = length_px(root.get("height"))
    view_box = root.get("viewBox", "0 0 %s %s" % (width_px, height_px)).split()
    if len(view_box) != 4:
        raise ExportError("VIEWBOX_INVALID", "SVG viewBox must have four numeric values.")
    try:
        view_width, view_height = float(view_box[2]), float(view_box[3])
    except ValueError:
        raise ExportError("VIEWBOX_INVALID", "SVG viewBox contains non-numeric values.")
    if not math.isfinite(view_width) or not math.isfinite(view_height) or view_width <= 0 or view_height <= 0:
        raise ExportError("VIEWBOX_INVALID", "SVG viewBox dimensions must be finite and positive.")
    identifiers: List[str] = []
    external_references: List[str] = []
    text_count = 0
    text_strings: List[str] = []
    font_families: set = set()
    font_sizes_pt: List[float] = []
    line_widths_px: List[float] = []

    def walk(element: ET.Element, family: Optional[str], size: Optional[str]) -> None:
        nonlocal text_count
        if "id" in element.attrib:
            identifiers.append(element.attrib["id"])
        for key, value in element.attrib.items():
            if key.endswith("href") and value and not value.startswith("#"):
                external_references.append(value)
        family = presentation(element, "font-family", family)
        size = presentation(element, "font-size", size)
        if family:
            for item in family.split(","):
                cleaned = item.strip().strip("\"'")
                if cleaned:
                    font_families.add(cleaned)
        if element.tag.endswith("text"):
            text_count += 1
            tspans = [child for child in element if child.tag.endswith("tspan")]
            pieces = [child.text or "" for child in tspans] if tspans else ["".join(element.itertext())]
            for piece in pieces:
                cleaned = " ".join(piece.split())
                if cleaned:
                    text_strings.append(cleaned)
            try:
                font_sizes_pt.append(length_px(size or "16") * 72.0 / 96.0)
            except ExportError:
                raise ExportError("FONT_SIZE_INVALID", "A text element has an unsupported font-size; use absolute units.")
        stroke = presentation(element, "stroke")
        if stroke and stroke.lower() != "none":
            width = presentation(element, "stroke-width") or "1"
            try:
                line_widths_px.append(length_px(width))
            except ExportError:
                raise ExportError("LINE_WIDTH_INVALID", "A stroked element has an unsupported stroke-width; use absolute units.")
        for child in element:
            walk(child, family, size)

    walk(root, root.get("font-family"), root.get("font-size"))
    duplicates = sorted({item for item in identifiers if identifiers.count(item) > 1})
    if duplicates:
        raise ExportError("DUPLICATE_SVG_ID", "Duplicate SVG IDs make editing ambiguous: " + ", ".join(duplicates))
    if external_references:
        raise ExportError("EXTERNAL_REFERENCE_PROHIBITED", "Self-contained local SVG is required; external hrefs: " + ", ".join(external_references[:10]))
    if text_count == 0:
        raise ExportError("EDITABLE_TEXT_ABSENT", "No native SVG text elements were found; outlined/raster labels do not satisfy editability.")
    physical_width_mm = requested_width_mm if requested_width_mm is not None else width_px / 96.0 * 25.4
    physical_height_mm = requested_height_mm if requested_height_mm is not None else height_px / 96.0 * 25.4
    # SVG user units are mapped by the actual viewBox. Non-uniform scaling is
    # rejected by the caller when physical dimensions change the aspect ratio.
    sx = physical_width_mm / (view_width * 25.4 / 96.0)
    sy = physical_height_mm / (view_height * 25.4 / 96.0)
    scale_mm_per_px = min(sx, sy) * 25.4 / 96.0
    return {
        "path": str(path), "sha256": sha256(data), "width_px": width_px, "height_px": height_px,
        "viewBox": view_box, "physical_width_mm": physical_width_mm, "physical_height_mm": physical_height_mm,
        "id_count": len(identifiers), "editable_text_element_count": text_count,
        "editable_text_strings": text_strings,
        "font_families": sorted(font_families), "font_sizes_pt": sorted(font_sizes_pt),
        "font_sizes_pt_at_requested_size": sorted(value * min(sx, sy) for value in font_sizes_pt),
        "line_widths_px": sorted(line_widths_px),
        "line_widths_mm_at_requested_size": sorted(value * scale_mm_per_px for value in line_widths_px),
        "external_references": external_references,
        "scope_note": "Text/font/line audit uses native SVG attributes and simple inline style; it does not prove visual correctness."
    }


def parse_png(data: bytes) -> Dict[str, Any]:
    if not data.startswith(PNG_SIGNATURE):
        raise ExportError("PNG_SIGNATURE_INVALID", "Exporter output is not a real PNG.")
    cursor = len(PNG_SIGNATURE)
    chunks: List[Tuple[str, bytes]] = []
    crc_valid = True
    saw_iend = False
    while cursor + 12 <= len(data):
        length = struct.unpack(">I", data[cursor:cursor + 4])[0]
        kind_bytes = data[cursor + 4:cursor + 8]
        end = cursor + 12 + length
        if end > len(data):
            raise ExportError("PNG_TRUNCATED", "PNG chunk extends beyond the file.")
        kind = kind_bytes.decode("ascii", errors="replace")
        payload = data[cursor + 8:cursor + 8 + length]
        expected_crc = struct.unpack(">I", data[cursor + 8 + length:end])[0]
        if binascii.crc32(kind_bytes + payload) & 0xFFFFFFFF != expected_crc:
            crc_valid = False
        chunks.append((kind, payload))
        cursor = end
        if kind == "IEND":
            saw_iend = True
            break
    ihdr = next((payload for kind, payload in chunks if kind == "IHDR"), None)
    if ihdr is None or len(ihdr) != 13 or not saw_iend or not crc_valid:
        raise ExportError("PNG_STRUCTURE_INVALID", "PNG requires valid CRCs, IHDR and IEND.")
    width, height, depth, color_type, compression, filtering, interlace = struct.unpack(">IIBBBBB", ihdr)
    phys = next((payload for kind, payload in chunks if kind == "pHYs"), None)
    dpi_x = dpi_y = None
    if phys is not None and len(phys) == 9:
        x_ppu, y_ppu, unit = struct.unpack(">IIB", phys)
        if unit == 1:
            dpi_x, dpi_y = x_ppu * 0.0254, y_ppu * 0.0254
    color_name = {0: "grayscale", 2: "RGB", 3: "indexed RGB", 4: "grayscale+alpha", 6: "RGBA"}.get(color_type, "unknown")
    return {"width_px": width, "height_px": height, "bit_depth": depth, "color_type": color_type,
            "color_mode": color_name, "dpi_x": dpi_x, "dpi_y": dpi_y, "crc_valid": crc_valid,
            "iend_present": saw_iend, "bytes": len(data), "sha256": sha256(data)}


def write_png_dpi(path: Path, dpi: float) -> Dict[str, Any]:
    """Write truthful pHYs metadata after actual pixel dimensions were verified."""
    data = path.read_bytes()
    parse_png(data)
    cursor = len(PNG_SIGNATURE)
    chunks: List[Tuple[bytes, bytes]] = []
    while cursor + 12 <= len(data):
        length = struct.unpack(">I", data[cursor:cursor + 4])[0]
        end = cursor + 12 + length
        kind = data[cursor + 4:cursor + 8]
        payload = data[cursor + 8:cursor + 8 + length]
        if kind != b"pHYs":
            chunks.append((kind, payload))
        cursor = end
        if kind == b"IEND":
            break
    ppm = int(round(dpi / 0.0254))
    payload = struct.pack(">IIB", ppm, ppm, 1)
    chunk = struct.pack(">I", len(payload)) + b"pHYs" + payload + struct.pack(">I", binascii.crc32(b"pHYs" + payload) & 0xFFFFFFFF)
    output = bytearray(PNG_SIGNATURE)
    inserted = False
    for kind, payload in chunks:
        raw = struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", binascii.crc32(kind + payload) & 0xFFFFFFFF)
        output.extend(raw)
        if kind == b"IHDR" and not inserted:
            output.extend(chunk)
            inserted = True
    atomic_write(path, bytes(output))
    result = parse_png(path.read_bytes())
    result["dpi_metadata_action"] = "pHYs written from requested physical size and verified raster dimensions"
    return result


def inspect_png_pixels(data: bytes) -> Dict[str, Any]:
    """Decode non-interlaced 8-bit PNG pixels and estimate non-background ink.

    This is deliberately limited rather than pretending to support every PNG.
    RGBA is composited on white. Four-corner background and a small RGB distance
    are used for the observation; this is not a scientific or aesthetic score.
    """
    cursor = len(PNG_SIGNATURE)
    idat = bytearray()
    ihdr = None
    while cursor + 12 <= len(data):
        length = struct.unpack(">I", data[cursor:cursor + 4])[0]
        kind = data[cursor + 4:cursor + 8]
        payload = data[cursor + 8:cursor + 8 + length]
        if kind == b"IHDR":
            ihdr = payload
        elif kind == b"IDAT":
            idat.extend(payload)
        cursor += 12 + length
        if kind == b"IEND":
            break
    if ihdr is None or len(ihdr) != 13:
        return {"status": "not_checked", "reason": "IHDR unavailable"}
    width, height, depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", ihdr)
    channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(color_type)
    if depth != 8 or channels is None or interlace != 0:
        return {"status": "not_checked", "reason": "Pixel audit supports only non-interlaced 8-bit gray/gray-alpha/RGB/RGBA PNG.",
                "bit_depth": depth, "color_type": color_type, "interlace": interlace}
    if width <= 0 or height <= 0 or width * height > 25000000:
        return {"status": "not_checked", "reason": "Pixel audit declined zero-size or >25-megapixel PNG to bound memory; inspect with an image tool."}
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as exc:
        return {"status": "not_checked", "reason": "IDAT decompression failed: " + str(exc)}
    stride = width * channels
    if len(raw) != height * (stride + 1):
        return {"status": "not_checked", "reason": "Decoded scanline byte count differs from IHDR."}

    def paeth(a: int, b: int, c: int) -> int:
        estimate = a + b - c
        da, db, dc = abs(estimate - a), abs(estimate - b), abs(estimate - c)
        return a if da <= db and da <= dc else (b if db <= dc else c)

    previous = bytearray(stride)
    rows: List[bytearray] = []
    offset = 0
    for _ in range(height):
        filter_type = raw[offset]
        source = raw[offset + 1:offset + 1 + stride]
        offset += stride + 1
        if filter_type == 0:
            current = bytearray(source)
        elif filter_type == 2:
            current = bytearray((value + previous[index]) & 255 for index, value in enumerate(source))
        elif filter_type in (1, 3, 4):
            current = bytearray(stride)
            for index, value in enumerate(source):
                left = current[index - channels] if index >= channels else 0
                up = previous[index]
                upper_left = previous[index - channels] if index >= channels else 0
                if filter_type == 1:
                    predictor = left
                elif filter_type == 3:
                    predictor = (left + up) // 2
                else:
                    predictor = paeth(left, up, upper_left)
                current[index] = (value + predictor) & 255
        else:
            return {"status": "not_checked", "reason": "Unknown PNG filter %d" % filter_type}
        rows.append(current)
        previous = current

    def rgb(x: int, y: int) -> Tuple[int, int, int]:
        row = rows[y]
        start = x * channels
        if color_type in (0, 4):
            gray = row[start]
            alpha = row[start + 1] if color_type == 4 else 255
            base = (gray, gray, gray)
        else:
            base = (row[start], row[start + 1], row[start + 2])
            alpha = row[start + 3] if color_type == 6 else 255
        if alpha < 255:
            return tuple((channel * alpha + 255 * (255 - alpha)) // 255 for channel in base)
        return base

    corners = [rgb(0, 0), rgb(width - 1, 0), rgb(0, height - 1), rgb(width - 1, height - 1)]
    background = max(sorted(set(corners)), key=corners.count)
    step_x = max(1, width // 1000)
    step_y = max(1, height // 1000)
    sampled = ink = 0
    min_x, min_y, max_x, max_y = width, height, -1, -1
    colors = set()
    for y in range(0, height, step_y):
        for x in range(0, width, step_x):
            color = rgb(x, y)
            sampled += 1
            if len(colors) < 4096:
                colors.add(color)
            if max(abs(color[index] - background[index]) for index in range(3)) > 12:
                ink += 1
                min_x, min_y = min(min_x, x), min(min_y, y)
                max_x, max_y = max(max_x, x), max(max_y, y)
    coverage = ink / sampled if sampled else 0.0
    return {"status": "checked", "method": "zlib IDAT decode + PNG unfilter; RGBA composited on white; sampled non-background pixels",
            "background_rgb": list(background), "sampled_pixels": sampled, "ink_pixels": ink,
            "ink_coverage": coverage, "distinct_sampled_rgb_colors_capped": len(colors),
            "ink_bbox_normalized": [min_x / width, min_y / height, max_x / width, max_y / height] if ink else None,
            "sample_step": [step_x, step_y],
            "scope": "Nonblank/layout observation only; ink is not correctness, readability, or scientific validation."}


def pdf_stream_data(data: bytes) -> Tuple[List[bytes], List[str]]:
    streams: List[bytes] = []
    warnings: List[str] = []
    for match in re.finditer(rb"stream\r?\n", data):
        start = match.end()
        end = data.find(b"endstream", start)
        if end < 0:
            continue
        payload = data[start:end].rstrip(b"\r\n")
        dictionary_start = data.rfind(b"<<", 0, match.start())
        dictionary = data[dictionary_start:match.start()] if dictionary_start >= 0 else b""
        if b"/FlateDecode" in dictionary:
            try:
                payload = zlib.decompress(payload)
            except zlib.error:
                warnings.append("A FlateDecode stream could not be decompressed; PDF operator coverage is incomplete.")
                continue
        streams.append(payload)
    return streams, warnings


def inspect_pdf(path: Path, tools: Dict[str, Any], timeout: int) -> Dict[str, Any]:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise ExportError("PDF_MISSING", "Exporter did not create the PDF: " + str(path))
    if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-4096:]:
        raise ExportError("PDF_SIGNATURE_INVALID", "Exporter output lacks a PDF header or nearby EOF marker.")
    boxes: List[List[float]] = []
    for match in re.finditer(rb"/MediaBox\s*\[\s*([0-9.+-]+)\s+([0-9.+-]+)\s+([0-9.+-]+)\s+([0-9.+-]+)\s*\]", data):
        try:
            boxes.append([float(match.group(i)) for i in range(1, 5)])
        except ValueError:
            pass
    pages_mm = [[(box[2] - box[0]) * 25.4 / 72.0, (box[3] - box[1]) * 25.4 / 72.0] for box in boxes]
    result: Dict[str, Any] = {"path": str(path), "bytes": len(data), "sha256": sha256(data),
                             "media_boxes_mm": pages_mm, "pdfinfo": {"status": "not_run_unavailable"},
                             "fonts": {"status": "not_checked", "reason": "pdffonts unavailable"}}
    if tools["pdfinfo"]["available"]:
        probe = command_output([tools["pdfinfo"]["path"], str(path)], timeout)
        parsed: Dict[str, Any] = {"status": "passed" if probe.get("returncode") == 0 else "failed", "raw": probe}
        match = re.search(r"^Pages:\s+(\d+)", probe.get("stdout", ""), re.MULTILINE)
        if match:
            parsed["pages"] = int(match.group(1))
        match = re.search(r"^Page size:\s+([0-9.]+)\s+x\s+([0-9.]+)\s+pts", probe.get("stdout", ""), re.MULTILINE)
        if match:
            parsed["page_size_mm"] = [float(match.group(1)) * 25.4 / 72.0, float(match.group(2)) * 25.4 / 72.0]
        result["pdfinfo"] = parsed
    if tools["pdffonts"]["available"]:
        probe = command_output([tools["pdffonts"]["path"], str(path)], timeout)
        fonts: List[Dict[str, Any]] = []
        for line in probe.get("stdout", "").splitlines():
            match = FONT_NAME_RE.search(line)
            if not match or line.lower().startswith("name "):
                continue
            name = line[:match.start()].strip()
            fonts.append({"descriptor": name, "embedded": match.group(1).lower(),
                          "subset": match.group(2).lower(), "unicode": match.group(3).lower()})
        result["fonts"] = {"status": "checked" if probe.get("returncode") == 0 else "failed",
                           "all_embedded": bool(fonts) and all(font["embedded"] == "yes" for font in fonts),
                           "items": fonts, "raw": probe,
                           "note": "No font resources with source SVG text is not treated as embedded-font success."}
    elif tools["pymupdf"]["available"]:
        # PyMuPDF can independently enumerate font resources and extract embedded
        # font programs. Empty extraction buffers are conservatively not embedded.
        try:
            module = importlib.import_module(tools["pymupdf"]["module"])
            document = module.open(str(path))
            fonts_by_xref: Dict[int, Dict[str, Any]] = {}
            for page in document:
                for item in page.get_fonts(full=True):
                    xref = int(item[0])
                    record = fonts_by_xref.setdefault(xref, {
                        "xref": xref, "extension": item[1], "type": item[2],
                        "basefont": item[3], "resource_name": item[4],
                        "encoding": item[5] if len(item) > 5 else None
                    })
                    try:
                        extracted = document.extract_font(xref)
                        buffer = extracted[3] if len(extracted) > 3 else b""
                        record["embedded"] = "yes" if buffer else "no"
                        record["embedded_font_bytes"] = len(buffer)
                    except Exception as exc:
                        record["embedded"] = "unknown"
                        record["extraction_error"] = str(exc)
            document.close()
            fonts = list(fonts_by_xref.values())
            result["fonts"] = {"status": "checked", "method": "PyMuPDF get_fonts/extract_font",
                               "all_embedded": bool(fonts) and all(font["embedded"] == "yes" for font in fonts),
                               "items": fonts,
                               "note": "No font resources with source SVG text is not treated as embedded-font success."}
        except Exception as exc:
            result["fonts"] = {"status": "failed", "method": "PyMuPDF get_fonts/extract_font", "error": str(exc)}
    streams, stream_warnings = pdf_stream_data(data)
    stream_method = "raw_and_flate_streams_best_effort"
    if tools["pymupdf"]["available"]:
        try:
            module = importlib.import_module(tools["pymupdf"]["module"])
            document = module.open(str(path))
            page_sizes = []
            page_streams = []
            page_text = []
            for page in document:
                page_sizes.append([page.rect.width * 25.4 / 72.0, page.rect.height * 25.4 / 72.0])
                contents = page.read_contents()
                if contents:
                    page_streams.append(bytes(contents))
                page_text.append(page.get_text("text"))
            result["pymupdf_page_count"] = document.page_count
            result["pymupdf_page_sizes_mm"] = page_sizes
            result["text_layer_extraction"] = {"status": "checked", "method": "PyMuPDF page.get_text",
                                               "characters": sum(len(text) for text in page_text),
                                               "text": "\n".join(page_text)}
            document.close()
            if page_streams:
                streams = page_streams
                stream_method = "PyMuPDF page.read_contents decoded page-content streams"
        except Exception as exc:
            stream_warnings.append("PyMuPDF page-content extraction failed; used raw-stream fallback: " + str(exc))
    operators = {"rgb": 0, "cmyk": 0, "gray": 0}
    line_widths_pt: List[float] = []
    number = rb"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"
    for stream in streams:
        operators["rgb"] += len(re.findall(number + rb"\s+" + number + rb"\s+" + number + rb"\s+(?:rg|RG)\b", stream))
        operators["cmyk"] += len(re.findall(number + rb"\s+" + number + rb"\s+" + number + rb"\s+" + number + rb"\s+(?:k|K)\b", stream))
        operators["gray"] += len(re.findall(number + rb"\s+(?:g|G)\b", stream))
        for match in re.finditer(rb"(?<![\w.])(" + number + rb")\s+w\b", stream):
            try:
                line_widths_pt.append(float(match.group(1)))
            except ValueError:
                pass
    result["content_operator_audit"] = {
        "status": "checked_best_effort" if streams else "not_checked", "method": stream_method,
        "color_operators": operators, "line_widths_pt": sorted(line_widths_pt),
        "line_widths_mm_before_transforms": sorted(value * 25.4 / 72.0 for value in line_widths_pt),
        "stream_count": len(streams), "warnings": stream_warnings,
        "scope": "Best-effort decoded operators; graphics-state transforms and all object-stream encodings may not be covered. SVG-derived physical line widths are the binding preflight check."
    }
    return result


def normalized_export_svg(source: Path, directory: Path, width_mm: float, height_mm: float) -> Path:
    tree = ET.parse(source)
    root = tree.getroot()
    root.set("width", "%.6fmm" % width_mm)
    root.set("height", "%.6fmm" % height_mm)
    target = directory / "export-normalized.svg"
    tree.write(target, encoding="utf-8", xml_declaration=True)
    return target


def simple_path_points(data: str) -> Tuple[List[Tuple[float, float]], bool]:
    pattern = re.compile(r"[MLZmlz]|[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
    tokens: List[str] = []
    cursor = 0
    for match in pattern.finditer(data):
        if data[cursor:match.start()].strip(" \t\r\n,"):
            raise ExportError("MARKER_PATH_UNSUPPORTED", "Unrecognized path syntax in " + repr(data))
        tokens.append(match.group(0))
        cursor = match.end()
    if data[cursor:].strip(" \t\r\n,"):
        raise ExportError("MARKER_PATH_UNSUPPORTED", "Unrecognized path syntax in " + repr(data))
    if not tokens or tokens[0] != "M" or any(token in ("m", "l", "z") for token in tokens):
        raise ExportError("MARKER_PATH_UNSUPPORTED", "PyMuPDF compatibility expansion supports only absolute M/L/Z paths.")
    points: List[Tuple[float, float]] = []
    closed = False
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token in ("M", "L"):
            if token == "M" and index != 0:
                raise ExportError("MARKER_PATH_UNSUPPORTED", "Multiple moveto commands are not supported by marker expansion.")
            index += 1
            if index + 1 >= len(tokens):
                raise ExportError("MARKER_PATH_UNSUPPORTED", "Incomplete absolute path coordinate pair.")
            points.append((float(tokens[index]), float(tokens[index + 1])))
            index += 2
        elif token == "Z":
            if index != len(tokens) - 1:
                raise ExportError("MARKER_PATH_UNSUPPORTED", "Closepath Z is supported only at the end of a marker path.")
            closed = True
            index += 1
        else:
            raise ExportError("MARKER_PATH_UNSUPPORTED", "Only absolute M/L/Z path syntax is supported, got " + repr(data))
    if len(points) < 2:
        raise ExportError("MARKER_PATH_UNSUPPORTED", "A path needs at least two points for marker expansion.")
    return points, closed


def expand_simple_end_markers(source: Path, target: Path) -> Dict[str, Any]:
    """Expand this Skill's simple native markers for MuPDF, which may ignore them.

    This operates only on a temporary export copy. Unsupported marker geometry is
    an explicit failure rather than a preview with silently missing arrows/bars.
    """
    tree = ET.parse(source)
    root = tree.getroot()
    markers: Dict[str, ET.Element] = {}
    parent_map = {child: parent for parent in root.iter() for child in parent}
    for element in root.iter():
        if element.tag.endswith("marker") and element.get("id"):
            markers[element.get("id")] = element
        if element.get("marker-start") or element.get("marker-mid"):
            raise ExportError("MARKER_KIND_UNSUPPORTED", "PyMuPDF fallback supports only marker-end; use CairoSVG/Inkscape/rsvg-convert for start/mid markers.")
    expanded: List[Dict[str, Any]] = []
    for element in list(root.iter()):
        reference = element.get("marker-end")
        if not reference:
            continue
        match = re.fullmatch(r"url\(#([^\)]+)\)", reference)
        if not match or match.group(1) not in markers:
            raise ExportError("MARKER_REFERENCE_UNSUPPORTED", "PyMuPDF fallback cannot resolve marker-end=" + repr(reference))
        marker = markers[match.group(1)]
        if marker.get("markerUnits") != "userSpaceOnUse" or marker.get("orient") != "auto":
            raise ExportError("MARKER_UNITS_UNSUPPORTED", "PyMuPDF fallback requires userSpaceOnUse and orient=auto markers.")
        view_box = [float(value) for value in marker.get("viewBox", "").split()]
        if len(view_box) != 4 or view_box[2] <= 0 or view_box[3] <= 0:
            raise ExportError("MARKER_VIEWBOX_UNSUPPORTED", "Marker requires a positive four-value viewBox.")
        marker_width = float(marker.get("markerWidth", "0"))
        marker_height = float(marker.get("markerHeight", "0"))
        sx, sy = marker_width / view_box[2], marker_height / view_box[3]
        if sx <= 0 or abs(sx - sy) > 1e-9:
            raise ExportError("MARKER_SCALE_UNSUPPORTED", "PyMuPDF fallback requires positive uniform marker scaling.")
        ref_x, ref_y = float(marker.get("refX", "0")), float(marker.get("refY", "0"))
        line_points, _ = simple_path_points(element.get("d", ""))
        end = line_points[-1]
        previous = line_points[-2]
        dx, dy = end[0] - previous[0], end[1] - previous[1]
        if math.hypot(dx, dy) <= 1e-12:
            raise ExportError("MARKER_TANGENT_UNSUPPORTED", "Cannot orient an end marker on a zero-length final segment.")
        length = math.hypot(dx, dy)
        cosine, sine = dx / length, dy / length
        children = list(marker)
        if len(children) != 1 or not children[0].tag.endswith("path"):
            raise ExportError("MARKER_CONTENT_UNSUPPORTED", "PyMuPDF fallback requires one simple path per marker.")
        child = children[0]
        local_points, closed = simple_path_points(child.get("d", ""))
        absolute = []
        for x, y in local_points:
            x = (x - view_box[0] - ref_x) * sx
            y = (y - view_box[1] - ref_y) * sy
            absolute.append((end[0] + x * cosine - y * sine, end[1] + x * sine + y * cosine))
        path_data = "M " + " L ".join("%.6f %.6f" % point for point in absolute) + (" Z" if closed else "")
        attributes = dict(child.attrib)
        attributes["d"] = path_data
        attributes["id"] = (element.get("id") or "anonymous-%d" % len(expanded)) + ".export-end-marker"
        replacement = ET.Element(child.tag, attributes)
        parent_map[element].append(replacement)
        del element.attrib["marker-end"]
        expanded.append({"path_id": element.get("id"), "marker_id": marker.get("id"),
                         "endpoint": end, "expanded_path_id": attributes["id"]})
    tree.write(target, encoding="utf-8", xml_declaration=True)
    return {"expanded_end_markers": expanded, "count": len(expanded),
            "source_sha256": sha256(source.read_bytes()), "output_sha256": sha256(target.read_bytes()),
            "scope": "Temporary export-only expansion; native delivered SVG and its markers are unchanged."}


def export_files(svg: Path, output_dir: Path, basename: str, width_px: int, height_px: int,
                 width_mm: float, height_mm: float, tools: Dict[str, Any], timeout: int,
                 audit: Dict[str, Any], audit_path: Path) -> Dict[str, Dict[str, Any]]:
    png_path = output_dir / (basename + ".png")
    pdf_path = output_dir / (basename + ".pdf")
    results = {"png": {"path": str(png_path), "status": "pending"},
               "pdf": {"path": str(pdf_path), "status": "pending"}}
    audit["exports"] = results
    atomic_write(audit_path, json_bytes(audit))
    with tempfile.TemporaryDirectory(prefix=".export-", dir=str(output_dir)) as temporary:
        temporary_path = Path(temporary)
        export_svg = normalized_export_svg(svg, temporary_path, width_mm, height_mm)
        for format_name in ("png", "pdf"):
            destination = png_path if format_name == "png" else pdf_path
            temporary_output = temporary_path / ("figure." + format_name)
            record = results[format_name]
            try:
                if tools["cairosvg"]["available"]:
                    record["exporter"] = "cairosvg"
                    record["status"] = "running"
                    atomic_write(audit_path, json_bytes(audit))
                    import cairosvg  # type: ignore
                    if format_name == "png":
                        cairosvg.svg2png(url=str(export_svg), write_to=str(temporary_output),
                                         output_width=width_px, output_height=height_px)
                    else:
                        cairosvg.svg2pdf(url=str(export_svg), write_to=str(temporary_output))
                    process = {"returncode": 0, "command": "Python CairoSVG API; local files only"}
                elif tools["inkscape"]["available"]:
                    executable = tools["inkscape"]["path"]
                    record["exporter"] = "inkscape"
                    command = [executable, str(export_svg), "--export-type=" + format_name,
                               "--export-filename=" + str(temporary_output)]
                    if format_name == "png":
                        command.extend(["--export-width=" + str(width_px), "--export-height=" + str(height_px)])
                    record["status"] = "running"
                    atomic_write(audit_path, json_bytes(audit))
                    process = command_output(command, timeout)
                elif tools["rsvg-convert"]["available"]:
                    executable = tools["rsvg-convert"]["path"]
                    record["exporter"] = "rsvg-convert"
                    command = [executable, "--format", format_name, "--output", str(temporary_output)]
                    if format_name == "png":
                        command.extend(["--width", str(width_px), "--height", str(height_px)])
                    command.append(str(export_svg))
                    record["status"] = "running"
                    atomic_write(audit_path, json_bytes(audit))
                    process = command_output(command, timeout)
                elif tools["pymupdf"]["available"]:
                    record["exporter"] = "pymupdf"
                    record["status"] = "running"
                    atomic_write(audit_path, json_bytes(audit))
                    module = importlib.import_module(tools["pymupdf"]["module"])
                    expanded_svg = temporary_path / ("pymupdf-markers-expanded." + format_name + ".svg")
                    record["marker_compatibility"] = expand_simple_end_markers(export_svg, expanded_svg)
                    document = module.open(str(expanded_svg))
                    if document.page_count != 1:
                        raise ExportError("SVG_PAGE_COUNT", "PyMuPDF SVG input must produce exactly one page.")
                    page = document[0]
                    if format_name == "png":
                        matrix = module.Matrix(width_px / page.rect.width, height_px / page.rect.height)
                        pixmap = page.get_pixmap(matrix=matrix, alpha=False)
                        pixmap.save(str(temporary_output))
                    else:
                        temporary_output.write_bytes(document.convert_to_pdf())
                    document.close()
                    process = {"returncode": 0, "command": "PyMuPDF local SVG open/render/convert_to_pdf API"}
                else:
                    record.update(status="failed", exporter=None,
                                  error={"code": "EXPORTER_UNAVAILABLE", "kind": "tool_unavailable",
                                         "message": "Provide CairoSVG, Inkscape, rsvg-convert, or PyMuPDF in environment/resources.yaml; no placeholder was created."})
                    atomic_write(audit_path, json_bytes(audit))
                    continue
                record["process"] = process
                if process.get("returncode") != 0 or not temporary_output.is_file() or temporary_output.stat().st_size == 0:
                    record.update(status="failed", error={"code": "EXPORT_PROCESS_FAILED", "kind": "tool_failure",
                                  "message": "Exporter returned failure or produced no nonempty output; inspect process stderr."})
                else:
                    shutil.copyfile(temporary_output, destination)
                    record["status"] = "rendered_unverified"
                    record["bytes_before_verification"] = destination.stat().st_size
            except ExportError as exc:
                record.update(status="failed", error={"code": exc.code, "kind": exc.kind, "message": str(exc)})
            except Exception as exc:
                record.update(status="failed", error={"code": "EXPORT_EXCEPTION", "kind": "tool_failure", "message": str(exc)})
            atomic_write(audit_path, json_bytes(audit))
    return results


def add_check(audit: Dict[str, Any], name: str, status: str, observed: Any,
              required: Any, source: str, note: str = "") -> None:
    audit["checks"].append({"name": name, "status": status, "observed": observed,
                            "required": required, "requirement_source": source, "note": note})


def font_availability(families: List[str], tools: Dict[str, Any], timeout: int) -> Dict[str, Any]:
    if not tools["fc-list"]["available"]:
        return {"status": "not_checked", "reason": "fc-list unavailable; actual PDF font embedding is a separate check."}
    probe = command_output([tools["fc-list"]["path"], ":", "family"], timeout)
    if probe.get("returncode") != 0:
        return {"status": "failed", "raw": probe}
    installed = set()
    for line in probe.get("stdout", "").splitlines():
        for family in re.split(r"[,:]", line):
            if family.strip():
                installed.add(family.strip().casefold())
    generic = {"serif", "sans-serif", "monospace", "system-ui", "cursive", "fantasy"}
    mapping = [{"requested": family, "exact_family_found": family.casefold() in installed,
                "generic_fallback": family.casefold() in generic} for family in families]
    return {"status": "checked", "families": mapping, "scope": "fontconfig exact-family match only; generic families do not identify actual glyphs."}


def export_command(args: argparse.Namespace) -> int:
    svg_path = Path(args.svg).resolve()
    output_dir = Path(args.output_dir).resolve()
    audit_path = Path(args.audit).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    if (args.width_mm is None) != (args.height_mm is None):
        print("specification: --width-mm and --height-mm must be supplied together.", file=sys.stderr)
        return 2
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", args.basename) or args.basename in (".", ".."):
        print("specification: --basename must be a simple file stem.", file=sys.stderr)
        return 2
    audit: Dict[str, Any] = {
        "status": "in_progress", "tool": "export_check.py", "tool_version": TOOL_VERSION,
        "scientific_accuracy": "not_assessed", "layout_quality": "not_assessed",
        "svg": str(svg_path), "output_dir": str(output_dir), "exports": {}, "checks": [], "errors": [],
        "requirements": {"dpi": args.dpi, "dpi_source": "command line" if args.dpi_explicit else "skill preview default; not a journal requirement",
                         "width_mm": args.width_mm, "height_mm": args.height_mm,
                         "color": args.require_color,
                         "color_source": "command line" if args.color_explicit else "skill RGB preview default; not a journal requirement",
                         "min_font_size_pt": args.min_font_size_pt,
                         "min_line_width_mm": args.min_line_width_mm,
                         "thumbnail_width_mm": args.thumbnail_width_mm,
                          "allow_unverified_fonts": args.allow_unverified_fonts}
    }

    def finish(code: int) -> int:
        audit["complete"] = True
        atomic_write(audit_path, json_bytes(audit))
        for error in audit["errors"]:
            print("%s %s: %s" % (error["kind"], error["code"], error["message"]), file=sys.stderr)
        for check in audit["checks"]:
            print("%s %s: observed=%r required=%r" % (check["status"].upper(), check["name"], check["observed"], check["required"]),
                  file=sys.stderr if check["status"] in ("failed", "not_checked") else sys.stdout)
        print("Export status: %s; audit: %s" % (audit["status"], audit_path), file=sys.stderr if code else sys.stdout)
        return code

    try:
        numeric_parameters = [args.dpi, args.width_mm, args.height_mm, args.min_font_size_pt, args.min_line_width_mm, args.thumbnail_width_mm]
        if any(value is not None and not math.isfinite(value) for value in numeric_parameters):
            raise ExportError("NUMERIC_PARAMETER_INVALID", "DPI, dimensions and thresholds must be finite.", "specification", 2)
        if args.dpi <= 0 or args.dpi > 2400:
            raise ExportError("DPI_INVALID", "DPI must be in (0, 2400].", "specification", 2)
        if any(value is not None and value <= 0 for value in (args.width_mm, args.height_mm, args.min_font_size_pt, args.min_line_width_mm, args.thumbnail_width_mm)):
            raise ExportError("PHYSICAL_REQUIREMENT_INVALID", "Physical dimensions and minimum font/line thresholds must be positive.", "specification", 2)
        svg = inspect_svg(svg_path, args.width_mm, args.height_mm)
        audit["svg_inspection"] = svg
        if args.width_mm is not None:
            source_ratio = svg["width_px"] / svg["height_px"]
            requested_ratio = args.width_mm / args.height_mm
            if abs(source_ratio - requested_ratio) / source_ratio > 0.001:
                raise ExportError("ASPECT_RATIO_MISMATCH", "Requested physical dimensions change the SVG aspect ratio; revise the canvas/layout, do not stretch it.", "specification", 2)
        width_px = int(round(svg["physical_width_mm"] / 25.4 * args.dpi))
        height_px = int(round(svg["physical_height_mm"] / 25.4 * args.dpi))
        audit["raster_request"] = {"width_px": width_px, "height_px": height_px, "dpi": args.dpi}
        if args.thumbnail_width_mm is not None:
            thumbnail_scale = args.thumbnail_width_mm / svg["physical_width_mm"]
            audit["thumbnail_preflight"] = {
                "status": "observation_only_visual_inspection_required",
                "width_mm": args.thumbnail_width_mm,
                "height_mm": svg["physical_height_mm"] * thumbnail_scale,
                "font_sizes_pt": sorted(value * thumbnail_scale for value in svg["font_sizes_pt_at_requested_size"]),
                "line_widths_mm": sorted(value * thumbnail_scale for value in svg["line_widths_mm_at_requested_size"]),
                "requirement_source": "command line working/review size, not a journal requirement unless explicitly supplied",
                "note": "Estimated native-SVG text/stroke sizes after uniform scaling; this does not replace opening the actual preview at thumbnail size."
            }
        tools = detect_tools(args.timeout)
        audit["tools"] = tools
        atomic_write(audit_path, json_bytes(audit))
        exports = export_files(svg_path, output_dir, args.basename, width_px, height_px,
                               svg["physical_width_mm"], svg["physical_height_mm"], tools,
                               args.timeout, audit, audit_path)
        png_path = Path(exports["png"]["path"])
        pdf_path = Path(exports["pdf"]["path"])
        if exports["png"]["status"] == "rendered_unverified":
            try:
                initial = parse_png(png_path.read_bytes())
                exports["png"]["initial_inspection"] = initial
                if abs(initial["width_px"] - width_px) > 1 or abs(initial["height_px"] - height_px) > 1:
                    raise ExportError("PNG_DIMENSION_MISMATCH", "Actual PNG %dx%d does not match requested %dx%d." % (initial["width_px"], initial["height_px"], width_px, height_px))
                exports["png"]["inspection"] = write_png_dpi(png_path, args.dpi)
                exports["png"]["inspection"]["pixel_audit"] = inspect_png_pixels(png_path.read_bytes())
                exports["png"]["status"] = "rendered_and_checked"
            except (OSError, ExportError) as exc:
                exports["png"]["status"] = "failed"
                exports["png"]["error"] = {"code": getattr(exc, "code", "PNG_INSPECTION_FAILURE"),
                                           "kind": getattr(exc, "kind", "tool_failure"), "message": str(exc)}
            atomic_write(audit_path, json_bytes(audit))
        if exports["pdf"]["status"] == "rendered_unverified":
            try:
                exports["pdf"]["inspection"] = inspect_pdf(pdf_path, tools, args.timeout)
                pdf_inspection = exports["pdf"]["inspection"]
                extraction = pdf_inspection.get("text_layer_extraction", {})
                if extraction.get("status") == "checked":
                    extracted_text = extraction.pop("text", "")
                    normalize = lambda value: " ".join(value.split()).casefold()
                    normalized_pdf = normalize(extracted_text)
                    expected = [normalize(value) for value in svg["editable_text_strings"] if normalize(value)]
                    missing = [value for value in expected if value not in normalized_pdf]
                    matched = len(expected) - len(missing)
                    pdf_inspection["text_layer_comparison"] = {
                        "status": "checked", "method": "normalized SVG text/tspan strings versus PyMuPDF extracted page text",
                        "svg_string_count": len(expected), "matched_string_count": matched,
                        "coverage": matched / len(expected) if expected else None,
                        "missing_strings": missing[:30],
                        "scope": "Text-layer presence check only. Partial extraction can reflect line breaks, ToUnicode/CID mappings, or glyph substitution; inspect the real preview. Extracted page text is not retained in this audit."
                    }
                exports["pdf"]["status"] = "rendered_and_checked"
            except (OSError, ExportError) as exc:
                exports["pdf"]["status"] = "failed"
                exports["pdf"]["error"] = {"code": getattr(exc, "code", "PDF_INSPECTION_FAILURE"),
                                           "kind": getattr(exc, "kind", "tool_failure"), "message": str(exc)}
            atomic_write(audit_path, json_bytes(audit))

        for format_name in ("png", "pdf"):
            status = exports[format_name]["status"]
            add_check(audit, format_name + "_actual_render", "passed" if status == "rendered_and_checked" else "failed",
                      status, "real rendered file with valid structure", "runtime contract")
            if status != "rendered_and_checked" and "error" in exports[format_name]:
                audit["errors"].append(exports[format_name]["error"])
        if exports["png"]["status"] == "rendered_and_checked":
            png = exports["png"]["inspection"]
            add_check(audit, "png_pixel_dimensions", "passed", [png["width_px"], png["height_px"]],
                      [width_px, height_px], "calculated from physical size and DPI")
            dpi_ok = png["dpi_x"] is not None and abs(png["dpi_x"] - args.dpi) < 0.2 and abs(png["dpi_y"] - args.dpi) < 0.2
            add_check(audit, "png_dpi", "passed" if dpi_ok else "failed", [png["dpi_x"], png["dpi_y"]], args.dpi,
                      audit["requirements"]["dpi_source"], "pHYs is written only after pixel dimensions match; this is metadata plus real raster geometry, not an upsampling claim.")
            if args.require_color == "RGB":
                color_ok = png["color_type"] in (2, 3, 6)
            else:
                color_ok = False
            add_check(audit, "png_color_mode", "passed" if color_ok else "failed", png["color_mode"], args.require_color,
                      audit["requirements"]["color_source"], "PNG has no standard CMYK mode; use a verified external prepress workflow for CMYK.")
            pixels = png.get("pixel_audit", {})
            if pixels.get("status") == "checked":
                ink = pixels.get("ink_coverage")
                add_check(audit, "png_nonblank_pixels", "passed" if ink is not None and ink > 0 else "failed",
                          {"ink_coverage": ink, "ink_bbox_normalized": pixels.get("ink_bbox_normalized"),
                           "distinct_sampled_rgb_colors_capped": pixels.get("distinct_sampled_rgb_colors_capped")},
                          "decoded preview must contain non-background ink", "runtime real-preview policy",
                          pixels.get("scope", "Nonblank pixel observation only."))
            else:
                audit["png_pixel_audit_note"] = pixels
        if exports["pdf"]["status"] == "rendered_and_checked":
            pdf = exports["pdf"]["inspection"]
            sizes = pdf.get("pymupdf_page_sizes_mm") or pdf["media_boxes_mm"]
            if pdf["pdfinfo"].get("page_size_mm"):
                sizes = [pdf["pdfinfo"]["page_size_mm"]]
            size_ok = bool(sizes) and all(abs(size[0] - svg["physical_width_mm"]) <= 0.6 and abs(size[1] - svg["physical_height_mm"]) <= 0.6 for size in sizes)
            add_check(audit, "pdf_page_size", "passed" if size_ok else ("not_checked" if not sizes else "failed"),
                      sizes, [svg["physical_width_mm"], svg["physical_height_mm"]], "SVG physical size or command line")
            page_count = pdf.get("pymupdf_page_count") or pdf["pdfinfo"].get("pages")
            page_count_method = "PyMuPDF page_count" if pdf.get("pymupdf_page_count") is not None else (
                "pdfinfo Pages" if pdf["pdfinfo"].get("pages") is not None else "unavailable")
            if page_count is None and pdf["media_boxes_mm"]:
                page_count = len(pdf["media_boxes_mm"])
                page_count_method = "count of raw MediaBox objects (fallback heuristic)"
            add_check(audit, "pdf_single_page", "passed" if page_count == 1 else ("not_checked" if page_count is None else "failed"),
                      page_count, 1, "runtime single-page graphical abstract contract",
                      "A graphical abstract is one page; multi-page PDF is not accepted as a single-page deliverable. Count method: " + page_count_method + ".")
            text_layer = pdf.get("text_layer_comparison")
            if isinstance(text_layer, dict) and text_layer.get("status") == "checked":
                coverage = text_layer.get("coverage")
                text_status = "failed" if text_layer.get("svg_string_count", 0) > 0 and coverage == 0 else "passed"
                add_check(audit, "pdf_native_text_layer", text_status,
                          {"coverage": coverage, "matched": text_layer.get("matched_string_count"),
                           "total": text_layer.get("svg_string_count"), "missing_strings": text_layer.get("missing_strings")},
                          "PDF must expose at least one source-SVG label as extractable native text; zero coverage indicates rasterized or missing labels",
                          "runtime editable/native export policy", text_layer.get("scope", "Best-effort text extraction only."))
            fonts = pdf["fonts"]
            if fonts["status"] == "checked":
                font_status = "passed" if fonts["all_embedded"] else "failed"
            elif fonts["status"] == "failed":
                font_status = "failed"
            else:
                font_status = "not_checked"
            add_check(audit, "pdf_fonts_embedded", font_status, fonts, "every PDF font embedded; no silent substitution claim",
                      "runtime export policy", "Without pdffonts, detected PyMuPDF font-program extraction is used; with neither inspector this remains unverified. SVG text editability is separately required.")

            def normalized_font_name(value: str) -> str:
                value = re.sub(r"^[A-Z]{6}\+", "", value.strip())
                return re.sub(r"[^a-z0-9]", "", value.casefold())

            actual_font_names = []
            for font in fonts.get("items", []):
                name = font.get("basefont") or font.get("descriptor", "").split(" ")[0]
                if name:
                    actual_font_names.append(name)
            generic = {"serif", "sans-serif", "monospace", "system-ui", "cursive", "fantasy"}
            exact_requests = [family for family in svg["font_families"] if family.casefold() not in generic]
            actual_normalized = [normalized_font_name(name) for name in actual_font_names]
            unmatched = []
            for requested in exact_requests:
                normalized_requested = normalized_font_name(requested)
                if not any(normalized_requested and (normalized_requested in actual or actual in normalized_requested)
                           for actual in actual_normalized):
                    unmatched.append(requested)
            if fonts["status"] == "checked":
                if not exact_requests:
                    identity_status = "not_applicable"
                else:
                    identity_status = "passed" if actual_font_names and not unmatched else "failed"
            elif fonts["status"] == "failed":
                identity_status = "failed"
            else:
                identity_status = "not_checked"
            add_check(audit, "pdf_requested_font_correspondence", identity_status,
                      {"requested": svg["font_families"], "actual": actual_font_names, "unmatched": unmatched},
                      "actual font corresponds to each non-generic requested family; generic families disclose actual fonts",
                      "editable SVG/export font policy",
                      "Subset prefixes and style suffixes are normalized. Metric-compatible or silent substitutes remain mismatches, not claimed identities. With only generic aliases requested, actual exported basefonts are disclosed but no family correspondence is claimed.")
            operators = pdf["content_operator_audit"]
            counts = operators["color_operators"]
            if operators["status"] == "not_checked":
                color_status = "not_checked"
            elif args.require_color == "CMYK":
                color_status = "passed" if counts["cmyk"] > 0 and counts["rgb"] == 0 else "failed"
            else:
                color_status = "passed" if counts["cmyk"] == 0 and (counts["rgb"] + counts["gray"] > 0) else "failed"
            add_check(audit, "pdf_color_operators", color_status, counts, args.require_color,
                      audit["requirements"]["color_source"], operators["scope"])
        families = font_availability(svg["font_families"], tools, args.timeout)
        audit["font_availability"] = families
        if families["status"] == "checked":
            missing = [entry["requested"] for entry in families["families"] if not entry["exact_family_found"] and not entry["generic_fallback"]]
            add_check(audit, "requested_font_families_available", "failed" if missing else "passed",
                      families["families"], "all non-generic requested families visible to fontconfig", "editable SVG font policy")
        elif families["status"] == "failed":
            add_check(audit, "requested_font_families_available", "failed", families,
                      "font inventory tool executed successfully", "editable SVG font policy", "fc-list was detected but failed; this is a tool failure, not a missing-font finding.")
        else:
            generic_only = bool(svg["font_families"]) and all(
                family.casefold() in {"serif", "sans-serif", "monospace", "system-ui", "cursive", "fantasy"}
                for family in svg["font_families"])
            if generic_only:
                add_check(audit, "requested_font_families_available", "not_applicable",
                          svg["font_families"], "no specific family was requested", "editable SVG font policy",
                          "Only generic CSS font aliases are requested, so no specific family can be verified as installed. The exported PDF fonts are disclosed separately; a future editor may render the SVG with a different local sans/serif face.")
            else:
                add_check(audit, "requested_font_families_available", "not_checked", families,
                          "font availability must be checked when a font inventory tool exists", "editable SVG font policy",
                          "A successful PDF embedding check can establish exported fonts, but not future edit-machine availability.")
        if args.min_font_size_pt is not None:
            minimum = min(svg["font_sizes_pt_at_requested_size"]) if svg["font_sizes_pt_at_requested_size"] else None
            add_check(audit, "minimum_font_size", "passed" if minimum is not None and minimum + 1e-6 >= args.min_font_size_pt else "failed",
                      minimum, args.min_font_size_pt, "command line", "Computed from native editable SVG text, not inferred from raster pixels.")
        else:
            add_check(audit, "minimum_font_size", "not_checked", svg["font_sizes_pt_at_requested_size"], None,
                      "not specified", "Observed values at the actual requested physical size are reported; no journal threshold is invented.")
        if args.min_line_width_mm is not None:
            minimum_width = min(svg["line_widths_mm_at_requested_size"]) if svg["line_widths_mm_at_requested_size"] else None
            add_check(audit, "minimum_line_width", "passed" if minimum_width is not None and minimum_width + 1e-9 >= args.min_line_width_mm else "failed",
                      minimum_width, args.min_line_width_mm, "command line", "Computed from SVG strokes at final physical size; raster line widths cannot be certified by pixel inspection alone.")
        else:
            add_check(audit, "minimum_line_width", "not_checked", svg["line_widths_mm_at_requested_size"], None,
                      "not specified", "Observed values are reported; no journal threshold is invented.")
        source_unchanged = sha256(svg_path.read_bytes()) == svg["sha256"]
        audit["source_svg_unchanged_during_export"] = source_unchanged
        add_check(audit, "source_svg_unchanged", "passed" if source_unchanged else "failed",
                  source_unchanged, True, "source-preservation policy")

        failed = [check for check in audit["checks"] if check["status"] == "failed"]
        unverified = [check for check in audit["checks"] if check["status"] == "not_checked"]
        # Unspecified optional thresholds are observations, not failed contract checks.
        unverified_required = [check for check in unverified if check["requirement_source"] != "not specified"]
        if failed:
            audit["status"] = "failed"
            code = 4
        elif unverified_required:
            fonts_only = all(check["name"] in ("pdf_fonts_embedded", "pdf_requested_font_correspondence", "requested_font_families_available") for check in unverified_required)
            if args.allow_unverified_fonts and fonts_only:
                audit["status"] = "partial"
                code = 0
            else:
                audit["status"] = "partial"
                code = 5
        else:
            audit["status"] = "passed"
            code = 0
        return finish(code)
    except ExportError as exc:
        audit["errors"].append({"code": exc.code, "kind": exc.kind, "message": str(exc)})
        audit["status"] = "failed"
        return finish(exc.exit_code)
    except (OSError, ValueError, ET.ParseError) as exc:
        audit["errors"].append({"code": "EXPORT_CHECK_FAILURE", "kind": "tool_failure", "message": str(exc)})
        audit["status"] = "failed"
        return finish(4)


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--svg", required=True, help="Actual native editable SVG")
    parser.add_argument("--output-dir", required=True, help="Directory for real PNG and PDF previews")
    parser.add_argument("--basename", required=True, help="Output file stem, without extension")
    parser.add_argument("--audit", required=True, help="Export/technical audit JSON path")
    parser.add_argument("--dpi", type=float, default=300, help="Raster resolution; default 300 is a preview preset, not a journal claim")
    parser.add_argument("--width-mm", type=float, help="Final physical width; requires --height-mm and matching aspect ratio")
    parser.add_argument("--height-mm", type=float, help="Final physical height; requires --width-mm")
    parser.add_argument("--require-color", choices=("RGB", "CMYK"), default="RGB", help="Required color policy; CMYK is not silently converted")
    parser.add_argument("--min-font-size-pt", type=float, help="Optional actual task/template minimum")
    parser.add_argument("--min-line-width-mm", type=float, help="Optional actual task/template minimum at final size")
    parser.add_argument("--thumbnail-width-mm", type=float, help="Optional final single-column/thumbnail width used only for estimated legibility observations")
    parser.add_argument("--allow-unverified-fonts", action="store_true", help="Return partial rather than exit 5 when only font verification is unavailable; never marks fonts as passed")
    parser.add_argument("--timeout", type=int, default=120, help="Timeout in seconds for each detected external tool")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = make_parser()
    argv = list(argv) if argv is not None else sys.argv[1:]
    args = parser.parse_args(argv)
    args.dpi_explicit = any(item == "--dpi" or item.startswith("--dpi=") for item in argv)
    args.color_explicit = any(item == "--require-color" or item.startswith("--require-color=") for item in argv)
    if args.timeout <= 0:
        print("specification: --timeout must be positive.", file=sys.stderr)
        return 2
    try:
        return export_command(args)
    except OSError as exc:
        print("tool_failure: " + str(exc), file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
