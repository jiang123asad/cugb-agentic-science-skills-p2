---
name: academic-slide-editor
description: Create evidence-bound academic presentations from actual research sources and templates, or iteratively edit a starting PPTX through stable slide/shape IDs, preconditions, versioned operation ledgers, originals, and rollback. Use for fixed audience/time/slide-count talks, one-claim-per-slide hierarchy, exact source locators, native editable text/tables/images, meaningful notes, template preservation, structural audits, and real PDF/page-PNG rendering. Do not use for invented findings/charts, decorative redesign alone, unsupported summarization, scientific certification, or fabricated render/review state.
---

# Academic slide editor

Read `USAGE.md` before acting. The evaluator installs this package at `/skills/weekly-skill`; elsewhere substitute the actual copied root. The bundled material is a **synthetic, non-official interface fixture**, never case evidence or a prepared answer.

## Non-negotiable inputs and state

1. Read `/input/case.json`, `/input/task.md`, every relevant actual research file, and the harness-exposed `environment/resources.yaml`. Inventory the actual template and starting deck when required. Do not infer content from labels, filenames, or this Skill's examples.
2. Work under `/app/work`; deliver under `/app/output`. Use explicit paths. Never modify an input, assume network access, install packages implicitly, or depend on the current working directory.
3. Save an honest partial before extraction or generation and preserve `case_id`, the verbatim `output_contract`, and **every original contract field**:

   ```bash
   mkdir -p /app/work /app/output
   python3 /skills/weekly-skill/scripts/deck_pipeline.py init-result \
     --case /input/case.json --task /input/task.md --output /app/output/result.json
   ```

   Null contract fields stay listed in `placeholder_fields`. Distinguish `missing_source`, `ambiguous_claim`, `tool_failure`, `render_failure`, `layout_issue`, `font_issue`, and `contract_issue`. Never fabricate claims, numbers, figures, notes, sources, software state, scores, or reviews.

## Create or adapt an evidence-bound deck

1. Reconstruct the talk for the specified audience, language, total time, Q&A reserve, and exact final slide count. Select and reorder the scientific narrative rather than copying paragraph order: question → gap → method → results → limitations → conclusion. Each content slide has one source-supported claim; bullets, a native table, or a real source image support that claim only. Add speaker notes that explain, transition, and state caveats instead of duplicating visible text.
2. Write `/app/work/plan-v1.json` using `schema/deck_plan.schema.json`. Every factual line links to contiguous source text with a local source ID and SHA-256. PDF evidence requires a 1-based `pdf_page` plus section/figure/table/equation/data-cell detail; UTF-8 text requires `lines` plus that detail. Add printed page, paragraph, and panel identifiers when actually established. Preserve exact values, units, conditions, figure/table numbering, attribution, and source wording strength.
3. Inspect the actual baseline and validate quotes before building:

   ```bash
   python3 /skills/weekly-skill/scripts/deck_pipeline.py inspect \
     --pptx "$ACTUAL_TEMPLATE_OR_STARTING_DECK" --output /app/work/baseline-inspection.json
   python3 /skills/weekly-skill/scripts/deck_pipeline.py validate-plan \
     --plan /app/work/plan-v1.json --root /input --output /app/work/plan-v1-validation.json \
     --evidence-map /app/work/plan-v1-evidence.json --verify-quotes --strict
   ```

   Use real layout names/placeholders and preserve slide size, master/layout/theme/footer behavior. Only `source_image` visuals are accepted; no generated scientific charts, placeholders, or unsupported redraws. Tables inserted by the tool are native editable PowerPoint tables, and all displayed numeric cells remain evidence-linked.

4. Build a new version. `mode=create` uses `template_path` and removes only template sample slides. `mode=adapt` uses `starting_deck_path`, original slide targets, and a mandatory original copy; unlisted slides remain:

   ```bash
   python3 /skills/weekly-skill/scripts/deck_pipeline.py build \
     --plan /app/work/plan-v1.json --root /input --output /app/output/talk-v1.pptx \
     --evidence-map /app/output/evidence-map-v1.json --audit /app/output/audit-v1.json \
     --run-record /app/output/build-v1.json --verify-quotes --strict
   ```

   For adapt, also supply `--original-copy /app/output/starting-original-v1.pptx`. Add `starting_deck_sha256` to the plan to prevent stale-base adaptation. Never overwrite a prior version.

## Iterate through stable-ID operation ledgers

1. Inspect the **exact accepted base** after every round. Address `slide_uid` values such as `s257` and top-level `shape_uid` values such as `s257:sh7`, not mutable slide positions or shape names. Copy the inspection's `shape_sha256`/`notes_sha256` into operation preconditions.
2. Write a ledger using `schema/edit_ledger.schema.json`. Include `base_pptx`, exact `base_sha256`, `base_version`, a new `output_version`, operation IDs, reasons, and source evidence for factual text/notes/tables/images. Supply `base_evidence_map` when one exists; its PPTX hash must match the base. One mutation per shape per round; dependent changes require another inspected round.
3. Validate, then apply to a new file while retaining a hash-identical base copy:

   ```bash
   python3 /skills/weekly-skill/scripts/deck_pipeline.py validate-ledger \
     --ledger /app/work/edit-v2.json --root /input --output /app/work/edit-v2-validation.json \
     --verify-quotes --strict
   python3 /skills/weekly-skill/scripts/deck_pipeline.py edit \
     --ledger /app/work/edit-v2.json --root /input --output /app/output/talk-v2.pptx \
     --applied-ledger /app/output/ledger-v2.json --evidence-map /app/output/evidence-map-v2.json \
     --audit /app/output/audit-v2.json --run-record /app/output/edit-v2.json \
     --original-copy /app/output/talk-v1-original.pptx --verify-quotes --strict
   ```

   Supported local operations are text/notes replacement, shape move/resize, native table-cell editing, native text/table addition, source-image addition/replacement, explicit shape retention, and shape deletion. Unaddressed slides, shapes, notes, and all prior accepted changes are retained and audited. A base hash, evidence-map hash, or shape/notes precondition mismatch stops the edit. To roll back, use a retained original as the base of a **new** ledger/output version; never rewrite history.

## Render, review, and finalize

1. Render the exact final PPTX to a real PDF and one PNG per PDF page:

   ```bash
   python3 /skills/weekly-skill/scripts/deck_pipeline.py render \
     --pptx /app/output/talk-v2.pptx --out-dir /app/output/render-v2 \
     --run-record /app/output/render-v2.json --case-id CASE_ID_FROM_CASE_JSON \
     --renderer auto --preview-engine auto --dpi 144 --timeout 120
   ```

   The tool detects LibreOffice or PowerPoint COM and renders the exported PDF through PyMuPDF or Poppler. Missing tools, COM rejection, export errors, or page-count mismatches are nonzero failures with a run record. A transient Office failure may be retried in a **new** render directory/run record; preserve the failed record. Never rename an image to PDF or claim previews that do not exist.

2. Open every `slide-*.png` and compare it with the final PPTX, actual sources, evidence map, and accepted base. Review one-claim hierarchy, audience/time/count fit, all text edges and table cells, overflow/density, font substitution/glyphs, footers, figure/table/panel references and units, image crop/aspect ratio, panel alignment, notes, retained content, and final delivery version. Resolve problems in a new version and rerender. Technical checks do **not** certify science or presentation quality.

3. Only after genuine full-page/source review may `--reviewed` be used:

   ```bash
   python3 /skills/weekly-skill/scripts/deck_pipeline.py finalize-result \
     --case /input/case.json --result /app/output/result.json \
     --run /app/output/edit-v2.json --run /app/output/render-v2.json \
     --status complete --reviewed --review-note "Identify actual pages and source/retention checks performed"
   python3 /skills/weekly-skill/scripts/deck_pipeline.py check-result \
     --case /input/case.json --result /app/output/result.json --output-root /app/output \
     --report /app/output/result-check.json
   ```

   For a creation-only delivery, use the final build run instead of the edit run. `complete` requires matching final deck/render hashes, verified quotes, no structural errors, actual PPTX/evidence map/audit/PDF/all page PNGs, all original contract fields, retained originals/ledger for edits, and review attestation. Otherwise finalize `partial` (or `failed` when no usable result exists) with specific uncertainties and keep every valid partial artifact.

`USAGE.md` documents the full schema, methods, dependencies/versions, fonts/template/export settings, failure recovery, synthetic example, self-check, limitations, and maintenance procedure.
