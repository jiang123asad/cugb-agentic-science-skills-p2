# Usage and methods — academic-slide-editor

This Skill creates and iteratively edits editable academic presentations from **actual supplied sources and actual PPTX baselines**. It is a workflow plus deterministic local tools, not a paper-answering dataset. It contains no organizer case, whiteboard, benchmark score, official template, prepared official answer/deck, or pre-extracted official solution. Every bundled example and fixture is deliberately synthetic and non-official. A valid PPTX, successful audit, or real render does not certify scientific correctness or presentation quality.

## 1. Purpose, triggers, and non-triggers

### Use for

- fixed-audience, fixed-language, fixed-duration, exact-slide-count academic talks from papers, data tables, notes, or supplied research figures;
- selective question/gap/method/result/limitation/conclusion narratives with one source-supported claim per content slide, concise supporting hierarchy, and meaningful non-duplicative notes;
- exact page/section/figure/table/panel/paragraph/data-cell locators and preservation of values, units, conditions, numbering, attribution, and evidence strength;
- template-based PPTX creation, whole-slide adaptation, native editable text/table/source-picture insertion, and source-faithful captions;
- multi-round local edits addressed to persistent slide/shape IDs, with base and shape preconditions, an operation ledger, retained originals, unaddressed-content checks, and rollback;
- structural checks and actual PDF/page-PNG export for native review of density, overflow, font substitution, crop/aspect ratio, panel alignment, footers, references, and delivery version;
- an honest `result.json` that preserves `case_id`, the verbatim `output_contract`, and all original contract fields.

### Do not use for

- invented findings, citations, numbers, notes, figures, charts, scientific peer review, statistical analysis, experiments, literature review, or manuscript writing;
- paragraph dumping, decorative redesign unrelated to the requested scientific communication, placeholder charts, AI-redrawn result figures, or charts without source values/provenance;
- arbitrary PowerPoint development, existing chart/OLE/SmartArt/macro/animation editing, equation reconstruction, slide insertion/reordering through the fine-grained ledger, or independent editing of grouped child shapes;
- scientific, aesthetic, accessibility, font, or presentation-quality certification merely because a technical check passed.

Use a dedicated chart tool when a new quantitative chart is explicitly authorized; its checked real output still needs a source path, hash, caption, and evidence locator here. This package itself only inserts `source_image` rasters.

## 2. Package, portability, and runtime contract

Exactly nine UTF-8 text files are included, with no binaries, symlinks, generated outputs, or personal resources. `GITHUB_URL.txt` points to this Skill's public directory:

```text
SKILL.md
USAGE.md
GITHUB_URL.txt
scripts/deck_pipeline.py
schema/deck_plan.schema.json
schema/edit_ledger.schema.json
examples/synthetic_case.json
examples/synthetic_plan.json
examples/synthetic_source.md
```

`make-fixture` creates synthetic PPTX/PPM test inputs only in a temporary directory outside the package; it refuses to write inside the Skill root. Runtime PPTX/PDF/PNG/result files are likewise outside the package. The evaluator installs the root as `/skills/weekly-skill`; elsewhere replace `$SKILL` below with the actual copied root.

At execution time:

- `/input/case.json` supplies the authoritative `case_id` and `output_contract`;
- `/input/task.md` supplies audience, language, duration, slide count, source scope, create/adapt/edit request, and output paths;
- actual papers/data/figures and the actual template/starting deck are the only factual bases;
- read the harness-exposed `environment/resources.yaml` to discover available parsers/renderers rather than assuming them;
- use `/app/work` for inventories, extracted text, plans, ledgers, inspections, and intermediate versions; use `/app/output` for deliverables and `result.json`.

No command performs network access, package installation, or implicit downloads. Relative source/baseline/image paths resolve against the plan/ledger directory or explicit `--root`; output paths are explicit. Versioned PPTX, maps, audits, ledgers, run records, and original copies must be new and are never overwritten.

## 3. Dependencies and tested versions

### Creation and editing

- Python 3.10+; tested with **3.11.2**.
- `python-pptx` 1.0+ with notes support; tested with **1.0.2**. The tool detects the installed version and exits nonzero if it is missing/too old.
- Pillow compatible with `python-pptx`; tested with **12.3.0**. It decodes real single-frame rasters, records dimensions, and contain-fits without crop/resampling. PNG/JPEG and other Pillow-readable single-frame formats are embedded as PNG. Multi-frame images are rejected.
- A readable actual `.pptx` template for create, or starting deck for adapt/edit.

### Source checks and previews

- PyMuPDF (`pymupdf`, with `fitz` accepted) for PDF page quote verification/page counts and default PDF-to-PNG rendering; tested with **1.28.2**.
- Poppler `pdftoppm` is an alternative actual-PDF-to-PNG engine. `pdffonts` and `fc-list` are optional diagnostics; unavailable tools are reported as unknown/unavailable, not as successful font checks.
- Actual PDF/OCR/figure-extraction utilities named in `environment/resources.yaml` remain the agent's responsibility. The tool does not OCR a paper or infer unreadable figures.

### Real PPTX-to-PDF renderer

1. LibreOffice, discovered as `soffice` then `libreoffice`, or supplied by `--renderer-path`; uses an isolated profile under the render directory, `--headless`, `--convert-to pdf`, and `--timeout` (default 120 seconds).
2. PowerPoint COM on Windows with `pywin32` and installed PowerPoint. A separate instance opens the deck read-only and calls `SaveAs(..., 32)` (`ppSaveAsPDF`). **PowerPoint 16.0** was exercised in the authoring test. COM export has no enforced timeout in this script and can transiently reject calls.

`--renderer auto` prefers LibreOffice when discovered, otherwise PowerPoint. `--preview-engine auto|pymupdf|pdftoppm` renders the actual exported PDF, not a reconstructed slide. If no renderer/preview engine works, the command returns nonzero, records the failure, and retains any real partial PDF/PNGs. No image is ever renamed to PDF.

For a self-managed installation outside the harness, explicitly install compatible packages using the environment's normal package manager; the Skill never does this automatically. Do not assume those packages exist in the official runtime without checking `resources.yaml` and the runtime error/report.

## 4. Fonts, template, and export settings

No font is bundled. Text inherits the actual layout/theme unless explicit fonts/sizes are requested.

Plan `font` settings:

- `name`: explicit font family;
- `title_size_pt`, `body_size_pt`, `caption_size_pt`: explicit sizes for generated title/body/caption/table content.

Ledger `font.size_pt` applies to `set_text`/`add_textbox`; `body_size_pt` and `caption_size_pt` apply to native table cells/captions. Avoid silently shrinking to fit. Shorten faithfully, select an actual layout, or revise explicit bounds and rerender. Targeted `set_text` rewrites that shape's text runs; mixed run-level formatting in a targeted shape is not preserved. Unaddressed shapes are checked for retention.

Other plan layout controls:

- `layout`: exact case-sensitive baseline layout name;
- `body_placeholder_idx`: actual placeholder index when body selection is ambiguous;
- `body_bounds_inches`, `visual.bounds_inches`, `table.bounds_inches`: explicit `{x,y,width,height}` in inches inside actual slide dimensions;
- `footer_source_slide`: optional 1-based baseline slide from which latent footer/date/slide-number placeholders are cloned;
- `preserve_shape_names`: existing shapes intentionally retained during whole-slide `replace`.

Original `ppt/slideMasters`, `ppt/slideLayouts`, and `ppt/theme` parts are hash-compared. Template sample slides are removed in create mode without removing masters/layouts/theme. An auxiliary notes-master theme addition is reported separately. Existing footers/date/slide numbers and notes require actual render inspection.

Export defaults: `--dpi 144` (allowed 72–300), `--timeout 120`, PDF basename equal to PPTX basename, previews `slide-001.png`, `slide-002.png`, etc. The render directory must be new/empty and its run record must not exist. Run records include actual commands/return codes or COM errors, detected versions, hashes, slide/PDF/PNG counts, elapsed time where measured, and font diagnostics. Byte-identical PPTX/PDF output across Office versions/fonts is not promised; deterministic operations and recorded actual hashes are the reproducibility target.

## 5. Academic planning method

1. **Inventory and save partial.** Hash actual inputs without modifying them. Initialize `result.json` before extraction. Record missing sources separately from parser/tool failures.
2. **Read the evidence.** Inspect actual PDF pages, captions, tables, methods, results, limitations, and source figures. Do not promote related-work findings, schematics, or filenames into this study's results.
3. **Allocate the talk.** Fix audience/language, total minutes, Q&A reserve, and exact final slide count before layout. Modified content-slide `time_seconds` plus `reserved_qa_seconds` must equal the slot. In adapt mode, retained slides are treated as untimed appendix/backup unless they receive a fully timed replacement plan.
4. **Select rather than dump.** Build question → gap → method → results → limitations → conclusion. Each content slide has one `claim` object; at most six supporting bullets, levels 0–2. Density heuristics warn on long titles/bodies, but native judgement decides what matters.
5. **Bind every statement.** Claims, bullets, table cells/captions, image captions, and factual edit operations link to evidence. Literal numbers and recognized number-unit pairs must occur in linked contiguous quotes. This is not a unit converter or proof of semantic equivalence.
6. **Preserve strength.** Ordered strengths are `speculative < suggested < supported < direct`; a claim/operation cannot exceed its linked evidence. Native review must still catch causal overstatement, omitted conditions, changed populations, and attribution errors.
7. **Add useful notes.** Generated slides require `talk_track`, `transition`, and `caveats`. Notes should explain emphasis, controls, anticipated questions, source boundaries, and transitions rather than read visible text. The notes placeholder also receives an evidence-map key.
8. **Use real visuals only.** A visual's evidence must identify a figure, table, or data cell. Any extraction/crop is a recorded provenance operation, not permission to erase a panel/condition or redraw a result.

## 6. Creation/adaptation plan schema

`schema/deck_plan.schema.json` is the machine-readable interface; the CLI performs additional semantic checks without requiring `jsonschema`.

Top-level required fields:

| Field | Meaning |
|---|---|
| `schema_version` | Literal `1.0`. |
| `case_id` | Exact ID from actual case. |
| `synthetic` | Optional `true` only for declared synthetic fixtures. |
| `mode` | `create` or `adapt`. |
| `audience`, optional `language` | Actual requested audience/output language. |
| `duration_minutes`, `reserved_qa_seconds` | Fixed slot and non-talk reserve. |
| `slide_count` | Exact final count, including retained/appendix slides. |
| `template_path` / `starting_deck_path` | Actual readable baseline for the selected mode. |
| `template_sha256` / `starting_deck_sha256` | Optional create hash / recommended adapt wrong-base guard. |
| `sources` | Nonempty actual source records: stable ID, path, kind, lowercase SHA-256. |
| `slides` | Ordered create operations or adapt operations. |
| `issues` | Optional typed open/resolved issues; open error issues block building. |

Modified slides (`create`, `append`, `replace`) require a stable `slide_id`, narrative `stage`, positive `time_seconds`, one `claim`, local `evidence`, and `speaker_notes`. `create`/`append` also require an existing `layout`. Create mode requires question, gap, method, result, limitation, and conclusion stages; adapt warns when modified slides omit stages because retained slides require full-deck review.

Adapt actions:

| Action | Semantics |
|---|---|
| `replace` | In-place content replacement on original `target_slide`; keeps actual layout and title/body/latent footer placeholders. Other target-slide shapes are removed unless in `preserve_shape_names`; notes are replaced. |
| `retain` | Keep target slide and notes unchanged. |
| `delete` | Explicitly remove target slide; included in count arithmetic and operation record. |
| `append` | Add a fully planned slide at the end using an actual baseline layout. |
| unlisted | Retain unrelated original slide/notes and compare its structure/text/formatting fingerprint. |

Original target numbers never refer to changing intermediate positions. Arbitrary insert/reorder is intentionally not implemented.

### Evidence object

```json
{
  "id": "e-result-2a",
  "source_id": "paper",
  "locator": {
    "pdf_page": 7,
    "printed_page": "6",
    "section": "3.2 Main results",
    "paragraph": 2,
    "figure": "Figure 2",
    "panel": "A"
  },
  "source_text": "Contiguous verbatim source text supporting the statement.",
  "strength": "supported"
}
```

PDF evidence requires 1-based `pdf_page`; UTF-8 text evidence requires `lines` such as `18-21`. Both also need section/figure/table/equation/data-cell detail. Add paragraph/panel/printed-page identifiers only when established. `--verify-quotes` checks whitespace-normalized contiguous text on the declared PDF page or text line range. A mismatch is `ambiguous_claim`; an unavailable parser is `tool_failure`; a missing file is `missing_source`.

### Native source image and table

A plan `visual` requires `kind:"source_image"`, actual path/SHA-256, source ID, evidence IDs, caption, alt text, explicit bounds, and optional actual derivation record. The builder decodes and embeds a real raster without crop/distortion, contain-fits it, and adds an editable caption.

A plan `table` requires equal-length `rows` (1–20 rows, 1–8 text columns), evidence IDs, and explicit bounds; caption is optional. It produces a real editable PowerPoint table and optional native caption. The audit checks native table structure and heuristic cell overflow. Tables are not a way to introduce unsourced values or unrelated density.

The evidence map records source paths/hashes, every final slide/action, stable `slide_uid`/shape IDs after save, claims/bullets/notes/visual/table mapping, locators/quotes/verification state, timing, and issues. Unlisted retained slides receive no inferred scientific evidence.

## 7. Stable-ID edit-ledger schema and semantics

`schema/edit_ledger.schema.json` defines a local editing round. Required top-level fields:

- `case_id`, `base_pptx`, exact `base_sha256`, `base_version`, new `output_version`, and nonempty `operations`;
- optional `base_evidence_map`, whose recorded PPTX hash must match the base;
- `sources` and global `evidence` for new factual operations; layout-only rounds may inherit verified evidence through the base map;
- `reason` for every operation and unique `op_id` for traceability.

After every accepted round, run `inspect` on the exact accepted PPTX. It returns:

- `slide_uid = s<OOXML slide ID>`;
- `shape_uid = <slide_uid>:sh<OOXML cNvPr ID>` for each top-level shape;
- `shape_sha256` preconditions covering content, bounds, table data, image state, and formatting XML;
- `notes_sha256`, layout, dimensions, placeholders, and actual text.

Do not hand-guess IDs or reuse an inspection from another version. One shape may be mutated only once per ledger; perform dependent changes in a new inspected round. A wrong base hash, base evidence-map mismatch, absent ID, or stale shape/notes precondition blocks the edit before a new PPTX is written.

Supported operations:

| Action | Target and required content |
|---|---|
| `set_text` | Existing text shape, expected shape hash, nonempty text, evidence/strength; optional font. Newlines become paragraphs. |
| `set_notes` | Slide, expected notes hash, substantive notes, evidence/strength; replaces the whole target notes text and appends ledger key. |
| `move_resize` | Existing shape, expected shape hash, in-slide bounds. No new factual content. |
| `set_cell_text` | Existing native table, expected shape hash, zero-based `row`/`column`, nonempty text, evidence/strength. |
| `add_textbox` | Slide, bounds, text, evidence/strength; optional name/alt text/font. |
| `add_table` | Slide, bounds, equal-length rows, evidence/strength; optional native caption/table font sizes. |
| `add_source_image` | Slide and complete source `visual`, evidence/strength; contain-fit native picture plus optional caption. |
| `replace_source_image` | Existing picture and expected shape hash plus complete source `visual`; preserves its stable shape ID and inserts the new real raster without crop. |
| `delete_shape` | Existing top-level shape and expected hash; explicit logged deletion. |
| `retain_shape` | Existing shape and expected hash; explicit no-op assertion. |

Fine-grained edit does not add/delete/reorder slides; use a fully evidenced adapt plan for those operations. Group children are not independently addressable. `edit` always requires `--original-copy` and creates an updated evidence map, structural audit, applied ledger, and run record. It checks that unaddressed shapes on touched slides and all unaddressed slides remain unchanged. Prior accepted changes persist because the exact accepted deck is the only valid base.

The applied ledger records base/output versions and hashes, per-operation before/after state, new stable shape IDs, source-image records, and retention status. Rollback means selecting a retained original as `base_pptx` for a new ledger and output version, then rerendering and explicitly marking that version as final; no prior file is overwritten.

## 8. Complete command reference

Set `SKILL=/skills/weekly-skill`. All paths below are examples; use actual inventoried paths.

### Initialize or merge partial result

```bash
python3 "$SKILL/scripts/deck_pipeline.py" init-result \
  --case /input/case.json --task /input/task.md --output /app/output/result.json
python3 "$SKILL/scripts/deck_pipeline.py" check-result \
  --case /input/case.json --result /app/output/result.json --output-root /app/output
```

`init-result --update` only merges newly missing fields into an existing result; it does not reset real state.

### Inspect template/deck and stable IDs

```bash
python3 "$SKILL/scripts/deck_pipeline.py" inspect \
  --pptx "$ACTUAL_PPTX" --output /app/work/inspection-vN.json
```

### Validate and build create/adapt plan

```bash
python3 "$SKILL/scripts/deck_pipeline.py" validate-plan \
  --plan /app/work/plan-v1.json --root /input --output /app/work/plan-v1-validation.json \
  --evidence-map /app/work/plan-v1-evidence.json --verify-quotes --strict

python3 "$SKILL/scripts/deck_pipeline.py" build \
  --plan /app/work/plan-v1.json --root /input --output /app/output/talk-v1.pptx \
  --evidence-map /app/output/evidence-map-v1.json --audit /app/output/audit-v1.json \
  --run-record /app/output/build-v1.json --verify-quotes --strict
```

For adapt, append `--original-copy /app/output/starting-original-v1.pptx`.

### Validate and apply one edit round

```bash
python3 "$SKILL/scripts/deck_pipeline.py" validate-ledger \
  --ledger /app/work/edit-v2.json --root /input --output /app/work/edit-v2-validation.json \
  --verify-quotes --strict

python3 "$SKILL/scripts/deck_pipeline.py" edit \
  --ledger /app/work/edit-v2.json --root /input --output /app/output/talk-v2.pptx \
  --applied-ledger /app/output/ledger-v2.json --evidence-map /app/output/evidence-map-v2.json \
  --audit /app/output/audit-v2.json --run-record /app/output/edit-v2.json \
  --original-copy /app/output/talk-v1-original.pptx --verify-quotes --strict
```

For round 3, inspect `talk-v2.pptx`, use its hash and current shape/notes preconditions, set `base_pptx` to v2, `base_version` to v2, `output_version` to v3, and `base_evidence_map` to v2's map. Never reuse v1 preconditions.

### Reaudit an existing create/adapt output

```bash
python3 "$SKILL/scripts/deck_pipeline.py" audit \
  --pptx /app/output/talk-v1.pptx --plan /app/work/plan-v1.json --root /input \
  --output /app/work/reaudit-v1.json --verify-quotes
```

The structural audit covers exact slide count/size, master/layout/theme part preservation, retained slides, populated generated title/notes/footer placeholders, out-of-bounds shapes, heuristic text/table-cell density and overflow, explicit small/missing/unknown fonts, text/picture overlap risks, picture aspect/cropping, native tables, near-miss panel alignment, and quote-reference state. Warnings require native review; `--strict` turns validation warnings into failures but does not pretend to resolve visual audit warnings.

### Render exact final PPTX

```bash
python3 "$SKILL/scripts/deck_pipeline.py" render \
  --pptx /app/output/talk-v2.pptx --out-dir /app/output/render-v2 \
  --run-record /app/output/render-v2.json --case-id "$CASE_ID" \
  --renderer auto --preview-engine auto --dpi 144 --timeout 120
```

PDF page count and PNG count must equal PPTX slide count. A PDF without all page PNGs is partial. On transient COM rejection, preserve the failed run and retry once in a new render directory/run record after Office becomes responsive; do not delete evidence of the earlier failure.

### Finalize and check result

```bash
python3 "$SKILL/scripts/deck_pipeline.py" finalize-result \
  --case /input/case.json --result /app/output/result.json \
  --run /app/output/edit-v2.json --run /app/output/render-v2.json \
  --status complete --reviewed \
  --review-note "Identify every final page inspected, source/retention checks, and accepted warnings"

python3 "$SKILL/scripts/deck_pipeline.py" check-result \
  --case /input/case.json --result /app/output/result.json --output-root /app/output \
  --report /app/output/result-check.json
```

For create/adapt-only delivery, supply the final build run rather than edit run. At most one final deck-producing run and one final render run are accepted. Use repeated `--note` for actual changes/resolved failures and `--uncertainty` for remaining limits.

## 9. Result manifest and completion rules

`result.json` preserves the original contract and contains:

| Field | Content |
|---|---|
| `case_id`, `output_contract` | Exact original ID and verbatim contract. |
| every original contract key | Real path/value, explicit not-applicable explanation where genuinely allowed, or `null` during partial work. |
| `status` | `partial`, `complete`, or `failed`. |
| `artifacts` | Actual records with kind, absolute path, SHA-256, bytes, and verification. |
| `sources` | Actual source path/hash/version/locator metadata from final runs. |
| `uncertainties` | Typed missing-source, ambiguity, tool/render/layout/font/contract limitations. |
| `changes` | Initialization, build/edit operations, render, resolved failures, agent notes, finalization. |
| `checks` | Actual quote, structural, retention, render, and contract checks. |
| `placeholder_fields` | Exactly the original contract fields currently null. |
| `review` | Actual full-page/source inspection attestation; never scientific certification. |
| `delivery` | Final deck run, PPTX/hash/version, and final render run. |
| `software_runs` | Actual detected software/renderer records. |

Common contract names (`pptx`, `editable_pptx`, `pdf`, `previews`, `evidence_map`, `structural_audit`, `original_pptx`, `operation_ledger`, etc.) bind only to matching verified artifacts. Existing agent-supplied values are not overwritten. Required PPTX/PDF/previews cannot be waived with “N/A.”

`complete` is capped to `partial` unless:

- one final build/edit and render have matching `case_id` and final PPTX SHA-256;
- quote verification was requested and all current/inherited checked quotes passed;
- build/edit and structural audit are complete, including unaddressed-shape retention;
- actual editable PPTX, evidence map, audit, PDF, and one PNG per slide exist and hashes match;
- edit delivery also has its applied operation ledger and original copy;
- all original contract fields have values and all declared artifacts exist under the output root;
- `--reviewed` records genuine inspection of every final page and source mapping.

A valid initialized partial passes `check-result` with declared null fields. A complete result with missing files, undeclared placeholders, mismatched hashes, or absent review fails the check. Keep successful artifacts after later failures.

## 10. Clearly synthetic non-official example

**The following is only a toy interface test. It is not an organizer case, real scientific result, official answer/template, benchmark score, or prepared official deck.** The source describes an imaginary buffer-scheduling toy study; the tiny two-bar raster is generated only as a synthetic source fixture. The fixture creates a seven-slide creation plan, an eight-slide adaptation plan with unrelated appendix, and a runnable first stable-ID edit ledger containing a native table.

Run in a temporary directory outside the submission:

```bash
SKILL=/skills/weekly-skill
TMP_WORK="$(mktemp -d)"
python3 "$SKILL/scripts/deck_pipeline.py" make-fixture --out-dir "$TMP_WORK/fixture"
mkdir -p "$TMP_WORK/work" "$TMP_WORK/output"

python3 "$SKILL/scripts/deck_pipeline.py" init-result \
  --case "$TMP_WORK/fixture/synthetic_case.json" --output "$TMP_WORK/output/result.json"
python3 "$SKILL/scripts/deck_pipeline.py" inspect \
  --pptx "$TMP_WORK/fixture/template.pptx" --output "$TMP_WORK/work/template-inspection.json"
python3 "$SKILL/scripts/deck_pipeline.py" validate-plan \
  --plan "$TMP_WORK/fixture/create_plan.json" --root "$TMP_WORK/fixture" \
  --output "$TMP_WORK/work/create-validation.json" --verify-quotes --strict
python3 "$SKILL/scripts/deck_pipeline.py" build \
  --plan "$TMP_WORK/fixture/create_plan.json" --root "$TMP_WORK/fixture" \
  --output "$TMP_WORK/output/talk-v1.pptx" --evidence-map "$TMP_WORK/output/evidence-v1.json" \
  --audit "$TMP_WORK/output/audit-v1.json" --run-record "$TMP_WORK/output/build-v1.json" \
  --verify-quotes --strict
```

Exercise adaptation and the first stable-ID editing round separately:

```bash
python3 "$SKILL/scripts/deck_pipeline.py" build \
  --plan "$TMP_WORK/fixture/adapt_plan.json" --root "$TMP_WORK/fixture" \
  --output "$TMP_WORK/output/adapt-v1.pptx" --original-copy "$TMP_WORK/output/starting-original.pptx" \
  --evidence-map "$TMP_WORK/output/adapt-evidence-v1.json" --audit "$TMP_WORK/output/adapt-audit-v1.json" \
  --run-record "$TMP_WORK/output/adapt-build-v1.json" --verify-quotes --strict

python3 "$SKILL/scripts/deck_pipeline.py" validate-ledger \
  --ledger "$TMP_WORK/fixture/edit-round1.json" --root "$TMP_WORK/fixture" \
  --output "$TMP_WORK/work/ledger1-validation.json" --verify-quotes --strict
python3 "$SKILL/scripts/deck_pipeline.py" edit \
  --ledger "$TMP_WORK/fixture/edit-round1.json" --root "$TMP_WORK/fixture" \
  --output "$TMP_WORK/output/talk-v2.pptx" --applied-ledger "$TMP_WORK/output/ledger-v2.json" \
  --evidence-map "$TMP_WORK/output/evidence-v2.json" --audit "$TMP_WORK/output/audit-v2.json" \
  --run-record "$TMP_WORK/output/edit-v2.json" --original-copy "$TMP_WORK/output/starting-original-v2.pptx" \
  --verify-quotes --strict
python3 "$SKILL/scripts/deck_pipeline.py" inspect \
  --pptx "$TMP_WORK/output/talk-v2.pptx" --output "$TMP_WORK/work/inspect-v2.json"
```

For a second round, create a new ledger from `inspect-v2.json` and the v2 PPTX/map hashes; do not copy stale preconditions from round 1. Then render the final version:

```bash
python3 "$SKILL/scripts/deck_pipeline.py" render \
  --pptx "$TMP_WORK/output/talk-v2.pptx" --out-dir "$TMP_WORK/output/render-v2" \
  --run-record "$TMP_WORK/output/render-v2.json" --case-id synthetic-paper-talk-001 --dpi 144
```

Only after actually opening every preview and checking the toy source may `finalize-result --status complete --reviewed` be used with the final deck/render runs. If no renderer is available, retain the valid PPTX/map/audit, finalize `partial` with a specific render uncertainty, leave `pdf`/`previews` null and declared, and do not use `--reviewed`.

Expected fixture assertions are seven created slides, ten verified creation quotes, one aspect-preserved synthetic source raster, an unchanged eighth appendix in adaptation, and a first edit round with stable title/body addresses, a native three-row table, notes, original copy, and retention checks. These are software fixture assertions, not scientific findings or evaluation scores.

## 11. Failure handling and actionable exits

Exit codes: **0** success; **2** input/plan/ledger/I-O validation; **3** dependency/internal tool failure; **4** render/export failure; **5** structural/result-contract verification failure. Some wrappers normalize nonzero values to 1; read the bracketed error and actual run/report. Failed validation/render/edit commands can still write honest reports/run records.

| Error/code examples | Classification and recovery |
|---|---|
| `E_INPUT_NOT_FOUND`, `E_JSON`, `E_UTF8` | Correct explicit path/UTF-8 JSON; never infer missing content. |
| `E_SOURCE_NOT_FOUND`, `E_SOURCE_HASH`, `E_SOURCE_REFERENCE` | `missing_source`: inventory actual files, refresh hash/reference, or remove unsupported content. |
| `E_BASELINE_NOT_FOUND`, `E_LAYOUT`, `E_BODY_PLACEHOLDER` | `missing_template`: inspect actual baseline/layout/placeholders. |
| `E_BASE_HASH`, `E_BASE_EVIDENCE_HASH` | Wrong-base guard: inspect the intended accepted base and update both deck/map references; never bypass to force an edit. |
| `E_SLIDE_UID`, `E_SHAPE_UID`, `E_SHAPE_PRECONDITION`, `E_NOTES_PRECONDITION` | Stale/incorrect address: refresh current inspection and preconditions. Use a new round for dependent edits. |
| `E_QUOTE_MISMATCH`, `E_OVERCLAIM`, `E_NUMERIC_PROVENANCE` | `ambiguous_claim`: reread source, correct wording/value/unit/locator, or remove/downgrade content. Never edit the quote to fit the slide. |
| `E_QUOTE_VERIFY`, `E_DEPENDENCY_PYTHON_PPTX`, `E_IMAGE_DECODE` | `tool_failure`: use declared available tools or retain partial; parser failure is not missing evidence. |
| `E_TIMING_BUDGET`, `E_SLIDE_COUNT`, `E_NARRATIVE` | Reallocate fixed slot/count and restore the scientific narrative. |
| `E_BOUNDS`, `E_OUT_OF_BOUNDS`, `W_TEXT_OVERFLOW`, `W_TABLE_CELL_OVERFLOW`, `W_PANEL_ALIGNMENT` | `layout_issue`: shorten faithfully, resize/reposition/align, select a layout, rerender, and inspect. |
| `E_IMAGE_ASPECT`, `E_VISUAL_LOCATOR` | Restore actual source aspect/provenance; do not stretch, generate, or substitute an unsupported visual. |
| renderer error, `E_DPI`, preview count mismatch | `render_failure`/`tool_failure`: inspect run record, choose available engine, retry transient Office rejection in new versioned paths, retain real partials. |
| `E_OUTPUT_EXISTS`, `E_ORIGINAL_COPY` | Use new versioned outputs and mandatory original copy; never overwrite evidence/history. |
| `E_CASE_ID`, contract/artifact blockers | Restore exact ID, all original fields, matching final runs, real artifacts, and actual review. |

Open plan/ledger issues with `severity=error` block building/editing. A source ambiguity can coexist with a structurally valid PPTX; a fully supported deck can still fail rendering. Record both independently. An earlier failed render/edit run is not erased by a later success; mark it resolved in change notes rather than deleting the record.

## 12. Required self-check

### Evidence and narrative

- [ ] Actual case ID, task constraints, resources, sources, template, and starting deck were inventoried/read and hashed.
- [ ] Audience/language/time/Q&A/exact slide count are explicit and match the final delivery.
- [ ] Question, gap, method, results, limitations, and conclusion reflect the actual research contribution, not paragraph order.
- [ ] Every modified content slide has one central claim; bullets/table/image support only that claim and do not dump paragraphs.
- [ ] Every factual line has exact source/page/section/figure/table/paragraph/panel/data-cell locators and a verified contiguous quote.
- [ ] Figure/table numbering, panel identity, values, units, conditions, terminology, and own-result versus related-work attribution match the source.
- [ ] Claim strength/causal language do not exceed the source; missing source, ambiguity, and tool failure are separately recorded.
- [ ] Notes add substantive explanation, transition/closing cue, and source-faithful caveats rather than duplicate visible text.

### Edit/version integrity

- [ ] Exact accepted base and base evidence map hashes match; all shape/notes preconditions came from current inspection.
- [ ] Starting/base deck was copied to a new original and output version; no input or prior accepted version was overwritten.
- [ ] Every operation has stable IDs and a reason; unaddressed slides/shapes/notes and prior accepted changes remain.
- [ ] Applied ledger, evidence map, audit, run record, and original copy identify the same base/output hashes and delivery version.
- [ ] Rollback path uses a retained original as the base of a new version; no fake diff or history was written.
- [ ] No dummy text, empty visible prompt, generated chart, unsupported crop, unrelated beautification, or invented reference remains.

### Render and final delivery

- [ ] Final PPTX opens with editable native text/tables/shapes/pictures and actual notes placeholders.
- [ ] PDF was exported from the exact final PPTX hash; PDF and PNG counts equal final slide count.
- [ ] Every `slide-*.png` was opened at full size and compared with the final PPTX and sources.
- [ ] No title/body/caption/table-cell/footer clipping, overlap, off-slide object, distorted/cropped image, unreadable text, missing glyph, or unexpected substitution is visible.
- [ ] Footers/date/slide numbers, master/layout/theme, figure/table/panel alignment, references, and image fidelity are correct.
- [ ] Any accepted warning is named in the result with the actual-render reason it is not a defect; otherwise revise/rerender.
- [ ] Final `result.json` passes `check-result`; technical checks are not represented as scientific/presentation approval.

## 13. Limitations and maintenance

- The tools do not decide which claims matter, perform OCR, resolve conflicting evidence, infer unreadable figures, or certify science/aesthetics. Native source reading and full-slide visual review are mandatory.
- PDF quote checks depend on extractable page text and whitespace-normalized contiguous matching. Ligatures, equations, scanned pages, and extraction order can require an honest partial rather than a forced pass. Literal-number checking is not unit conversion or semantic verification.
- Only single-frame raster source images are inserted. Figure extraction/cropping must use actual declared tools and be recorded. No vector scientific redraw, chart engine, equation engine, or OCR layer is included.
- Text/table overflow and panel-alignment checks are deterministic heuristics, not real font shaping or intended-layout inference. Font discovery can be unavailable; the actual render and agent inspection are authoritative for visible problems.
- `python-pptx` has limited support for proprietary features. Slide deletion/footer cloning/notes handling uses library internals and must be regression-tested on upgrades. Existing charts, OLE, macros, animations, SmartArt, equations, grouped children, and arbitrary slide insertion/reordering are not implemented.
- Whole-slide `replace` intentionally removes non-preserved shapes on its target; `set_text`, `set_notes`, and `set_cell_text` intentionally replace their target content. Use original copies and inspect the target. Unaddressed-content retention does not make an addressed destructive operation reversible without those originals.
- LibreOffice and PowerPoint may render the same PPTX differently. Record actual renderer/version/fonts and retry transient COM failures without erasing failed records. PowerPoint COM is Windows-only and has no enforced timeout here.
- Office ZIP serialization, dates/fields, fonts, and exports can differ across environments. Never invent identical hashes or runtime state.

For maintenance, update tool/schema versions deliberately and preserve or migrate stable IDs and contract fields. Update `SKILL.md`, `USAGE.md`, both schemas, script, and synthetic fixtures together. In a temporary directory outside the package: read all files back, parse/compile in memory, validate all JSON schemas/examples, run strict create/adapt builds, run at least two stable-ID edit rounds, verify native tables/notes/source-image aspect/original-copy/appendix/unaddressed-shape retention, test rollback addressing, and exercise wrong-base, stale-shape, ambiguous-unit, missing-source, missing-renderer, wrong-slide-count, and contract failures. Render and inspect every page when a real renderer exists. Remove `__pycache__` and all generated test artifacts from the package; keep exactly the nine documented UTF-8 files.
