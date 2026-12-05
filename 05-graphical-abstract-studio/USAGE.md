# Graphical abstract studio — usage, method, limits, maintenance

## 1. Purpose

This Skill implements one narrow, reusable chain:

`actual sources -> sourced central message + evidence ledger -> deterministic
single-page JSON model -> layered native SVG -> addressed versioned edits -> real
PNG/PDF -> technical audit + agent scientific/visual review`.

It is designed for the `graphical_abstract` workorder: a one-page visual summary in
which a reader can follow **problem → method → result → conclusion**, see **one
primary finding**, and trace every entity, relation, value, and qualifier back to
the supplied material.

The package contains nine UTF-8 text files: `SKILL.md`, this document, three Python
scripts (`render.py` and `edit_svg.py` are standard-library only; `export_check.py`
adds optional detected exporters), one local JSON Schema, two deliberately
synthetic example inputs, and the preserved `GITHUB_URL.txt`. It contains no
official case, prepared official answer, font binary, exporter, pre-rendered output,
or test artifact.

The public challenge/rubric used for design alignment is
<https://play.bohrium.com/challenges/graphical-abstract-7030fff2>: actual effect,
quality/efficiency gain, method innovation, reliable experience, and reusable
documentation. No hidden case, whiteboard, or score is included here. Version 1.1
focuses on those public criteria with conclusion-to-evidence links, declared numeric
bar encodings, stronger primary-finding/type hierarchy, byte-reproduction checks,
read-only edit ID inventories, decoded nonblank-PNG and native-PDF-text checks, and
stale-preview/provenance rejection.

## 2. Triggers and non-triggers

**Use this Skill when**

- the task asks for a graphical abstract, visual/graphical summary, or a one-page
  problem-method-result-conclusion figure from a real paper, data, or task text;
- an existing graphical-abstract SVG must be edited while preserving the source,
  stable IDs, layering, and an auditable before/after record;
- the deliverable must include an editable native figure plus real PNG/PDF previews,
  source mapping, version history, and export checks.

**Do not use this Skill for**

- posters, journal covers, promotional or decorative artwork, icon/illustration
  generation, or aesthetic "beautification" without a source-bound message;
- manuscript writing, statistical analysis, experimental design, or new data;
- multi-page documents, slide decks, interactive dashboards, or bitmap-only output;
- dense pathway/mechanism atlases whose main problem is compartment topology rather
  than a single-page narrative (use a pathway-specific workflow instead);
- inferring missing numbers, entities, or causal links to make a figure look full.

The agent supplies scientific judgement. Scripts check structure, evidence strings,
geometry, and files; they never certify that a claim is true, complete, or well
expressed.

## 3. Runtime contract and the first valid deliverable

At evaluation the Skill is installed as `/skills/weekly-skill`. Inputs are the actual
`/input/case.json`, `/input/task.md`, and real materials. Inspect
`environment/resources.yaml` at its actual runtime path and probe any tool locally;
an authoring machine's software is not evidence of runtime availability. Use no
network. Work in `/app/work`; deliver real artifacts and `result.json` in
`/app/output`.

Run this before interpretation or rendering can fail:

```sh
mkdir -p /app/work /app/output
python /skills/weekly-skill/scripts/render.py init-result \
  --case /input/case.json --output /app/output/result.json
```

`init-result`:

- requires the original non-null `case_id` and refuses to mix different case IDs;
- copies `output_contract` verbatim and creates every field it names (object keys,
  or list entries given as strings/`field`/`name`/`key`), using an explicit contract
  `default` when one exists and null otherwise;
- adds `status: partial`, `sources`, `uncertainty`, `changes`, `artifacts`,
  `export_checks`, `review`, and `pending_output_contract_fields` when absent;
- preserves existing values on repeat runs and never treats null as a negative
  scientific finding.

Null contract fields mean **pending**, not "not applicable". Read the real contract
descriptions and populate every required field at its expected location and type.
Save the JSON after source review, rendering, each edit, and each export attempt so
a late failure cannot erase earlier real work. On a non-evaluation installation,
replace `/skills/weekly-skill` with that installation's absolute path.

## 4. Method: from sources to a one-page narrative

### 4.1 Source inventory

For every paper, data file, task text, or existing SVG record the local path, real
SHA-256, known document/data version, and the locators you actually used (page,
section, paragraph, figure/panel, table row/cell, or SVG ID). Keep originals
unchanged. PDF parsing receives the real PDF: use the runtime's declared PDF tools
and store derived text under `/app/work`, keeping the original page locator. The
standard-library scripts do **not** parse PDFs.

### 4.2 Message and scope before geometry

Write down, in this order:

1. **Central message** — one sentence the figure must communicate, tied to evidence.
2. **Scope** — model/population/material, conditions, comparator, and limiting
   qualifiers. Never widen "in cell model X under condition Y" into a general claim.
3. **One primary finding** — exactly one entity or quantitative callout in the
   result section. Everything else is supporting.
4. **Four section points** — problem, method, result, conclusion, each one concise
   sourced statement. Detail that does not fit stays in the ledger/caption, not in
   shrinking text.
5. **Entities and relations** — exact names, types, direction, semantics, and
   qualifiers. Use `association` when the source does not establish direction.
6. **Quantitative callouts** — exact value string, unit (or explicit `unitless`),
   comparator, and qualifier, each with a data locator.
7. **Conclusion evidence chain** — map each conclusion card to declared
   problem/method/result entities or callouts using `conclusion_links` with kind
   `supports`, `qualifies`, or `limits`. These are not scientific relations and do
   not create arrowheads. An unmapped conclusion card produces
   `CONCLUSION_EVIDENCE_UNMAPPED`; a missing source, reversed section role, or
   conclusion-supports-itself chain is not acceptable.
8. **Data encoding where useful** — for two to six exact numeric values sharing one
   unit, declare a horizontal `encodings` block and its presentation axis. Preserve
   the displayed value/min/max strings verbatim. Do not use bars for ranges,
   non-numeric results, silently converted units, or values outside the axis.

### 4.3 Claim status is part of the drawing

| `claim_type` | Use for | Visual treatment |
|---|---|---|
| `context` | Problem/background objects | Solid card |
| `method` | What was done; `sequence` steps | Solid card/line |
| `observed_result` | Reported observation or measurement | Solid; primary card is emphasized |
| `interpretation` | Source-supported interpretation | Dashed + `INTERPRETATION` badge |
| `proposed_mechanism` | Mechanism the source proposes, not demonstrates | Dashed + `PROPOSED MECHANISM` badge |
| `conclusion` | Bounded conclusion statement | Solid card |

Causal or inhibition marks must be `observed_result`, `interpretation`, or
`proposed_mechanism`; a method step uses `sequence`. Co-mention, correlation, or a
canonical pathway never becomes a causal arrow. Do not introduce biological or
chemical objects for decoration: the renderer draws only generic labelled geometry
for declared entities.

### 4.4 Evidence object

```json
{
  "source_id": "src.paper",
  "quote": "Exact contiguous supporting text",
  "page": 3,
  "section": "Results",
  "figure": "Fig. 2",
  "panel": "b",
  "table": "Table 1",
  "cell": "row 4, column 'response'"
}
```

Only applicable locators are needed, but at least one precise locator is mandatory,
and a `table` locator requires `cell`. For UTF-8 text/Markdown/CSV/TSV/JSON/HTML/
TeX/YAML/XML/SVG sources the quote is checked after whitespace normalization, and a
declared `lines` range (exact `N`, or `N-M` treated as a contiguous range) is
additionally checked to actually contain that quote, so a reviewer can find it. Both
checks support copying fidelity, not semantic interpretation. For PDF and other
non-text sources the renderer verifies existence and SHA-256, records
`quote_check: not_run_nontext_source` plus `line_check: not_run_nontext_source`, and
the agent must inspect the real page/region instead of claiming machine verification.

If sources conflict, name both and leave the claim unresolved instead of silently
choosing one. Distinguish states explicitly:

- **missing evidence** — no source/value/locator exists (`SOURCE_MISSING`,
  `LOCATOR_REQUIRED`, `UNIT_REQUIRED`);
- **ambiguity/mismatch** — evidence or versions disagree (`SOURCE_QUOTE_MISMATCH`,
  `SOURCE_VERSION_MISMATCH`, `BEFORE_MISMATCH`);
- **layout/encoding problem** — overflow, crossing, density, wrong marker;
- **tool failure** — parser, exporter, or runtime failed or is unavailable.

## 5. Schema and rendering model

The authoritative format is `schema/graphical_abstract.schema.json` (local Draft
2020-12 keywords). `render.py` implements every keyword that schema uses; it never
downloads a schema or follows a remote reference.

| Field | Meaning |
|---|---|
| `schema_version` | Exactly `1.1`. |
| `synthetic_example` | Optional boolean; true only in the invented fixture. |
| `figure` | Stable ID, version, canvas width/height, `reading_direction`, background, requested font family, base font size. |
| `sources` | Declared local files with real SHA-256, optional version/kind. |
| `central_message` | Sourced message and claim status. |
| `scope` | Sourced population/condition/comparator/qualifiers. |
| `sections` | Exactly four: problem, method, result, conclusion, with `order` 1–4, title, sourced summary. |
| `conclusion_links` | Optional but recommended `supports`/`qualifies`/`limits` evidence chains from a non-conclusion card to a conclusion card. |
| `encodings` | Optional native horizontal bars: exact numeric strings, shared exact unit, explicit exact min/max axis, per-value evidence. |
| `entities` | Labelled research objects with section, type, shape, claim status, optional qualifier/primary. |
| `relations` | Sourced `from`/`to` entity pairs, semantics, claim status, optional label and absolute waypoints. |
| `callouts` | Exact value/unit/comparison/qualifier with claim status and optional primary. |
| `scale_bars` | Optional sourced scale label and presentation length. |

All IDs match `[A-Za-z][A-Za-z0-9_.-]*` and are globally unique; keep them stable
across revisions. An ID is an internal identifier, never evidence for a name.

### Deterministic layout

- `left_to_right`: four ordered columns, one card column per section; the result
  column has a fixed 1.12 space weight. `top_to_bottom`: four ordered rows with a
  fixed 1.08 result-row weight and cards flowing in two columns.
- Section order and the primary card's position are deterministic; the primary card
  is placed first in the result section and receives larger value/entity type, a
  badge, stronger stroke, and an outer halo. Sparse-panel ratios and type/alignment
  observations are reported for visual review. Re-running the same spec produces
  byte-identical SVG; `verify` proves this against the delivered bytes.
- Fonts are **not** auto-shrunk to fit. Overflow, excessive wrapping, more than six
  cards per section, over-long routes, and canvas limits produce actionable errors.
- Relation endpoints are computed on card boundaries; optional absolute waypoints
  give explicit routing. Crossing/label-overlap risks are warnings for the agent to
  resolve with waypoints and preview inspection, not silent fixes.
- The visual key is generated from the same relation semantics and claim styles that
  are actually used: `sequence`/`causal` arrow at `to`, `inhibition` end bar at `to`,
  `association` no marker; dashed means interpretation/proposed mechanism.
- Scale bars are drawn only when declared with sourced labels; their length is a
  presentation value, not an image calibration.
- For numeric encodings the only arithmetic is `(value-min)/(max-min)` multiplied by
  the declared track length. Exact source strings remain visible; no unit conversion,
  statistic, imputation, clamping, or value rounding occurs. Axis endpoints are a
  declared presentation choice tied to evidence, not a claim that the paper chose
  that axis. Each value→fraction→SVG-length mapping is recorded in the audit.

### Native editable output

The SVG contains named Inkscape-compatible layers (`header`, `guides`, `sections`,
`relations`, `traces`, `cards`, `encodings`, `scales`, `legend`), semantic groups
with `data-kind`, `data-claim-type`, `data-source-*`, exact bar-value/axis attributes,
stable IDs, native `<text>` with deterministic `<tspan>` line IDs, and native markers.
`metadata.provenance` holds the spec/schema hashes, figure version, sources, full
ledger, reproduction command, and the complete input specification. The renderer
re-parses its own output and verifies unique IDs, native text, no raster images, and
provenance before reporting success. No rasterized labels are produced.
`scientific_accuracy` and `visual_review` stay unassessed.

## 6. Commands and full invocation

### Validate only

```sh
python /skills/weekly-skill/scripts/render.py validate \
  --spec /app/work/abstract.json --source-root /input \
  --audit /app/output/validation-audit.json
```

### Render native SVG

```sh
python /skills/weekly-skill/scripts/render.py render \
  --spec /app/work/abstract.json --source-root /input \
  --output /app/output/abstract.svg --audit /app/output/render-audit.json
```

Relative evidence paths resolve under `--source-root`; absolute local paths are
accepted, and without `--source-root` they resolve relative to the spec. The audit
records spec/schema/output hashes, source and quote states, ledger, layout geometry,
relation-to-marker mapping, conclusion-trace and exact value→bar mappings, legend
mapping, visual-hierarchy observations, counts, errors, and warnings.

### Reproduce the delivered bytes

```sh
python /skills/weekly-skill/scripts/render.py verify \
  --spec /app/work/abstract.json --source-root /input \
  --svg /app/output/abstract.svg --audit /app/output/reproduction-audit.json
```

`verify` validates the real sources again, renders twice in memory, and compares
both outputs and the delivered SVG byte-for-byte. Exit 0 means exact reproduction;
exit 4 means the delivered file belongs to another version (including an addressed
edit); exits 2/3 cover validation/tool failures. It does not compare raster pixels
across platforms and does not certify science. For an unedited `complete` result,
record the audit as `reproduction: {status: "passed", audit: "/app/output/reproduction-audit.json"}`.
For an edited SVG, retain the passed edit audit instead of claiming that the
original spec regenerates the edited bytes.

### Source-preserving edit

Compute the actual source hash and inspect actual stable IDs/current values without
modifying the SVG:

```sh
python /skills/weekly-skill/scripts/edit_svg.py inspect \
  --source /app/work/abstract-v1.svg --audit /app/work/id-inventory.json
```

The inventory records ordered IDs, tags, current attributes, exact editable text,
and whether an element is a simple text target. Copy `before` values from it rather
than guessing. Then write `/app/work/edit-plan.json`:

```json
{
  "plan_id": "edit.abstract.v2",
  "target_version": "v2",
  "source_sha256": "REPLACE_WITH_REAL_64_CHARACTER_LOWERCASE_SHA256",
  "operations": [
    {
      "op": "replace_text",
      "id": "entity.example.label.line.1",
      "before": "Exact old line text",
      "after": "Exact evidence-supported new line text",
      "reason": "Why this correction is needed",
      "confirmation": "pending",
      "source": {
        "file": "actual-source.md",
        "sha256": "REPLACE_WITH_REAL_64_CHARACTER_LOWERCASE_SHA256",
        "section": "Results",
        "lines": "10-12",
        "quote": "Actual supporting quote"
      }
    },
    {
      "op": "set_attribute",
      "id": "relation.example.path",
      "attribute": "stroke-width",
      "before": "2.8",
      "after": "3.4",
      "reason": "Actual readability requirement",
      "confirmation": "not_required",
      "source": {
        "file": "actual-source.md",
        "sha256": "REPLACE_WITH_REAL_64_CHARACTER_LOWERCASE_SHA256",
        "section": "Results",
        "lines": "10-12",
        "quote": "Actual supporting quote"
      }
    }
  ]
}
```

This illustrates the interface only; it is not permission to invent old/new
scientific text. `confirmation` is `pending`, `confirmed`, or `not_required` and is
never upgraded by the script. `source.sha256` is optional for compatibility but
strongly recommended; when supplied it is verified, and the actual evidence hash is
always recorded. Text-source `lines` must be `N`/`N-M` and actually contain the
quote. No-op before/after values, missing locators, and version/quote/line mismatches
fail without creating an output.

```sh
python /skills/weekly-skill/scripts/edit_svg.py \
  --source /app/work/abstract-v1.svg --plan /app/work/edit-plan.json \
  --source-root /input --output /app/output/abstract-v2.svg \
  --audit /app/output/edit-audit.json
```

The output must be a new path and the source is never overwritten. Missing or
duplicate IDs, wrong source hash, mismatched `before`, nested-markup text targets,
ID/namespace edits, attribute creation, conflicting writes to one span, missing
evidence, and quote mismatches fail explicitly. The editor applies replacements to
the original bytes, parses the result, compares ordered IDs/tags, and reconstructs
the original by reversing only the mapped spans. The audit records every
before/after/reason/source/confirmation, `applied` flags, and all invariants; add
them to `result.json.changes`. Structural insertion/deletion or rich-text changes
need a reviewed rebuild with a new figure version, not a byte-preservation claim.
An addressed edit also does not rewrite embedded metadata: the visible version stamp
and `metadata.provenance` still describe the original spec, so if the stamp should
show the new version, include that text element as another explicitly addressed,
explained operation and keep the edit audit as the version record.

### Export and technical audit

```sh
python /skills/weekly-skill/scripts/export_check.py \
  --svg /app/output/abstract.svg --output-dir /app/output --basename abstract \
  --audit /app/output/export-audit.json \
  --width-mm 180 --height-mm 135 --dpi 300 --require-color RGB \
  --min-font-size-pt 7 --min-line-width-mm 0.15 --thumbnail-width-mm 90
```

**The numbers above are interface illustrations, not journal recommendations.** Use
real task/template requirements when supplied; otherwise omit thresholds and report
the script defaults as Skill preview presets. Both dimensions must be supplied
together and preserve aspect ratio; the tool refuses to stretch a figure.

Exporter selection is honest and ordered: detected CairoSVG, else Inkscape, else
rsvg-convert, else PyMuPDF (`pymupdf`, legacy `fitz` fallback). Actual paths, module
origins, and version evidence are recorded. Nothing is installed or downloaded. Both
PNG and PDF are attempted and the audit is saved before and between attempts, so real
partial exports survive a later failure.

Checks include:

- SVG self-containment, unique IDs, native editable text, font sizes and stroke
  widths **at the requested physical size**;
- PNG signature/chunk CRC/IEND, actual pixels versus requested size, truthful pHYs
  DPI written only after pixel dimensions match, color type, and (for supported
  non-interlaced 8-bit gray/RGB/alpha PNGs at most 25 megapixels) zlib-decoded
  non-background ink coverage/bounds. Zero decoded ink fails; unsupported formats
  stay honestly unobserved rather than blocking export;
- PDF signature/EOF, page geometry, and single-page count via PyMuPDF/`pdfinfo` with
  a labelled MediaBox-count fallback. When PyMuPDF text extraction is available,
  normalized SVG text/tspan strings are compared with the PDF page text; zero
  coverage fails as rasterized/missing labels, while partial coverage is disclosed
  as a best-effort observation requiring visual inspection;
- PDF font resources and embedding via `pdffonts` or PyMuPDF font-program extraction
  (empty extraction is not called embedded; with no inspector it is unverified), and
  requested-versus-exported family correspondence for non-generic families;
- best-effort decoded PDF color operators with coverage limits, and minimum
  font/line thresholds only when supplied.

`--allow-unverified-fonts` permits exit 0 with overall `partial` **only** when font
availability/embedding/identity is the sole unverified required check; it never marks
fonts passed and never excuses a known substitution mismatch. With no `fc-list` and
only generic aliases requested (`sans-serif`, `serif`, …), availability is reported
`not_applicable` and the actual exported basefonts are disclosed instead of claiming
a family match. RGB is not silently converted to CMYK, and PNG cannot represent
standard CMYK; CMYK/EPS/TIFF/prepress profiles need a real external workflow.

### Final contract/artifact verification

```sh
python /skills/weekly-skill/scripts/render.py check-result \
  --case /input/case.json --result /app/output/result.json \
  --audit /app/output/result-check-audit.json
```

This verifies the original `case_id`, verbatim `output_contract`, presence of every
original field, list-valued `sources`/`uncertainty`/`changes`, artifact absolute
paths, non-empty real SVG/PNG/PDF signatures, unique SVG IDs/native text, and
declared hashes. For `status: complete` it additionally requires nonempty `sources`
objects whose absolute files, declared SHA-256 values, and used locators all verify;
resolved contract fields, real SVG+PNG+PDF, both agent review attestations, and an
export record whose
**actual audit file** reports `passed`, whose source SVG path **and SHA-256** are the
delivered SVG, and whose verified preview paths/hashes match the delivered previews.
A same-path edit after export therefore fails as stale rather than slipping through.

Complete also needs version provenance. For an unedited render declare
`"reproduction":{"status":"passed","audit":"/app/output/reproduction-audit.json"}`:
the real `render.py verify` audit must report two identical renders and delivered
byte identity, and its exact spec and delivered SVG hashes must still exist and
match. For an edited SVG, `changes` names a real passed `edit_svg.py` audit, for
example `{"operation":"addressed_edit","audit":"/app/output/edit-audit.json"}`.
The latter supports pre-existing SVGs without renderer metadata, but its original
file/hash and exact delivered output/hash must still exist and match. Embedded
metadata is retained as supporting evidence but is not sufficient by itself.
Missing, changed, stale, or unpassed declared audits fail. A claimed status string
alone is never accepted.

## 7. Dependencies and fonts

- Python 3.9+ standard library only for `render.py` and `edit_svg.py`
  (`argparse`, `hashlib`, `json`, `pathlib`, `re`, `tempfile`,
  `xml.etree.ElementTree`, `xml.parsers.expat`, …). No package installation, no
  network, no non-standard import.
- `export_check.py` uses the same standard library plus **optional detected**
  CairoSVG, Inkscape, rsvg-convert, PyMuPDF, `pdffonts`, `pdfinfo`, `fc-list`.
  Their absence is reported, not worked around with placeholders.
- PDF reading, image inspection, and any journal-specific prepress tool must come
  from `environment/resources.yaml` or a real local probe.
- **No fonts are bundled.** `figure.font_family` is a request, not a guarantee. Use
  families actually available in the runtime, observe their licenses, and record
  requested versus exported/substituted families. Note that some SVG renderers map
  generic `sans-serif` to a serif fallback; the audit's exported basefont list is the
  evidence. PDF font embedding does not install that font on a future editor's
  machine, so keep the SVG's text editable and disclose substitutions.

## 8. Export settings and assumptions

| Setting | Default | Meaning |
|---|---|---|
| `--dpi` | 300 | Skill preview preset, not a journal requirement unless explicitly passed from a real requirement. |
| `--require-color` | RGB | Preview preset. CMYK is never synthesized. |
| `--width-mm`/`--height-mm` | unset | Intrinsic SVG size at CSS 96 DPI when unset; both required together otherwise. |
| `--min-font-size-pt` | unset | Observed sizes are always reported; a threshold is enforced only when supplied. |
| `--min-line-width-mm` | unset | Same, for final-size strokes. |
| `--thumbnail-width-mm` | unset | Adds estimated font/line sizes after uniform scaling; observation only. |
| `--timeout` | 120 s | Per external tool. |

If the task supplies no journal dimensions, say so in `result.json.uncertainty` and
describe the chosen canvas/export size as a working assumption. Legibility at final
single-column/thumbnail size is a **visual** requirement: the numeric preflight
cannot prove it, and a very small thumbnail cannot carry dense text. Reduce content
rather than shrinking type below the required minimum.

## 9. Clearly synthetic, non-official minimal example

`examples/synthetic-source.md` and `examples/synthetic_abstract.json` are an entirely
invented interface demonstration. They are **not** an official case, real biological
evidence, a gold standard, a whiteboard, an expected official output, or a benchmark
result; the source says so itself. No example SVG/PNG/PDF is bundled.

Run it in a temporary location outside the package:

```sh
mkdir -p /app/work/synthetic-demo
python /skills/weekly-skill/scripts/render.py render \
  --spec /skills/weekly-skill/examples/synthetic_abstract.json \
  --source-root /skills/weekly-skill/examples \
  --output /app/work/synthetic-demo/synthetic.svg \
  --audit /app/work/synthetic-demo/render-audit.json

python /skills/weekly-skill/scripts/render.py verify \
  --spec /skills/weekly-skill/examples/synthetic_abstract.json \
  --source-root /skills/weekly-skill/examples \
  --svg /app/work/synthetic-demo/synthetic.svg \
  --audit /app/work/synthetic-demo/reproduction-audit.json

python /skills/weekly-skill/scripts/export_check.py \
  --svg /app/work/synthetic-demo/synthetic.svg \
  --output-dir /app/work/synthetic-demo --basename synthetic \
  --audit /app/work/synthetic-demo/export-audit.json --dpi 300 --require-color RGB
```

With a supported exporter this yields one layered SVG, real PNG/PDF, and three audits;
without one, the SVG and render audit are still real and export status is honestly
failed. The invented fixture has four ordered sections, a scoped central message,
one primary 67% versus 42% callout, a native two-bar encoding on an explicitly
declared 0–100% presentation axis, a conclusion-to-response evidence trace, a
reported association (no arrow), a method sequence arrow, and a **proposed**
inhibition drawn dashed with an end bar and a `PROPOSED MECHANISM` badge. The visual
key has exactly the three used relation encodings plus the independent trace/bar
explanations. These statements describe only the fixture's intended mapping.

To test addressed editing, hash the generated SVG and adapt the plan above to a real
existing text ID (for example `entity.marker.label` in this fixture), writing to a
new `synthetic-v2.svg`. Inspect the output even for this demonstration; a text edit
does not re-flow the layout, so longer replacement text may require a reviewed
rebuild.

## 10. Failure handling and exit codes

| Tool | Exit | Meaning and action |
|---|---:|---|
| `render.py validate/render` | 0 | Schema, local evidence, narrative, encoding, and geometry checks passed; science/layout still need review. |
|  | 2 | Invalid spec/evidence/locator/endpoint/unit/claim/narrative/layout. Read the audit code+path and fix or record the omission. |
|  | 3 | I/O, schema resource, XML, or other tool failure. Preserve prior outputs and report the exception. A run whose errors are all `tool_failure` uses 3; mixed or specification/evidence errors use 2. An unexpected internal fault is recorded as `UNEXPECTED_TOOL_FAILURE` (3) and the audit is still written. |
| `render.py init-result` | 0 | Valid partial result written. |
|  | 2 | Missing case ID, invalid result, or case-ID mixing refused. |
| `render.py verify` | 0 | Two in-memory renders and the delivered unedited SVG are byte-identical. |
|  | 2/3 | Invalid input/evidence or tool failure. |
|  | 4 | Delivered bytes differ from this spec/version; use the matching edit audit for an edited version. |
| `render.py check-result` | 0 | Contract/artifact checks passed for the declared status. |
|  | 2/3 | Invalid input or tool failure. |
|  | 4 | Missing/changed contract fields or artifacts, invalid formats, or a `complete` claim contradicted by exports/review. |
| `edit_svg.py` | 0 | New version written and byte/XML/source invariants passed; meaning not certified. |
|  | 2 | Plan/evidence/version/before-state/ID/no-op/operation problem; no fuzzy edit or overwrite. |
|  | 3 | Parse/index/I/O/invariant failure; output not written. |
| `edit_svg.py inspect` | 0 | Read-only stable-ID/current-value inventory written; source hash and bytes unchanged. |
|  | 2/3 | Input/audit conflict, missing source, or parse/I/O failure. |
| `export_check.py` | 0 | Required checks passed, or an explicit font-only exception leaves honest `partial`. |
|  | 2 | Invalid CLI dimensions/aspect ratio/basename/DPI/timeout. |
|  | 4 | Missing exporter, exporter failure, invalid output, or failed required check. |
|  | 5 | Real outputs may exist but required checks remain unverified (or fonts were not explicitly excepted). |

Frequent actionable codes: `SOURCE_MISSING`, `SOURCE_QUOTE_MISMATCH`,
`SOURCE_VERSION_MISMATCH`, `LINE_LOCATOR_MISMATCH`, `LINES_OUT_OF_RANGE`,
`LINES_FORMAT_INVALID`,
`LOCATOR_REQUIRED`, `UNKNOWN_SOURCE_ID`,
`UNKNOWN_RELATION_ENDPOINT`, `RELATION_CLAIM_MISMATCH`, `PRIMARY_FINDING_COUNT`,
`NARRATIVE_SEQUENCE_INVALID`, `UNIT_REQUIRED`, `SECTION_CONTENT_OVERFLOW`,
`CARD_TEXT_TOO_LONG`, `RELATION_CROSSES_CARD`, `LAYOUT_SPARSE_SECTION`,
`CONCLUSION_EVIDENCE_UNMAPPED`, `CONCLUSION_LINK_TARGET_SECTION`,
`ENCODING_UNIT_MISMATCH`, `ENCODING_VALUE_OUTSIDE_AXIS`, `ENCODING_LABEL_OVERFLOW`,
`BEFORE_MISMATCH`, `NO_OP_EDIT`, `EVIDENCE_VERSION_MISMATCH`, `REPRODUCTION_MISMATCH`,
`REPRODUCTION_SPEC_STALE`, `REPRODUCTION_OUTPUT_NOT_DELIVERED`,
`ADDRESSED_ID_MISSING`, `OUTPUT_EXISTS`, `EXPORTER_UNAVAILABLE`,
`PNG_DIMENSION_MISMATCH`, `PDF_SIGNATURE_INVALID`, `EXPORT_STATUS_CONFLICT`,
`EXPORT_PREVIEW_PATH_MISMATCH`, `EXPORT_SOURCE_SVG_STALE`, `SVG_PROVENANCE_INCOMPLETE`,
`CHANGE_OUTPUT_NOT_DELIVERED`, `RESULT_SOURCE_HASH_MISMATCH`,
`RESULT_SOURCE_LOCATORS_REQUIRED`, `RESERVED_ID_COLLISION`, `UNEXPECTED_TOOL_FAILURE`,
`CONTRACT_FIELDS_MISSING`. Export checks `png_nonblank_pixels` and
`pdf_native_text_layer` also reject blank raster output or zero extractable-label
coverage. The JSON audits are the
durable record; console text is only a summary, and very early CLI errors can occur
before an audit exists.

## 11. Limitations

- Evidence quotes for PDFs/images are not machine-verified; page/region inspection is
  the agent's job, and a matching quote never proves the claim was interpreted
  correctly.
- Text metrics are approximate. Real glyph substitution, clipping, contrast,
  crossings, and thumbnail readability require opening the actual previews.
- The renderer intentionally supports a constrained single-page narrative, not free
  illustration, image tracing, statistical plots, or dense pathway topology.
- Relations connect entities, not callouts/sections; self-loops and automatic
  transitive closure are unsupported by design.
- Waypoints are absolute user units and are not auto-optimized; an edit that changes
  text length does not re-flow geometry.
- PNG DPI metadata does not add information, RGB is not CMYK, and no EPS/TIFF or
  journal prepress profile is produced or certified. Pixel ink coverage is sampled
  non-background evidence, not an aesthetic score; PDF text comparison can be
  affected by line breaking, CID/ToUnicode mappings, and font substitution.
- Bar encodings are deliberately limited to a shared-unit linear horizontal axis.
  They do not provide log scales, uncertainty intervals, distributions, regression,
  or derived statistics. Addressed text edits do not reflow cards, bars, or axes.
- Byte reproduction applies to SVG from the identical spec/schema/tool, not to PNG
  or PDF bytes across exporters/platforms. Addressed edits intentionally preserve
  original embedded metadata; the passed edit plan+audit is their version layer.
- A `passed` export audit is a technical file/format result only. Scientific
  correctness, completeness, and visual quality remain with the agent/reviewer, and
  no benchmark score is ever self-awarded.

## 12. Mandatory self-check before finalizing

- [ ] Re-read the actual task, case, and sources; confirm `case_id` and **all**
      original contract fields in `result.json`.
- [ ] Trace the central message, primary finding, every entity, relation, value,
      unit, comparison, and qualifier to an exact file/locator/quote, separating
      missing, conflicting, and unreadable evidence.
- [ ] Confirm scope was not broadened, and that observed results cannot be mistaken
      for proposed mechanisms/interpretations (badges, dashes, and legend agree).
- [ ] Confirm every conclusion card has an appropriate `supports`/`qualifies`/`limits`
      evidence trace, and every bar's exact value, shared unit, axis, and value→length
      audit mapping agree with the source; no clamped or converted number is present.
- [ ] Confirm arrowheads/bars sit at the intended target, associations have no
      marker, no unsupported causal arrow or decorative entity was added, and the
      visual key matches the figure exactly.
- [ ] Confirm section order is problem → method → result → conclusion with one
      dominant reading direction and one visually dominant primary finding.
- [ ] Open the real PNG at final size and at single-column/thumbnail scale; inspect
      clipping, wrapping, overlap, arrow clearance/crossings, contrast, units,
      legend, scale label, and font substitution.
- [ ] Inspect the real PDF page size/count/fonts/text layer and confirm the SVG still
      has editable text, stable IDs, semantic groups, and layers; run `verify` for an
      unedited render and retain its reproduction audit.
- [ ] After editing, recompute hashes, inspect every before/after, verify
      unaddressed content is unchanged, and re-export so previews match the final
      SVG rather than an older version.
- [ ] Reconcile `status`, `sources`, `uncertainty`, `changes`, `export_checks`, and
      `review` with what actually exists; run `check-result` and keep a valid partial
      result if anything is unresolved.

## 13. Maintenance and extension rules

- Keep the current package at nine UTF-8 text files (and never above the official
  50-file/500KB-per-file/2MB-total limits), with no symlinks, binaries, caches,
  generated previews, official answers, or test outputs.
- Core scripts stay standard-library only and network-free; optional exporters are
  runtime capabilities, never bundled dependencies. Resolve resources via `__file__`.
- On a breaking model change, increment `schema_version` and update the schema,
  internal validator, renderer, example, and documentation in the same revision.
  Preserve stable IDs in existing figures where possible.
- Do not add a relation marker or visual channel without defining its semantics,
  legend mapping, native geometry, validation, and tests; never silently reinterpret
  `from`/`to` or upgrade an inferred claim to an observed one.
- Keep edits byte-preserving. If a future operation cannot prove the original is
  reconstructible by reversing addressed spans, implement it as a reviewed rebuild.
- After every change: compile all scripts with `py_compile` directed to a cache
  outside the package; render the synthetic fixture twice and run `verify`; inspect
  the stable-ID inventory; exercise a bad quote, unknown endpoint, missing unit,
  wrong source hash, narrative reorder, edit before/line mismatch, no-op edit,
  invalid SVG, aspect-ratio mismatch, reversed conclusion trace, mixed-unit and
  out-of-axis bars, and a decoded-blank PNG; test both reading directions and the
  scale-bar path; and inspect the real previews.
- Run all tests in a temporary directory outside the submission and remove
  `__pycache__`, `.pyc`, temporary SVGs, audits, and generated examples from the
  package. Report which success/failure paths actually ran and which could not run
  because software or sources were absent.
