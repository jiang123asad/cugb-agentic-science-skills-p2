# Usage and methods — paper-to-academic-slides

This Skill converts actual research material into an editable, evidence-bound academic presentation. It does not contain official cases, whiteboards, benchmark scores, prepared official decks, or pre-extracted answers. Every file under `examples/` is deliberately synthetic. A valid PPTX, successful renderer exit, or structural audit is not evidence that the science or presentation is correct.

## 1. Triggers and non-triggers

### Use when asked to

- turn a paper or supplied research materials into a fixed-audience, fixed-duration, exact-slide-count talk;
- reconstruct question, gap, method, results, limitations, and conclusion into a page-level narrative;
- maintain one source-supported claim per modified content slide, with exact page/section/figure/table/paragraph locators;
- preserve figure/table numbers, values, units, conditions, captions, and the paper's evidence strength;
- create an editable PPTX from an actual master/layout template, or adapt an actual starting deck while retaining unrelated slides and the original version;
- add meaningful speaker notes with talk track, transitions, and caveats;
- inspect master/layout/placeholders/fonts/bounds/image aspect ratio and produce actual PDF plus per-page PNG previews;
- preserve an original `case_id` and every original `output_contract` field in an honest result manifest.

### Do not use as a substitute for

- paper-reading judgement, scientific peer review, statistical analysis, experiments, or manuscript writing;
- unsupported summarization, citation guessing, OCR claims, related-work attribution changes, or canonical-domain recall;
- generated scientific charts, decorative artwork, placeholder figures, or an AI-redrawn version of a result figure;
- arbitrary PowerPoint automation, chart/OLE/macro editing, slide reordering, or a guarantee that every proprietary template feature survives;
- automatic certification of scientific correctness, narrative quality, accessibility, font availability, or visual quality.

For a new quantitative chart, use a source-value chart tool and then supply its actual checked output as a source image with provenance. This Skill deliberately rejects `visual.kind` values other than `source_image`.

## 2. Package and portability

The package contains nine UTF-8 text files and no symlink, binary, personal resource, generated deck, or test output. `GITHUB_URL.txt` points to this Skill's public directory:

```text
SKILL.md
USAGE.md
GITHUB_URL.txt
scripts/slide_pipeline.py
schema/slide_plan.schema.json
examples/synthetic_case.json
examples/synthetic_plan.json
examples/synthetic_paper.md
examples/synthetic_figure.txt
```

The `.txt` file contains an ASCII PPM synthetic two-bar fixture, not official data; Pillow detects the P3 magic rather than relying on the filename extension. Runtime PPTX/PDF/PNG files are generated outside the package. `make-fixture` refuses to write inside the Skill root. The evaluator installs the root as `/skills/weekly-skill`; elsewhere, substitute the actual copied root in commands.

No network access, implicit installation, machine-specific absolute path, or cloud service is used. Relative source/template/image paths resolve against the plan directory, or against `--root` when supplied. Use explicit output paths. Versioned PPTX/build/render outputs are never overwritten.

## 3. Dependencies, versions, fonts, template, and export parameters

### Required for creation/adaptation

- Python 3.10+; tested locally with Python 3.11.2.
- `python-pptx` 1.0+; tested with 1.0.2. Notes support and version are checked at runtime.
- Pillow, compatible with the installed `python-pptx`; used for real source-image decoding, dimensions, and aspect-ratio preservation. PNG/JPEG and other single-frame Pillow-readable rasters are decoded and embedded as PNG without resampling. Multi-frame images are rejected.
- An actual readable `.pptx` template for `create`, or an actual starting `.pptx` for `adapt`.

### Source verification and preview tools

- PyMuPDF (`pymupdf`, with `fitz` accepted) for PDF page-text quote checks, PDF page counts, and default PDF-to-PNG rendering.
- Poppler `pdftoppm` is an alternative PNG preview renderer when PyMuPDF is unavailable.
- Actual PDF extraction/OCR/figure cropping tools declared in `environment/resources.yaml` remain the agent's responsibility. The script does not OCR a paper or generate a pre-extracted answer layer.
- `fc-list` optionally inventories font families; `pdffonts` optionally reports actual exported PDF fonts. Absence is recorded as unknown/unavailable, never as successful font verification.

### Real PPTX-to-PDF renderers, selected explicitly or by `auto`

1. LibreOffice: discovered as `soffice` then `libreoffice`, or supplied with `--renderer-path`. The command uses an isolated local profile under the render directory, `--headless`, and `--convert-to pdf`. `--timeout` defaults to 120 seconds.
2. PowerPoint COM on Windows: optional `pywin32` and an installed PowerPoint. A separate local application instance is opened read-only and exported with `SaveAs(..., 32)` (`ppSaveAsPDF`). PowerPoint 16 was exercised locally. A visible Office window may be required for reliable export; COM export has no enforced timeout in this script.

`--renderer auto` prefers LibreOffice and otherwise attempts PowerPoint COM. A missing renderer is an explicit failure. The render directory must be new/empty; its run record is versioned and must not exist. `--dpi` is 72–300, default 144. `--preview-engine auto|pymupdf|pdftoppm` renders the actual exported PDF, not an independently reconstructed slide. The PDF basename comes from the PPTX, and previews are `slide-001.png`, `slide-002.png`, etc.

The run records actual commands, return codes, stdout/stderr or COM errors, versions when available, hashes, slide/PDF/PNG counts, elapsed time where measured, and font diagnostics. PPTX/PDF bytes can vary by Office version and fonts; identical semantics, not byte-identical exports across machines, is the reproducibility target.

### Fonts and template parameters

No font is bundled. By default, text inherits the actual layout/theme. The optional per-slide `font` object can set:

- `name`: explicit installed font family;
- `title_size_pt`, `body_size_pt`, `caption_size_pt`: explicit sizes, useful when a long but source-faithful claim would otherwise inherit an oversized template title.

Do not silently shrink to an unreadable size. Shorten the claim without changing its meaning, choose an appropriate actual layout, or revise bounds and rerender. The audit estimates inherited title/body/footer sizes conservatively, but only rendered inspection reveals real font metrics and substitution.

Other layout controls:

- `layout`: exact case-sensitive layout name in the baseline;
- `body_placeholder_idx`: actual placeholder index when automatic body selection is ambiguous;
- `body_bounds_inches`: explicit `{x,y,width,height}` within the slide, especially when reserving visual space;
- `visual.bounds_inches`: explicit image-plus-caption rectangle; the picture is centered with contain fit and no crop;
- `footer_source_slide`: optional 1-based template slide from which to clone footer/date/slide-number placeholders when the layout lacks them;
- `preserve_shape_names`: named existing shapes to retain during an in-place replacement.

Original `ppt/slideMasters`, `ppt/slideLayouts`, and existing `ppt/theme` parts are hash-compared. Adding an auxiliary notes-master theme is reported separately and does not overwrite the original theme. Layout footer/date/slide-number placeholders are cloned onto new slides; inspect their actual fields and text after rendering.

## 4. Official inputs, work area, and outputs

### Inputs

- `/input/case.json`: authoritative `case_id` and `output_contract`;
- `/input/task.md`: audience, time, slide count, edit/adapt mode, source scope, output fields, and other requirements;
- actual PDFs/data/figures and any additional material under `/input`;
- actual template and starting deck when required;
- `environment/resources.yaml` at the path exposed by the harness.

Read all relevant content. Do not assume that a file named `figure3` depicts a result, or that a domain label supplies a finding.

### Work and delivery

Use `/app/work` for source inventories, extracted text, plans, validation reports, and intermediate versions. Use `/app/output` for final/versioned deliverables:

- `result.json`;
- editable `talk-vN.pptx`;
- `evidence-map-vN.json`;
- `structural-audit-vN.json`;
- `build-vN.json` and `render-vN.json` run records;
- `render-vN/talk-vN.pdf` and `render-vN/slide-*.png`;
- for adaptation, a byte-identical copy of the actual starting deck and its recorded operations.

Names above are defaults; satisfy the original contract's actual paths/fields. Keep successful artifacts when a later step fails.

## 5. Slide-plan and evidence-map schema

The machine-readable interface is `schema/slide_plan.schema.json`; the CLI adds semantic checks without requiring `jsonschema`.

### Top level

| Field | Required | Meaning |
|---|---:|---|
| `schema_version` | yes | Literal `1.0`. |
| `case_id` | yes | Exact value from actual `case.json`. |
| `synthetic` | no | `true` only for declared synthetic examples. |
| `mode` | yes | `create` or `adapt`. |
| `audience` | yes | Real fixed audience, not a generic label. |
| `duration_minutes` | yes | Total fixed slot. |
| `reserved_qa_seconds` | yes | Non-talk reserve; may be zero. |
| `slide_count` | yes | Exact final count, including retained appendix/unrelated slides. |
| `template_path` | create | Actual master/layout template. |
| `starting_deck_path` | adapt | Actual starting deck. |
| `footer_source_slide` | no | Extra footer source in the baseline. |
| `sources` | yes | Nonempty actual source records with stable ID, path, kind, and lowercase SHA-256. |
| `slides` | yes | Ordered create operations, or adaptation operations. |
| `issues` | no | Typed open/resolved source, ambiguity, tool, render, layout, font, or contract issues. |

For modified content slides, the sum of `time_seconds` plus `reserved_qa_seconds` must equal the fixed slot. Retained slides are treated as unpresented appendix/backup material for timing; if retained slides are part of the timed talk, include their full replacement plan and evidence rather than hiding time in `retain`.

### Modified slide (`create`, `append`, or `replace`)

- `slide_id`: stable `[A-Za-z][A-Za-z0-9_.-]*` identifier;
- `stage`: `title`, `question`, `gap`, `method`, `result`, `limitation`, `conclusion`, or `other`;
- `claim`: one `{text,strength,evidence_ids}` object; its text becomes the actual title placeholder text;
- `bullets`: zero to six `{text,level,evidence_ids}` objects, levels 0–2;
- `evidence`: local evidence objects referenced by the claim, bullets, and optional visual;
- `speaker_notes`: `talk_track`, `transition`, and `caveats` (string or list);
- optional source `visual`, layout/font controls, and `preserve_shape_names`.

Create mode requires all six narrative stages: question, gap, method, result, limitation, conclusion. A title stage is additional. Adapt mode warns when modified slides omit a stage because retained slides may carry it; the agent must review the entire final deck rather than assume coverage.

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
  "source_text": "Contiguous verbatim source text supporting the slide claim.",
  "strength": "supported"
}
```

Allowed locator detail also includes `table`, `equation`, and `data_cell`. PDF evidence requires `pdf_page`; UTF-8 text evidence requires `lines` such as `18-21`. At least one section/figure/table/equation/data-cell locator is always required. Add `paragraph` and `panel` whenever known; do not invent a paragraph number that was not established during reading.

`strength` is an ordered wording guard: `speculative` < `suggested` < `supported` < `direct`. The claim cannot exceed the strongest linked evidence. This does not prove semantic equivalence: native review must still detect causal overstatement, omitted conditions, population changes, or attribution errors.

`source_text` must be contiguous and verbatim. `--verify-quotes` checks whitespace-normalized text in the declared text line range or extracted PDF page. A mismatch is `ambiguous_claim`; missing source and parser/tool failure are separate. All displayed literal numbers and recognized number-unit pairs in claims, bullets, and visual captions must also occur in their linked quotes, with unit case preserved. This mechanical check is not a unit converter and cannot certify every symbol.

### Source image

```json
{
  "kind": "source_image",
  "path": "/input/actual-figure-2a.png",
  "sha256": "64-lowercase-hex-characters",
  "source_id": "paper",
  "evidence_ids": ["e-result-2a"],
  "caption": "Figure 2A — source-faithful caption.",
  "alt_text": "Concise description of the actual supplied figure.",
  "bounds_inches": {"x": 6.2, "y": 1.7, "width": 3.1, "height": 3.5},
  "derivation": "Actual crop command/tool and source PDF page, if derived"
}
```

The linked evidence must identify a figure, table, or data cell. The builder decodes the real image, preserves its pixel aspect ratio, performs no crop/resampling, embeds PNG, and adds editable caption text. The audit compares embedded/native aspect ratios and flags cropping. A crop or extraction is a provenance operation, not permission to erase a condition or panel.

### Speaker notes

Notes are written to the actual notes placeholder as:

1. substantive talk track;
2. `Transition:` cue or closing cue;
3. `Caveats:` source/interpretation boundaries;
4. evidence-map key.

The validator rejects minimal/duplicate talk tracks and warns on high lexical containment. The agent must still ensure notes add emphasis, explanation, anticipated-question support, and transitions rather than merely rephrasing all visible text.

### Evidence map output

`validate-plan --evidence-map` writes a draft map; `build` writes the final versioned map. It contains the plan hash, actual source paths/hashes, every final slide number/action, claim, bullets, notes, visual mapping, evidence quotes/locators/verification state, timing, and issues. Unlisted retained slides are included with `claim:null` and an explicit no-inference review note; they are not assigned invented paper evidence.

## 6. Creation and versioned adaptation semantics

### Create from actual template

1. Open `template_path` with `python-pptx`.
2. Remove template sample slides while retaining masters, layouts, theme, and footer-bearing layouts.
3. Add exactly the planned slides using named actual layouts.
4. Populate real title/body placeholders, source pictures, captions, and notes.
5. Save to a new PPTX and hash-compare master/layout/theme parts.

### Adapt actual starting deck

Target numbers always refer to **original starting-deck slides**, not changing intermediate positions.

| Action | Semantics |
|---|---|
| `replace` | In-place content replacement on `target_slide`; keeps its actual master/layout and title/body/latent footer placeholders. Other shapes on that target are removed unless listed in `preserve_shape_names`. Existing notes on that target are replaced. Layout changes are rejected. |
| `retain` | Explicitly keep target slide and notes unchanged. |
| `delete` | Explicitly remove target slide; logged and included in count arithmetic. |
| `append` | Add a fully planned slide at the end using an actual baseline layout. |
| unlisted | Retain unrelated original slide and notes; include it in final count/map and compare its structure/text with the original. |

Deletion is processed after replacement/retention; appends follow remaining original order. Arbitrary reorder/insert is intentionally not implemented. `--original-copy` is mandatory and must hash-match the starting deck. Never overwrite the supplied starting file.

All build outputs (`PPTX`, evidence map, audit, run record, original copy) must be new and distinct. A revision uses a new plan/output version and records prior/source/output hashes. The audit checks retained-slide structure/text/notes, but package serialization can change formatting; the byte-identical original copy is the preservation anchor.

## 7. Complete command reference

Set `SKILL=/skills/weekly-skill` in the evaluator. All paths are explicit; `$TEMPLATE` below means the actual inventoried path.

### Inspect

```bash
python3 "$SKILL/scripts/slide_pipeline.py" inspect \
  --pptx "$TEMPLATE" --output /app/work/template-inspection.json
```

Reports slide dimensions/count, masters, layouts, placeholders, shape bounds/text, notes, theme fonts, actual `python-pptx` version, and SHA-256. It does not render.

### Validate plan and draft evidence map

```bash
python3 "$SKILL/scripts/slide_pipeline.py" validate-plan \
  --plan /app/work/plan-v1.json --root /input \
  --output /app/work/plan-v1-validation.json \
  --evidence-map /app/work/plan-v1-evidence.json \
  --verify-quotes --strict
```

`--strict` turns warnings into validation failure. Validation errors always block `build`.

### Build/create/adapt

```bash
python3 "$SKILL/scripts/slide_pipeline.py" build \
  --plan /app/work/plan-v1.json --root /input \
  --output /app/output/talk-v1.pptx \
  --evidence-map /app/output/evidence-map-v1.json \
  --audit /app/output/structural-audit-v1.json \
  --run-record /app/output/build-v1.json \
  --verify-quotes --strict
```

For adapt, append `--original-copy /app/output/starting-deck-original-v1.pptx`. The build can leave a PPTX plus a failed audit/run record for diagnosis; do not finalize it as complete.

### Reaudit an existing output

```bash
python3 "$SKILL/scripts/slide_pipeline.py" audit \
  --pptx /app/output/talk-v1.pptx \
  --plan /app/work/plan-v1.json --root /input \
  --output /app/work/reaudit-v1.json --verify-quotes
```

Checks exact final count, slide size, master count, original master/layout/theme part hashes, generated layout/title/notes/footer presence, retained-slide fingerprints, out-of-bounds shapes, deterministic overflow risks, small explicit fonts, text/picture overlap risks, image aspect/cropping, and available font evidence.

### Render

```bash
python3 "$SKILL/scripts/slide_pipeline.py" render \
  --pptx /app/output/talk-v1.pptx \
  --out-dir /app/output/render-v1 \
  --run-record /app/output/render-v1.json \
  --case-id "$CASE_ID" \
  --renderer auto --preview-engine auto --dpi 144 --timeout 120
```

A PDF existing without all page PNGs is partial. Any renderer error/nonzero return, PDF/PPTX count mismatch, PNG/PPTX count mismatch, or missing render blocks `complete` even if some files exist.

### Initialize, finalize, and check result

```bash
python3 "$SKILL/scripts/slide_pipeline.py" init-result \
  --case /input/case.json --task /input/task.md \
  --output /app/output/result.json

python3 "$SKILL/scripts/slide_pipeline.py" finalize-result \
  --case /input/case.json --result /app/output/result.json \
  --run /app/output/build-v1.json --run /app/output/render-v1.json \
  --status complete --reviewed \
  --review-note "Every final PNG and every claim/locator was inspected on YYYY-MM-DD; list any accepted warning"

python3 "$SKILL/scripts/slide_pipeline.py" check-result \
  --case /input/case.json --result /app/output/result.json \
  --output-root /app/output --report /app/output/result-check.json
```

Use `--update` with `init-result` only to merge newly missing contract fields into an existing result; it does not reset real state. `finalize-result` accepts at most one final build run and one final render run. Use repeated `--note` and `--uncertainty` for actual change/limitation records. Never use `--reviewed` unless the review actually happened.

## 8. Result manifest schema and completion rules

`result.json` preserves the following plus any case-specific fields:

| Field | Content |
|---|---|
| `case_id` | Exact original ID. |
| `output_contract` | Verbatim original object/list. |
| original contract keys | Each flattened original field; real path/value or null during partial work. |
| `status` | `partial`, `complete`, or `failed`. |
| `artifacts` | Actual records with `kind`, absolute `path`, SHA-256, bytes, and verification. |
| `sources` | Actual source path/hash/version/locator metadata. |
| `uncertainties` | Distinct typed missing-source, ambiguous-claim, tool/render/layout/font/contract limitations. |
| `changes` | Initialization, build/adapt operations, render, notes, and finalization history. |
| `checks` | Actual quote, structural, render, and contract checks. |
| `placeholder_fields` | Exactly the original contract fields currently null. |
| `review` | Whether the agent actually inspected all renders/evidence; never scientific certification. |
| `software_runs` | Actual versions/renderer records supplied by runs. |

Common null contract names (`pptx`, `editable_pptx`, `pdf`, `previews`, `evidence_map`, `structural_audit`, `original_pptx`, etc.) are bound only to matching verified artifacts. Existing agent-supplied values are not overwritten. A genuinely not-applicable original field can contain an explicit explanation, but required PPTX/PDF/previews cannot be waived by writing “N/A.”

`complete` is capped to `partial` unless all conditions hold:

- build and render `case_id` match the case and their PPTX hashes match;
- quote verification was requested and all checked quotes passed;
- build/structural audit and render are complete;
- actual editable PPTX, slide evidence map, structural audit, PDF, and one PNG per slide exist and hashes match;
- all original contract fields have real values or explicit not-applicable explanations;
- all declared artifacts exist under the output root;
- `--reviewed` records genuine full-page/source inspection.

A valid initialized partial passes `check-result` while its null fields are declared. A complete result with undeclared placeholders, missing files, or absent review fails the check.

## 9. Synthetic non-official minimal example

**This is only a toy interface demonstration. It is not an organizer case, real scientific result, official template, prepared answer, or benchmark score.** It creates a seven-minute, seven-slide toy talk and an eight-slide adaptation with a retained appendix.

Run in a POSIX-like local environment with a temporary directory outside the submission:

```bash
SKILL=/skills/weekly-skill
TMP_WORK="$(mktemp -d)"
python3 "$SKILL/scripts/slide_pipeline.py" make-fixture \
  --out-dir "$TMP_WORK/fixture"

# Honest partial first.
python3 "$SKILL/scripts/slide_pipeline.py" init-result \
  --case "$TMP_WORK/fixture/synthetic_case.json" \
  --output "$TMP_WORK/output/result.json"
python3 "$SKILL/scripts/slide_pipeline.py" check-result \
  --case "$TMP_WORK/fixture/synthetic_case.json" \
  --result "$TMP_WORK/output/result.json" \
  --output-root "$TMP_WORK/output"

# Inspect and validate actual generated template plus all toy quotes.
python3 "$SKILL/scripts/slide_pipeline.py" inspect \
  --pptx "$TMP_WORK/fixture/template.pptx" \
  --output "$TMP_WORK/work/template-inspection.json"
python3 "$SKILL/scripts/slide_pipeline.py" validate-plan \
  --plan "$TMP_WORK/fixture/create_plan.json" \
  --output "$TMP_WORK/work/validation.json" \
  --evidence-map "$TMP_WORK/work/evidence-draft.json" \
  --verify-quotes --strict

# Create editable PPTX/evidence map/audit from the actual generated template.
python3 "$SKILL/scripts/slide_pipeline.py" build \
  --plan "$TMP_WORK/fixture/create_plan.json" \
  --output "$TMP_WORK/output/synthetic-create-v1.pptx" \
  --evidence-map "$TMP_WORK/output/create-evidence-v1.json" \
  --audit "$TMP_WORK/output/create-audit-v1.json" \
  --run-record "$TMP_WORK/output/create-build-v1.json" \
  --verify-quotes --strict

# Real PDF and seven actual PDF-page PNGs, only if a renderer is available.
python3 "$SKILL/scripts/slide_pipeline.py" render \
  --pptx "$TMP_WORK/output/synthetic-create-v1.pptx" \
  --out-dir "$TMP_WORK/output/render-v1" \
  --run-record "$TMP_WORK/output/create-render-v1.json" \
  --case-id synthetic-paper-talk-001 --dpi 144

# After actually opening and reviewing all seven PNGs and the toy source:
python3 "$SKILL/scripts/slide_pipeline.py" finalize-result \
  --case "$TMP_WORK/fixture/synthetic_case.json" \
  --result "$TMP_WORK/output/result.json" \
  --run "$TMP_WORK/output/create-build-v1.json" \
  --run "$TMP_WORK/output/create-render-v1.json" \
  --status complete --reviewed \
  --review-note "Toy pages 1-7 inspected for text bounds, units, figure fidelity, footer, and notes"
python3 "$SKILL/scripts/slide_pipeline.py" check-result \
  --case "$TMP_WORK/fixture/synthetic_case.json" \
  --result "$TMP_WORK/output/result.json" \
  --output-root "$TMP_WORK/output"
```

Exercise source-preserving adaptation separately:

```bash
python3 "$SKILL/scripts/slide_pipeline.py" build \
  --plan "$TMP_WORK/fixture/adapt_plan.json" \
  --output "$TMP_WORK/output/synthetic-adapt-v1.pptx" \
  --original-copy "$TMP_WORK/output/starting-deck-original-v1.pptx" \
  --evidence-map "$TMP_WORK/output/adapt-evidence-v1.json" \
  --audit "$TMP_WORK/output/adapt-audit-v1.json" \
  --run-record "$TMP_WORK/output/adapt-build-v1.json" \
  --verify-quotes --strict
```

Expected toy behavior is seven created slides, ten verified evidence quotes, one aspect-preserved two-bar source image, meaningful notes on each created slide, and one unchanged eighth appendix in adaptation. These are fixture assertions, not scientific findings or evaluation scores. The source figure is intentionally low-resolution because its purpose is deterministic aspect-ratio testing.

If no renderer is available, keep the PPTX/map/audit, use `finalize-result --status partial --run ...create-build-v1.json --uncertainty "render_failure: no actual PPTX renderer available"`, and leave `pdf`/`previews` null and declared. Do not create fake PDFs/PNGs and do not use `--reviewed`.

## 10. Failure handling and actionable exits

The CLI uses `0` success, `2` input/plan/I-O validation, `3` dependency/internal tool failure, `4` render/export failure, and `5` structural/result-contract verification failure. Some command wrappers normalize nonzero values to `1`; read the bracketed error and actual run/report. Failed validation/render commands can still write useful honest reports.

| Error code/examples | Classification and recovery |
|---|---|
| `E_INPUT_NOT_FOUND`, `E_JSON`, `E_UTF8` | Correct explicit path or UTF-8 JSON; never infer content. |
| `E_SOURCE_NOT_FOUND`, `E_SOURCE_HASH`, `E_SOURCE_REFERENCE` | `missing_source`: inventory actual material, update hash/reference, or remove unsupported content. |
| `E_BASELINE_NOT_FOUND`, `E_LAYOUT`, `E_BODY_PLACEHOLDER`, `E_FOOTER_SOURCE` | `missing_template`: inspect actual layouts/placeholders and choose existing resources. |
| `E_QUOTE_MISMATCH`, `E_OVERCLAIM`, `E_NUMERIC_PROVENANCE` | `ambiguous_claim`: reread source, correct wording/value/unit/locator, or remove/downgrade claim. Do not edit the quote to fit the slide. |
| `E_QUOTE_VERIFY`, `E_DEPENDENCY_PYTHON_PPTX`, `E_IMAGE_DECODE` | `tool_failure`: use declared preinstalled tools or retain partial; distinguish parser failure from absent evidence. |
| `E_TIMING_BUDGET`, `E_SLIDE_COUNT`, `E_NARRATIVE` | Reallocate exact slot/count and restore question→gap→method→results→limitations→conclusion. |
| `E_BOUNDS`, `E_OUT_OF_BOUNDS`, `W_TEXT_OVERFLOW`, `W_TEXT_IMAGE_OVERLAP` | `layout_issue`: shorten faithfully, resize/reposition, select layout, rerender, and inspect. |
| `E_IMAGE_ASPECT`, `E_VISUAL_KIND`, `E_VISUAL_LOCATOR` | Restore source aspect/provenance; never stretch, generate, or substitute an unsupported chart. |
| renderer error, `E_DPI`, preview count mismatch | `render_failure`/`tool_failure`: consult actual run record, choose available renderer/preview engine, retain partial PDF if valid. |
| `E_OUTPUT_EXISTS`, `E_ORIGINAL_COPY` | Use a new version and mandatory original copy; never overwrite evidence or prior versions. |
| `E_CASE_ID`, contract/artifact blockers | Restore exact ID, all original fields, matching final runs, real artifacts, and review record. |

Open plan issues with `severity=error` block building. A source ambiguity can coexist with a structurally valid PPTX; a fully supported plan can still fail rendering. Record both independently.

## 11. Required self-check

### Source and narrative

- [ ] Actual case ID, task constraints, sources, template, and starting deck were inventoried and hashed.
- [ ] Question, gap, method, results, limitations, and conclusion reflect the paper's contribution, not paragraph order.
- [ ] Every modified slide has exactly one central claim and all bullets/visuals support it; no unrelated extra result is smuggled in.
- [ ] Every claim/bullet/figure has exact source/page/section/figure/table/paragraph/panel locators and a verified contiguous quote.
- [ ] Figure/table numbering, panel identity, values, units, sample/condition, and related-work versus own-result attribution match the source.
- [ ] Claim strength and causal language do not exceed the source; omissions/ambiguities are explicit, not silently resolved.
- [ ] Slide count and talk/Q&A seconds match the fixed slot; the narrative is appropriate to the actual audience.

### Notes and edit/version preservation

- [ ] Every modified slide has substantive non-duplicative notes, a transition/closing cue, and source-faithful caveats.
- [ ] Actual notes placeholders contain the notes; unrelated retained slides and their notes are unchanged.
- [ ] Adaptation has a hash-identical original copy, explicit operations, new output version, and no unlisted slide deletion.
- [ ] No dummy text, empty visible prompt, generated chart, unsupported image crop, or invented figure reference remains.

### Render and visual inspection

- [ ] Final PPTX opens as editable native text/placeholders/pictures; PDF was exported from that exact PPTX hash.
- [ ] PDF page count and PNG count equal final slide count; each `slide-*.png` was opened at full size and inspected.
- [ ] No title/body/caption/footer clipping, overlap, off-slide object, distorted image, unreadable tiny text, missing glyph, or unexpected font substitution is visible.
- [ ] Footers/date/slide numbers behave correctly and template master/layout/theme parts are preserved.
- [ ] Any accepted audit warning is named in the result with the reason it is not a defect; otherwise revise and rerender.
- [ ] The final result passes `check-result`; technical checks are not represented as scientific approval.

## 12. Limitations and maintenance

- The tool does not decide which paper claims matter, perform OCR, infer an unreadable figure, resolve conflicting evidence, or certify scientific/presentation quality. Native agent reading and full-slide visual review are mandatory.
- PDF quote verification depends on extractable page text and whitespace-normalized contiguous matching. Ligatures, equations, scanned pages, and text extraction order can require an honest partial rather than a forced pass.
- Only raster source images are inserted. Figure cropping/extraction must be done with actual declared tools and recorded. No vector scientific redraw, chart engine, equation engine, or table reconstructor is included.
- Text overflow is a deterministic glyph-width risk estimate, not real font shaping. Inherited font sizes and `fc-list`/`pdffonts` availability can be unknown. The real render is authoritative for visual inspection.
- `python-pptx` has limited support for proprietary PowerPoint features. Slide deletion/footer cloning and notes handling rely on library internals and must be regression-tested on upgrades. Arbitrary layout switching, slide reorder/insert, macros, OLE, animations, SmartArt, and existing chart editing are not implemented.
- `replace` intentionally removes non-preserved shapes on its target slide. Use `preserve_shape_names` and inspect that slide; unlisted unrelated slides are not a license to ignore intentional target-slide losses.
- LibreOffice and PowerPoint can render the same PPTX differently. Record the actual renderer/version/fonts. PowerPoint COM is Windows-only and has no enforced timeout here.
- Plan operations are deterministic for the same files/library, but Office ZIP serialization, dates/fields, fonts, and exports can differ across environments. Never invent identical hashes or runtime state.

For maintenance, increment `TOOL_VERSION` and schema version deliberately; preserve or migrate stable IDs and fields. Update `SKILL.md`, `USAGE.md`, schema, script, and synthetic examples together. In a temporary directory outside the package: compile the script in memory, parse all JSON, decode the PPM-format `.txt` fixture, run strict create/adapt validation/builds, verify notes/footer/master/layout/theme/original-copy/appendix preservation, render and inspect every page when a real renderer exists, and run deliberate ambiguous-unit, missing-source, missing-renderer, wrong-slide-count, and contract-failure cases. Remove `__pycache__` and all test artifacts from the package; keep exactly the nine documented UTF-8 files.
