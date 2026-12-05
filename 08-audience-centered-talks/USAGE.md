# Usage and methods — audience-centered-talks

This Skill organizes **existing** research material into an audience-, goal-, time-, and evidence-bound academic talk. It contains no organizer cases, whiteboards, benchmark scores, prepared official answers, or official decks. Every bundled example is deliberately synthetic. A valid PPTX, renderer exit, schema pass, or structural audit does not certify scientific correctness, narrative quality, accessibility, or visual quality.

## 1. Triggers and non-triggers

### Use when asked to

- organize supplied research into a group-meeting, proposal, defense, or review talk with a fixed goal, audience, duration, Q&A reserve, and exact slide count;
- reconstruct question, gap, method, progress/results, supported innovation, limitations, and conclusion into a coherent page-level narrative;
- adapt emphasis and terminology for different audiences without changing facts, conditions, attribution, numbers, or evidence strength;
- maintain one central claim per modified content slide and map every claim, bullet, figure, table, formula, and citation to an exact source location;
- keep limitations visible and place claim strength plus concise source citations on each modified slide;
- write notes that add an audience cue, explanation, transition, planned timing, caveats, and Q&A/evidence keys rather than duplicate slide text;
- prepare anticipated questions with concise source-bound answers and evidence-bearing backup-slide pointers;
- create an editable PPTX from an actual master/layout template or adapt an actual starting deck while preserving unrelated slides and an original copy;
- contain-fit actual source images, audit structure, export a real PDF, and render one PNG per actual PDF page;
- preserve the original `case_id` and every original `output_contract` field in an honest result manifest.

### Do not use as a substitute for

- literature review, paper-reading judgement, scientific peer review, experiments, statistical analysis, manuscript writing, or new scientific figure/chart design;
- unsupported summarization, citation guessing, OCR claims, related-work attribution changes, domain-recall completion, or inferred findings from filenames;
- decorative design alone, generated scientific artwork, placeholder figures, unsupported redraws, or concealment of missing evidence;
- arbitrary PowerPoint automation, chart/OLE/macro/SmartArt/animation editing, arbitrary slide reorder/insert, or guaranteed preservation of every proprietary template feature;
- automatic certification of scientific correctness, narrative effectiveness, actual speaking duration, font availability, or visual quality.

For a genuinely new quantitative figure, use a separate authorized source-value chart workflow and then supply its checked output with provenance. This Skill itself accepts only `visual.kind = source_image` and never designs a new figure.

## 2. Package and portability

The package contains nine UTF-8 text files and no symlink, binary, personal resource, generated deck, or test output. `GITHUB_URL.txt` points to this Skill's public directory:

```text
SKILL.md
USAGE.md
GITHUB_URL.txt
scripts/talk_pipeline.py
schema/talk_plan.schema.json
examples/synthetic_case.json
examples/synthetic_plan.json
examples/synthetic_material.md
examples/synthetic_figure.txt
```

The `.txt` file contains an ASCII PPM synthetic two-bar fixture, not official data; Pillow detects the P3 magic rather than relying on the filename extension. Runtime PPTX/PDF/PNG artifacts are generated outside the package. `make-fixture` refuses to write inside the Skill root. The evaluator installs this root as `/skills/weekly-skill`; elsewhere, substitute the actual copied root in every command.

No network access, implicit installation, machine-specific absolute path, cloud service, or cwd assumption is used. Relative source/template/image paths resolve against `--root` when supplied, otherwise against the plan directory. Use explicit input/output paths. Versioned PPTX, map, audit, build, render, and original-copy outputs are never overwritten.

## 3. Dependencies, tested versions, fonts, template, and export settings

### Required for planning, creation, and adaptation

- Python 3.10+; tested locally with Python 3.11.2.
- `python-pptx` 1.0+ for native PPTX and notes; tested with 1.0.2. The runtime version is checked and recorded.
- Pillow compatible with the installed `python-pptx`; tested with 12.3.0. It decodes actual source rasters, records dimensions, and preserves pixel aspect ratio. Multi-frame images are rejected.
- An actual readable `.pptx` template for `create`, or an actual starting `.pptx` for `adapt`.
- The JSON Schema is Draft 2020-12. The CLI performs semantic checks using the Python standard library and does not require `jsonschema`; an external validator may optionally be used.

### Source verification and preview tools

- PyMuPDF (`fitz`) verifies PDF page-text quotes, counts actual PDF pages, and is the default PDF-to-PNG engine; tested locally with 1.28.2.
- Poppler `pdftoppm` is an alternative PNG preview engine when PyMuPDF is unavailable.
- Actual PDF extraction/OCR/figure-cropping tools listed in `environment/resources.yaml` remain the agent's responsibility. The script does not OCR a paper, invent a pre-extracted answer layer, or interpret an unreadable figure.
- `fc-list` optionally inventories font families; `pdffonts` optionally reports exported PDF fonts. Absence is recorded as unknown/unavailable, never as successful font verification.

### Real PPTX-to-PDF renderers

1. **LibreOffice:** discovered as `soffice`, then `libreoffice`, or supplied with `--renderer-path`. Uses an isolated local profile under the render directory, `--headless`, and `--convert-to pdf`; `--timeout` defaults to 120 seconds.
2. **PowerPoint COM on Windows:** optional `pywin32` plus installed PowerPoint. A separate application instance opens the actual PPTX read-only and calls `SaveAs(..., 32)` (`ppSaveAsPDF`). PowerPoint 16.0 was exercised locally. A visible Office window may be required. COM export has no enforced timeout in this script; cleanup errors are recorded.

`--renderer auto` prefers LibreOffice and otherwise attempts PowerPoint COM. Missing renderers are explicit failures. The render directory must be new/empty and its run record must not exist. `--dpi` is 72–300, default 144. `--preview-engine auto|pymupdf|pdftoppm` renders the **actual exported PDF**, not a separately reconstructed slide. The PDF basename comes from the PPTX and previews are `slide-001.png`, `slide-002.png`, etc.

Run records contain actual commands/return codes/stdout/stderr or COM errors, available versions, hashes, PPTX/PDF/PNG counts, measured renderer elapsed time when available, and font diagnostics. No elapsed value is a claimed speaking duration. Office serialization, fonts, and exports can differ across machines; semantic fidelity, not byte-identical exports, is the portability target.

### Fonts and template parameters

No font is bundled. Text inherits the actual layout/theme unless the optional per-slide `font` object sets:

- `name`: explicit font family;
- `title_size_pt`, `body_size_pt`, `caption_size_pt`, `evidence_size_pt`: explicit sizes within schema limits.

Do not silently shrink text to hide overflow. Shorten wording without changing meaning, select a real layout, or revise explicit bounds and rerender. The overflow audit is a conservative glyph-width estimate, not real font shaping; the actual render and native inspection remain authoritative.

Layout controls:

- `layout`: exact case-sensitive baseline layout name **or** exact package partname such as `ppt/slideLayouts/slideLayout7.xml`; `inspect` reports both for every master;
- `body_placeholder_idx`: actual placeholder index when automatic body selection is ambiguous;
- `body_bounds_inches`: explicit `{x,y,width,height}` within the slide;
- `visual.bounds_inches`: explicit image-plus-caption rectangle; the actual picture is centered with contain fit and no crop;
- `evidence_band_bounds_inches`: optional native-text evidence-strength/citation band bounds;
- `footer_source_slide`: optional 1-based baseline slide from which to clone footer/date/slide-number placeholders when the layout lacks them;
- `preserve_shape_names`: named existing shapes to retain during in-place replacement.

By default, the evidence band is placed immediately above the actual latent footer/date/slide-number placeholders. If body geometry was inherited, the builder materializes that geometry and shortens only body height enough to reserve the band. Explicit incompatible bounds produce warnings or errors; inspect the render. Original `ppt/slideMasters`, `ppt/slideLayouts`, and existing `ppt/theme` parts are hash-compared. An auxiliary notes-master theme may be added and is reported separately.

Layout selection covers the layouts of **every** slide master, not just the first. When the same layout name occurs on multiple masters, validation emits `W_LAYOUT_AMBIGUOUS` and building with the bare name fails with `E_LAYOUT`; select the intended layout by its exact partname. The audit accepts either addressing form and records the resolved layout partname in the build operations. Arbitrary master switching, layout switching during replacement, and proprietary feature reconstruction are not implemented.

## 4. Official inputs, work area, and outputs

### Inputs

- `/input/case.json`: authoritative `case_id` and `output_contract`;
- `/input/task.md`: report goal, talk type, audience, duration, slide count, create/adapt requirements, and output fields;
- actual research PDFs/text/data/figures and any other supplied material under `/input`;
- actual template and starting deck when required;
- `environment/resources.yaml` at the explicit path exposed by the harness.

Read every relevant input. Do not assume a file named `figure3` depicts a result or that a domain label supplies a finding. Pass the actual resources path to `init-result --resources` to record its hash. If it is not exposed, document that tool-inventory limitation rather than claiming inspection.

### Work and delivery

Use `/app/work` for inventories, extracted text, plans, validation reports, and intermediate versions. Use `/app/output` for final/versioned deliverables:

- `result.json`;
- editable `talk-vN.pptx`;
- `evidence-map-vN.json` and `qa-map-vN.json`;
- `structural-audit-vN.json`;
- `build-vN.json` and `render-vN.json` run records;
- `page-review-vN.json`: the agent-authored ordered per-page observations/checks required for `complete`;
- `render-vN/talk-vN.pdf` and `render-vN/slide-*.png`;
- for adaptation, a byte-identical copy of the actual starting deck and its recorded operations.

These are default names; satisfy the actual contract's required paths and fields. Keep successful artifacts when a later step fails.

## 5. Goal, audience, narrative, and time method

### Report contract

`talk_type` is one of `group_meeting`, `proposal`, `defense`, or `review`.

`report_goal` requires:

- `statement`: what this talk must achieve;
- `decision_or_action`: what the audience should understand, discuss, decide, or do;
- `success_criteria`: observable presentation outcomes, not invented scientific outcomes.

`audience` requires `label`, `prior_knowledge`, `priorities`, `likely_concerns`, `terminology_scope`, and `evidence_depth`. These fields guide emphasis; they do not license stereotyping or facts not present in the task.

`narrative` requires:

- `ordering_rationale`: why this order serves the goal;
- `adaptation_summary`: what is emphasized/deemphasized for this audience and talk type;
- `selection_rationale`: what is included, omitted, or reserved and why;
- `priority_stages`: stages that must receive actual modified-slide time.

### Talk-type emphasis and mechanical stage coverage

| Talk type | Emphasize without changing evidence | Required modified-stage alternatives |
|---|---|---|
| `group_meeting` | Method/progress, controls, current evidence, risks, next discussion | question; method; progress **or** result; limitation; conclusion |
| `proposal` | Question/gap, planned-method feasibility, supplied preliminary evidence only, risks | question; gap; method; limitation; conclusion |
| `defense` | Contribution, controls, results, supported innovation, boundaries | question; gap; method; result; limitation; conclusion |
| `review` | Conclusions, controls, evidence strength/consistency, alternative explanations, limitations | question; method; result; limitation; conclusion |

A proposal must not relabel planned work as a result. A defense must not invent an innovation stage when the source cannot support one; innovation is optional and evidence-bound. In `adapt`, missing stages produce a warning because retained slides may supply them; `--strict` rejects that warning, so use non-strict only after genuine full-deck review and record the accepted warning.

The mechanical order is:

```text
title → question → gap → method → progress → result → innovation → limitation → conclusion → other
```

Skip stages that are not applicable, but do not move a later core stage before an earlier one. `other` is for source-bound backup material and comes last. The agent must still judge whether the order is persuasive and whether transitions make conceptual sense.

### Exact time and count

`duration_minutes` is the full slot. Every `create`, `append`, or `replace` slide has a positive integer `time_seconds`. Their sum plus `reserved_qa_seconds` must equal `round(duration_minutes * 60)`. `slide_count` includes retained, deleted, and appended arithmetic exactly: retained/unlisted slides count, deleted slides subtract, appended slides add.

Explicitly retained or unlisted original slides are treated as unpresented appendix/backup material. If they are part of the timed talk, provide full replacement plans and evidence instead of hiding time in `retain`. Created/appended/replaced `other` slides currently require a timed allocation; untimed retained backups are supported in adaptation.

The validation report includes `stage_seconds`, total talk seconds, Q&A reserve, expected slide count, and notes-density records. These are deterministic allocations, not measured rehearsal timing.

## 6. Slide-plan and evidence schema

The machine-readable interface is `schema/talk_plan.schema.json`; the CLI adds semantic checks.

### Modified slide

Each `create`, `append`, or `replace` entry requires:

- `slide_id`: stable `[A-Za-z][A-Za-z0-9_.-]*` identifier;
- `stage` and `audience_purpose`;
- `time_seconds`;
- exactly one `claim: {text,strength,evidence_ids}`; claim text becomes the native title. Outside the `title` stage it must be a specific source-bounded assertion of at least eight characters — bare paper-section labels (`Methods`, `Results`, `Discussion`, `Conclusion`, …) and fragments are rejected with `E_ACTION_TITLE`;
- `evidence`: local evidence objects;
- `speaker_notes`: `audience_cue`, `talk_track`, `transition`, and `caveats`;
- optional `bullets` (zero to six, levels 0–2), one source `visual`, and layout/font/bounds controls.

Every bullet and visual must support the page's one claim. The validator cannot decide semantic relevance; native review must reject smuggled second claims, causal overstatement, omitted conditions, population changes, and attribution errors.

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
  "short_citation": "Paper: Fig. 2A, PDF p. 7",
  "strength": "supported"
}
```

Allowed granular locators are `section`, `figure`, `table`, `equation`, `data_cell`, and `citation`; at least one is required. Add `paragraph` and `panel` whenever established. PDF evidence requires a 1-based `pdf_page`; UTF-8 text evidence requires `lines` such as `18-21`. Do not invent a paragraph number that was not established during reading.

`strength` is an ordered wording guard: `speculative` < `suggested` < `supported` < `direct`. A claim or Q&A answer cannot exceed its strongest linked evidence. This does not prove semantic equivalence or evidence quality.

`source_text` must be contiguous and verbatim. `--verify-quotes` checks whitespace-normalized text in the declared text line range or extracted PDF page. A mismatch is `ambiguous_claim`; a missing source is `missing_source`; parser/dependency failure is `tool_failure`. Displayed literal numbers and recognized number-unit pairs in claims, bullets, visual captions, and Q&A answers must occur in linked quotes with unit case preserved. This is not a unit converter or scientific validator.

The builder uses all claim/bullet/visual `short_citation` values in a visible native-text band prefixed by `Evidence: <claim-strength>`. Keep citations concise enough to remain readable. Exact full locators and quotes remain in the evidence map.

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

Linked visual evidence must identify a figure, table, or data cell. The builder decodes the real image, performs no crop/resampling, embeds PNG, and adds an editable caption. The audit compares embedded/native aspect ratios and flags cropping. A crop/extraction is a provenance operation, not permission to erase a condition or panel.

### Speaker notes and timing checks

Actual notes placeholders contain:

1. `Timing: N seconds planned (allocation, not measured delivery)`;
2. `Audience cue:` audience-specific emphasis;
3. substantive talk track;
4. `Transition:` or closing cue;
5. `Caveats:` source/interpretation boundaries;
6. linked `Q&A map keys` and the `Evidence map key`.

The validator rejects missing/minimal notes and exact talk-track duplication, warns when talk-track token containment in visible slide text exceeds 0.85, and warns when speech-like units exceed four per planned second. The density heuristic counts Latin words plus CJK characters; it is only a rehearsal prompt, not a duration estimate. Native review must ensure notes add explanation, emphasis, transitions, and caveats rather than rephrasing the slide.

### Anticipated Q&A

Each entry requires:

- `id` and `category` (`mechanism`, `data`, `control`, `limitation`, `interpretation`, `method`, or `other`);
- `question`, concise `answer` (maximum 600 characters), `answer_strength`, and `caveat`;
- `evidence_refs`: nonempty `slide_id/evidence_id` references;
- `backup_slide_ids`: zero or more existing evidence-bearing slides.

Every backup slide must contribute at least one of that answer's evidence references. Unknown references, unsupported backup pointers, numeric provenance failures, and answer overclaiming block building. If no evidence exists, do not prepare an answer; record an open uncertainty.

`qa-map-vN.json` resolves each reference to the actual quote, locator, source/hash, quote-verification state, final slide number, and backup final slide numbers. It does not claim that all possible questions were anticipated.

### Evidence map output

`validate-plan --evidence-map` writes a draft; `build` writes the final versioned map. It contains the plan hash, goal, audience, narrative, actual source paths/hashes, every final slide/action, claim, bullets, notes, visual mapping, evidence quotes/locators/verification state, timing, Q&A, and issues. Explicitly retained and unlisted retained slides have `claim:null` and an explicit no-inference review note.

## 7. Creation and versioned adaptation semantics

### Create from actual template

1. Open `template_path` with `python-pptx`.
2. Remove template sample slides while retaining masters, layouts, theme, and footer-bearing layouts.
3. Add exactly the planned slides using actual named layouts.
4. Populate native title/body placeholders, source pictures, captions, evidence bands, and notes.
5. Save to a new PPTX and hash-compare original master/layout/theme parts.

### Adapt actual starting deck

Target numbers always refer to **original starting-deck slides**, not changing intermediate positions.

| Action | Semantics |
|---|---|
| `replace` | In-place content replacement on `target_slide`; keeps actual master/layout and title/body/latent footer placeholders. Other target shapes are removed unless in `preserve_shape_names`. Existing target notes are replaced. Layout changes are rejected. |
| `retain` | Explicitly keep target slide and notes unchanged. |
| `delete` | Explicitly remove target slide; logged and included in count arithmetic. |
| `append` | Add a fully planned slide at the end using an actual baseline layout. |
| unlisted | Retain unrelated original slide and notes; include it in final count/map and compare its structure/text/notes with the original. |

Deletion follows replacement/retention; appends follow remaining original order. Arbitrary reorder/insert is intentionally not implemented. `--original-copy` is mandatory and must hash-match the starting deck. Never overwrite the supplied starting file.

All build outputs (PPTX, evidence map, Q&A map, audit, run record, original copy) must be new and distinct. A revision uses a new plan/output version and records prior/source/output hashes. Package serialization can change formatting; the byte-identical original copy is the preservation anchor.

## 8. Complete command reference

Set `SKILL=/skills/weekly-skill` in the evaluator. All paths are explicit; `$TEMPLATE` and `$RESOURCES` mean actual inventoried paths.

### Initialize a valid partial early

```bash
python3 "$SKILL/scripts/talk_pipeline.py" init-result \
  --case /input/case.json --task /input/task.md \
  --resources "$RESOURCES" --output /app/output/result.json
```

Use `--update` only to merge newly missing fields into an existing result; it does not reset real state.

### Inspect

```bash
python3 "$SKILL/scripts/talk_pipeline.py" inspect \
  --pptx "$TEMPLATE" --output /app/work/template-inspection.json
```

Reports slide dimensions/count, masters, layouts, placeholders, shape bounds/text, notes, theme fonts, actual `python-pptx` version, and SHA-256. It does not render.

### Validate plan and draft evidence map

```bash
python3 "$SKILL/scripts/talk_pipeline.py" validate-plan \
  --plan /app/work/plan-v1.json --root /input \
  --output /app/work/plan-v1-validation.json \
  --evidence-map /app/work/plan-v1-evidence.json \
  --verify-quotes --strict
```

`--strict` turns warnings into validation failure. Validation errors always block `build`.

### Build/create/adapt

```bash
python3 "$SKILL/scripts/talk_pipeline.py" build \
  --plan /app/work/plan-v1.json --root /input \
  --output /app/output/talk-v1.pptx \
  --evidence-map /app/output/evidence-map-v1.json \
  --qa-map /app/output/qa-map-v1.json \
  --audit /app/output/structural-audit-v1.json \
  --run-record /app/output/build-v1.json \
  --verify-quotes --strict
```

For adapt, append `--original-copy /app/output/starting-deck-original-v1.pptx`. The build can leave a PPTX plus failed audit/run record for diagnosis; do not finalize it as complete.

### Reaudit an existing output

```bash
python3 "$SKILL/scripts/talk_pipeline.py" audit \
  --pptx /app/output/talk-v1.pptx \
  --plan /app/work/plan-v1.json --root /input \
  --output /app/work/reaudit-v1.json --verify-quotes
```

Checks exact final count, slide size, master count, original master/layout/theme part hashes, generated layout/title/notes/evidence-band/footer presence, retained-slide fingerprints, out-of-bounds shapes, deterministic overflow risks, small explicit fonts, text/picture and evidence-band overlap risks, image aspect/cropping, and available font evidence.

### Render

```bash
python3 "$SKILL/scripts/talk_pipeline.py" render \
  --pptx /app/output/talk-v1.pptx \
  --out-dir /app/output/render-v1 \
  --run-record /app/output/render-v1.json \
  --case-id "$CASE_ID" \
  --renderer auto --preview-engine auto --dpi 144 --timeout 120
```

A PDF without all page PNGs is partial. Any renderer error/nonzero return, PDF/PPTX count mismatch, PNG/PPTX count mismatch, or missing render blocks `complete` even if some files exist.

### Per-page review record

After opening every final PNG and rechecking it against the original sources, write `page-review-vN.json` yourself:

```json
{
  "slides": [
    {
      "slide": 1,
      "status": "pass",
      "observations": "Page-specific facts actually seen: title, claim/citation identity, figure aspect, footer, fonts, clipping.",
      "checks": {
        "audience_time": "pass",
        "claims_sources": "pass",
        "notes": "pass",
        "layout_text": "pass",
        "images_fonts": "pass",
        "export_consistency": "pass"
      }
    }
  ]
}
```

The record must contain exactly one ordered entry per final rendered slide. `status` is `pass`, `fail`, or `unknown`; every check is `pass`, `fail`, `unknown`, or `not_applicable`; `observations` must be page-specific, not a copied sentence. `audience_time` records that the page still serves the fixed audience and fits its planned (not measured) seconds; `claims_sources` records that the rendered claim, values/units, citation, and figure identity match the source. `finalize-result` revalidates the record against the render run's measured slide count: missing/duplicated pages, invalid values, `pass` with unresolved checks, and any non-`pass` page all block `complete`. The record and its path are stored under `result.review.page_reviews` / `page_review_record`.

### Finalize and check result

```bash
python3 "$SKILL/scripts/talk_pipeline.py" finalize-result \
  --case /input/case.json --result /app/output/result.json \
  --run /app/output/build-v1.json --run /app/output/render-v1.json \
  --status complete --reviewed --page-review /app/output/page-review-v1.json \
  --review-note "Identify every final PNG and source-to-claim/Q&A review actually performed"

python3 "$SKILL/scripts/talk_pipeline.py" check-result \
  --case /input/case.json --result /app/output/result.json \
  --output-root /app/output --report /app/output/result-check.json
```

`finalize-result` accepts at most one final build run and one final render run. Use repeated `--note` and `--uncertainty` for actual change/limitation records. Never use `--reviewed` unless every final preview and the evidence/Q&A map were actually inspected. `--status complete` also requires `--page-review`; without it the result is capped to `partial` with a named blocker and exit 5, even when `--reviewed` is present.

## 9. Result manifest schema and completion rules

`result.json` preserves the following plus case-specific contract fields:

| Field | Content |
|---|---|
| `case_id` | Exact original ID. |
| `output_contract` | Verbatim original object/list. |
| original contract keys | Each flattened original field; real path/value or null during partial work. |
| `status` | `partial`, `complete`, or `failed`. |
| `artifacts` | Actual records with `kind`, absolute `path`, SHA-256, bytes, and verification. |
| `sources` | Actual source path/hash/version/locator metadata. |
| `uncertainties` | Distinct missing-source, ambiguous-claim, tool/render/layout/font/contract limitations. |
| `changes` | Initialization, build/adapt operations, render, notes, and finalization history. |
| `checks` | Actual quote, structural, render, and contract checks. |
| `placeholder_fields` | Exactly the original contract fields currently null. |
| `review` | Whether the agent actually inspected all renders/evidence, plus the validated per-page review records and their source path; never scientific certification. |
| `software_runs` | Actual versions/renderer records supplied by runs. |

Common contract names (`pptx`, `editable_pptx`, `pdf`, `previews`, `evidence_map`, `qa_map`, `anticipated_qa`, `structural_audit`, `original_pptx`, etc.) bind only to matching verified artifacts. Existing agent-supplied values are not overwritten. A genuinely not-applicable field can contain an explicit explanation, but required PPTX/PDF/previews cannot be waived by writing `N/A`.

`complete` is capped to `partial` unless all conditions hold:

- build/render `case_id` values match and their PPTX hashes match;
- quote verification was requested and all checked quotes passed;
- build/structural audit and render are complete;
- actual editable PPTX, evidence map, Q&A map, structural audit, PDF, and one PNG per slide exist and hashes match;
- all original contract fields have real values or explicit not-applicable explanations;
- all declared artifacts exist under the output root;
- `--reviewed` records genuine full-page/source/Q&A inspection;
- `--page-review` supplies a valid ordered per-page record with page-specific observations and all pages `pass`.

A valid initialized partial passes `check-result` while null fields are declared. A complete result with undeclared placeholders, missing files, or absent review fails the check.

## 10. Clearly synthetic non-official example

**This is only a toy interface demonstration. It is not an organizer case, real scientific result, official template, prepared official answer, benchmark score, or measured rehearsal.** It creates an eight-minute, seven-slide defense-format toy talk: 420 planned talk seconds + 60 reserved Q&A seconds. Adaptation retains an eighth synthetic appendix.

Run in a POSIX-like local environment with a temporary directory outside the submission:

```bash
SKILL=/skills/weekly-skill
TMP_WORK="$(mktemp -d)"
python3 "$SKILL/scripts/talk_pipeline.py" make-fixture \
  --out-dir "$TMP_WORK/fixture"

# Honest partial first.
python3 "$SKILL/scripts/talk_pipeline.py" init-result \
  --case "$TMP_WORK/fixture/synthetic_case.json" \
  --output "$TMP_WORK/output/result.json"
python3 "$SKILL/scripts/talk_pipeline.py" check-result \
  --case "$TMP_WORK/fixture/synthetic_case.json" \
  --result "$TMP_WORK/output/result.json" \
  --output-root "$TMP_WORK/output"

# Inspect the actual generated template and verify all toy quotes.
python3 "$SKILL/scripts/talk_pipeline.py" inspect \
  --pptx "$TMP_WORK/fixture/template.pptx" \
  --output "$TMP_WORK/work/template-inspection.json"
python3 "$SKILL/scripts/talk_pipeline.py" validate-plan \
  --plan "$TMP_WORK/fixture/create_plan.json" \
  --output "$TMP_WORK/work/validation.json" \
  --evidence-map "$TMP_WORK/work/evidence-draft.json" \
  --verify-quotes --strict

# Create native PPTX, evidence map, Q&A map, and structural audit.
python3 "$SKILL/scripts/talk_pipeline.py" build \
  --plan "$TMP_WORK/fixture/create_plan.json" \
  --output "$TMP_WORK/output/synthetic-create-v1.pptx" \
  --evidence-map "$TMP_WORK/output/create-evidence-v1.json" \
  --qa-map "$TMP_WORK/output/create-qa-v1.json" \
  --audit "$TMP_WORK/output/create-audit-v1.json" \
  --run-record "$TMP_WORK/output/create-build-v1.json" \
  --verify-quotes --strict

# Real PDF and seven actual PDF-page PNGs, only if a renderer is available.
python3 "$SKILL/scripts/talk_pipeline.py" render \
  --pptx "$TMP_WORK/output/synthetic-create-v1.pptx" \
  --out-dir "$TMP_WORK/output/render-v1" \
  --run-record "$TMP_WORK/output/create-render-v1.json" \
  --case-id synthetic-audience-talk-001 --dpi 144

# Only after actually opening all seven PNGs and reviewing the toy source/maps,
# write page-review-v1.json with one ordered entry per slide (six checks each:
# audience_time, claims_sources, notes, layout_text, images_fonts, export_consistency),
# then finalize with that record.
python3 "$SKILL/scripts/talk_pipeline.py" finalize-result \
  --case "$TMP_WORK/fixture/synthetic_case.json" \
  --result "$TMP_WORK/output/result.json" \
  --run "$TMP_WORK/output/create-build-v1.json" \
  --run "$TMP_WORK/output/create-render-v1.json" \
  --status complete --reviewed \
  --page-review "$TMP_WORK/output/page-review-v1.json" \
  --review-note "Toy pages 1-7 and all claim/Q&A locators inspected for bounds, units, figure fidelity, footer, notes, and evidence bands"
python3 "$SKILL/scripts/talk_pipeline.py" check-result \
  --case "$TMP_WORK/fixture/synthetic_case.json" \
  --result "$TMP_WORK/output/result.json" \
  --output-root "$TMP_WORK/output"
```

Exercise source-preserving adaptation separately:

```bash
python3 "$SKILL/scripts/talk_pipeline.py" build \
  --plan "$TMP_WORK/fixture/adapt_plan.json" \
  --output "$TMP_WORK/output/synthetic-adapt-v1.pptx" \
  --original-copy "$TMP_WORK/output/starting-deck-original-v1.pptx" \
  --evidence-map "$TMP_WORK/output/adapt-evidence-v1.json" \
  --qa-map "$TMP_WORK/output/adapt-qa-v1.json" \
  --audit "$TMP_WORK/output/adapt-audit-v1.json" \
  --run-record "$TMP_WORK/output/adapt-build-v1.json" \
  --verify-quotes --strict
```

Expected fixture assertions are seven created slides, 420 + 60 exact seconds, ten verified evidence quotes, three source-bound Q&A entries, one aspect-preserved two-bar source image, visible evidence bands, meaningful notes, and one unchanged eighth appendix in adaptation. These are test assertions, not scientific findings or evaluation scores. The source figure is intentionally low-resolution because its purpose is deterministic aspect-ratio testing.

A meaningful negative test is to change `qa-controls.answer` to claim a `9 ms` quantum while leaving its original control evidence, and point its backup to `s05-result`. Strict validation must exit 2 with `E_QA_NUMERIC_PROVENANCE` and `E_QA_BACKUP`; do not edit the quote to accommodate the invented answer. Further checks exercised during maintenance: renaming a content claim to `Methods` fails with `E_ACTION_TITLE`; requesting `--status complete` without `--page-review`, with a record covering only six of seven pages, or with a page marked `fail` is capped to `partial` with exit 5; an all-`pass` seven-page record completes and passes `check-result`; a layout addressed as `ppt/slideLayouts/slideLayout2.xml` validates, builds, and audits exactly like its name, while a duplicated bare name across masters is refused until a partname is supplied.

If no renderer is available, keep the PPTX/maps/audit, use `finalize-result --status partial --run ...create-build-v1.json --uncertainty "render_failure: no actual PPTX renderer available"`, and leave `pdf`/`previews` null and declared. Do not create fake PDFs/PNGs and do not use `--reviewed`.

## 11. Failure handling and actionable exits

The CLI uses `0` success, `2` input/plan/I-O validation, `3` dependency/internal tool failure, `4` render/export failure, and `5` structural/result-contract verification failure. Some wrappers normalize nonzero values to `1`; read the bracketed error and actual run/report. Failed validation/render commands can still write useful honest reports.

| Error code/examples | Classification and recovery |
|---|---|
| `E_INPUT_NOT_FOUND`, `E_JSON`, `E_UTF8` | Correct the explicit path or UTF-8 JSON; never infer content. |
| `E_SOURCE_NOT_FOUND`, `E_SOURCE_HASH`, `E_SOURCE_REFERENCE` | `missing_source`: inventory actual material, update hash/reference, or remove unsupported content. |
| `E_BASELINE_NOT_FOUND`, `E_LAYOUT`, `E_BODY_PLACEHOLDER`, `E_FOOTER_SOURCE`, `W_LAYOUT_AMBIGUOUS` | `missing_template`: inspect actual layouts/placeholders on every master and choose existing resources; disambiguate repeated layout names with the exact partname reported by `inspect`. |
| `E_REPORT_GOAL`, `E_AUDIENCE`, `E_AUDIENCE_PURPOSE`, `E_NARRATIVE_STRATEGY` | Derive the real task contract; do not substitute generic audience labels or scientific claims. |
| `E_ACTION_TITLE` | Replace a paper-section label/fragment with the slide's one specific source-bounded assertion; the title stage is exempt. |
| `E_QUOTE_MISMATCH`, `E_OVERCLAIM`, `E_NUMERIC_PROVENANCE` | `ambiguous_claim`: reread source, correct wording/value/unit/locator, or remove/downgrade the claim. Never edit the quote to fit the slide. |
| `E_QA_EVIDENCE`, `E_QA_BACKUP`, `E_QA_OVERCLAIM`, `E_QA_NUMERIC_PROVENANCE` | Remove unsupported answers/pointers or link existing exact evidence; never fabricate a backup slide. |
| `E_QUOTE_VERIFY`, `E_DEPENDENCY_PYTHON_PPTX`, `E_IMAGE_DECODE` | `tool_failure`: use declared preinstalled tools or retain partial; distinguish parser failure from absent evidence. |
| `E_TIMING_BUDGET`, `E_SLIDE_COUNT`, `E_NARRATIVE`, `E_NARRATIVE_ORDER`, `E_NARRATIVE_PRIORITY` | Reallocate the exact slot/count and restore a source-supported audience-centered order. |
| `E_NOTES`, `E_NOTES_DUPLICATE`, `W_NOTES_DUPLICATIVE`, `W_NOTES_DENSITY` | Add explanation/caveats/transition, reduce duplication, rehearse, and revise without inventing measured timing. |
| `E_BOUNDS`, `E_OUT_OF_BOUNDS`, `W_TEXT_OVERFLOW`, `W_EVIDENCE_BAND_OVERLAP` | `layout_issue`: shorten faithfully, resize/reposition, select an actual layout, rerender, and inspect. |
| `E_IMAGE_ASPECT`, `E_VISUAL_KIND`, `E_VISUAL_LOCATOR` | Restore source aspect/provenance; never stretch, generate, or substitute an unsupported chart. |
| renderer error, `E_DPI`, preview count mismatch | `render_failure`/`tool_failure`: consult actual run record, choose available renderer/preview engine, retain valid partial PDF if present. |
| `E_OUTPUT_EXISTS`, `E_ORIGINAL_COPY` | Use a new version and mandatory original copy; never overwrite evidence or prior versions. |
| `E_CASE_ID`, contract/artifact blockers | Restore exact ID, all original fields, matching final runs, real artifacts, and genuine review record. |
| `E_REVIEW_RECORD`, missing/non-`pass` `--page-review` | Inspect every final PNG and write one honest ordered record per slide; never fabricate observations or certify a page whose checks are unresolved. |

Open plan issues with `severity=error` block building. A source ambiguity can coexist with a structurally valid PPTX; a fully supported plan can still fail rendering. Record both independently.

## 12. Required self-check

### Goal, audience, narrative, and time

- [ ] Actual case ID, task constraints, sources, resources inventory, template, and starting deck were inventoried and hashed as available.
- [ ] Report goal, desired audience action, prior knowledge, concerns, terminology scope, and evidence depth come from the real task.
- [ ] Emphasis changed for the talk type without changing facts, conditions, values, attribution, or evidence strength.
- [ ] Question, gap, method, progress/results, limitations, and conclusion form a defensible claim-evidence outline rather than document-order compression.
- [ ] Each modified slide has exactly one central claim, an audience purpose, and bullets/visuals that support that claim.
- [ ] Slide count, per-slide seconds, stage allocations, and Q&A reserve match the fixed slot; no timing is represented as measured delivery.
- [ ] Every transition explains the next conceptual move; native narrative review was performed.

### Evidence, limitations, and Q&A

- [ ] Every claim/bullet/figure/table/formula/citation has an exact source/page/section/figure/table/equation/data-cell/citation locator and verified contiguous quote as applicable.
- [ ] Figure/table numbering, panel identity, values, units, sample/condition, formula identity, citation identity, and related-work versus own-result attribution match the source.
- [ ] Claim strength and causal language do not exceed the source; limitations remain on a visible main slide.
- [ ] Every modified slide has a readable evidence-strength/citation band; ambiguity is not hidden in notes.
- [ ] Every anticipated answer is concise, source-bound, strength-bounded, and caveated; every backup pointer contributes actual answer evidence.
- [ ] Missing source, narrative ambiguity, and tool failure are recorded as different uncertainty types.

### Notes, edit/version preservation, and rendering

- [ ] Every modified slide has substantive non-duplicative notes with audience cue, planned timing, explanation, transition/closing cue, caveats, and Q&A/evidence keys.
- [ ] Actual notes placeholders contain the notes; unrelated retained slides and their notes are unchanged.
- [ ] Adaptation has a hash-identical original copy, explicit operations, a new output version, and no unlisted slide deletion.
- [ ] No dummy text, generated chart, unsupported image crop, invented figure reference, or unreported scientific detail remains.
- [ ] Final PPTX opens as editable native text/placeholders/pictures; PDF was exported from that exact PPTX hash.
- [ ] PDF page count and PNG count equal final slide count; every `slide-*.png` was opened and inspected.
- [ ] `page-review-vN.json` records those actual inspections slide by slide (audience/time fit, claim/source identity, notes, layout/text, images/fonts, export consistency) and was passed to `finalize-result --page-review`.
- [ ] No clipping, overlap, off-slide object, distorted image, unreadable evidence band, missing glyph, or unexpected font substitution is visible.
- [ ] Footers/date/slide numbers behave correctly and original template master/layout/theme parts are preserved.
- [ ] Every accepted audit/render warning is named with a reason; otherwise revise and rerender.
- [ ] The final result passes `check-result`; technical checks are not represented as scientific or presentation-quality approval.

## 13. Limitations and maintenance

- The tool does not decide which claims matter, judge audience appropriateness, perform OCR, infer an unreadable figure, resolve conflicting evidence, or certify scientific/narrative/visual quality. Native agent reading and full-slide review are mandatory.
- Goal/audience/narrative fields and stage-order checks make intent auditable but cannot prove that a talk is persuasive. One claim object cannot detect every additional claim hidden in a bullet.
- Evidence strength is an agent-assigned wording guard, not an independent rating of study quality. Numeric provenance is lexical and cannot certify every symbol, formula, unit conversion, or citation semantics.
- PDF quote verification depends on extractable page text and whitespace-normalized contiguous matching. Ligatures, equations, scanned pages, and extraction order can require an honest partial rather than a forced pass.
- Only raster source images are inserted. Figure cropping/extraction must use actual declared tools and be recorded. No vector scientific redraw, chart engine, equation engine, or table reconstructor is included.
- Text overflow is a deterministic glyph-width risk estimate, not real font shaping. Inherited font sizes and `fc-list`/`pdffonts` availability can be unknown. The real render is authoritative for visual inspection.
- `python-pptx` has limited proprietary-feature support. Slide deletion/footer cloning and notes handling rely on library internals and must be regression-tested on upgrades. Arbitrary master/layout switching, slide reorder/insert, macros, OLE, animations, SmartArt, and existing chart editing are not implemented.
- `replace` intentionally removes non-preserved shapes on its target slide. Use `preserve_shape_names` and inspect that slide; unlisted-slide preservation does not excuse intentional target-slide losses.
- Created/appended/replaced slides are timed; untimed backups are currently supported only as retained slides in adaptation. Do not hide untimed new content or exceed the fixed count.
- LibreOffice and PowerPoint can render the same PPTX differently. Record actual renderer/version/fonts. PowerPoint COM is Windows-only, has no enforced export timeout, may require a visible window, and can record cleanup warnings even after valid export.
- Office ZIP serialization, dates/fields, fonts, and exports can differ across environments. Never invent identical hashes or runtime state.

For maintenance, increment `TOOL_VERSION` and schema version deliberately; preserve or migrate stable IDs and fields. `TOOL_VERSION` 1.1.0 restored the historical best attempt's assertion-title gate and structured per-page review discipline on top of the current single-file pipeline, and added multi-master layout addressing by exact partname; the plan schema itself is unchanged at 1.0. Update `SKILL.md`, `USAGE.md`, schema, script, and synthetic examples together. In a temporary directory outside the package: compile the script in memory, parse all JSON, decode the PPM-format `.txt` fixture, run strict create/adapt validation/builds, verify goal/audience/stage/time allocations, notes/evidence bands/Q&A/footer/master/layout/theme/original-copy/appendix preservation, render and inspect every page when a real renderer exists, complete with an honest per-page review record, and run deliberate ambiguous-unit, unsupported-Q&A, missing-source, missing-renderer, wrong-slide-count, wrong-time, section-title, absent/ambiguous-layout, missing/incomplete/failing-page-review, and contract-failure cases. Remove `__pycache__` and all test artifacts from the package; keep exactly the nine documented UTF-8 files.
