#!/usr/bin/env python3
"""Initialize/finalize result.json without dropping case output_contract fields.

Standard library only.  This script verifies file existence and hashes; it does
not judge scientific correctness or turn an incomplete export into a success.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

VERSION = "1.1.0"


class ResultError(Exception):
    pass


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise ResultError(f"required JSON file is missing: {path}")
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ResultError(f"invalid UTF-8 JSON at {path}: {exc}")


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def dedupe(values: list[Any]) -> list[Any]:
    result = []
    seen = set()
    for value in values:
        key = json.dumps(value, ensure_ascii=False, sort_keys=True)
        if key not in seen:
            seen.add(key)
            result.append(value)
    return result


def schema_properties(contract: Any) -> dict[str, Any] | None:
    """Recognize a JSON-Schema object contract without inventing a wrapper."""
    if (isinstance(contract, dict) and contract.get("type") == "object"
            and isinstance(contract.get("properties"), dict)):
        return contract["properties"]
    return None


def contract_keys(contract: Any) -> list[str]:
    properties = schema_properties(contract)
    if properties is not None:
        return [str(key) for key in properties]
    if isinstance(contract, dict):
        return [str(key) for key in contract]
    if isinstance(contract, list):
        result = []
        for item in contract:
            if isinstance(item, str):
                result.append(item)
            elif isinstance(item, dict):
                name = item.get("field", item.get("name", item.get("key")))
                if isinstance(name, str):
                    result.append(name)
        return result
    return []


def initial_contract_value(descriptor: Any) -> Any:
    # Only explicit contract constants/defaults are copied. Descriptions are not
    # values. JSON-Schema object/array shapes are instantiated so the original
    # structure survives, but unknown scalars stay null and block `complete`.
    if not isinstance(descriptor, dict):
        return None
    if "const" in descriptor:
        return copy.deepcopy(descriptor["const"])
    if "default" in descriptor:
        return copy.deepcopy(descriptor["default"])
    kind = descriptor.get("type")
    if isinstance(kind, list):
        kind = next((item for item in kind if item != "null"), "null")
    if kind == "object" or (kind is None and isinstance(descriptor.get("properties"), dict)):
        return {key: initial_contract_value(value) for key, value in descriptor.get("properties", {}).items()}
    if kind == "array":
        return []
    return None


def contract_descriptor(contract: Any, key: str) -> Any:
    properties = schema_properties(contract)
    if properties is not None:
        return properties.get(key)
    if isinstance(contract, dict):
        return contract.get(key)
    return None


def merge_result(case: dict[str, Any], existing: dict[str, Any], run: dict[str, Any] | None,
                 run_path: Path | None, requested_status: str | None, notes: list[str],
                 uncertainty_notes: list[str], reviewed: bool,
                 audit: dict[str, Any] | None = None, audit_path: Path | None = None) -> tuple[dict[str, Any], bool]:
    if "case_id" not in case:
        raise ResultError("case.json lacks required case_id; refusing to invent one")
    contract = case.get("output_contract", {})
    result = copy.deepcopy(existing)
    result["case_id"] = case["case_id"]
    # Retain the verbatim contract as well as every flattened field it names.
    result["output_contract"] = copy.deepcopy(contract)
    for key in contract_keys(contract):
        if key == "case_id":
            continue
        if key not in result:
            result[key] = initial_contract_value(contract_descriptor(contract, key))

    checks: list[dict[str, Any]] = []
    artifacts: list[dict[str, Any]] = list(result.get("artifacts", [])) if isinstance(result.get("artifacts", []), list) else []
    sources: list[dict[str, Any]] = list(result.get("sources", [])) if isinstance(result.get("sources", []), list) else []
    uncertainty: list[str] = list(result.get("uncertainty", [])) if isinstance(result.get("uncertainty", []), list) else []
    changes: list[dict[str, Any]] = list(result.get("changes", [])) if isinstance(result.get("changes", []), list) else []
    verification_ok = True
    contract_missing = "output_contract" not in case
    contract_unsupported = not isinstance(contract, (dict, list))
    if contract_missing:
        uncertainty.append("case.json has no output_contract; no original fields could be verified, so completion is capped.")
    elif contract_unsupported:
        uncertainty.append("case.output_contract is not an object/list; its fields cannot be enumerated, so completion is capped.")

    run_status = "initializing"
    if run is not None:
        if run.get("run_schema") != "source-value-chart-run-1.0":
            raise ResultError("run JSON has an unsupported or missing run_schema")
        run_status = run.get("status", "partial")
        if run_status not in ("complete", "partial", "failed"):
            run_status = "partial"
            uncertainty.append("Run record had an unrecognized status; conservatively treated as partial.")
        for artifact in run.get("artifacts", []):
            path = Path(artifact.get("path", ""))
            checked = copy.deepcopy(artifact)
            if not path.is_absolute():
                raise ResultError(f"run artifact path is not absolute: {path}")
            if not path.is_file():
                checked["verification"] = "missing"
                checks.append({"check": "artifact_exists", "path": str(path), "status": "fail"})
                verification_ok = False
            else:
                actual_hash = digest(path)
                checked["verification"] = "present"
                checked["actual_sha256"] = actual_hash
                if artifact.get("sha256") and artifact["sha256"] != actual_hash:
                    checked["verification"] = "hash_mismatch"
                    checks.append({"check": "artifact_sha256", "path": str(path), "status": "fail"})
                    verification_ok = False
                else:
                    checks.append({"check": "artifact_sha256", "path": str(path), "status": "pass"})
            artifacts.append(checked)
        for source in run.get("sources", []):
            sources.append(copy.deepcopy(source))
        spec = run.get("spec")
        if isinstance(spec, dict) and spec.get("file"):
            sources.append({"file": spec["file"], "sha256": spec.get("sha256"), "kind": "chart_spec"})
        uncertainty.extend(str(item) for item in run.get("uncertainty", []))
        changes.extend(copy.deepcopy(run.get("changes", [])))
        checks.extend(copy.deepcopy(run.get("checks", [])))
        for export in run.get("exports", []):
            if export.get("status") != "exported":
                checks.append({"check": "requested_export", "format": export.get("format"),
                               "status": "fail", "detail": export.get("detail", export.get("status"))})
        if run_path is not None:
            run_artifact = {"path": str(run_path), "kind": "run_record", "status": "written",
                            "sha256": digest(run_path), "bytes": run_path.stat().st_size,
                            "verification": "present"}
            artifacts.append(run_artifact)

    if audit is not None:
        if audit.get("audit_schema") != "source-value-chart-source-audit-1.0":
            raise ResultError("audit JSON has an unsupported or missing audit_schema")
        audit_status = audit.get("status")
        if audit_status not in ("pass", "pass_with_warnings", "fail"):
            raise ResultError("audit JSON has an unrecognized status")
        checks.append({"check": "source_reread_audit", "status": audit_status,
                       "issue_counts": audit.get("issue_counts"), "report": str(audit_path) if audit_path else None})
        if audit_path is not None:
            artifacts.append({"path": str(audit_path), "kind": "source_reread_audit", "status": "written",
                              "sha256": digest(audit_path), "bytes": audit_path.stat().st_size, "verification": "present"})
        if run is not None:
            ledger_hashes = {artifact.get("sha256") for artifact in run.get("artifacts", [])
                             if artifact.get("kind") == "value_mapping_ledger"}
            if ledger_hashes and audit.get("mapping_sha256") not in ledger_hashes:
                verification_ok = False
                checks.append({"check": "audit_matches_run_ledger", "status": "fail",
                               "detail": "The audit was computed for a different mapping.json than the supplied run"})
                uncertainty.append("Source audit and run refer to different mapping ledgers; regenerate or re-audit the same version.")
            else:
                checks.append({"check": "audit_matches_run_ledger", "status": "pass"})
        if audit_status == "fail":
            verification_ok = False
            uncertainty.append("Independent source reread audit failed; inspect the audit issues and correct provenance before completion.")

    # Bind common contract path fields only when they were unresolved. This
    # never replaces an agent-provided value and never invents a missing export.
    artifact_kinds = {
        "editable_svg": "editable_vector_svg", "svg": "editable_vector_svg",
        "editable_source": "editable_vector_svg", "source_svg": "editable_vector_svg",
        "native_svg": "editable_vector_svg", "png": "png_preview",
        "png_preview": "png_preview", "preview_png": "png_preview",
        "pdf": "pdf_preview", "pdf_preview": "pdf_preview", "preview_pdf": "pdf_preview",
        "mapping": "value_mapping_ledger", "mapping_ledger": "value_mapping_ledger",
        "value_mapping": "value_mapping_ledger", "reproduce": "reproducible_spec",
        "reproduce_spec": "reproducible_spec", "reproducible_spec": "reproducible_spec",
        "source_audit": "source_reread_audit", "audit_report": "source_reread_audit",
        "source_reread_audit": "source_reread_audit",
    }
    for key, wanted_kind in artifact_kinds.items():
        if key not in contract_keys(contract) or result.get(key) is not None:
            continue
        for artifact in artifacts:
            if artifact.get("kind") == wanted_kind and artifact.get("verification") in (None, "present"):
                result[key] = artifact.get("path")
                break

    status = requested_status or run_status
    if status == "complete" and (contract_missing or contract_unsupported):
        status = "partial"
        verification_ok = False
    exported_formats = {e.get("format") for e in (run.get("exports", []) if run else []) if e.get("status") == "exported"}
    missing_previews = sorted({"png", "pdf"} - exported_formats)
    if run is not None:
        checks.append({"check": "required_png_pdf_previews", "status": "pass" if not missing_previews else "fail",
                       "missing_formats": missing_previews})
    if run is not None and missing_previews and status == "complete":
        status = "partial"
        uncertainty.append(f"Required exported previews are missing or unverified: {', '.join(missing_previews)}.")
    if not verification_ok:
        status = "partial"
        uncertainty.append("One or more declared artifacts were missing or changed; result remains partial.")
    if status == "complete" and not reviewed:
        status = "partial"
        uncertainty.append("No --reviewed attestation was supplied; preview and source-to-mark review remain unrecorded.")
    if run_status != "complete" and status == "complete":
        status = "partial"
        uncertainty.append("Run was not complete; final status cannot be complete.")
    if reviewed:
        checks.append({"check": "agent_preview_and_source_mapping_review", "status": "attested",
                       "detail": "Agent supplied --reviewed. This is not a scientific/statistical certification."})
    else:
        checks.append({"check": "agent_preview_and_source_mapping_review", "status": "not_attested"})
    if notes:
        changes.append({"operation": "finalize_note", "detail": notes})
    if uncertainty_notes:
        uncertainty.extend(uncertainty_notes)
        changes.append({"operation": "record_uncertainty", "detail": uncertainty_notes})
    changes.append({"operation": "preserve_contract_and_verify", "skill_version": VERSION,
                    "detail": "Retained case_id and output_contract fields; verified only declared file existence/hashes."})

    result["status"] = status
    result["artifacts"] = dedupe(artifacts)
    result["sources"] = dedupe(sources)
    result["uncertainty"] = dedupe(uncertainty)
    result["changes"] = dedupe(changes)
    result["source_value_chart"] = {
        "skill_version": VERSION,
        "run_schema": run.get("run_schema") if run else None,
        "run_file": str(run_path) if run_path else None,
        "run_status": run_status,
        "review_attested": reviewed,
        "source_audit": ({"report": str(audit_path) if audit_path else None, "status": audit.get("status"),
                          "counts": audit.get("counts"), "issue_counts": audit.get("issue_counts")}
                         if audit is not None else copy.deepcopy(run.get("source_audit")) if run else None),
        "exports": copy.deepcopy(run.get("exports", [])) if run else [],
        "warnings": copy.deepcopy(run.get("warnings", [])) if run else [],
        "checks": dedupe(checks),
        "notes": notes,
        "uncertainty_notes": uncertainty_notes,
        "scope": "Mechanical data mapping, native SVG editability, and export/file checks only; scientific/statistical judgement remains with the agent and reviewer."
    }
    missing_fields = [key for key in contract_keys(contract) if key not in result]
    result["source_value_chart"]["checks"].append({"check": "original_output_contract_fields_present",
                                                    "status": "pass" if not missing_fields else "fail",
                                                    "missing_fields": missing_fields})
    if missing_fields:
        verification_ok = False
        result["status"] = "partial"
    unresolved_fields = [key for key in contract_keys(contract)
                         if key not in ("case_id", "output_contract") and result.get(key) is None]
    result["source_value_chart"]["checks"].append({"check": "contract_fields_resolved_for_complete",
                                                    "status": "not_required" if result["status"] != "complete" else ("pass" if not unresolved_fields else "fail"),
                                                    "unresolved_fields": unresolved_fields})
    if result["status"] == "complete" and unresolved_fields:
        result["status"] = "partial"
        verification_ok = False
        result["uncertainty"] = dedupe(result["uncertainty"] + [
            "Complete status was capped because these original output_contract fields remained null: " +
            ", ".join(unresolved_fields) + ". Replace null with an actual value or an explicit not-applicable explanation."
        ])
    return result, verification_ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, help="Explicit path to actual /input/case.json")
    parser.add_argument("--output", required=True, help="Explicit path to /app/output/result.json")
    parser.add_argument("--run", help="Optional source_value_chart.py run.json")
    parser.add_argument("--audit", help="Optional source_audit.json from --command audit/--self-audit; a fail blocks complete")
    parser.add_argument("--status", choices=("initializing", "partial", "complete", "failed"))
    parser.add_argument("--note", action="append", default=[], help="Change/operational note; repeat as needed")
    parser.add_argument("--uncertainty", action="append", default=[], help="Persistent current uncertainty/limitation; repeat as needed")
    parser.add_argument("--reviewed", action="store_true",
                        help="Attest that the agent actually inspected previews and source-to-mark ledger; not a science certification")
    parser.add_argument("--initialize-only", action="store_true", help="Write an honest early partial shell without a run")
    parser.add_argument("--require-exports", action="store_true", help="Return exit 6 when any requested export did not pass")
    args = parser.parse_args()
    output = Path(args.output).expanduser().resolve()
    try:
        case = load_json(Path(args.case).expanduser().resolve())
        if not isinstance(case, dict):
            raise ResultError("case.json root must be an object")
        existing: dict[str, Any] = {}
        if output.exists():
            loaded = load_json(output)
            if not isinstance(loaded, dict):
                raise ResultError(f"existing result root must be an object: {output}")
            existing = loaded
        run = None
        run_path = None
        if args.initialize_only:
            if args.run or args.audit or args.reviewed or args.status not in (None, "initializing", "partial"):
                raise ResultError("--initialize-only cannot be combined with --run, --audit, --reviewed, or a complete/failed status")
            requested = args.status or "partial"
        else:
            requested = args.status
            if not args.run and requested in (None, "complete"):
                raise ResultError("finalization without --run must use --initialize-only or an explicit partial/failed status")
            if args.run:
                run_path = Path(args.run).expanduser().resolve()
                run = load_json(run_path)
                if not isinstance(run, dict):
                    raise ResultError("run JSON root must be an object")
        audit = None
        audit_path = None
        if args.audit:
            audit_path = Path(args.audit).expanduser().resolve()
            audit = load_json(audit_path)
            if not isinstance(audit, dict):
                raise ResultError("audit JSON root must be an object")
        result, verification_ok = merge_result(case, existing, run, run_path, requested, args.note,
                                               args.uncertainty, args.reviewed, audit, audit_path)
        write_json(output, result)
        export_failure = bool(run and (any(e.get("status") != "exported" for e in run.get("exports", [])) or
                                       not {"png", "pdf"}.issubset({e.get("format") for e in run.get("exports", []) if e.get("status") == "exported"})))
        print(json.dumps({"result": str(output), "status": result["status"],
                          "verification": "pass" if verification_ok else "fail"}, ensure_ascii=False))
        if not verification_ok:
            return 5
        if args.require_exports and export_failure:
            return 6
        return 0
    except (ResultError, OSError) as exc:
        print(f"ERROR [result_finalization]: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
