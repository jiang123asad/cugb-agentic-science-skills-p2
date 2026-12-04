#!/usr/bin/env python3
"""Read-only PPTX/ZIP forensics for academic template and whole-deck adaptation.

Pure standard library (Pillow optional for real image pixel sizes).  No network,
no writes to the inspected package, no cwd assumptions.  This module reports
what is actually inside the file; it never certifies scientific content,
aesthetic quality, or successful rendering.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

FORENSICS_VERSION = "1.1.0"
EMUS_PER_INCH = 914400
EMUS_PER_POINT = 12700

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
}
A = NS["a"]
P = NS["p"]
R = NS["r"]
REL_SLIDE_LAYOUT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
REL_SLIDE_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster"
REL_THEME = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"
REL_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
REL_NOTES_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide"
LATENT_PH = {"dt", "ftr", "sldNum"}
FIGREF_RE = re.compile(
    r"(?:\b(?:Figure|Fig\.?|Table|Tbl\.?|Scheme|Equation|Eq\.?)\s*[\-–]?\s*\d+[A-Za-z]?(?:\s*[\-–]\s*\d+)?"
    r"|[图表]\s*\d+(?:[\-–.]\d+)?)",
    re.IGNORECASE,
)


def qn(tag: str) -> str:
    prefix, local = tag.split(":", 1)
    return "{%s}%s" % (NS[prefix], local)


def sha256_bytes(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical_hash(value: Any) -> str:
    return sha256_bytes(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def inches(value: int | None) -> float | None:
    return None if value is None else round(int(value) / EMUS_PER_INCH, 4)


def emu_from_inches(value: float) -> int:
    return int(round(float(value) * EMUS_PER_INCH))


def parse_xml(blob: bytes, partname: str = "") -> ET.Element:
    try:
        return ET.fromstring(blob)
    except ET.ParseError as exc:
        raise ValueError(f"Malformed XML in {partname or 'part'}: {exc}") from exc


def rels_name(partname: str) -> str:
    directory, _, base = partname.rpartition("/")
    return f"{directory}/_rels/{base}.rels"


def parent_dir(partname: str) -> str:
    return partname.rsplit("/", 1)[0] if "/" in partname else ""


def resolve_target(source_part: str, target: str) -> str:
    """Resolve an internal relationship Target to an absolute part name."""
    if target.startswith("/"):
        return target.lstrip("/")
    segments = parent_dir(source_part).split("/") if parent_dir(source_part) else []
    for piece in target.split("/"):
        if piece in ("", "."):
            continue
        if piece == "..":
            if segments:
                segments.pop()
        else:
            segments.append(piece)
    return "/".join(segments)


def relative_target(source_part: str, target_part: str) -> str:
    source_segments = parent_dir(source_part).split("/") if parent_dir(source_part) else []
    target_segments = target_part.split("/")
    common = 0
    while common < len(source_segments) and common < len(target_segments) - 1 and source_segments[common] == target_segments[common]:
        common += 1
    ups = len(source_segments) - common
    return "/".join([".."] * ups + target_segments[common:])


def read_rels(parts: dict[str, bytes], partname: str) -> list[dict[str, Any]]:
    name = rels_name(partname)
    if name not in parts:
        return []
    root = parse_xml(parts[name], name)
    rels = []
    for rel in root.findall(qn("pr:Relationship")):
        target = rel.get("Target", "")
        external = rel.get("TargetMode") == "External"
        rels.append({
            "id": rel.get("Id"),
            "type": rel.get("Type"),
            "target": target,
            "external": external,
            "resolved_part": None if external else resolve_target(partname, target),
        })
    return rels


def relationship(rels: list[dict[str, Any]], reltype: str) -> dict[str, Any] | None:
    for rel in rels:
        if rel.get("type") == reltype:
            return rel
    return None


def theme_info(blob: bytes, partname: str) -> dict[str, Any]:
    root = parse_xml(blob, partname)
    scheme = root.find(".//" + qn("a:clrScheme"))
    colors: dict[str, str | None] = {}
    color_kinds: dict[str, str] = {}
    if scheme is not None:
        for child in list(scheme):
            name = child.tag.split("}", 1)[-1]
            srgb = child.find(qn("a:srgbClr"))
            sysclr = child.find(qn("a:sysClr"))
            if srgb is not None:
                colors[name] = (srgb.get("val") or "").upper()
                color_kinds[name] = "srgb"
            elif sysclr is not None:
                colors[name] = (sysclr.get("lastClr") or "").upper() or None
                color_kinds[name] = "sys:" + str(sysclr.get("val"))
            else:
                colors[name] = None
                color_kinds[name] = "unresolved"
    fonts: dict[str, Any] = {}
    for role in ("majorFont", "minorFont"):
        node = root.find(".//" + qn("a:" + role))
        if node is None:
            continue
        entry: dict[str, Any] = {}
        for kind in ("latin", "ea", "cs"):
            item = node.find(qn("a:" + kind))
            entry[kind] = item.get("typeface") if item is not None else None
        entry["supplemental"] = {
            item.get("script"): item.get("typeface")
            for item in node.findall(qn("a:font"))
        }
        fonts[role] = entry
    return {
        "partname": partname,
        "name": root.get("name"),
        "color_scheme_name": scheme.get("name") if scheme is not None else None,
        "colors": colors,
        "color_kinds": color_kinds,
        "fonts": fonts,
        "sha256": sha256_bytes(blob),
    }


def xfrm_info(node: ET.Element | None) -> dict[str, Any] | None:
    if node is None:
        return None
    off = node.find(qn("a:off"))
    ext = node.find(qn("a:ext"))
    result: dict[str, Any] = {}
    if off is not None:
        result["x"] = int(off.get("x", "0"))
        result["y"] = int(off.get("y", "0"))
    if ext is not None:
        result["cx"] = int(ext.get("cx", "0"))
        result["cy"] = int(ext.get("cy", "0"))
    for key in ("rot", "flipH", "flipV"):
        if node.get(key) is not None:
            result[key] = node.get(key)
    result["inches"] = {k: inches(v) for k, v in list(result.items()) if k in ("x", "y", "cx", "cy")}
    return result


def placeholder_info(node: ET.Element | None) -> dict[str, Any] | None:
    if node is None:
        return None
    return {
        "type": node.get("type") or "body-default",
        "idx": int(node.get("idx", "0")),
        "orient": node.get("orient"),
        "sz": node.get("sz"),
    }


def fill_info(node: ET.Element | None) -> dict[str, Any] | None:
    if node is None:
        return None
    srgb = node.find(".//" + qn("a:srgbClr"))
    scheme = node.find(".//" + qn("a:schemeClr"))
    sysclr = node.find(".//" + qn("a:sysClr"))
    if srgb is not None:
        return {"kind": "srgb", "value": (srgb.get("val") or "").upper()}
    if scheme is not None:
        return {"kind": "scheme", "value": scheme.get("val")}
    if sysclr is not None:
        return {"kind": "sys", "value": sysclr.get("val"), "last": sysclr.get("lastClr")}
    return None


def text_style_levels(node: ET.Element | None) -> dict[str, Any]:
    levels: dict[str, Any] = {}
    if node is None:
        return levels
    for level in range(1, 10):
        item = node.find(qn(f"a:lvl{level}pPr"))
        if item is None:
            continue
        defrpr = item.find(qn("a:defRPr"))
        entry: dict[str, Any] = {}
        if item.get("marL") is not None:
            entry["marL"] = int(item.get("marL", "0"))
        if item.get("indent") is not None:
            entry["indent"] = int(item.get("indent", "0"))
        if item.get("algn") is not None:
            entry["algn"] = item.get("algn")
        if defrpr is not None:
            if defrpr.get("sz") is not None:
                entry["size_pt"] = int(defrpr.get("sz", "1800")) / 100
            if defrpr.get("b") is not None:
                entry["bold"] = defrpr.get("b") == "1"
            latin = defrpr.find(qn("a:latin"))
            ea = defrpr.find(qn("a:ea"))
            if latin is not None:
                entry["latin"] = latin.get("typeface")
            if ea is not None:
                entry["ea"] = ea.get("typeface")
            fill = fill_info(defrpr.find(qn("a:solidFill")))
            if fill:
                entry["color"] = fill
        levels[str(level)] = entry
    return levels


def shape_text(shape: ET.Element) -> str:
    paragraphs = []
    for para in shape.findall(".//" + qn("a:p")):
        chunks = []
        for node in para.iter():
            if node.tag == qn("a:t"):
                chunks.append(node.text or "")
            elif node.tag == qn("a:br"):
                chunks.append("\n")
            elif node.tag == qn("a:fld"):
                chunks.append("".join(t.text or "" for t in node.findall(".//" + qn("a:t"))))
        paragraphs.append("".join(chunks))
    return "\n".join(paragraphs)


def run_info(run: ET.Element) -> dict[str, Any]:
    rpr = run.find(qn("a:rPr"))
    info: dict[str, Any] = {"text": "".join(t.text or "" for t in run.findall(qn("a:t")))}
    if rpr is None:
        return info
    if rpr.get("sz") is not None:
        info["size_pt"] = int(rpr.get("sz", "1800")) / 100
    for attr, key in (("b", "bold"), ("i", "italic"), ("u", "underline"), ("lang", "lang")):
        if rpr.get(attr) is not None:
            info[key] = rpr.get(attr)
    for kind in ("latin", "ea", "cs"):
        node = rpr.find(qn("a:" + kind))
        if node is not None:
            info[kind] = node.get("typeface")
    fill = fill_info(rpr.find(qn("a:solidFill")))
    if fill:
        info["color"] = fill
    return info


def body_pr_info(txbody: ET.Element | None) -> dict[str, Any]:
    if txbody is None:
        return {}
    bodypr = txbody.find(qn("a:bodyPr"))
    if bodypr is None:
        return {}
    info: dict[str, Any] = {"insets_emu": {}}
    for attr in ("lIns", "tIns", "rIns", "bIns", "anchor", "wrap", "vert"):
        if bodypr.get(attr) is not None:
            if attr.endswith("Ins"):
                info["insets_emu"][attr] = int(bodypr.get(attr, "0"))
            else:
                info[attr] = bodypr.get(attr)
    autofit = "inherited"
    scale = None
    if bodypr.find(qn("a:noAutofit")) is not None:
        autofit = "none"
    elif bodypr.find(qn("a:spAutoFit")) is not None:
        autofit = "shape_grows"
    else:
        norm = bodypr.find(qn("a:normAutofit"))
        if norm is not None:
            autofit = "shrink_text"
            if norm.get("fontScale") is not None:
                scale = int(norm.get("fontScale", "100000")) / 100000
    info["autofit"] = autofit
    info["font_scale"] = scale
    return info


def shape_info(shape: ET.Element, slide_part: str, parts: dict[str, bytes], rels: list[dict[str, Any]], image_sizes: dict[str, Any] | None = None) -> dict[str, Any]:
    tag = shape.tag.split("}", 1)[-1]
    cnvpr = shape.find(".//" + qn("p:cNvPr"))
    ph = shape.find(".//" + qn("p:nvPr") + "/" + qn("p:ph"))
    if ph is None:
        ph = shape.find(".//" + qn("p:ph"))
    sppr = shape.find(qn("p:spPr"))
    if sppr is None:
        sppr = shape.find(qn("p:grpSpPr"))
    xfrm = None
    if sppr is not None:
        xfrm = sppr.find(qn("a:xfrm"))
    if xfrm is None:
        xfrm = shape.find(qn("p:xfrm"))
    info: dict[str, Any] = {
        "element": tag,
        "shape_id": int(cnvpr.get("id", "0")) if cnvpr is not None else None,
        "name": cnvpr.get("name") if cnvpr is not None else None,
        "descr": cnvpr.get("descr") if cnvpr is not None else None,
        "placeholder": placeholder_info(ph),
        "bounds_emu": xfrm_info(xfrm),
        "geometry_inherited": xfrm is None,
        "text": shape_text(shape),
    }
    fill = fill_info(sppr.find(qn("a:solidFill")) if sppr is not None else None)
    if fill:
        info["fill"] = fill
    txbody = shape.find(qn("p:txBody"))
    if txbody is not None:
        info["body"] = body_pr_info(txbody)
        info["list_style_levels"] = text_style_levels(txbody.find(qn("a:lstStyle")))
        runs = []
        paragraphs = []
        for para in txbody.findall(qn("a:p")):
            ppr = para.find(qn("a:pPr"))
            level = int(ppr.get("lvl", "0")) + 1 if ppr is not None else 1
            para_runs = [run_info(r) for r in para.findall(qn("a:r"))]
            for fld in para.findall(qn("a:fld")):
                para_runs.append({"text": "".join(t.text or "" for t in fld.findall(".//" + qn("a:t"))), "field_type": fld.get("type")})
            runs.extend(para_runs)
            paragraphs.append({
                "level": level,
                "text": "".join(r.get("text", "") for r in para_runs),
                "runs": para_runs,
                "explicit_size_pt": int(ppr.find(qn("a:defRPr")).get("sz", "0")) / 100 if ppr is not None and ppr.find(qn("a:defRPr")) is not None and ppr.find(qn("a:defRPr")).get("sz") else None,
            })
        info["runs"] = runs
        info["paragraphs"] = paragraphs
    if tag == "pic":
        blip = shape.find(".//" + qn("a:blip"))
        embed = blip.get(qn("r:embed")) if blip is not None else None
        rel = next((r for r in rels if r["id"] == embed), None)
        srcrect = shape.find(".//" + qn("a:srcRect"))
        crop = {k: int(srcrect.get(k, "0")) / 100000 for k in ("l", "t", "r", "b")} if srcrect is not None else {"l": 0, "t": 0, "r": 0, "b": 0}
        info["image"] = {
            "r_id": embed,
            "partname": rel.get("resolved_part") if rel else None,
            "external": rel.get("external") if rel else None,
            "crop_fraction": crop,
        }
        if rel and rel.get("resolved_part") in parts:
            blob = parts[rel["resolved_part"]]
            info["image"]["sha256"] = sha256_bytes(blob)
            info["image"]["bytes"] = len(blob)
            if image_sizes and rel["resolved_part"] in image_sizes:
                info["image"].update(image_sizes[rel["resolved_part"]])
    # Stable content fingerprint for optimistic-concurrency preconditions.
    # Optional Pillow-derived pixel/decode fields are deliberately excluded so
    # --no-pixels and full inspection produce the same precondition hash.
    hash_record = dict(info)
    if isinstance(hash_record.get("image"), dict):
        optional = {"width_px", "height_px", "format", "frames", "decode_error"}
        hash_record["image"] = {k: v for k, v in hash_record["image"].items() if k not in optional}
    info["shape_sha256"] = canonical_hash(hash_record)
    return info


def image_pixel_sizes(parts: dict[str, bytes]) -> dict[str, Any]:
    sizes: dict[str, Any] = {}
    try:
        from PIL import Image  # type: ignore
    except Exception:
        return sizes
    import io
    for name, blob in parts.items():
        if not name.startswith("ppt/media/"):
            continue
        try:
            with Image.open(io.BytesIO(blob)) as image:
                sizes[name] = {"width_px": image.width, "height_px": image.height, "format": image.format, "frames": getattr(image, "n_frames", 1)}
        except Exception as exc:
            sizes[name] = {"decode_error": str(exc)}
    return sizes


def layout_info(parts: dict[str, bytes], partname: str) -> dict[str, Any]:
    root = parse_xml(parts[partname], partname)
    rels = read_rels(parts, partname)
    master_rel = relationship(rels, REL_SLIDE_MASTER)
    csld = root.find(qn("p:cSld"))
    shapes = []
    sp_tree = root.find(".//" + qn("p:spTree"))
    if sp_tree is not None:
        for shape in list(sp_tree):
            if shape.tag in (qn("p:sp"), qn("p:pic"), qn("p:graphicFrame"), qn("p:grpSp"), qn("p:cxnSp")):
                shapes.append(shape_info(shape, partname, parts, rels))
    bg = root.find(".//" + qn("p:bg"))
    return {
        "partname": partname,
        "name": csld.get("name") if csld is not None else None,
        "type": root.get("type"),
        "preserve": root.get("preserve"),
        "show_master_shapes": root.get("showMasterSp") != "0",
        "master_part": master_rel.get("resolved_part") if master_rel else None,
        "background": fill_info(bg),
        "placeholders": [s for s in shapes if s.get("placeholder")],
        "shapes": shapes,
        "text_styles": {
            role: text_style_levels(root.find(qn("p:" + role)))
            for role in ("txStyles",)
        },
        "sha256": sha256_bytes(parts[partname]),
    }


def master_info(parts: dict[str, bytes], partname: str) -> dict[str, Any]:
    root = parse_xml(parts[partname], partname)
    rels = read_rels(parts, partname)
    theme_rel = relationship(rels, REL_THEME)
    layouts = []
    for rel in rels:
        if rel.get("type") == REL_SLIDE_LAYOUT and rel.get("resolved_part") in parts:
            layouts.append(rel["resolved_part"])
    txstyles = root.find(qn("p:txStyles"))
    styles = {}
    if txstyles is not None:
        for role in ("titleStyle", "bodyStyle", "otherStyle"):
            styles[role] = text_style_levels(txstyles.find(qn("p:" + role)))
    sp_tree = root.find(".//" + qn("p:spTree"))
    shapes = []
    if sp_tree is not None:
        for shape in list(sp_tree):
            if shape.tag in (qn("p:sp"), qn("p:pic"), qn("p:graphicFrame"), qn("p:grpSp"), qn("p:cxnSp")):
                shapes.append(shape_info(shape, partname, parts, rels))
    return {
        "partname": partname,
        "theme_part": theme_rel.get("resolved_part") if theme_rel else None,
        "layout_parts": sorted(layouts),
        "text_styles": styles,
        "background": fill_info(root.find(".//" + qn("p:bg"))),
        "shapes": shapes,
        "sha256": sha256_bytes(parts[partname]),
    }


def inspect_deck(path: str | Path, *, pixels: bool = True, max_text_chars: int = 4000) -> dict[str, Any]:
    """Deep, deterministic inspection of one PPTX package."""
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"PPTX not found: {path}")
    if path.suffix.lower() not in (".pptx", ".pptm", ".potx", ".ppsx"):
        raise ValueError(f"Expected a PPTX-family OPC package, got: {path.name}")
    try:
        with zipfile.ZipFile(path) as zf:
            bad = zf.testzip()
            if bad:
                raise ValueError(f"Corrupt ZIP member {bad} in {path}")
            parts = {name: zf.read(name) for name in zf.namelist() if not name.endswith("/")}
    except zipfile.BadZipFile as exc:
        raise ValueError(f"Not a valid PPTX ZIP package: {path}: {exc}") from exc
    if "ppt/presentation.xml" not in parts:
        raise ValueError(f"Missing ppt/presentation.xml; not a presentation package: {path}")
    presentation = parse_xml(parts["ppt/presentation.xml"], "ppt/presentation.xml")
    pres_rels = read_rels(parts, "ppt/presentation.xml")
    sldsz = presentation.find(qn("p:sldSz"))
    width = int(sldsz.get("cx", "0")) if sldsz is not None else None
    height = int(sldsz.get("cy", "0")) if sldsz is not None else None
    pixels_map = image_pixel_sizes(parts) if pixels else {}
    themes = {name: theme_info(blob, name) for name, blob in sorted(parts.items()) if name.startswith("ppt/theme/") and name.endswith(".xml")}
    masters = {name: master_info(parts, name) for name, blob in sorted(parts.items()) if re.fullmatch(r"ppt/slideMasters/slideMaster\d+\.xml", name)}
    layouts = {name: layout_info(parts, name) for name, blob in sorted(parts.items()) if re.fullmatch(r"ppt/slideLayouts/slideLayout\d+\.xml", name)}
    master_order = []
    for node in presentation.findall(".//" + qn("p:sldMasterId")):
        rid = node.get(qn("r:id"))
        rel = next((r for r in pres_rels if r["id"] == rid), None)
        master_order.append({"id": node.get("id"), "r_id": rid, "part": rel.get("resolved_part") if rel else None})
    slides = []
    for position, node in enumerate(presentation.findall(".//" + qn("p:sldId")), 1):
        rid = node.get(qn("r:id"))
        rel = next((r for r in pres_rels if r["id"] == rid), None)
        partname = rel.get("resolved_part") if rel else None
        entry: dict[str, Any] = {"position": position, "presentation_id": node.get("id"), "r_id": rid, "partname": partname}
        if partname not in parts:
            entry["error"] = "slide part missing"
            slides.append(entry)
            continue
        slide_rels = read_rels(parts, partname)
        layout_rel = relationship(slide_rels, REL_SLIDE_LAYOUT)
        layout_part = layout_rel.get("resolved_part") if layout_rel else None
        root = parse_xml(parts[partname], partname)
        sp_tree = root.find(".//" + qn("p:spTree"))
        shapes = []
        if sp_tree is not None:
            for shape in list(sp_tree):
                if shape.tag in (qn("p:sp"), qn("p:pic"), qn("p:graphicFrame"), qn("p:grpSp"), qn("p:cxnSp")):
                    item = shape_info(shape, partname, parts, slide_rels, pixels_map)
                    if item.get("text") and len(item["text"]) > max_text_chars:
                        item["text"] = item["text"][:max_text_chars] + "…[truncated]"
                    shapes.append(item)
        notes_rel = relationship(slide_rels, REL_NOTES_SLIDE)
        notes_text = None
        if notes_rel and notes_rel.get("resolved_part") in parts:
            notes_root = parse_xml(parts[notes_rel["resolved_part"]], notes_rel["resolved_part"])
            if notes_root.tag != qn("p:notes"):
                raise ValueError(f"Invalid notes part root in {notes_rel['resolved_part']}: expected p:notes, got {notes_root.tag}")
            notes_text = "\n".join(
                shape_text(sp) for sp in notes_root.findall(".//" + qn("p:sp"))
                if (sp.find(".//" + qn("p:ph")) is not None and sp.find(".//" + qn("p:ph")).get("type") == "body")
            )
        entry.update({
            "layout_part": layout_part,
            "layout_name": layouts.get(layout_part, {}).get("name"),
            "show_master_shapes": root.get("showMasterSp") != "0",
            "background": fill_info(root.find(".//" + qn("p:bg"))),
            "shapes": shapes,
            "shape_ids": [s.get("shape_id") for s in shapes],
            "notes_part": notes_rel.get("resolved_part") if notes_rel else None,
            "notes_text": notes_text,
            "notes_sha256": sha256_bytes(notes_text.encode("utf-8")) if notes_text is not None else None,
            "figure_table_references": sorted(set(FIGREF_RE.findall("\n".join(s.get("text", "") for s in shapes)))),
            "sha256": sha256_bytes(parts[partname]),
        })
        slides.append(entry)
    used_layouts = sorted({s.get("layout_part") for s in slides if s.get("layout_part")})
    used_masters = sorted({layouts.get(l, {}).get("master_part") for l in used_layouts if layouts.get(l, {}).get("master_part")})
    used_themes = sorted({masters.get(m, {}).get("theme_part") for m in used_masters if masters.get(m, {}).get("theme_part")})
    font_tokens: dict[str, list[str]] = {}
    for slide in slides:
        for shape in slide.get("shapes", []):
            for run in shape.get("runs", []):
                for key in ("latin", "ea", "cs"):
                    if run.get(key):
                        font_tokens.setdefault(run[key], []).append(f"slide {slide['position']} shape {shape.get('shape_id')}")
    # Notes masters may legitimately add an auxiliary theme while the actual
    # slide template remains unchanged.  Fingerprint only themes attached to
    # slide masters; notes-theme additions must not masquerade as master loss.
    slide_theme_parts = sorted({info.get("theme_part") for info in masters.values() if info.get("theme_part") in themes})
    structural = {
        "slide_size_emu": [width, height],
        "master_parts": {name: info["sha256"] for name, info in masters.items()},
        "layout_parts": {name: info["sha256"] for name, info in layouts.items()},
        "theme_parts": {name: themes[name]["sha256"] for name in slide_theme_parts},
        "slide_layout_assignment": {str(s["position"]): s.get("layout_part") for s in slides},
    }
    return {
        "schema": "pptx-forensics-1.0",
        "tool_version": FORENSICS_VERSION,
        "path": str(path),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "zip_part_count": len(parts),
        "zip_parts": sorted(parts),
        "slide_width_emu": width,
        "slide_height_emu": height,
        "slide_size_emu": [width, height],
        "slide_size_inches": [inches(width), inches(height)],
        "aspect_ratio": round(width / height, 5) if width and height else None,
        "masters": masters,
        "master_order": master_order,
        "layouts": layouts,
        "themes": themes,
        "slides": slides,
        "slide_count": len(slides),
        "used_layout_parts": used_layouts,
        "used_master_parts": used_masters,
        "used_theme_parts": used_themes,
        "explicit_font_tokens": {k: sorted(set(v)) for k, v in sorted(font_tokens.items())},
        "media": {name: {"sha256": sha256_bytes(blob), "bytes": len(blob), **pixels_map.get(name, {})} for name, blob in sorted(parts.items()) if name.startswith("ppt/media/")},
        "template_fingerprint": canonical_hash({k: structural[k] for k in ("slide_size_emu", "master_parts", "layout_parts", "theme_parts")}),
        "deck_fingerprint": canonical_hash(structural),
        "scope": "Structural inspection only; not scientific, aesthetic, or render certification",
    }


def font_families() -> dict[str, Any]:
    """Best-effort installed-font inventory; absence is reported as unknown."""
    if sys.platform.startswith("win"):
        try:
            import winreg  # type: ignore
            families: set[str] = set()
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    key = winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts")
                except OSError:
                    continue
                index = 0
                while True:
                    try:
                        name, _, _ = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    index += 1
                    families.add(re.sub(r"\s*\((?:TrueType|OpenType|PostScript)\)\s*$", "", name).strip())
            if families:
                return {"status": "available", "method": "windows_registry", "families": sorted(families)}
        except Exception as exc:
            return {"status": "unavailable", "method": "windows_registry", "error": str(exc), "families": []}
        return {"status": "unavailable", "method": "windows_registry", "families": []}
    try:
        proc = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True, timeout=30, check=False)
        if proc.returncode == 0:
            families = sorted({part.strip() for line in proc.stdout.splitlines() for part in line.split(",") if part.strip()})
            return {"status": "available", "method": "fc-list", "families": families}
        return {"status": "unavailable", "method": "fc-list", "returncode": proc.returncode, "stderr": proc.stderr[-1000:], "families": []}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"status": "unavailable", "method": "fc-list", "error": str(exc), "families": []}


def compare_template_fingerprints(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Compare used template structures between two inspection dictionaries."""
    before_used = set(before.get("used_layout_parts", []))
    after_used = set(after.get("used_layout_parts", []))
    layout_names_before = {name: before.get("layouts", {}).get(name, {}).get("name") for name in before_used}
    layout_names_after = {name: after.get("layouts", {}).get(name, {}).get("name") for name in after_used}
    return {
        "slide_size_equal": before.get("slide_size_emu") == after.get("slide_size_emu") if "slide_size_emu" in before else [before.get("slide_width_emu"), before.get("slide_height_emu")] == [after.get("slide_width_emu"), after.get("slide_height_emu")],
        "template_fingerprint_equal": before.get("template_fingerprint") == after.get("template_fingerprint"),
        "deck_fingerprint_equal": before.get("deck_fingerprint") == after.get("deck_fingerprint"),
        "used_layout_parts_before": sorted(layout_names_before.items()),
        "used_layout_parts_after": sorted(layout_names_after.items()),
        "used_master_parts_before": before.get("used_master_parts", []),
        "used_master_parts_after": after.get("used_master_parts", []),
        "used_theme_parts_before": before.get("used_theme_parts", []),
        "used_theme_parts_after": after.get("used_theme_parts", []),
    }


if __name__ == "__main__":  # small standalone entry point for portability checks
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pptx")
    parser.add_argument("--output")
    parser.add_argument("--no-pixels", action="store_true")
    args = parser.parse_args()
    report = inspect_deck(args.pptx, pixels=not args.no_pixels)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
        print(json.dumps({"output": args.output, "slides": report["slide_count"], "fingerprint": report["template_fingerprint"]}, ensure_ascii=False))
    else:
        print(text)
