# Usage, method, limits, and maintenance

## 1. Purpose and scope

This Skill implements a narrow, reusable chain for **source-bound relationship
schematics**:

`actual source -> explicit evidence ledger -> native editable SVG -> addressed
edits -> real PNG/PDF -> technical audit + scientific/visual review`.

It is intended for `editable_relationship_schematic` workorders involving
mechanisms, processes, directed interactions, attributes, and containment. It is
not a statistical analysis package, automatic scientific-claim extractor, poster
or cover designer, decorative illustrator, CMYK prepress suite, or source of
scientific facts. The agent must read and interpret the actual paper, tables,
task, and existing artifacts. A filename or domain label is never evidence.

The package contains eight UTF-8 text files: this document, `SKILL.md`, three
Python scripts, one JSON Schema, and two deliberately synthetic example inputs.
It contains no official case, prepared official answer, font binary, exporter, or
pre-rendered test output.

## 2. Runtime contract and first valid deliverable

At evaluation, the Skill is installed as `/skills/weekly-skill`. Inputs are the
actual `/input/case.json`, `/input/task.md`, and real source files. Inspect the
provided `environment/resources.yaml` at its actual runtime path and probe any
claimed tool locally. Do not assume that an authoring machine has the same tools.
Use no network. Work in `/app/work`; deliver actual artifacts and `result.json` in
`/app/output`.

Run this before source interpretation or rendering:

```sh
mkdir -p /app/work /app/output
python /skills/weekly-skill/scripts/render.py init-result \
  --case /input/case.json \
  --output /app/output/result.json
```

`init-result`:

* requires the original non-null `case_id` and an object `output_contract`;
* creates every original top-level contract key, initially null if not populated;
* adds/maintains honest `status`, `sources`, `uncertainty`, `changes`, `artifacts`,
  and `export_checks` fields when they are absent or null;
* lists still-pending contract keys without interpreting null as a negative
  scientific finding;
* preserves existing values on a repeat run and refuses to combine different
  case IDs.

It creates valid partial JSON, **not proof that the case-specific response schema
is final**. Read the actual contract descriptions and populate every required
field at its expected location and type. Do not discard unknown contract keys.
Save progress after source review, SVG creation, editing, and each export attempt.
A late tool failure must not erase earlier real artifacts or their limitations.

Scripts use `Path(__file__)` to locate the bundled schema, so they do not depend
on the current working directory. On a non-evaluation installation, replace
`/skills/weekly-skill` with that installation's absolute path.

## 3. Source extraction and evidence ledger

Before choosing geometry, make a table in the work directory or case notes with:

1. exact entity label and entity type;
2. every displayed attribute name, value, sign, and unit;
3. containment parent and children, including nested hierarchy;
4. relation source entity, target entity, type, direction, and any contextual
   qualifier;
5. every source version and precise locator;
6. ambiguity, contradiction, missing material, and human-review state.

Each scientific element uses this provenance object in the specification or edit
plan:

```json
{
  "file": "relative/or/absolute/local-source.pdf",
  "page": 3,
  "section": "Results",
  "lines": "optional for text",
  "table": "optional table identifier",
  "cell": "required when table is used",
  "svg_id": "optional.source.element",
  "quote": "Exact supporting text"
}
```

Only applicable locator keys need to be present, but at least one precise locator
is mandatory. A table locator must include a cell. For an existing SVG, `svg_id`
can identify the addressed source element; pair it with the scientific source for
a changed scientific claim. For PDFs and other nontext sources, the renderer checks
existence but deliberately reports quote checking as not run. The agent must still
inspect the actual page/region and must not claim machine verification. For UTF-8
text, Markdown, CSV/TSV, JSON, HTML, TeX, YAML, and XML/SVG, the quote is checked
after whitespace normalization. That check supports copying fidelity, not semantic
interpretation.

Never invent a gene/protein/chemical name, numerical value, range, unit, relation,
direction, citation, coordinate in a source, or locator. Presentation coordinates,
colors, and font sizes are layout choices, not scientific source data; label their
requirements separately. If two sources conflict, identify both and leave the
claim unresolved rather than silently selecting one. If material is missing, use
`SOURCE_MISSING`/`EVIDENCE_SOURCE_MISSING`; if a reference or before-state is
ambiguous, use the relevant ambiguity/mismatch error; if software fails, preserve
the process error. These are not interchangeable.

## 4. Generation specification

The authoritative format is `schema/schematic.schema.json` (local JSON Schema
Draft 2020-12 keywords). `render.py` includes a standard-library validator covering
every keyword used by that schema; it never downloads the schema or follows remote
references. An external full JSON Schema validator may also be used if already
installed, but is not required.

### Top-level fields

| Field | Meaning |
|---|---|
| `schema_version` | Currently exactly `1.0`. |
| `synthetic_example` | Optional boolean; the bundled example sets true. |
| `figure` | Stable ID, sourced title, canvas width/height, background, font family/size. |
| `groups` | Containment rectangles and explicit `children` IDs. |
| `nodes` | Entities with absolute top-left `x/y`, explicit `width/height`, sourced label and optional sourced attributes. |
| `relation_types` | Sourced label, semantics, RGB color, line width and optional dash pattern. |
| `edges` | Stable ID, relation-type reference, exact `from`/`to` node IDs, evidence, optional sourced-context label and waypoints. |
| `legend` | Position and sizing; entries are generated from the same used relation types as edges. |

All input IDs match `[A-Za-z][A-Za-z0-9_.:-]*` and must be globally unique. Keep
IDs stable across revisions. IDs such as `node.receptor` are internal identifiers,
not evidence for a scientific name. Generated shape/text/marker/layer IDs are
deterministic; collisions with reserved generated IDs are rejected.

### Geometry and grouping

Coordinates are explicit SVG user units. Nodes support `rectangle`, `rounded`, and
`ellipse`; groups are rounded containment rectangles. The renderer uses explicit
geometry, not a nondeterministic graph-layout library. It checks canvas bounds,
node overlap, non-nested group overlap, multiple parents, containment cycles,
geometric containment, group-title clearance, approximate text fit, legend fit,
unknown references, self-loops, and parallel-path risk.

Containment belongs only in `groups[].children`. A group is not an edge endpoint.
Each child has at most one parent. A child box must be geometrically inside its
parent and below the 32-unit group-title band. Nodes that are not contained are
allowed when the source does not assert containment.

Labels are deterministically wrapped without deleting text. The complete label is
also stored in `data-full-label`. Single-line labels are native `<text>` content;
multiline lines are stable `<tspan>` elements. Attributes render as
`name: value unit`, with each attribute independently sourced. Approximate text
metrics are only a preflight: inspect the real raster for glyph substitution,
clipping, and readability.

### Relation semantics and exact legend mapping

| `semantics` | Native path marker | Meaning of `from` → `to` |
|---|---|---|
| `directed` | Filled arrowhead only at `to` | Directed/activation/causal/sequence relation as established by evidence. |
| `inhibition` | Perpendicular terminal bar only at `to` | `from` inhibits `to`, not the reverse. |
| `undirected` | No marker | Association only when evidence does not establish direction. |

The renderer computes line endpoints at source/target shape boundaries. Optional
absolute `waypoints` route a polyline; self-loops are intentionally rejected. An
edge label is optional. If present, it must be supported by that edge's evidence;
the legend label comes from its sourced relation type. Every used relation type
appears exactly once in the legend with the same color, width, dash and marker.
Unused types remain in the ledger, produce a warning, and are not added as extra
legend categories. This structural consistency check does not decide whether the
chosen scientific relation type is correct.

## 5. Commands

### Generate native SVG

```sh
python /skills/weekly-skill/scripts/render.py render \
  --spec /app/work/schematic.json \
  --source-root /input \
  --output /app/output/figure.svg \
  --audit /app/output/render-audit.json
```

Relative evidence filenames resolve under `--source-root`; absolute local paths
are accepted. Without `--source-root`, they resolve relative to the specification.
The audit contains the schema/spec/output SHA-256, source existence/quote state,
element-level ledger, relation-to-legend/marker mapping, counts, errors and
warnings. The SVG contains named layers (`groups`, `edges`, `nodes`, `legend`,
`title`), editable text, stable groups/IDs, native markers and JSON provenance in
`metadata.provenance`. No scientific-accuracy flag is set to true.

### Source-preserving SVG edit

First inspect the exact source SVG and compute its actual hash, for example:

```sh
python -c "import hashlib,pathlib; p=pathlib.Path('/app/work/source-v1.svg'); print(hashlib.sha256(p.read_bytes()).hexdigest())"
```

Create `/app/work/edit-plan.json`:

```json
{
  "plan_id": "edit.figure.v2",
  "target_version": "v2",
  "source_sha256": "REPLACE_WITH_THE_ACTUAL_64_CHARACTER_LOWERCASE_SHA256",
  "operations": [
    {
      "op": "replace_text",
      "id": "node.example.label",
      "before": "Exact old text",
      "after": "Exact evidence-supported new text",
      "reason": "Why this addressed correction is needed",
      "confirmation": "pending",
      "source": {
        "file": "actual-source.md",
        "section": "Actual section",
        "lines": "10-12",
        "quote": "Actual supporting source quote"
      }
    },
    {
      "op": "set_attribute",
      "id": "edge.example.path",
      "attribute": "stroke-width",
      "before": "2.5",
      "after": "3",
      "reason": "Actual layout/readability requirement",
      "confirmation": "pending",
      "source": {
        "file": "actual-source.md",
        "section": "Actual section",
        "lines": "10-12",
        "quote": "Actual supporting source quote"
      }
    }
  ]
}
```

This is an interface illustration, not permission to invent the old/new scientific
text. `confirmation` must reflect reality: `pending`, `confirmed`, or
`not_required`; the script never upgrades it.

```sh
python /skills/weekly-skill/scripts/edit_svg.py \
  --source /app/work/source-v1.svg \
  --plan /app/work/edit-plan.json \
  --source-root /input \
  --output /app/output/figure-v2.svg \
  --audit /app/output/edit-audit.json
```

The source and output paths must differ, and output must be a new path. Operations
are limited to simple text content and existing attributes. Missing IDs, duplicate
IDs, wrong source hash, mismatched `before`, nested-markup text targets, ID or
namespace edits, multiple writes to one original span, missing evidence, and quote
mismatch fail explicitly. For a multiline label, target its line `tspan`, not the
parent `<text>`.

The editor applies replacements to the original bytes, parses the result, compares
ordered IDs and element tags, and reconstructs the original by reversing only the
mapped output spans. This verifies that unaddressed XML bytes and the source file
remained unchanged. The audit records every before/after/reason/source/
confirmation, an `applied` flag (false on failed plans), and all invariants. Add these records to `result.json.changes`.
Structural insertion/deletion, automatic CSS refactoring, arbitrary nested rich
text and attribute creation require a reviewed rebuild into another version; do
not describe such a rebuild as byte-preserving.

### Export and technical audit

```sh
python /skills/weekly-skill/scripts/export_check.py \
  --svg /app/output/figure.svg \
  --output-dir /app/output \
  --basename figure \
  --audit /app/output/export-audit.json \
  --dpi 300 \
  --require-color RGB
```

When actual task/template requirements exist, add them explicitly, for example
`--width-mm 180 --height-mm 100 --min-font-size-pt 7
--min-line-width-mm 0.15`. Both dimensions must be supplied together and must
preserve aspect ratio. The example numbers are not journal recommendations. When
requirements are absent, the default 300 DPI is labelled as a Skill preview
preset; intrinsic SVG size is used at the CSS 96-DPI mapping. Report observed font
sizes and line widths without inventing thresholds.

The exporter selection is honest and ordered: detected CairoSVG, else Inkscape,
else rsvg-convert, else PyMuPDF (`pymupdf`, with legacy `fitz` fallback). Actual
executable paths, module origins and available version information are recorded.
No tool is installed or downloaded. Both PNG and PDF are attempted, with
an audit saved before and between attempts. Real partial exports are retained when
the other format or a check fails.

The temporary export copy sets physical width/height in millimetres while retaining
the viewBox. For the PyMuPDF fallback, the Skill's simple absolute-path end markers
are expanded to explicit geometry in another temporary copy so arrows/bars are not
silently dropped; unsupported marker geometry fails instead. The audit records the
expansion and hashes, and the delivered editable SVG remains unchanged. PNG IHDR/chunk
CRC/IEND, actual pixel dimensions, color type and pHYs are checked. After actual
pixel dimensions match the requested physical size/DPI, the script writes truthful
pHYs pixels-per-metre metadata and checks it. This is not a claim that upsampling
adds information. PDF signature/EOF and MediaBox are checked directly, with
`pdfinfo` cross-checking when installed. `pdffonts` checks actual font resources
and embedding; if it is unavailable, detected PyMuPDF can enumerate font resources
and test extraction of their embedded font programs. Empty/missing extraction is
not called embedded; with neither inspector, embedding is unverified. Requested
non-generic families are also compared with actual exported basefont names after
normalizing subset/style decorations; silent or metric-compatible substitutes are
reported as mismatches rather than accepted as the requested font. Best-effort
decoded PDF color operators are reported with their coverage limitations.

Native SVG text/font/stroke attributes provide the editable-text, minimum-font and
final-size line-width preflight. `fc-list`, when available, checks requested family
names; generic families do not prove which glyphs were used. PDF content line-width
operators are observations only because graphics-state transforms may not be
fully interpreted. RGB is not silently converted to CMYK. PNG cannot represent
standard CMYK. If CMYK, EPS, TIFF, or a specific journal prepress profile is
required, use a real provided tool/workflow and independent verification; this
script neither creates those formats nor certifies them.

`--allow-unverified-fonts` is an explicit exception that can return exit 0 with
overall status `partial` when **only** font availability/embedding/identity remains
unverified. It never turns those checks into `passed`, and it never excuses a known font substitution mismatch. Failed renders, dimensions,
DPI, color or specified thresholds still fail.

## 6. Clearly synthetic, non-official minimal example

The files `examples/synthetic-source.md` and `examples/synthetic.json` are an
entirely invented interface demonstration. They are not an official case, real
biological evidence, gold standard, whiteboard, expected official output, or
benchmark result. The source deliberately says so. No example SVG/PNG/PDF is
bundled.

Run the example in a temporary work location outside the package:

```sh
mkdir -p /app/work/synthetic-demo
python /skills/weekly-skill/scripts/render.py render \
  --spec /skills/weekly-skill/examples/synthetic.json \
  --source-root /skills/weekly-skill/examples \
  --output /app/work/synthetic-demo/synthetic.svg \
  --audit /app/work/synthetic-demo/render-audit.json

python /skills/weekly-skill/scripts/export_check.py \
  --svg /app/work/synthetic-demo/synthetic.svg \
  --output-dir /app/work/synthetic-demo \
  --basename synthetic \
  --audit /app/work/synthetic-demo/export-audit.json \
  --dpi 300 --require-color RGB
```

On a machine with a supported exporter and fonts, this demonstrates one SVG plus
real PNG/PDF and two audits. On a machine without an exporter, the SVG/render audit
are still real, export status is failed, and no preview file is fabricated. The
minimal drawing has two containment groups, three entities, one sourced activation
arrow from Ligand L to Receptor R, one sourced inhibition bar from Receptor R to
Response Y, and exactly two matching legend entries. Those statements describe
only the invented fixture's intended mapping.

To test addressed editing, hash the generated `synthetic.svg` and adapt the plan
above to change `figure.synthetic.title` from `Synthetic two-step mechanism` to
`Synthetic minimal mechanism`, citing line 1 of `synthetic-source.md`. Write to a
new `synthetic-v2.svg`; do not reuse the input path. Always inspect the output,
even for this synthetic demonstration.

## 7. Failure handling and exit codes

| Tool | Exit | Meaning and action |
|---|---:|---|
| `render.py` | 0 | Schema, local evidence checks and technical geometry checks passed; science/layout still need review. |
|  | 2 | Invalid spec, missing source, quote mismatch, unknown/ambiguous reference, containment/direction representation or layout constraint failure. Read the audit path/code and correct the spec or record missing evidence. |
|  | 3 | I/O, schema resource, XML writing or other tool failure. Preserve prior outputs and report the actual exception. |
| `edit_svg.py` | 0 | New version written and all byte/XML/source invariants passed; scientific meaning not certified. |
|  | 2 | Plan/evidence/version/before-state/ID/operation problem. No fuzzy edit or source overwrite is attempted. |
|  | 3 | SVG parse/index/I/O/invariant tool failure; output is not written when verification fails. |
| `export_check.py` | 0 | All required checks passed, or an explicit font-only exception leaves honest `partial` status. |
|  | 2 | Invalid CLI dimensions, aspect ratio, basename, DPI or timeout. |
|  | 4 | Missing exporter, exporter failure, invalid/failed output, or failed required technical check. Keep any actual partial files. |
|  | 5 | Real outputs may exist, but required non-font or non-excepted checks remain unverified, or font checks were not explicitly allowed to remain unverified. |

Typical actionable codes include `SOURCE_MISSING`, `SOURCE_QUOTE_MISMATCH`,
`DUPLICATE_ID`, `UNKNOWN_EDGE_ENDPOINT`, `CONTAINMENT_AS_EDGE`,
`CONTAINMENT_GEOMETRY`, `NODE_TEXT_OVERFLOW`, `SOURCE_VERSION_MISMATCH`,
`BEFORE_MISMATCH`, `ADDRESSED_ID_MISSING`, `EXPORTER_UNAVAILABLE`,
`PNG_DIMENSION_MISMATCH`, and `PDF_SIGNATURE_INVALID`. Console text is only a
summary; the JSON audits are the durable record. Very early CLI argument errors
may occur before an audit path can be initialized.

## 8. Mandatory scientific and visual self-check

Technical checks never certify science. Before finalizing, the agent must:

- [ ] Re-open the actual task, case and sources; verify original `case_id` and all
      original contract fields in `result.json`.
- [ ] Trace every scientific label, attribute, number, sign and unit to an exact
      file/locator/quote; distinguish missing, conflicting and unreadable sources.
- [ ] Check each entity's identity and each relation's source, target, direction,
      type and qualifiers against the scientific context, not just a literal quote.
- [ ] Confirm containment is represented by the correct group boundaries, not as
      peer entities or interaction arrows.
- [ ] Confirm arrowheads/bars are at the biological target, undirected relations
      have no marker, and every used legend entry has identical mapping.
- [ ] Open the actual PNG at final display size. Inspect clipping, wrapping,
      overlap, arrow/label clearance, crossings, alignment, whitespace, grouping,
      contrast, glyph substitution and small-size readability. A layout warning-
      free audit does not replace this inspection.
- [ ] Inspect the real PDF page geometry and fonts; confirm the delivered SVG still
      has editable text, meaningful groups, stable IDs and no raster-only labels.
- [ ] Recompute/compare source and output hashes after editing; inspect every
      before/after and ensure unaddressed IDs/XML remained untouched.
- [ ] Verify referenced files exist, are nonempty, and really are SVG/PNG/PDF.
      Record unrendered previews and unavailable inspection tools explicitly.
- [ ] Reconcile `status`, `uncertainty`, `sources`, `changes`, and export checks
      with the actual artifacts. Never self-award a quality/benchmark score.

If visual inspection or source interpretation remains impossible, deliver the
valid partial result and native artifacts that do exist, with an actionable
uncertainty/failure statement. Do not upgrade status to complete.

## 9. Maintenance and extension rules

* Keep the package at or below eight files, UTF-8 text only, with no symlinks,
  binaries, caches, generated previews, official answers, or test outputs.
* Core scripts must remain Python 3 standard-library only and network-free.
  Optional exporters/inspection tools are runtime capabilities, not bundled
  dependencies. Resolve all Skill resources relative to `__file__`.
* On a breaking specification change, increment `schema_version`, update the local
  schema, internal validator coverage, renderer, example and this document in the
  same revision. Preserve stable IDs in existing figures where possible.
* Do not add a relation marker without defining its semantics, legend mapping,
  native SVG marker, validation and tests. Do not silently reinterpret `from/to`.
* Keep edits byte-preserving. If a future operation cannot prove the original can
  be reconstructed by reversing addressed spans, implement it as a reviewed
  rebuild with a different audit, not as an invariant-preserving edit.
* After every change, compile all scripts with `py_compile` directed to a temporary
  cache outside the package; run the synthetic fixture twice and compare SVG hashes;
  test a wrong evidence quote or unknown endpoint, an edit before-mismatch, and an
  unavailable-exporter path. When real exporters exist, also test PNG CRC/pixel/
  DPI/color and PDF MediaBox/fonts/color/page size. Inspect the rendered image.
* Run tests in a temporary directory outside the submission. Remove `__pycache__`,
  `.pyc`, temporary normalized SVGs, audits and generated examples from the
  package. Report which success/failure paths actually ran and which could not run
  because software or sources were absent.
* Fonts are not bundled. Use fonts already provided by the runtime, observe license
  requirements, and record requested versus exported/substituted families. A PDF
  font-embedding pass does not install that font on a future editor's machine.
