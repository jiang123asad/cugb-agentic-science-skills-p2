#!/usr/bin/env python3
"""Offline regression tests for pathway_tool using only the synthetic example."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zlib

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pathway_tool as tool  # noqa: E402


class PathwayToolTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="pathway-skill-test-")
        self.work = Path(self.temporary.name)
        self.model_path = EXAMPLES / "synthetic_pathway.json"
        self.model = tool.load_json(self.model_path)

    def tearDown(self):
        self.temporary.cleanup()

    def render(self, model=None, name="pathway"):
        model = model or self.model
        svg = self.work / f"{name}.svg"
        ledger = self.work / f"{name}.provenance.json"
        summary = tool.render_model(
            model, self.model_path, svg, ledger, EXAMPLES,
            show_unapproved=False, strict=True, verify_quotes=True,
        )
        return svg, ledger, summary

    def svg_operations(self, quote):
        return {
            "reason": "Synthetic quote-verification regression test",
            "sources": [{"id": "toy-source", "path": "synthetic_sources.md"}],
            "operations": [{
                "op": "set_text", "id": "label-kinase-0", "text": "ToyKinaseAlpha",
                "evidence": {
                    "status": "direct", "source_id": "toy-source",
                    "locator": "synthetic_sources.md, line 12", "source_text": quote,
                },
            }],
        }

    def svg_args(self, operations_path, output_name="edited.svg"):
        return argparse.Namespace(
            svg=str(self.work / "pathway.svg"), operations=str(operations_path),
            output=str(self.work / output_name),
            original_copy=str(self.work / f"{output_name}.original.svg"),
            record=str(self.work / f"{output_name}.record.json"),
            case_id=self.model["case_id"], source_root=str(EXAMPLES),
            verify_quotes=True, reason="Synthetic regression test",
        )

    def test_strict_render_has_native_layers_and_exact_ledger(self):
        problems, _ = tool.validate_model(self.model, self.model_path, EXAMPLES, True)
        self.assertEqual([], problems.errors)
        self.assertEqual([], problems.warnings)
        svg, ledger_path, summary = self.render()
        self.assertEqual((9, 5, 1), (summary["nodes"], summary["edges"], summary["exclusions"]))
        inspection = tool.inspect_svg(svg)
        self.assertEqual(6, len(inspection["layers"]))
        self.assertEqual(inspection["layers"], inspection["inkscape_layers"])
        root = ET.parse(svg).getroot()
        for layer_id in inspection["layers"]:
            layer = root.find(f".//{{http://www.w3.org/2000/svg}}g[@id='{layer_id}']")
            self.assertEqual("layer", layer.get(f"{{{tool.INKSCAPE_NS}}}groupmode"))
            self.assertTrue(layer.get(f"{{{tool.INKSCAPE_NS}}}label"))
        ledger = tool.load_json(ledger_path)
        edge = next(record for record in ledger["records"] if record["id"] == "e-transport")
        self.assertEqual("tf-cytosolic", edge["semantic_snapshot"]["source"])
        self.assertEqual("cytosol", edge["semantic_snapshot"]["from_compartment"])
        nuclear = next(node for node in self.model["nodes"] if node["id"] == "tf-nuclear")
        self.assertEqual("ToyTF-pSer9", nuclear["modifications"][0]["text"])
        self.assertTrue(ledger["quote_verification"]["requested"])

    def test_model_edit_preserves_source_and_before_after_snapshots(self):
        original_bytes = self.model_path.read_bytes()
        operations = tool.load_json(EXAMPLES / "synthetic_operations.json")
        updated = tool.apply_model_operations(self.model, operations, "Synthetic edit test")
        problems, _ = tool.validate_model(updated, self.work / "edited.json", EXAMPLES, True)
        self.assertEqual([], problems.errors)
        self.assertEqual([], problems.warnings)
        revision = updated["revisions"][-1]
        self.assertEqual(tool.model_hash(self.model), revision["previous_model_sha256"])
        self.assertEqual("ToyKinase", revision["changes"][0]["before"]["label"])
        self.assertEqual("ToyKinaseAlpha", revision["changes"][0]["after"]["label"])
        self.assertEqual(original_bytes, self.model_path.read_bytes())
        self.assertNotEqual(tool.model_hash(self.model), tool.model_hash(updated))

    def test_svg_edit_verifies_quote_and_preserves_original_and_ids(self):
        svg, _, _ = self.render()
        original = svg.read_bytes()
        original_ids = {element.get("id") for element in ET.parse(svg).getroot().iter() if element.get("id")}
        quote = "ToyKinaseAlpha is an alternative exact label for ToyKinase in this toy source."
        operations_path = self.work / "svg_operations.json"
        tool.write_json(operations_path, self.svg_operations(quote))
        args = self.svg_args(operations_path)
        tool.command_svg_edit(args)
        self.assertEqual(original, Path(args.original_copy).read_bytes())
        edited_root = ET.parse(args.output).getroot()
        edited_ids = {element.get("id") for element in edited_root.iter() if element.get("id")}
        self.assertEqual(original_ids, edited_ids)
        label = edited_root.find(".//{http://www.w3.org/2000/svg}text[@id='label-kinase-0']")
        self.assertEqual("ToyKinaseAlpha", label.text)
        record = tool.load_json(Path(args.record))
        self.assertTrue(record["evidence_verification"]["utf8_quotes_checked"])
        self.assertEqual(hashlib.sha256(original).hexdigest(), record["source_sha256"])

    def test_svg_edit_rejects_quote_not_in_referenced_source(self):
        self.render()
        operations_path = self.work / "bad_svg_operations.json"
        tool.write_json(operations_path, self.svg_operations("ToyKinaseAlpha appears in this fabricated quote only."))
        args = self.svg_args(operations_path, "rejected.svg")
        with self.assertRaises(tool.ToolError) as caught:
            tool.command_svg_edit(args)
        self.assertEqual("E_QUOTE_MISMATCH", caught.exception.code)
        self.assertFalse(Path(args.output).exists())
        self.assertFalse(Path(args.original_copy).exists())

    def test_invalid_membrane_role_and_overlap_are_detected(self):
        invalid = copy.deepcopy(self.model)
        receptor = next(node for node in invalid["nodes"] if node["id"] == "receptor")
        receptor["compartment"] = "cytosol"
        receptor["location_role"] = "membrane_bound"
        problems, _ = tool.validate_model(invalid, self.model_path, EXAMPLES, False)
        self.assertIn("E_MEMBRANE_ROLE", {problem["code"] for problem in problems.errors})
        overlap = copy.deepcopy(self.model)
        ligand = next(node for node in overlap["nodes"] if node["id"] == "ligand")
        context = next(node for node in overlap["nodes"] if node["id"] == "cell-context")
        context["x"], context["y"] = ligand["x"], ligand["y"]
        problems, _ = tool.validate_model(overlap, self.model_path, EXAMPLES, False)
        self.assertIn("W_NODE_OVERLAP", {problem["code"] for problem in problems.warnings})
        with self.assertRaises(tool.ToolError):
            problems.raise_if_invalid(strict=True)

    def test_result_audit_rejects_stale_ledger_and_blocking_complete(self):
        svg, ledger_path, _ = self.render()
        ledger = tool.load_json(ledger_path)
        ledger["model_sha256"] = "0" * 64
        tool.write_json(ledger_path, ledger)
        result = {
            "case_id": self.model["case_id"], "status": "partial",
            "editable_svg": str(svg), "png_preview": None, "pdf_export": None,
            "provenance_ledger": str(ledger_path),
            "placeholder_fields": ["png_preview", "pdf_export"],
            "sources": [{"id": "toy-source", "path": str(EXAMPLES / "synthetic_sources.md")}],
            "uncertainties": [], "changes": [],
            "artifacts": {"metadata": {"status": "partial"}},
        }
        result_path = self.work / "result.json"
        tool.write_json(result_path, result)
        args = argparse.Namespace(
            result=str(result_path), case=str(EXAMPLES / "synthetic_case.json"),
            output_root=str(self.work), model=str(self.model_path), ledger=str(ledger_path),
            svg=str(svg), export_report=None, source_root=str(EXAMPLES),
            verify_quotes=True, strict=False,
        )
        with self.assertRaises(tool.ToolError) as caught:
            tool.command_check_result(args)
        self.assertIn("E_MODEL_HASH", str(caught.exception))
        ledger["model_sha256"] = tool.model_hash(self.model)
        tool.write_json(ledger_path, ledger)
        result["status"] = "complete"
        result["placeholder_fields"] = []
        tool.write_json(result_path, result)
        with self.assertRaises(tool.ToolError) as caught:
            tool.command_check_result(args)
        self.assertIn("E_BLOCKING_ISSUE", str(caught.exception))

    def test_truncated_png_is_not_accepted(self):
        ihdr = struct.pack(">IIBBBBB", 10, 10, 8, 2, 0, 0, 0)
        payload = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr) & 0xffffffff)
        fake = self.work / "truncated.png"
        fake.write_bytes(payload)
        with self.assertRaises(tool.ToolError) as caught:
            tool.inspect_png(fake)
        self.assertEqual("E_PNG_CHECK", caught.exception.code)


if __name__ == "__main__":
    unittest.main(verbosity=2)
