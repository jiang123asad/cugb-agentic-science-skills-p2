# Usage and methods — biological-mechanism-pathway

This Skill turns actual scientific sources into a source-bound mechanism model, layered editable SVG, real exports, and a reviewable result manifest. It contains no official case answers, whiteboards, benchmark scores, or pre-extracted paper layer. All included biological names and values under `examples/` are deliberately synthetic.

## 1. Triggers and non-triggers

### Use it when the task asks to

- reconstruct a biological mechanism, signalling pathway, receptor cascade, intracellular/nuclear mechanism, branch, or source-supported feedback;
- distinguish genes, transcripts, proteins, complexes, small molecules, cell types/contexts, processes, and compartments;
- show activation, inhibition, binding, modification, transport, direction, uncertain edges, complex membership, or membrane placement;
- place source-located expression/significance values on a mechanism figure without inventing statistics;
- generate native editable/layered SVG plus PNG/PDF and provenance;
- change a label, relation marker, route, or layout in a supplied SVG while preserving the original and edit/version record;
- audit entity/edge evidence, legend agreement, stable IDs, and export integrity.

### Do not use it as a substitute for

- statistical analysis, significance testing, experimental design, scientific manuscript writing, or a general layout/beautification service;
- decorative biological artwork or an unconstrained infographic;
- bitmap-only delivery, unsupported canonical-pathway recall, automated relation discovery, or transitive closure;
- certification that a mechanism is biologically correct. That judgement remains with the native/LLM reviewer using actual sources.

If the task is primarily a quantitative chart rather than a biological mechanism, use a chart-specific tool. This renderer can annotate direct measurements but intentionally does not calculate statistics or automate a continuous color/size scale.

## 2. Files and installation

The Skill root contains exactly these portable UTF-8 resources:

```text
GITHUB_URL.txt
SKILL.md
USAGE.md
scripts/pathway_tool.py
scripts/test_pathway_tool.py
schema/pathway.schema.json
examples/synthetic_case.json
examples/synthetic_operations.json
examples/synthetic_pathway.json
examples/synthetic_sources.md
```

In the evaluator, use the installed root `/skills/weekly-skill`. For local reuse, copy the whole directory and substitute that root in the commands. No symlink, binary resource, personal absolute path, network service, or pre-existing answer is required. Runtime SVG/PNG/PDF outputs are generated outside the Skill directory.

## 3. Dependencies, fonts, and exports

### Required for model validation/rendering/editing

- Python 3.10 or newer; only the Python standard library is used.
- UTF-8 JSON and source files. JSON schema is supplied for interoperability; the CLI performs its own semantic checks and does not require the `jsonschema` package.
- Actual input PDF/data/SVG and task-specific PDF/data tools from `environment/resources.yaml`. The script does not parse PDFs or perform OCR.

### Optional local exporters, auto-detected in this order

1. Inkscape (`inkscape`);
2. CairoSVG executable (`cairosvg`);
3. `rsvg-convert`;
4. PyMuPDF (`pymupdf`, with legacy `fitz` accepted for conversion).

Choose one explicitly with `--exporter inkscape|cairosvg|rsvg-convert|pymupdf` when reproducibility requires it. Export records the executable, version when available, full command, requested DPI, output hashes, and integrity checks. Poppler `pdftoppm` is optionally used to render the actual PDF to `BASENAME.pdf_preview.png`; `pdffonts` output is captured when available. Absence of these inspection tools is reported, not disguised.

No fonts are bundled. The default SVG font stack is `Arial, Helvetica, sans-serif`; override `font_family` if the task specifies another installed stack. Font substitution and PDF embedding are exporter/platform dependent. Inspect text in both previews and record actual font/export limitations. SVG labels are editable `<text>` elements, never pre-rasterized label images.

The script performs no network access and does not install dependencies. Missing software is a `tool_failure` or `export_failure`, never a reason to claim an output exists.

## 4. Inputs, work area, and outputs

### Official runtime inputs

- `/input/case.json`: authoritative `case_id` and original `output_contract`;
- `/input/task.md`: requested scientific/edit/layout/export work;
- actual papers, data, images, and source SVG under `/input`;
- `environment/resources.yaml` at the path exposed by the harness: actual available resources, not an assumed package list.

Read the files themselves. A figure label such as `figure03` identifies a target but says nothing about its mechanism.

### Work and delivery

- Put extraction notes, mechanism tables, operation files, and intermediate models under `/app/work`.
- Put `result.json`, final `pathway.source.json`, `pathway.svg`, `pathway.png`, `pathway.pdf`, `provenance.json`, `integrity.json`/export report, and any actual PDF preview under `/app/output`.
- For a supplied-SVG edit, also deliver the byte-identical original copy and SVG edit record. For model edits, preserve the original model and append revision hashes.
- Use paths required by the original contract; the names above are defaults, not permission to omit or rename contract fields.

`result.json` always includes `case_id`, all original `output_contract` fields, `status`, `sources`, `uncertainties`, and `changes`. `artifacts` maps actual output names to paths or objects containing `path`. Status is `complete`/`completed`, `partial`, or `failed`. Useful successful files survive a later failure.

## 5. Method and biological constraints

1. **Source inventory:** hash actual inputs, identify versions, and record precise page/panel/paragraph/table-row/cell locators. Derived PDF text is a convenience, not a substitute for the original page.
2. **Entity table:** transcribe exact names/modifications, type each entity, and keep gene/protein/family/complex distinctions. Use stable IDs that do not encode a changing label.
3. **Containment table:** record direct compartment placement, membrane role, and immediate complex membership. Do not infer observed membership from similarity or co-mention.
4. **Edge table:** record relation, source/upstream, target/downstream, direction, certainty, and evidence. Add only stated edges; no transitive closure.
5. **Layout:** use compartments as containers, cross membrane boundaries with transmembrane entities, and route branches/feedback explicitly. Keep a dedicated legend region.
6. **Render and provenance:** generate native SVG and a ledger containing model/SVG hashes, sources, every element's complete semantic snapshot and evidence, exclusions, issues, revisions, quote-check scope, and required reviews.
7. **Export and native review:** inspect the real SVG/PNG/PDF, revise coordinates/evidence, and repeat exports until scientific and visual checks pass or honest limits remain.

Coordinates and ordering are deterministic for a given model/tool version. Model hashes are canonical JSON SHA-256; timestamps are null unless supplied in an operations document. Export bytes can vary with converter and fonts, so actual versions and output hashes are recorded.

## 6. Pathway JSON schema

The full machine-readable schema is `schema/pathway.schema.json`. The CLI additionally checks cross-references, geometry, evidence states, exact source text, transport routes, and membrane/complex rules.

### Top level

| Field | Required | Meaning |
|---|---:|---|
| `schema_version` | yes | Literal `1.0`. |
| `case_id` | yes | Exact input case ID. |
| `synthetic` | no | `true` adds a conspicuous synthetic watermark; omit/false for real cases. |
| `title` | yes | Figure title, not an unsupported mechanistic claim. |
| `canvas` | yes | Positive `width`, `height` in SVG user units. |
| `font_family`, `background` | no | Font stack and six-digit background color. |
| `legend` | recommended | `x`, `y`, `width`, `height`; rendering fails rather than silently overflowing it. |
| `sources` | yes | Nonempty array of actual local source records. |
| `compartments`, `nodes`, `edges` | yes | Arrays, possibly empty when scientifically appropriate. |
| `issues`, `revisions` | no | Open/resolved issues and source-preserving edit history. |

Every `source` needs stable `id` and local `path`; `title`, `version`, `uri`, and lowercase `sha256` are optional. `uri` is metadata only and is never fetched. Relative paths resolve against `--source-root`, or the model directory when omitted. If a hash is supplied, a readable local file must match it.

### Evidence objects

Direct source statement:

```json
{
  "status": "direct",
  "source_id": "paper1",
  "locator": "PDF p. 6, Fig. 3B, caption sentence 2",
  "source_text": "Verbatim contiguous text supporting the displayed claim."
}
```

Agent inference:

```json
{
  "status": "inference",
  "rationale": "Why this is proposed rather than observed.",
  "based_on": ["stable-element-or-source-id"],
  "approval": {
    "approved": false
  }
}
```

Explicit approval, only when genuinely supplied by the user/task:

```json
{
  "approved": true,
  "approved_by": "named user or reviewer",
  "reference": "task.md sentence or user approval identifier",
  "note": "Scope of approval"
}
```

Do not use agent self-approval. Unapproved inference is omitted by default and listed in ledger `exclusions`. `--show-unapproved-inference` retains it only as a visibly marked review draft. Approved inference remains visually distinct. Inference `based_on` references must be declared source/element IDs; the checker warns when omitted and errors on unknown references.

Additional evidence separation:

- inferred node/compartment: direct `name_evidence` is still required for its exact name;
- physical node with explicit `compartment`: direct `location_evidence` is required;
- node with `member_of`: direct `membership_evidence` is required. Omit `member_of` when membership is only inferred/ambiguous;
- compartment with `parent`: direct `parent_evidence` is required for the containment claim;
- modification `text`, optional edge `label`, and measurement `display`: exact text must appear in their direct `source_text`; inferred modifications are rejected;
- expression/significance/other measurement: direct evidence and precise data locator are mandatory; inference is rejected. When optional numeric `value` or `unit` is supplied, it must agree with and appear in `display`; the full measurement is retained in the ledger.
- unresolved inference/uncertainty and unknown placement should be linked to an open typed issue. A central unresolved gap carries `blocks_completion: true`; the combined final audit rejects `complete` while such an issue remains open.

### Compartments

Each compartment has:

```text
id, type="compartment", compartment_kind, label,
x, y, width, height, optional parent + parent_evidence, evidence
```

`compartment_kind` is `extracellular`, `cell`, `cytosol`, `nucleus`, `membrane`, `organelle`, or `other`. Parent references must be acyclic and geometrically containing. A membrane is rendered with a double line. Compartment names are exact source labels; generic placement knowledge does not replace evidence.

### Nodes and containment

Required: `id`, `type`, `label`, `x`, `y`, `width`, `height`, `evidence`.

Types are `gene`, `rna`, `protein`, `complex`, `small_molecule`, `cell_type`, `process`, and `other`.

Optional fields:

- `compartment`: immediate compartment ID; a member can inherit it from its complex;
- `member_of`: immediate complex ID, never a transitive membership assertion;
- `location_role`: `soluble` (default), `membrane_bound`, `transmembrane`, `extracellular_surface`, `intracellular_surface`, or `unknown`;
- `modifications`: `{text, evidence}` entries;
- `measurements`: `{kind, display, optional value, optional unit, evidence}` entries;
- corresponding `location_evidence`, `membership_evidence`, and `name_evidence` described above.

The checker requires complex members geometrically inside the complex and in the same inherited compartment. Ordinary physical nodes must be inside their compartment. A transmembrane node must belong to a membrane, be centered on it, and cross both its top and bottom bounds. `membrane_bound`, `extracellular_surface`, and `intracellular_surface` likewise require a membrane compartment rather than a soluble substitute. A soluble node cannot be placed inside a membrane. Unknown physical placement produces a visible `[compartment unknown]` mark and warning; add a `missing_evidence` issue and do not silently guess.

### Edges and direction

Required: `id`, `source`, `target`, `relation`, `direction`, `certainty`, `evidence`.

For `source_to_target`, `source` is upstream and `target` is downstream. Optional `points` are explicit `{x,y}` bend points; `label_position` can move a label. Self-edges are rejected because auto-routing would be ambiguous; use distinct source-supported states instead.

| `relation` | Actual editable endpoint geometry | Direction rule |
|---|---|---|
| `activation` | Filled arrowhead | `source_to_target`; if unknown, explicitly uncertain |
| `inhibition` | T-bar | `source_to_target`; if unknown, explicitly uncertain |
| `binding` | Open circle at both ends for undirected binding | `undirected` or source-supported `source_to_target` |
| `modification` | Filled diamond | `source_to_target`; details need exact source text |
| `transport` | Double chevron | `source_to_target`; route compartments required unless uncertain |
| `unknown` | Open arrow when directed; no endpoint glyph if direction unknown | Must carry an uncertainty explanation |

`certainty` is `certain` or `uncertain`. `direction="unknown"` requires `certainty="uncertain"` and a nonempty `uncertainty` explanation. Transport `from_compartment`/`to_compartment` must match endpoint node compartments. Modification edges should carry a target modified state or exact edge detail. Dashes encode uncertainty/evidence separately from marker shape; the generated legend lists each actually used combination.

Validation also reports non-endpoint node overlap, edge/node intersection, and unrelated edge crossings as warnings. These checks deliberately permit complex/member containment and shared endpoints; they do not replace visual inspection. Resolve warnings by changing coordinates/routes or documenting the deliberate layout before using `--strict`.

### Issues and revisions

An issue has `id`, `type`, `status` (`open`/`resolved`), `detail`, optional `elements`, optional `blocks_completion`, and optional `resolution`. Types are `missing_evidence`, `ambiguous_mechanism`, `export_failure`, `tool_failure`, `layout_issue`, `data_mapping`, and `other`. Set `blocks_completion: true` only for a genuinely central unresolved requirement, not to inflate the importance of a minor limitation.

A revision records `revision`, `previous_model_sha256`, `reason`, nullable `timestamp_utc`, exact `operations`, and `changes` with before/after semantic snapshots. Never overwrite original evidence silently.

## 7. Complete command reference

Replace `/skills/weekly-skill` with the local Skill root outside the evaluator.

### Validate

```bash
python3 /skills/weekly-skill/scripts/pathway_tool.py validate \
  /app/work/pathway.json --source-root /input --verify-quotes --strict
```

- `--verify-quotes` checks whitespace-normalized contiguous quotes in UTF-8 text-like sources and verifies supplied source hashes. It warns that PDF/binary quotes need external/native verification; consequently `--strict` can reject an otherwise usable PDF-only model.
- Without `--strict`, warnings are reported but do not block a partial render. Errors always block rendering.

### Render native SVG and ledger

```bash
python3 /skills/weekly-skill/scripts/pathway_tool.py render \
  /app/work/pathway.json --source-root /input \
  --svg /app/output/pathway.svg --ledger /app/output/provenance.json
```

Add `--show-unapproved-inference` only to a review draft. Stable layers are `layer-compartments`, `layer-compartment-labels`, `layer-complexes`, `layer-nodes`, `layer-edges`, and `layer-legend`; each is both an ordinary stable SVG group and a named native Inkscape layer. IDs include `node-ID`, `edge-ID`, `compartment-ID`, text IDs, and endpoint glyph IDs. Marker definitions are also retained as reusable SVG semantics; visible endpoint geometry is explicit for compatibility with renderers that ignore SVG `<marker>` references. Every ledger element record includes `semantic_snapshot`, so the exact displayed entity type/name, endpoints, relation, direction, certainty, route, placement, and evidence remain auditable together.

### Source-preserving JSON edit

```bash
python3 /skills/weekly-skill/scripts/pathway_tool.py edit \
  /app/work/pathway.json --operations /app/work/operations.json \
  --source-root /input --output /app/work/pathway.r0001.json \
  --reason "Task-requested label correction and layout revision"
```

The output must differ from the input. Supported operations:

| `op` | Required fields beyond `op` |
|---|---|
| `set_node_label` | node `id`, exact `label`, replacement `evidence` |
| `move_node` | node `id`, finite `x`, `y` |
| `resize_node` | node `id`, finite `width`, `height` |
| `set_compartment_bounds` | compartment `id`, finite `x`, `y`, `width`, `height` |
| `set_edge_points` | edge `id`, `points` array |
| `set_edge_relation` | edge `id`, `relation`, `direction`, replacement direct `evidence`; optional `certainty`, `uncertainty`, `from_compartment`, `to_compartment` |
| `approve_inference` | inferred element `id`, `approved_by`, `reference`, optional `note` |
| `add_issue` | new `issue` object |
| `resolve_issue` | issue `id` and `resolution` |

An operations document can contain `operations`, `revision`, `reason`, and `timestamp_utc`. The edited model is revalidated before writing. Label and relation replacements require direct evidence. Each revision stores before/after snapshots for reversible semantic review in addition to the previous canonical model hash. Moving/resizing can expose invalid containment, overlap, or label overflow, which must be fixed rather than ignored.

### Source-preserving supplied-SVG edit

```bash
python3 /skills/weekly-skill/scripts/pathway_tool.py svg-edit \
  /input/original.svg --operations /app/work/svg_operations.json \
  --output /app/output/pathway.svg \
  --original-copy /app/output/original.svg \
  --record /app/output/svg_edit.json --case-id CASE_ID_FROM_CASE_JSON \
  --source-root /input --verify-quotes
```

For verifiable text-source edits, the operations object includes a `sources` array using the same `id`/`path`/optional `sha256` records as the pathway model. `--verify-quotes` requires this array, validates source IDs/hashes, and checks every direct edit quote against the referenced UTF-8 text-like file. For a PDF/binary source, omit `--verify-quotes` and perform/record native page quotation review; the tool does not pretend to parse it. Without a declared source registry, structural evidence validation still works but `evidence_verification.external_native_review_required` remains true.

Operations target existing stable IDs:

- `{"op":"set_text","id":"label-id","text":"Exact source label","evidence":{...}}`
- `{"op":"translate","id":"node-id","dx":10,"dy":-5}`
- `{"op":"set_attribute","id":"edge-path-id","name":"stroke-width","value":"2.5"}`

Allowed attributes are `transform`, `fill`, `stroke`, `stroke-width`, `stroke-dasharray`, `d`, `points`, `x`, `y`, `x1`, `x2`, `y1`, `y2`, `marker-end`, `marker-start`, `opacity`, and `visibility`. Marker edits must reference an existing local marker ID. `set_text` and semantic/path/style changes require direct `source_id`/`locator`/`source_text` evidence; replacement text must be verbatim in that quote. Layout-only transforms/coordinates do not require evidence. IDs cannot be added/removed, scripts/`foreignObject` are rejected, and the original copy must hash-match the input.

This XML editor preserves the original bytes separately, not the edited file's original formatting. It cannot prove that a manually maintained legend still agrees; inspect and, if needed, edit that legend with the same evidence discipline.

### Export and check integrity

```bash
python3 /skills/weekly-skill/scripts/pathway_tool.py export \
  /app/output/pathway.svg --out-dir /app/output --basename pathway \
  --formats svg png pdf --dpi 160 --preview-dpi 120 --timeout 90

python3 /skills/weekly-skill/scripts/pathway_tool.py check-exports \
  --svg /app/output/pathway.svg --png /app/output/pathway.png \
  --pdf /app/output/pathway.pdf --report /app/output/integrity.json
```

Export writes `pathway.export.json` unless `--report` is supplied. It stages conversions before atomically accepting them, retains successful artifacts, identifies pre-existing stale outputs rather than counting them as current, and returns nonzero if any requested export/integrity check fails. SVG checking parses XML and duplicate IDs/layers/text, including native Inkscape layer declarations. PNG checking walks every chunk, verifies CRCs, requires IHDR/IDAT/IEND and nonzero dimensions, and reports `pHYs` DPI when present. PDF checking validates header/EOF/page objects. PyMuPDF PNG export sets both pixel scaling and actual DPI metadata. `check-exports` with no file is an error, not a pass. These are integrity checks, not full renderer or scientific validation.

### Initialize and check `result.json`

```bash
python3 /skills/weekly-skill/scripts/pathway_tool.py init-result \
  --case /input/case.json --task /input/task.md --output /app/output/result.json

python3 /skills/weekly-skill/scripts/pathway_tool.py check-result \
  --case /input/case.json --result /app/output/result.json --output-root /app/output \
  --model /app/output/pathway.source.json --ledger /app/output/provenance.json \
  --svg /app/output/pathway.svg --export-report /app/output/pathway.export.json \
  --source-root /input
```

Initialization refuses to overwrite an existing result unless `--update` is explicitly given. `--update` merges only newly missing contract fields and current input hashes, preserves existing real values/status, removes placeholders once real values are supplied, and rejects a different `case_id`; normally update the existing JSON with real state instead of reinitializing it. The basic checker verifies case ID, original contract-field presence, declared placeholders, completion state, nested `type`/`required`/`properties`/`items`/`enum`/length constraints used by the contract, real nonempty artifact paths, declared artifact hashes, and SVG/PNG/PDF integrity. Metadata strings such as `status` are not misclassified as paths.

The combined options additionally revalidate the final model, compare canonical model and actual SVG hashes across model/ledger/export report, require a passed export report for `complete`, and reject unresolved model issues or result uncertainties marked `blocks_completion`. Add `--verify-quotes` for text-like sources and `--strict` to reject model warnings. For supplied-SVG-only edits, omit `--model`/`--ledger` if no model was created and audit the actual edit record; never invent a source model. These checks improve contract/hash honesty but do not replace case-specific judgement or certify biology.

## 8. Synthetic non-official minimal example

**This is only a toy interface demonstration. It is not an organizer case, real paper, scientific claim, or prepared answer.** The toy source deliberately says that no feedback is observed; the unapproved feedback inference is excluded by default.

Run from a POSIX-like Python environment with a temporary directory outside the submission:

```bash
SKILL=/skills/weekly-skill
TMP_WORK="$(mktemp -d)"

# Run seven offline structural/provenance/edit/result/negative regression tests.
PYTHONDONTWRITEBYTECODE=1 python3 "$SKILL/scripts/test_pathway_tool.py"

# Initialize a syntactically valid, honest partial manifest with all toy contract fields.
python3 "$SKILL/scripts/pathway_tool.py" init-result \
  --case "$SKILL/examples/synthetic_case.json" \
  --output "$TMP_WORK/result.json"
python3 "$SKILL/scripts/pathway_tool.py" check-result \
  --case "$SKILL/examples/synthetic_case.json" \
  --result "$TMP_WORK/result.json" --output-root "$TMP_WORK"

# Verify every toy quote and render the layered native source.
python3 "$SKILL/scripts/pathway_tool.py" validate \
  "$SKILL/examples/synthetic_pathway.json" \
  --source-root "$SKILL/examples" --verify-quotes --strict
python3 "$SKILL/scripts/pathway_tool.py" render \
  "$SKILL/examples/synthetic_pathway.json" \
  --source-root "$SKILL/examples" --verify-quotes \
  --svg "$TMP_WORK/pathway.svg" --ledger "$TMP_WORK/provenance.json"

# Produce real exports when one documented local exporter is available.
python3 "$SKILL/scripts/pathway_tool.py" export \
  "$TMP_WORK/pathway.svg" --out-dir "$TMP_WORK" --basename pathway \
  --formats svg png pdf --dpi 144

# Demonstrate a non-destructive exact-name edit and layout-only move.
python3 "$SKILL/scripts/pathway_tool.py" edit \
  "$SKILL/examples/synthetic_pathway.json" \
  --operations "$SKILL/examples/synthetic_operations.json" \
  --source-root "$SKILL/examples" --verify-quotes \
  --output "$TMP_WORK/pathway.edited.json"
python3 "$SKILL/scripts/pathway_tool.py" render \
  "$TMP_WORK/pathway.edited.json" --source-root "$SKILL/examples" \
  --verify-quotes --svg "$TMP_WORK/pathway.edited.svg" \
  --ledger "$TMP_WORK/provenance.edited.json"
```

Expected structural behavior for the unedited toy model: nine typed nodes, five rendered direct edges, and one excluded unapproved inference. The figure includes a transmembrane receptor, a contained two-member complex, modification, cytosol-to-nucleus transport retaining the source-stated modified state, inhibition, a data-located synthetic expression label, six native layers, and a generated legend. This numeric description is a test expectation for the toy interface, not a benchmark result.

For a visibly marked inference review draft only:

```bash
python3 "$SKILL/scripts/pathway_tool.py" render \
  "$SKILL/examples/synthetic_pathway.json" --source-root "$SKILL/examples" \
  --show-unapproved-inference --svg "$TMP_WORK/review.svg" \
  --ledger "$TMP_WORK/review.provenance.json"
```

If no exporter exists, validation/render/edit still work; keep the SVG/ledger and a partial result with an `export_failure`. Do not fabricate `pathway.png` or `pathway.pdf`.

## 9. Failure handling and recovery

Standard Python exit codes are `0` for success and nonzero for actionable failure: `2` input/model/validation/I-O, `3` export/conversion, and `4` export-integrity/result-contract checks. Some command wrappers can normalize different nonzero values to `1`; read the bracketed error code and message.

| Error/examples | Recovery |
|---|---|
| `E_INPUT_NOT_FOUND`, `E_JSON`, `E_DUPLICATE_JSON_KEY` | Correct actual path/UTF-8 JSON; do not assume input content. |
| `E_SOURCE_REFERENCE`, `E_DIRECT_LOCATOR`, `E_QUOTE_MISMATCH` | Read original source, add exact contiguous quote and locator, or downgrade/remove unsupported content. |
| `E_EXACT_SOURCE_TEXT` | Preserve the exact source name/modification/value display or correct the quote; do not invent a synonym. |
| `E_DIRECTION_REQUIRED`, `E_UNKNOWN_DIRECTION` | Establish upstream/downstream or mark uncertain with an ambiguity issue. |
| `E_MEMBRANE_ROLE`, `E_TRANSMEMBRANE_SPAN`, `E_COMPARTMENT_PLACEMENT` | Correct evidence-backed compartment and geometry; visually recheck membrane biology. |
| `E_COMPLEX_MEMBER`, `E_COMPLEX_GEOMETRY` | Use direct immediate membership and contain members in the complex, or omit unsupported membership. |
| `E_LABEL_OVERFLOW`, `E_LEGEND_OVERFLOW`, `E_OUTSIDE_CANVAS` | Enlarge node/legend/canvas or reduce source-faithful annotations; no silent truncation. |
| `W_NODE_OVERLAP`, `W_EDGE_NODE_OVERLAP`, `W_EDGE_CROSSING` | Adjust coordinates or explicit route bends and inspect previews; `--strict` rejects unresolved warnings. |
| `E_INFERENCE_BASIS`, `W_UNRESOLVED_ISSUE`, `E_BLOCKING_ISSUE` | Correct `based_on` IDs, link open typed issues, and resolve central gaps before claiming completion. |
| `E_EXPORTER_UNAVAILABLE`, `E_EXPORT_PROCESS`, `E_EXPORT_INCOMPLETE` | Keep partial SVG/ledger, consult `resources.yaml`, select a real exporter, record failure separately, rerun. |
| `E_SVG_ID`, `E_STABLE_ID`, `E_SOURCE_PRESERVATION` | Target existing stable IDs and use distinct original/output paths. |
| `E_CONTRACT_FIELD`, `E_CASE_ID`, `E_ARTIFACT_MISSING` | Restore original contract fields, exact case ID, and actual artifact paths before completion. |

A scientific ambiguity can coexist with perfectly valid exports. Conversely, a fully supported model can encounter an export failure. Record both independently.

## 10. Required self-check

### Structural and provenance

- Exact `case_id`, every original output field, real source/version/hash/locator, and no undeclared placeholders.
- Stable unique IDs, native compartment/complex/node/edge/legend layers, editable text, and parseable SVG.
- Every rendered entity/edge/modification/value has direct evidence or the required explicit inference state; excluded elements appear in ledger exclusions.
- Direct complex membership and compartment placement; no transitive or canonical-only relation presented as observed.
- Original source/model copy and revision/edit hashes preserved for every edit.

### Visual and export

- Open the final SVG in an SVG-capable viewer/editor and edit one label without regenerating the whole figure.
- Inspect final SVG-derived PNG and actual PDF-rendered preview when available. Confirm they correspond to the final SVG hash/version.
- Check crossings, hidden arrowheads/T-bars, unintended endpoints, label overflow/clipping, text/font substitution, membrane spans, compartment nesting, complex members, and legend agreement at full size and zoom.
- Confirm requested dimensions/DPI/format and readable small labels. Run `check-exports`, but do not mistake file signatures for visual or biological correctness.
- Recheck every uncertainty and issue; a central unresolved mechanism prevents `complete` even if files exist.

## 11. Limits and maintenance

- The renderer uses explicit coordinates and simple polyline routing, not automatic graph layout or a crossing optimizer. Native visual review and manual route revision are required.
- Text fit uses deterministic font-size-independent character estimates; actual font metrics can differ. Inspect exports.
- Rectangular compartments/complex containers cannot represent every irregular cell shape. Do not distort biological topology to fit the primitives.
- No PDF/OCR parser, external identifier resolver, statistical engine, continuous expression/significance scale, or general draw.io/PowerPoint editor is included. Use actual runtime tools and retain source locators. Do not add unsupported values to force a visual mapping.
- Arbitrary supplied-SVG semantics cannot be inferred from XML. `svg-edit` is deliberately allowlisted and depends on stable IDs and native review.
- Structural validators and export checks never certify biological correctness.

For maintenance, increment `TOOL_VERSION`/schema version deliberately; keep stable IDs and visual mappings backward compatible or document migration. Update `SKILL.md`, `USAGE.md`, schema, tests, and synthetic model together. Run `PYTHONDONTWRITEBYTECODE=1 python3 scripts/test_pathway_tool.py`, in-memory compilation (or remove generated bytecode), strict synthetic quote validation, default and marked-inference renders, model and quote-verified SVG edit tests, actual PNG/PDF/PDF-preview inspection, and deliberate quote/geometry/truncated-export/stale-hash failures in a temporary directory outside the submission. Preserve the rule that unapproved inference cannot silently become observed and that partial outputs remain honest.
