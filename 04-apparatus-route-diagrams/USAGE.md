# Apparatus and technical route — usage, schema, verification, and maintenance

## 1. Purpose, triggers, and non-triggers

This package implements a reusable, offline chain for the final workorder **`apparatus_and_technical_route`**:

`actual material -> evidence-bound model -> explicit-port topology -> deterministic native SVG -> independent SVG/model fidelity audit -> stable-ID versioned edits -> model-gated real PNG/PDF and independent PDF preview -> technical audit + agent scientific/visual review`.

### Trigger when the task asks for

- an experimental apparatus, instrument assembly, reactor/train, tubing/wiring or sensor/control diagram;
- a technical route, method sequence, staged process, parallel branch, recycle/feedback loop, termination, or milestone figure;
- a combined apparatus + technical-route figure with panel labels;
- source-faithful editing of such a model or an existing stable-ID SVG;
- editable layered SVG with real SVG/PNG/PDF exports and element-level provenance.

### Do not trigger or claim capability for

- judging whether the experimental design is scientifically sound, safe, feasible, or optimal;
- numerical analysis, data fitting, statistical plots, pathway inference, decorative illustration, poster/cover design, or journal manuscript layout;
- inventing missing apparatus, ports, tubes/wires, conditions, steps, sources, tools, or benchmark results;
- bitmap-only delivery, CMYK/EPS/TIFF prepress conversion, or guaranteeing scientific correctness from schema/export checks.

The package contains exactly nine UTF-8 text files: `SKILL.md`, this document, `GITHUB_URL.txt`, two Python scripts, one local JSON Schema, and three synthetic example files. It contains no official case material, official answer, whiteboard, font binary, exporter, generated preview, cache, or test output.

## 2. Runtime and first valid deliverable

At evaluation the installation is `/skills/weekly-skill`; actual inputs are `/input/case.json`, `/input/task.md`, and source material under `/input`. Read the provided `environment/resources.yaml` at its actual harness-resolved path and probe claimed tools. Use `/app/work` for intermediate work and `/app/output` for actual deliverables. No network or author-machine path is required.

Run this **before** extraction or conversion:

```sh
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/apparatus_tool.py init-result \
  --case /input/case.json --task /input/task.md \
  --output /app/output/result.json
```

`init-result`:

- requires the original scalar `case_id`; it never invents one;
- creates every original top-level `output_contract` key, using descriptor-aware empty arrays/objects where possible and declared null placeholders otherwise;
- adds/maintains `status`, `sources`, `uncertainty`, `changes`, `artifacts`, `export_checks`, `run_provenance`, and `placeholder_fields` without replacing the case-specific contract;
- refuses to merge a different case ID or silently overwrite an existing result; repeat with `--update` only to merge real state;
- records actual case/task hashes. Null means pending, **not** a negative scientific finding.

Read the actual contract descriptions and populate every field at its expected location/type. If the original contract names `uncertainties` or `change_records`, preserve and populate those exact fields too. Save progress after source review, model creation, rendering, editing, and every export attempt.

All bundled resources resolve relative to `Path(__file__)`, not the current working directory. Outside evaluation, replace `/skills/weekly-skill` with the actual absolute installation path.

## 3. Evidence and extraction method

### 3.1 Source inventory

For each actual source record:

```json
{
  "id": "src.methods",
  "path": "paper.pdf",
  "sha256": "64-lowercase-hex-characters-if-recorded",
  "version": "source version actually known",
  "document_title": "actual document title"
}
```

Relative paths resolve under `--source-root`; absolute local paths are accepted. URLs are rejected. Existence is always checked. A recorded SHA-256 must match. With `--verify-quotes`, UTF-8 text/Markdown/CSV/TSV/JSON/HTML/TeX/YAML/XML/SVG quotations are checked after whitespace normalization. PDF/image quotation and visual claims remain unverified by the standard library and produce an explicit warning; inspect them with actual runtime PDF/image tools.

### 3.2 Evidence object

Every component, port, connection, step, condition, panel, stage, container, and membership has evidence:

```json
{
  "source_id": "src.methods",
  "basis": "text_and_visual",
  "locator": {
    "page": 4,
    "figure": "Figure 2",
    "panel": "a",
    "section": "Methods",
    "paragraph": "Assembly",
    "table": "Table 1",
    "row": "P-101",
    "cell": "Connection",
    "lines": "optional for UTF-8 text",
    "svg_id": "optional-existing-native-id"
  },
  "quote": "Contiguous verbatim source text required for text evidence",
  "visual_note": "What the agent actually saw; required for visual evidence",
  "mapping_note": "Optional honest explanation of a type/order mapping"
}
```

Only applicable locator keys are used; do not pad an evidence record with invented page/table/figure values. At least one precise locator is required. A table locator should identify its row/cell, and visual evidence should identify page/figure or native SVG ID. The source record supplies the file path. For `text`, `quote` is required and displayed scientific text must occur verbatim in it. `visual` requires `visual_note`; `text_and_visual` requires both. Machine quotation matching establishes copying fidelity, not correct interpretation.

### 3.3 Extraction table before coordinates

Record these rows in work notes and then in the JSON model:

| Element | Required interpretation before layout |
|---|---|
| Component | stable ID; exact equipment/step label; source-supported kind; panel; bounds; evidence |
| Port | stable local ID; exact optional label; N/E/S/W side; 0–1 offset; compatible flow; evidence |
| Connection | exact from/to component+port; connector; flow; direction; role; evidence; explicit waypoints |
| Step | stable step ID; exact label; integer order; owning component; evidence |
| Stage | exact label/order; logical component membership and membership evidence |
| Container | exact label/kind; physical membership or nested parent with separate evidence |
| Condition | exact text/value/unit; explicit target type/ID; bounds; evidence |
| Issue | missing material vs ambiguity/conflict vs tool/export/layout failure; affected IDs; status/detail |

Presentation coordinates and visual styling are not scientific measurements. Keep them separate from evidence. If two materials conflict, retain both locators and open `source_conflict`; do not silently choose. If a connector or flow is not given, use `unspecified` and open `missing_material`. If direction is unresolved, use `unknown`, `uncertainty`, and an open `ambiguous_source` or `source_conflict` issue.

## 4. Input model and output schema

The authoritative input format is `schema/apparatus-route.schema.json` (JSON Schema Draft 2020-12 vocabulary, stored locally). `apparatus_tool.py` implements every schema keyword used by that file with the Python standard library; it never downloads a schema or follows a remote reference. An already-installed full JSON Schema validator may be used additionally.

### 4.1 Top-level object

| Field | Type/meaning |
|---|---|
| `schema_version` | Exactly `1.0` in this version. |
| `case_id` | Original nonempty string or integer case ID; preserve it exactly in `result.json`. |
| `synthetic_example` | Optional boolean; bundled fixture sets `true`, producing a visible watermark. |
| `figure` | Stable ID, exact/layout title, `x=y=0`, positive canvas width/height, optional font family/size, RGB background, optional title evidence. |
| `sources` | Nonempty array of actual local source records. |
| `panels` | Nonempty disjoint apparatus/technical-route/combined/other panel bounds with exact labels and evidence. |
| `stages` | Logical stage groups with order and separately evidenced component membership. |
| `containers` | Physical containment groups with separately evidenced membership and optional nested parent. |
| `components` | Nonempty typed component array with explicit bounds and ports; optional one step per component. |
| `connections` | Explicit port-to-port material/energy/information/sequence/other/unspecified connections. |
| `conditions` | Exact condition callouts with declared component/connection/step/stage/container targets. |
| `issues` | Open/resolved missing/ambiguous/conflict/tool/export/layout/contract/other records. |
| `revisions` | Version ledger; each revision stores prior canonical model hash, reason, operations, and optional honest timestamp. |
| `legend` | Explicit bounds and 1–4 columns; entries are generated from used model mappings. |

IDs match `[A-Za-z][A-Za-z0-9_.-]*` and are stable across revisions. Scientific IDs must be unique across panels/stages/containers/components/steps/connections/conditions. Port IDs are unique within a component and are addressed as `component.port` in native SVG metadata. Do not use IDs as evidence for a scientific name.

### 4.2 Components, kinds, and steps

`kind` is an enum declared in the schema, including pump, valve, sensor, reactor, column, tank/vessel, heater/cooler/heat exchanger, compressor, filter/separator/mixer/splitter/junction, trap/dryer/furnace, controller/computer/detector/analyser, mass-flow/pressure control, power supply/motor/agitator/probe/gauge, feed/sample/product/waste, process/method/input/output/decision/milestone/terminus, and other.

The enum is **not permission to invent a kind**. Use a specific apparatus kind only when named or visually supported. `other` preserves an explicitly sourced component that does not fit. Components are native editable cards with type-specific simple icons and `data-component-kind`; icons do not add scientific claims.

A `step` has `id`, exact `label`, integer `order`, and evidence. A sequence connection requires steps at both ends. Non-feedback sequence order must increase. Duplicate step orders warn because they are valid only when the source genuinely uses shared/parallel numbering.

### 4.3 Ports and explicit endpoints

Each port contains:

```json
{
  "id": "out",
  "label": "out",
  "side": "E",
  "offset": 0.5,
  "flow": "material",
  "evidence": {"source_id": "src.methods", "basis": "visual", "locator": {"page": 4, "figure": "Figure 2"}, "visual_note": "Outlet is visible on the east side"}
}
```

`label` can be null when the source establishes a port but gives no exact port label. Side/offset are explicit layout choices. The renderer computes a native port circle at the exact component boundary and starts/ends every connection at that same coordinate. Duplicate compound port addresses or coordinates fail; crowded ports and every shared port warn for inspection. A connection cannot address only a component, and self-component loops are rejected instead of auto-routed.

Port and connection flow types must agree unless one is explicitly `other`/`unspecified`. Material cannot silently become a wire/signal, and information cannot silently become a tube/duct. A missing tube/wire type is never guessed.

### 4.4 Flow, direction, and role mappings

| `flow` | Native visual mapping generated identically in figure and legend |
|---|---|
| `material` | Solid blue line |
| `energy` | Long-dashed amber line |
| `information` | Dotted violet line |
| `sequence` | Dash-dot slate route with sourced step-order semantics |
| `other` | Dashed gray, explicitly sourced other flow |
| `unspecified` | Sparse gray dots + visible unspecified tag + missing-material issue |

| `direction` | Semantics and native marker |
|---|---|
| `from_to` | Filled editable arrow polygon at the exact `to` port |
| `bidirectional` | Filled arrows at both ports, only when directly supported |
| `undirected` | No arrow; source establishes connection but not flow direction |
| `unknown` | Gray dashed line, visible direction-unknown tag, uncertainty text, open ambiguity/conflict issue |

`connector` distinguishes tube/pipe/hose/wire/cable/signal/duct/channel/route/other/unspecified. Connector and flow are separate: a material connection is not assumed to be a particular tube type when the material does not say so.

`role` is main, branch, feedback, recycle, waste, termination, or other. Branch, feedback, recycle, waste, and termination require `role_evidence` (the renderer also checks branch evidence). Every cycle in the directed `from_to` graph must include a sourced feedback/recycle edge. The validator enforces this by removing sourced feedback/recycle edges and finding any remaining directed cycle with an iterative Tarjan strongly-connected-component pass (`UNSOURCED_CYCLE_ROLE`). A second unsourced loop therefore fails even when it shares a component with a valid recycle, and long apparatus trains do not hit Python recursion limits. A sourced bidirectional connector is not expanded into two opposing sequence edges. The tool does not calculate transitive closure or silently add a junction, return tube, or branch.

### 4.5 Panels, stages, containment, and conditions

- Panels are disjoint labeled regions for combined figures. Components/stages/containers must be geometrically inside their declared panel. Cross-panel connections require `cross_panel: true` and visual review.
- Stages are dashed slate logical groups. Each component has at most one immediate stage; stage/member panels must agree and members must lie inside below the label band.
- Containers are solid teal physical-containment groups, never flow arrows. Each component has at most one immediate container. Nested containers require `parent` + `parent_evidence`; cycles and invalid geometry fail.
- Conditions are amber editable callouts with exact text and explicit target IDs. Targets must exist and the callout must be in the target's panel. Their association and any leader/placement still require visual review; a target ID does not make an inferred condition valid.

### 4.6 Native and machine-readable outputs

A real run should retain, as applicable:

| Artifact | Content |
|---|---|
| `apparatus-route.source.json` | Final deterministic, editable input model with version ledger |
| `apparatus-route.svg` | Native layered SVG, editable text, stable IDs, port markers, stage/container groups, provenance attributes |
| `provenance.json` / validation audit | Schema/model/source/SVG hashes, element ledger, counts, issues, warnings, mapping records; scientific certification false |
| `svg-audit.json` | Independent delivered-SVG versus model fidelity report: layers, labels, geometry, ports, routes, arrows, legend, provenance and regeneration comparison |
| `edit-record.json` | Original/current hashes, exact operations, stable-ID invariant, revision, validation state |
| `apparatus-route.png` | Real SVG-derived raster with checked pixels, CRC/IEND, RGB mode and pHYs DPI |
| `apparatus-route.pdf` | Real vector PDF with page-size/font/color inspections |
| `apparatus-route.pdf_preview.png` | Independent raster rendering of the delivered PDF, when a PDF renderer exists |
| `export-audit.json` | Detected tools, actual commands/API methods, optional `svg_model_audit` gate, requirements, observed checks, errors and honest status |
| `result.json` | Original case ID and all contract fields, actual artifacts/status/sources/uncertainty/changes |

## 5. Full command reference

### 5.1 Validate

```sh
python3 /skills/weekly-skill/scripts/apparatus_tool.py validate \
  --spec /app/work/apparatus-route.json \
  --source-root /input --verify-quotes \
  --audit /app/work/validation.json
```

`--strict` turns warnings, including open issues and crossing/layout warnings, into validation failures. Without it, a valid partial model can render while retaining warnings; final status must remain honest.

### 5.2 Render native SVG

```sh
python3 /skills/weekly-skill/scripts/apparatus_tool.py render \
  --spec /app/work/apparatus-route.json \
  --source-root /input --verify-quotes \
  --output /app/output/apparatus-route.svg \
  --audit /app/output/provenance.json
cp /app/work/apparatus-route.json /app/output/apparatus-route.source.json
```

Rendering is deterministic for identical model/schema/tool versions. Labels are wrapped without deleting text; full text is in `data-full-label`. Approximate text metrics and geometry checks are preflight only. Inspect the actual raster for fonts, glyph coverage, clipping, crossing, and alignment.

### 5.3 Independent SVG/model audit (`audit-svg`)

A valid model and a successful render do not prove that the **delivered SVG bytes** still express that model: a stale render, an unrecorded hand edit, or a later file replacement can silently detach the figure from its evidence. Run this audit after every render and every SVG edit, and before export:

```sh
python3 /skills/weekly-skill/scripts/apparatus_tool.py audit-svg \
  --model /app/work/apparatus-route.json --svg /app/output/apparatus-route.svg \
  --source-root /input --verify-quotes --report /app/output/svg-audit.json
```

The command revalidates the model (including quotes when requested) and independently checks the actual SVG:

- required named layers and per-element editable groups, including rejection of stale groups absent from the current model;
- exact visible labels and `data-full-label` text for components, panels, stages (including order), containers, ports, conditions, step badges and every generated legend entry;
- component/panel/stage/container/condition bounds and port-circle/`data-x`/`data-y` coordinates against model geometry;
- each connection polyline against the declared from-port, all waypoints and to-port, plus flow/direction colour and dash mappings;
- arrowhead presence, absence and tip position for `from_to`, `bidirectional`, `undirected` and `unknown`, distinguishing reversed arrows from detached arrows;
- duplicate IDs, scripts/`foreignObject`, external `href`/`url()` references, absent editable text, and SVG-declared model hash, case ID and schema version;
- a fresh deterministic re-render for byte comparison. A difference is the warning `SVG_DIFFERS_FROM_REGENERATED`, not an automatic error, because a reviewed `svg-edit` legitimately changes bytes; structural/scientific drift is always an error.

Exit 0 means no errors (warnings allowed unless `--strict`); exit 2 reports model or SVG/model fidelity errors. Only the absolute `M`/`L`/`Z` path syntax emitted by this Skill is endpoint-audited; curves, arcs and relative commands produce `CONNECTION_PATH_UNSUPPORTED` and require manual geometric review rather than guessed endpoints. The audit is technical fidelity checking, not scientific certification or a substitute for opening the rendered figure.

### 5.4 Source-preserving JSON model edit

An edit document has this shape:

```json
{
  "source_sha256": "CURRENT_CANONICAL_MODEL_SHA256",
  "revision": "r0001",
  "reason": "Actual reason for this addressed revision",
  "timestamp_utc": null,
  "operations": [
    {
      "op": "set_connection_route",
      "id": "flow.actual",
      "before": [{"x": 400, "y": 200}],
      "after": [{"x": 420, "y": 200}]
    }
  ]
}
```

The canonical hash is SHA-256 of UTF-8 JSON with sorted keys, compact separators, and `ensure_ascii=false`; the bundled edit record reports it after every run. The example below also works through its bundled operation.

Supported operations:

| `op` | Address and requirements |
|---|---|
| `set_component_label` | Component `id`; exact before/after label; replacement evidence |
| `set_component_bounds` | Component `id`; exact before/after `{x,y,width,height}`; layout only |
| `move_port` | Component `id` plus `port`; exact before/after `{side,offset}`; layout only |
| `set_connection_route` | Connection `id`; exact before/after waypoint arrays; layout only |
| `set_connection_semantics` | Connection `id`; before/after `{flow,connector,direction,role}`; evidence and role evidence when applicable |
| `set_step` | Stepped component `id`; before/after `{label,order}`; replacement evidence |
| `set_condition_text` | Condition `id`; exact before/after text; replacement evidence |
| `add_issue` | New full issue object; no invented resolution |
| `resolve_issue` | Issue `id`, before `open`, after `resolved`, and actual resolution text |

Run:

```sh
python3 /skills/weekly-skill/scripts/apparatus_tool.py edit \
  --model /app/work/apparatus-route.json \
  --operations /app/work/edits.json \
  --output /app/work/apparatus-route-v2.json \
  --record /app/output/edit-record.json \
  --source-root /input --verify-quotes
```

The input is never overwritten. Wrong hashes/before-state, unknown IDs, unsupported operations, missing replacement evidence, or invalid resulting topology fail without accepting the edit. Scientific stable IDs are compared before/after. Structural insertion/deletion requires a reviewed rebuild into a new model version.

### 5.5 Existing stable-ID SVG edit

```sh
python3 /skills/weekly-skill/scripts/apparatus_tool.py svg-edit \
  --svg /app/work/source.svg --operations /app/work/svg-edits.json \
  --output /app/output/figure-v2.svg \
  --original-copy /app/output/source-original.svg \
  --record /app/output/svg-edit-record.json \
  --case-id ACTUAL_CASE_ID --source-root /input --verify-quotes
```

The operation document's `source_sha256` is the actual source SVG **byte hash**, not the canonical model hash. `set_text` targets only simple `text`/`tspan`/`title`/`desc`, needs exact before/after and replacement evidence, and uses an edit-document `sources` array with the same source-record structure. `set_attribute` permits only `transform`, `fill`, `stroke`, `stroke-width`, `stroke-dasharray`, `x`, `y`, `x1`, `x2`, `y1`, `y2`, `opacity`, and `visibility`, with exact before-state. IDs, hrefs, paths, points, topology and markers are immutable in this command.

The source, output, original copy and record paths must be distinct. The original byte copy and source hashes are verified; ordered stable IDs must be unchanged. XML serialization of the edited SVG may differ in formatting, so the audit does **not** claim unaddressed-byte identity. Re-render and inspect the edited output.

### 5.6 Export and technical checks

```sh
python3 /skills/weekly-skill/scripts/export_check.py \
  --svg /app/output/apparatus-route.svg \
  --model /app/work/apparatus-route.json \
  --output-dir /app/output --basename apparatus-route \
  --audit /app/output/export-audit.json \
  --dpi 300 --preview-dpi 160 --require-color RGB \
  --min-font-size-pt 7 --min-line-width-mm 0.15
```

`--model` runs the independent SVG/model fidelity audit (section 5.3) **before any conversion** and records it as `svg_model_audit` plus the `svg_model_fidelity` check. Fidelity errors stop the run with exit 4 and create no new PNG/PDF, so a reversed arrow, detached port, drifted label, stale model hash or undeclared group cannot be silently baked into deliverables; warnings remain visible in the audit. Without `--model`, structural/export checks still run, but the weaker provenance must be disclosed. `MODEL_AUDIT_INPUT_INVALID`/`MODEL_AUDIT_UNAVAILABLE` report gate setup failures honestly.

Only supply the last two thresholds and physical dimensions when they come from the actual task/template:

```sh
  --width-mm 180 --height-mm 100
```

Both dimensions must be present and preserve aspect ratio; the tool never stretches the figure. If omitted, intrinsic SVG pixels map at CSS 96 DPI. Default 300-DPI RGB is explicitly a Skill preview preset, not a journal recommendation.

Exporter selection is honest and ordered: detected CairoSVG, then Inkscape, then rsvg-convert, then PyMuPDF (`pymupdf`, legacy `fitz` fallback). No package is installed or downloaded. Real partial exports remain when the other format fails. The source SVG is unchanged; physical-size normalization happens only in a temporary export copy.

Checks include:

- native SVG parse/viewBox, unique IDs, editable text, external-reference rejection, requested font/size/stroke observations;
- optional `svg_model_fidelity` gate from `--model`: delivered SVG must still match the reviewed source-bound model before conversion;
- actual PNG signature/chunks/CRC/IEND, pixel dimensions, color type and pHYs; truthful DPI metadata is written only after raster dimensions match (no added-information claim);
- actual PDF signature/EOF, MediaBox/page geometry, pdfinfo cross-check when present, best-effort decoded RGB/CMYK/gray and line operators with disclosed coverage;
- actual PDF font resources and embedding with pdffonts or PyMuPDF font-program extraction; requested vs actual family correspondence, including subset/style normalization and mismatch reporting;
- independent `basename.pdf_preview.png` from the delivered PDF using pdftoppm or PyMuPDF. An SVG-derived PNG is not accepted as proof of PDF rendering. Preview rasterization occurs in a new temporary staging path before atomic acceptance; an older same-named preview is explicitly marked stale and is never accepted when no new render succeeds. Failed PNG/PDF conversions likewise do not count pre-existing files as current exports.

`--allow-unverified-fonts` can return exit 0 with overall `partial` only when the sole required unverified checks concern fonts. It never marks a check passed and never excuses known substitution/mismatch, bad dimensions, failed export, color/line failure, or an unavailable/failed required PDF preview.

RGB is not silently converted to CMYK. PNG has no standard CMYK mode. This exporter does not create or certify CMYK, EPS, TIFF, or journal-specific prepress profiles; use a real supplied workflow and independent verification for those requirements.

### 5.7 Check final result contract

```sh
python3 /skills/weekly-skill/scripts/apparatus_tool.py check-result \
  --case /input/case.json --result /app/output/result.json \
  --output-root /app/output --report /app/output/result-check.json \
  --require apparatus-route.svg --require apparatus-route.source.json
```

This checks case ID, every original top-level contract field, declared null placeholders, status/sources/uncertainty/changes, complete-state open uncertainties, and declared artifact existence. Repeat `--require` for each artifact the actual task requests; required paths must be relative and stay inside `--output-root` (absolute paths, `..` and escapes are rejected), and missing/empty files fail.

When a contract descriptor uses JSON Schema keywords, field **values** are also validated with the tool's local schema subset: types, nested `properties`/`required`, `enum`/`const`, numeric minima/maxima, string length/pattern, array items/size/uniqueness, `additionalProperties: false`, local `$ref`, and the documented combinators. Violations are reported as `CONTRACT_SCHEMA_*` with the exact result path. Unsupported validation keywords produce `CONTRACT_SCHEMA_UNSUPPORTED` (exit 2) instead of being silently ignored. Legacy descriptive field maps/lists keep their presence-only behavior unless a descriptor actually uses schema keywords, and root-level `additionalProperties` is not applied to the Skill's own run-record keys (`status`, `sources`, `artifacts`, and similar). This still does not prove case-specific scientific fidelity; the agent must judge that separately.

## 6. Dependencies, fonts, portability, and limitations

### Required

- Python 3.9+ (for `ElementTree.indent`) and only its standard library for validation/model editing/SVG rendering/SVG-model audit/result checks. `export_check.py --model` loads the sibling `apparatus_tool.py` from its own installation directory; no third-party module is imported for that gate.
- Actual local source material and native/PDF tools appropriate to the supplied formats. The standard-library tool does not extract PDF text or interpret source images.

### Optional, honestly detected

- CairoSVG, Inkscape, rsvg-convert, or PyMuPDF for real PNG/PDF conversion;
- pdffonts/pdfinfo for PDF font/page inspection;
- pdftoppm or PyMuPDF for independent PDF raster previews;
- fc-list for requested font-family availability.

### Fonts

No fonts are bundled. Choose an actually provided family that covers every required glyph, including Chinese/Greek/symbols, and observe its license. Record requested, available, exported, embedded, and substituted families separately. Generic families do not identify actual glyphs. PDF embedding does not install a font on a future editor's machine. Font availability, embedding, identity, and visual glyph coverage are distinct checks.

### Limitations

- Explicit coordinates are deterministic; this is not an automatic graph-layout optimizer or scientific information extractor.
- Text-fit/crossing checks use approximate metrics and simple geometry. They miss some label collisions, renderer defects, port-label clutter, semantic mistakes, and misleading visual arrangements.
- Schema validation cannot determine whether a named valve/pump/sensor/reactor is truly supported, whether an endpoint is scientifically correct, or whether a condition belongs to a step. Native/LLM source judgement is mandatory.
- The tool checks representation consistency, not experimental soundness, safety, completeness beyond supplied evidence, or benchmark quality.
- PDF color/line operator inspection is best effort; native SVG final-size checks and actual preview inspection remain necessary.
- `audit-svg` endpoint/route checks cover the absolute `M`/`L`/`Z` polylines emitted by this Skill; other path syntax is warned about, not geometrically certified. A byte difference from a fresh render is only a warning so reviewed `svg-edit` output remains usable, which means structural drift checks and agent review are the binding gates. Contract value checking implements the documented local schema subset only and does not apply root `additionalProperties` to the Skill's own run-record keys.
- Very large figures may exceed runtime/memory or become unreadable; split into sourced panels without dropping required content.

## 7. Clearly synthetic, non-official example

`examples/synthetic-source.md`, `synthetic.json`, and `synthetic-edits.json` are entirely invented interface fixtures. They are not official cases, real experimental evidence, gold standards, expected official outputs, or benchmark results. The source and rendered watermark say so. No generated SVG/PNG/PDF is bundled.

The fixture has two labelled panels, ten typed apparatus components, six stepped route components, explicit ports, material/energy/information/sequence flows, a product branch, recycle and route feedback, three stages, one physical cabinet containment, and four explicitly targeted conditions. These statements describe only the invented fixture.

Run outside the package:

```sh
mkdir -p /app/work/synthetic-demo
python3 /skills/weekly-skill/scripts/apparatus_tool.py validate \
  --spec /skills/weekly-skill/examples/synthetic.json \
  --source-root /skills/weekly-skill/examples --verify-quotes \
  --audit /app/work/synthetic-demo/validation.json

python3 /skills/weekly-skill/scripts/apparatus_tool.py render \
  --spec /skills/weekly-skill/examples/synthetic.json \
  --source-root /skills/weekly-skill/examples --verify-quotes \
  --output /app/work/synthetic-demo/synthetic.svg \
  --audit /app/work/synthetic-demo/provenance.json

python3 /skills/weekly-skill/scripts/apparatus_tool.py audit-svg \
  --model /skills/weekly-skill/examples/synthetic.json \
  --svg /app/work/synthetic-demo/synthetic.svg \
  --source-root /skills/weekly-skill/examples --verify-quotes \
  --report /app/work/synthetic-demo/svg-audit.json

python3 /skills/weekly-skill/scripts/apparatus_tool.py edit \
  --model /skills/weekly-skill/examples/synthetic.json \
  --operations /skills/weekly-skill/examples/synthetic-edits.json \
  --output /app/work/synthetic-demo/synthetic-edited.json \
  --record /app/work/synthetic-demo/edit-record.json \
  --source-root /skills/weekly-skill/examples --verify-quotes

python3 /skills/weekly-skill/scripts/export_check.py \
  --svg /app/work/synthetic-demo/synthetic.svg \
  --model /skills/weekly-skill/examples/synthetic.json \
  --output-dir /app/work/synthetic-demo --basename synthetic \
  --audit /app/work/synthetic-demo/export-audit.json \
  --dpi 300 --preview-dpi 160 --require-color RGB
```

The bundled edit is layout-only: it changes `route.condition` waypoints from x=890 to x=885 with exact before-state and appends a synthetic revision. On a machine with an exporter, the last command creates real PNG/PDF and an independent PDF preview; otherwise it records exporter unavailability and creates no fake preview. Font substitution or unavailable font inspection can correctly produce `failed`/`partial`; inspect the audit rather than claiming success.

A meaningful failure test can be made outside the submission by changing `connections[0].to.port` to `not-present` in a temporary copy. Validation must exit 2 with `UNKNOWN_CONNECTION_ENDPOINT`, identifying the expected explicit port instead of auto-connecting it. Setting a direction to `unknown` without its required uncertainty/open ambiguity issue must likewise fail rather than silently selecting an arrow. Further useful synthetic mutations: change the recycle connection's role to `main` (expects `UNSOURCED_CYCLE_ROLE`), add a second unsourced return edge while keeping the valid recycle (same code, proving the SCC check is not satisfied by one sourced loop), reverse one arrowhead's tip to its from-port (`CONNECTION_ARROW_REVERSED`), move a port circle (`PORT_ENDPOINT_DRIFT`), alter one visible label tspan (`VISIBLE_LABEL_DRIFT`), rename a layer (`SVG_LAYER_MISSING`), add an undeclared `component-*` group (`SVG_UNDECLARED_ELEMENT_GROUP`), or run `export_check.py --model` against any of those drifted SVGs (exit 4, `svg_model_fidelity` failed, no new PNG/PDF).

## 8. Failure handling and exit codes

### `apparatus_tool.py`

| Exit | Meaning and action |
|---:|---|
| 0 | Requested validation/render/edit/SVG-model audit/result check passed, possibly with recorded warnings unless `--strict`; science still requires review. |
| 2 | Schema/evidence/source/topology/geometry/before-state/edit/CLI specification problem, an `audit-svg` fidelity error, or an unsupported contract schema keyword. Read the exact code/path, correct the model/SVG or record missing/ambiguous material. |
| 3 | I/O, schema resource, XML, invariant, or unexpected tool failure. Preserve earlier artifacts and record actual exception/tool state. |
| 4 | `check-result` found missing case/contract/run fields, contract value violations, invalid complete status, or missing/empty declared or `--require`d artifacts. |

Actionable codes include `SOURCE_MISSING`, `SOURCE_HASH_MISMATCH`, `SOURCE_QUOTE_MISMATCH`, `EXACT_LABEL_NOT_IN_QUOTE`, `DUPLICATE_ID`, `UNKNOWN_CONNECTION_ENDPOINT`, `PORT_FLOW_MISMATCH`, `UNRECORDED_UNKNOWN_DIRECTION`, `UNRECORDED_MISSING_CONNECTOR`, `STEP_ORDER_CONTRADICTION`, `UNSOURCED_CYCLE_ROLE`, `CONTAINER_CONTAINMENT_GEOMETRY`, `CONDITION_PANEL_MISMATCH`, `COMPONENT_TEXT_OVERFLOW`, `CONNECTION_CROSSING` (warning), `SOURCE_VERSION_MISMATCH`, `BEFORE_MISMATCH`, and `ADDRESSED_ID_MISSING`.

`audit-svg` adds `SVG_MODEL_HASH_MISMATCH`, `SVG_CASE_ID_MISMATCH`, `SVG_LAYER_MISSING`, `SVG_ELEMENT_GROUP_MISSING`, `SVG_UNDECLARED_ELEMENT_GROUP`, `SVG_UNSAFE`, `EXTERNAL_REFERENCE_PROHIBITED`, `EDITABLE_TEXT_ABSENT`, `*_GEOMETRY_DRIFT`, `LABEL_NOT_EXACT`, `VISIBLE_LABEL_DRIFT`, `COMPONENT_KIND_DRIFT`, `PORT_ENDPOINT_DRIFT`, `CONNECTION_ROUTE_DRIFT`, `CONNECTION_ATTRIBUTE_DRIFT`, `CONNECTION_ENCODING_DRIFT`, `CONNECTION_ARROW_MISSING`, `CONNECTION_ARROW_REVERSED`, `CONNECTION_ARROW_UNEXPECTED`, `CONNECTION_ARROW_ENDPOINT_DRIFT`, `CONDITION_TARGET_DRIFT`, `LEGEND_ENTRY_MISSING`/`LEGEND_ENTRY_MISMATCH`/`LEGEND_ENTRY_UNEXPECTED`, and `CONNECTION_PATH_UNSUPPORTED`/`SVG_DIFFERS_FROM_REGENERATED`/`SVG_PROVENANCE_ABSENT` (warnings). `check-result` adds `CONTRACT_SCHEMA_*`, `CONTRACT_SCHEMA_UNSUPPORTED`, `REQUIRED_ARTIFACT_PATH_INVALID`, `REQUIRED_ARTIFACT_MISSING`, and `REQUIRED_ARTIFACT_EMPTY`.

### `export_check.py`

| Exit | Meaning |
|---:|---|
| 0 | Required checks passed, or an explicit font-only exception leaves honest `partial`. |
| 2 | Invalid CLI dimensions, aspect ratio, basename, DPI, threshold, timeout or `--model` gate input. |
| 4 | Missing exporter, failed/invalid render, missing file, failed `svg_model_fidelity` gate, or failed required technical check. Keep actual partial artifacts; a blocked fidelity gate creates no new PNG/PDF. |
| 5 | Real outputs may exist, but required non-font or non-excepted checks remain unverified. |

Missing source material is not an export failure; ambiguity is not a tool crash; a missing exporter is not evidence that a connection is absent. Record them separately. Save audits before/between attempts and never delete successful artifacts because a later operation failed.

## 9. Mandatory scientific and visual self-check

Before finalizing, the agent must:

- [ ] Re-open actual task/case/material and confirm original `case_id` and every original contract field.
- [ ] Trace every component, exact label, kind, port, connection, step/order, stage/member, containment/member, condition/value/unit to file + precise locator; distinguish missing, ambiguous, conflicting and unreadable material.
- [ ] Check each from/to endpoint and arrow against actual assembly/route context; ensure no missing tube/wire/port/condition was silently completed.
- [ ] Run `audit-svg` on the actual delivered SVG after the final render/edit, resolve every fidelity error, review warnings, and export with `--model` so drifted bytes cannot be converted silently.
- [ ] Verify material/energy/information/sequence colors and dashes, marker direction, and every generated legend entry against the figure.
- [ ] Verify stage and step order, explicit branches, feedback/recycle cycles, physical vs logical containment, and combined panel/target assignment.
- [ ] Open actual SVG-derived PNG and independent PDF preview at final size and zoom. Inspect crossings, routes through components, port alignment/labels, overlap, clipping, wrapping, tiny text, contrast, glyph substitution and panel labels; iterate and re-export.
- [ ] Confirm native SVG text remains text, layers/groups and stable IDs are meaningful, and no raster-only labels substitute for editability.
- [ ] Inspect real PDF pages/size/fonts/color and PNG pixels/DPI/color; record unavailable checks and failed font substitution honestly.
- [ ] Compare original/current model/SVG hashes, exact before/after operations and revisions; ensure source files remained unchanged.
- [ ] Reconcile `status`, sources, uncertainty, changes, artifacts and export checks with reality. Never self-award a benchmark score or claim experimental-design soundness.

If source interpretation or visual inspection is impossible, deliver the valid partial result and real native artifacts that exist, with actionable limits; do not upgrade to complete.

## 10. Maintenance and extension rules

- Keep at most nine UTF-8 text files, each below platform limits; no symlinks, binaries, caches, generated previews, official answers or formal test outputs in the package. Keep `GITHUB_URL.txt` synchronized with this Skill's current public directory.
- Core scripts remain Python standard-library only, offline and cwd-independent. Optional tools are runtime capabilities, never implicit installs.
- On a breaking model change, increment `schema_version`; update schema, internal keyword coverage, renderer/editor, examples and documentation together. Preserve existing stable IDs where possible.
- Do not add a component kind, flow/direction mapping, marker, or role without schema semantics, native rendering, legend mapping, validation, documentation and success/failure tests.
- Keep edits hash- and before-state-checked. Do not silently broaden SVG attribute editing into topology/path changes; use a reviewed model rebuild.
- After every change, compile both scripts to temporary `.pyc` files outside the package; validate/render the synthetic fixture twice and compare SVG hashes; run `audit-svg` on the clean render and the edited model; test unknown endpoint, unknown direction, unsourced cycle (including a second loop beside a valid recycle), quote mismatch, and edit before-mismatch; mutate the delivered SVG to test reversed arrow, detached port, label drift, missing layer and undeclared group; test `export_check.py --model` both passing on the clean SVG and blocking a drifted SVG without creating PNG/PDF; test nested contract values and `--require`; test unavailable exporter without fabricating files.
- When exporters exist, check actual PNG CRC/pixels/DPI/color, PDF MediaBox/fonts/color/page size, and independent PDF preview. Inspect actual SVG/PNG/PDF preview visually, including crossings, port alignment and scientific fidelity.
- Run all tests in a temporary directory outside the submission. Remove `__pycache__`, `.pyc`, audits, normalized export SVGs and generated example outputs from the package. Report exactly which paths ran and which capabilities were unavailable.
