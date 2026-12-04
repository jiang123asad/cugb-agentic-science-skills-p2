---
name: paper-to-academic-slides
description: Transform actual papers into fixed-audience, fixed-time, fixed-slide-count academic talks with one source-supported claim per slide, exact page/section/figure/table/paragraph evidence locators, non-duplicative speaker notes, template-preserving editable PPTX creation or versioned adaptation, structural audits, and real PDF/page-PNG rendering. Use for paper-to-slides conversion or evidence-bound deck editing. Do not use for unsupported paper summarization, invented charts, scientific peer review, decorative design alone, or fabricated render/completion state.
---

# Paper to academic slides

Read `USAGE.md`, `/input/case.json`, `/input/task.md`, every relevant input, and the harness-exposed `environment/resources.yaml`. Actual papers, figures, data, template, and starting deck are the only factual bases. The bundled example is synthetic and is never case material. Do not infer findings from filenames or domain labels.

## Required execution sequence

1. **Inventory and save a valid partial immediately.** Create `/app/work` and `/app/output`; hash actual inputs without modifying them. Preserve `case_id`, the verbatim `output_contract`, and **every original contract field**:

   ```bash
   python3 /skills/weekly-skill/scripts/slide_pipeline.py init-result \
     --case /input/case.json --task /input/task.md \
     --output /app/output/result.json
   ```

   Null contract fields must remain listed in `placeholder_fields` until real values exist. Update the same result as state changes; do not delete unknown or case-specific fields.

2. **Reconstruct the talk, not the paper's paragraph order.** Read the actual PDF pages, captions, tables, methods, results, and limitations. Build a source inventory and a narrative table covering question → gap → method → results → limitations → conclusion. Allocate the required audience, total time, Q&A reserve, and exact slide count before layout. Each content slide has one claim, direct supporting evidence, a stage, a time budget, and notes that add explanation, transition, and caveats rather than repeat visible text.

3. **Bind every claim and visual to evidence.** In `/app/work/plan-v1.json`, follow `schema/slide_plan.schema.json`. Each evidence object needs a local source ID, SHA-256, contiguous source quote, epistemic strength, and exact locator. PDF evidence requires a 1-based `pdf_page` plus section/figure/table/equation/data-cell detail; text evidence requires a line/range plus that detail. Add paragraph/panel/printed-page identifiers whenever available. Preserve figure/table numbering, values, units, conditions, and source wording strength. Never promote “suggested” to “demonstrated,” turn schematics into measurements, or import related-work results as this paper's results.

4. **Inspect the actual template or starting deck.** Use the path identified from the real input, not an assumed name:

   ```bash
   python3 /skills/weekly-skill/scripts/slide_pipeline.py inspect \
     --pptx "$TEMPLATE_OR_STARTING_DECK" \
     --output /app/work/baseline-inspection.json
   python3 /skills/weekly-skill/scripts/slide_pipeline.py validate-plan \
     --plan /app/work/plan-v1.json --root /input \
     --output /app/work/plan-v1-validation.json \
     --evidence-map /app/work/plan-v1-evidence-draft.json \
     --verify-quotes --strict
   ```

   Select existing master layouts and real title/body placeholders. Respect the theme, footer, slide dimensions, and placeholder geometry. For a source visual, provide its real path/hash, figure/table locator, alt text, caption, and explicit inch bounds. Only source images are accepted: no generated charts, dummy graphics, or unsupported redraws.

5. **Build a new version from the actual baseline.** For `mode=create`, use `template_path`; template sample slides are removed while master/layout/theme parts remain. For `mode=adapt`, use `starting_deck_path`, target original slide numbers, and preserve the original plus every unlisted slide:

   ```bash
   python3 /skills/weekly-skill/scripts/slide_pipeline.py build \
     --plan /app/work/plan-v1.json --root /input \
     --output /app/output/talk-v1.pptx \
     --evidence-map /app/output/evidence-map-v1.json \
     --audit /app/output/structural-audit-v1.json \
     --run-record /app/output/build-v1.json \
     --verify-quotes --strict
   ```

   Adapt additionally requires `--original-copy /app/output/starting-deck-original-v1.pptx`. Output files must be new; use `v2`, not overwrite, after any change. The builder writes native editable text/placeholders/pictures and speaker notes, contain-fits images without cropping or distortion, clones layout footers, and records each operation. See `USAGE.md` for replace/append/retain/delete semantics and limitations.

6. **Audit, render, and inspect every page.** Resolve overflow/font risks rather than hiding them with automatic shrinking. Then render the final PPTX:

   ```bash
   python3 /skills/weekly-skill/scripts/slide_pipeline.py render \
     --pptx /app/output/talk-v1.pptx \
     --out-dir /app/output/render-v1 \
     --run-record /app/output/render-v1.json \
     --case-id CASE_ID_FROM_CASE_JSON \
     --renderer auto --preview-engine auto --dpi 144 --timeout 120
   ```

   Rendering discovers LibreOffice or local PowerPoint COM and renders the **actual PDF pages** to one PNG per slide using PyMuPDF or Poppler. If no real renderer/preview tool is available, the command returns nonzero, records `render_failure`/`tool_failure`, and leaves any valid partial artifacts. Never rename an image to PDF or claim previews that were not produced.

   Open every `slide-*.png` and compare it with the final PPTX, plan, and original paper. Check all text edges, line breaks, fonts/glyphs, footers, figure/table numbers and units, image fidelity/aspect ratio, overlaps, notes, narrative timing, and evidence strength. Technical checks do not certify scientific or presentation quality. Revise into a new version and rerender after any correction.

7. **Finalize honestly.** Only after actual full-slide and source review may `--reviewed` be supplied:

   ```bash
   python3 /skills/weekly-skill/scripts/slide_pipeline.py finalize-result \
     --case /input/case.json --result /app/output/result.json \
     --run /app/output/build-v1.json --run /app/output/render-v1.json \
     --status complete --reviewed \
     --review-note "Identifies the actual pages and source-to-claim review performed"
   python3 /skills/weekly-skill/scripts/slide_pipeline.py check-result \
     --case /input/case.json --result /app/output/result.json \
     --output-root /app/output --report /app/output/result-check.json
   ```

   `complete` requires a matching build/render PPTX hash, verified quotes, no structural errors, actual PPTX/evidence map/audit/PDF/all page PNGs, resolved original contract fields, and review attestation. Otherwise use `--status partial` (or `failed` if no usable result) with specific missing-source, ambiguous-claim, layout, dependency, or render uncertainties. Preserve successful artifacts after later failures. Never invent sources, notes, software state, scores, or review outcomes.

`USAGE.md` contains the complete interface, methods, dependencies, fonts/template/export parameters, failure handling, synthetic non-official example, self-check, and maintenance procedure.
