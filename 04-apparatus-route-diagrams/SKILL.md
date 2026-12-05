---
name: apparatus-technical-route
description: Build or edit source-bound experimental apparatus diagrams and technical route figures with typed components, exact labels, explicit ports and connection endpoints, distinct material/energy/information/sequence flows, sourced direction and step order, stages, branches, feedback, containment, conditions, combined panel labels, provenance, stable-ID edits, native layered SVG, and checked real SVG/PNG/PDF exports. Use for apparatus_and_technical_route workorders, assembly schematics, instrument connections, process routes, or apparatus-plus-route panels. Do not use for experimental-design soundness review, numerical analysis/fitting, decorative art, manuscript typesetting, or bitmap-only delivery.
---

# Apparatus and technical route

Produce an auditable editable figure from the **actual supplied material**, not a plausible-looking assembly. Never invent a component, port, tube, wire, connection, direction, condition, step, tool, source, score, or reviewer approval. Technical validation and successful export do not certify scientific fidelity, and this Skill does not judge whether an experimental design is scientifically sound.

## Runtime contract

The evaluator installs this Skill at `/skills/weekly-skill`. Read the actual `/input/case.json`, `/input/task.md`, all relevant material under `/input`, and the harness-resolved `environment/resources.yaml`. Work under `/app/work`; deliver under `/app/output`. Do not assume the authoring machine's files, fonts, cwd, network, or exporters exist at runtime.

1. Preserve the original `case_id` and **every original top-level `output_contract` field**. Save an honest partial before PDF parsing, extraction, or conversion can fail:

   ```bash
   mkdir -p /app/work /app/output
   python3 /skills/weekly-skill/scripts/apparatus_tool.py init-result \
     --case /input/case.json --task /input/task.md \
     --output /app/output/result.json
   ```

   Update the result as real state changes. Retain null contract values only in `placeholder_fields`; remove each placeholder when a real value is supplied. Preserve successful artifacts after later failures.
2. Inventory actual source paths, versions, SHA-256 hashes, page/figure/panel/table/section locators, available PDF/SVG tools, fonts, and exporters. Do not infer content from a filename, domain label, or the bundled synthetic fixture. Standard-library code here does not parse PDFs; use provided native/PDF tools and inspect the actual page/region.
3. Read `/skills/weekly-skill/USAGE.md` for the complete model/schema, edit operations, dependencies, font/export policy, commands, failure handling, and synthetic example. Nothing under `examples/` is official material or an official answer.

## A. Bind evidence before choosing geometry

Create `/app/work/apparatus-route.json` and an extraction table. For every item, record stable ID, exact display text, type, evidence, and explicit layout coordinates:

- **Components:** use a named apparatus/route kind only when text or visual evidence supports it. Preserve exact equipment IDs and labels. A valve, pump, sensor, reactor, controller, junction, or other specific kind is never a decorative guess.
- **Ports:** declare every port on its component with stable local ID, optional exact source label, side/offset, flow compatibility, and evidence. Connections must address `component` + `port`; component-to-component implicit endpoints are forbidden.
- **Connections:** record explicit `from`/`to` ports, connector, flow, direction, role, evidence, and waypoints. Distinguish material, energy, information, and step sequence visually and in the generated legend. `from_to` means the filled arrow ends at `to`. Use `undirected` only when a sourced connection does not assert flow direction; use `unknown` plus uncertainty and an open ambiguity issue when direction is unresolved.
- **Steps/stages:** bind every step label/order and stage label/order/membership to evidence. Use sequence connections for order. A non-feedback sequence must increase step order. Every cycle in the directed `from_to` graph must contain an explicitly sourced `feedback` or `recycle` connection; the validator removes those sourced edges and rejects any remaining directed cycle by strongly connected component, so a second unsourced loop inside an otherwise sourced recycle component still fails. A sourced bidirectional connector is not expanded into two opposing sequence edges. Do not compute or “repair” topology.
- **Branches/feedback/containment:** represent branches by actual sourced port topology and roles, not extra arrows. Use `role_evidence` for branch/feedback/recycle/waste/termination. Put logical stage membership in `stages[].members`; put physical containment in `containers[].members` with separate membership evidence. Never use a flow arrow to mean containment.
- **Conditions:** preserve exact wording/value/unit and attach each condition to a declared component, connection, step, stage, or container ID. Do not infer a temperature, pressure, duration, threshold, or termination condition.
- **Combined figures:** use disjoint `panels` with exact sourced panel labels and `apparatus`, `technical_route`, `combined`, or `other` kind. Components, stages, containers, and conditions must remain in their declared panel unless a connection is explicitly marked and reviewed as `cross_panel`.

Each evidence object names a local `source_id`, `basis` (`text`, `visual`, or `text_and_visual`), and precise locator. Use page/figure/panel for visual evidence; table plus row/cell for tabular evidence; section/paragraph/lines for text; and `svg_id` for an existing native element. Text evidence needs a contiguous verbatim `quote`; visual evidence needs an honest `visual_note`. The file path comes from the referenced source record. Preserve conflicting locators rather than silently choosing one.

Classify failures distinctly in `issues` and the final uncertainty record:

- `missing_material`: absent source, port, connector, condition, or other required material;
- `ambiguous_source` / `source_conflict`: multiple directions, endpoints, orders, or interpretations remain;
- `tool_failure`: parser/runtime/tool unavailable or crashed;
- `export_failure`: an actual conversion/export/check failed;
- `layout_issue`: crossing, overlap, clipping, port-label or readability problem.

An unspecified flow/connector requires an open `missing_material` issue. Unknown direction requires an open ambiguity/conflict issue. Never silently turn either into a tube/wire or directed arrow.

## B. Validate and render native editable SVG

Use explicit finite canvas/panel/component/group/condition/legend bounds and stable IDs matching `[A-Za-z][A-Za-z0-9_.-]*`. Coordinates, colors, and font sizes are layout choices, not scientific evidence. The authoritative format is `schema/apparatus-route.schema.json`.

```bash
python3 /skills/weekly-skill/scripts/apparatus_tool.py validate \
  --spec /app/work/apparatus-route.json --source-root /input \
  --verify-quotes --audit /app/work/validation.json

python3 /skills/weekly-skill/scripts/apparatus_tool.py render \
  --spec /app/work/apparatus-route.json --source-root /input \
  --verify-quotes --output /app/output/apparatus-route.svg \
  --audit /app/output/provenance.json
```

Copy the final JSON model to `/app/output/apparatus-route.source.json`. Use `--strict` only when all warnings/open issues are intentionally resolved or disposed. A non-strict render can be a useful honest partial, but its open issues must keep final status `partial`.

Model validation does not prove the **delivered SVG** still matches that model. After every render and every SVG edit, independently audit the actual delivered bytes:

```bash
python3 /skills/weekly-skill/scripts/apparatus_tool.py audit-svg \
  --model /app/work/apparatus-route.json --svg /app/output/apparatus-route.svg \
  --source-root /input --verify-quotes --report /app/output/svg-audit.json
```

`audit-svg` rechecks required editable layers, per-element groups, exact visible labels, component/panel/stage/container/condition geometry, port-marker coordinates, connection polylines through the declared from-port/waypoints/to-port, arrowhead presence and direction, flow/direction styling, generated legend entries, stale undeclared groups, external references, and the SVG's declared model hash/case ID. It also compares against a fresh deterministic render: a byte difference is a **warning** (a reviewed `svg-edit` can explain it), while scientific/geometry drift is an **error**. Endpoint auditing supports the absolute `M`/`L`/`Z` polylines this Skill emits; other path syntax is warned about and needs manual inspection. Fix errors before export; do not export a stale or drifted figure.

The deterministic SVG has named panel, stage, container, connection, component, port, condition, legend, and title layers. It preserves editable text, stable IDs, explicit port circles, stage/container groups, source data attributes, and editable polygon arrowheads. The legend is generated from the same flow/direction/component mappings as the drawing. The audit contains source/element provenance, counts, issues, warnings, revisions, hashes, and `scientific_correctness_certified: false`.

## C. Edit by ID without destroying sources

Never overwrite an input model or SVG. `edit` requires the current canonical model hash and exact before-state for every operation. It supports allowlisted component label/bounds, port side/offset, connection route/semantics, step, condition, and issue operations, then validates the result and appends a revision containing the prior model hash. Scientific replacements require new evidence. Adding/deleting scientific topology requires a separately reviewed model rebuild, not a hidden edit.

```bash
python3 /skills/weekly-skill/scripts/apparatus_tool.py edit \
  --model /app/work/apparatus-route.json \
  --operations /app/work/edits.json \
  --output /app/work/apparatus-route-v2.json \
  --record /app/output/edit-record.json \
  --source-root /input --verify-quotes
```

For an existing SVG, `svg-edit` permits only simple text and allowlisted style/position attributes by stable ID. It requires the actual SVG byte hash and before-state, writes a byte-identical original copy and an edit record, and preserves the ordered stable-ID set. Scientific text edits require a source registry and replacement evidence. XML serialization of the edited file may change formatting; the original copy and hashes are the preservation record. Rebuild reviewed structural/path/topology changes from the model instead.

## D. Export real files and inspect them

```bash
python3 /skills/weekly-skill/scripts/export_check.py \
  --svg /app/output/apparatus-route.svg \
  --model /app/work/apparatus-route.json \
  --output-dir /app/output --basename apparatus-route \
  --audit /app/output/export-audit.json \
  --dpi 300 --preview-dpi 160 --require-color RGB
```

`--model` is the export fidelity gate: the same independent SVG/model audit runs **before conversion**, and any fidelity error (for example a reversed arrow, detached port, drifted exact label, stale model hash, or undeclared component group) stops the export with `svg_model_fidelity` failed instead of baking the defect into PNG/PDF. Omit `--model` only for an SVG that genuinely has no source-bound model, and disclose that weaker provenance in the audit/result.

When actual task/template requirements exist, add `--width-mm ... --height-mm ...`, `--min-font-size-pt ...`, and `--min-line-width-mm ...`; never invent journal thresholds. The default 300-DPI RGB setting is only a Skill preview preset. Export selects an actually detected CairoSVG, Inkscape, rsvg-convert, or PyMuPDF and records tools, versions/origins, dimensions, DPI, color, font, line, hash, and failure evidence. It also renders `apparatus-route.pdf_preview.png` from the **delivered PDF** with pdftoppm or PyMuPDF when available. Conversion and PDF-preview rasterization are staged; only newly created checked files are accepted, and a pre-existing stale file is not counted as current output. No exporter is installed/downloaded and no file extension is renamed to fake an export.

Open the actual SVG, SVG-derived PNG, and independent PDF preview at final size and zoomed regions. Iterate on coordinates/routes and re-export. Mandatory agent review:

- exact component kinds/labels, port identity/alignment, connection endpoints and arrow direction;
- material vs energy vs information vs sequence styling and exact legend agreement;
- source-bound step/stage order, branches, feedback/recycle, physical containment, and condition targets;
- unintended crossings, routes through unrelated components, clipping, overlap, tiny text, glyph substitution, and panel-label clarity;
- native editable layers/text/stable IDs, real PDF pages/fonts/colors/size, real PNG pixels/DPI/color, and requested final line widths.

The validator detects several schema, provenance, topology, and geometry problems, not every crossing or semantic error. A technical/export pass is not scientific certification.

## E. Final result and stop criteria

Update `/app/output/result.json` with all original contract fields plus actual artifact paths, `status`, `sources`, `uncertainty` (and `uncertainties` when required by the original contract), `changes`, provenance/version/edit records, export checks, exclusions, and unresolved issues. Use `complete` only when required outputs exist and central source/contract requirements are satisfied; use `partial` for useful artifacts with unresolved evidence, ambiguity, inspection, or export limits; use `failed` when the requested task cannot be completed. Do not erase earlier real artifacts or invent runtime state, scientific data, uncertainty resolution, benchmark scores, or scientific/design approval.

```bash
python3 /skills/weekly-skill/scripts/apparatus_tool.py check-result \
  --case /input/case.json --result /app/output/result.json \
  --output-root /app/output --report /app/output/result-check.json \
  --require apparatus-route.svg --require apparatus-route.source.json
```

Add one `--require` per artifact the actual task requests (relative paths inside the output root only; absolute paths and `..` are rejected). Schema-shaped contract descriptors are validated recursively for types, nested required fields, enum/const, numeric/array bounds and `additionalProperties`; unsupported schema keywords are reported explicitly rather than silently ignored. This remains a contract/technical check, not a scientific-fidelity judgment.

Read back final JSON/SVG and audits, compare hashes and revision records, verify every declared artifact exists and previews correspond to the final SVG, then stop with an honest status.
