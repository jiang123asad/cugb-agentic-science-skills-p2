---
name: audience-centered-talks
description: >-
  Organize supplied research material into fixed-goal, fixed-audience, fixed-time, exact-slide-count academic talks for group meetings, proposals, defenses, or reviews. Build one-source-supported-claim-per-slide narratives with visible evidence strength and exact locators, non-duplicative timed speaker notes, source-bound anticipated Q&A and backup pointers, template-preserving editable PPTX creation or adaptation, structural audits, and real PDF/page-PNG previews gated by a per-page review record. Use for audience-centered talk planning or evidence-bound deck adaptation, not literature reviews, manuscript writing, new scientific figure design, unsupported claims, or fabricated render/review state.
---

# Audience-centered talks

Read `USAGE.md` before acting. At runtime read `/input/case.json`, `/input/task.md`, every relevant supplied research source, the actual template and starting deck when required, and the harness-exposed `environment/resources.yaml`. Actual inputs are the only factual basis. The bundled example is synthetic and is never case material or an official answer.

## Required execution sequence

1. **Inventory inputs and save an honest partial immediately.** Create `/app/work` and `/app/output`; do not alter inputs. Use the actual resources path exposed by the harness rather than searching from an assumed cwd:

   ```bash
   python3 /skills/weekly-skill/scripts/talk_pipeline.py init-result \
     --case /input/case.json --task /input/task.md \
     --resources /actual/harness-path/environment/resources.yaml \
     --output /app/output/result.json
   ```

   Preserve the exact `case_id`, verbatim `output_contract`, and every original contract field. Null fields stay listed in `placeholder_fields` until real artifacts exist. If the resources file or required material is absent, record that specific limitation; never infer tool or source state.

2. **Extract a source inventory and make the report contract explicit.** Read actual pages, captions, tables, equations, citations, methods, results, and limitations. Record source paths and SHA-256 hashes. Derive from `/input/task.md` the talk type (`group_meeting`, `proposal`, `defense`, or `review`), report goal, desired audience action, audience prior knowledge/priorities/concerns, exact slide count, total seconds, and Q&A reserve. Do not infer scientific facts from filenames or domain labels.

3. **Reconstruct the narrative rather than copying document order.** In `/app/work/plan-v1.json`, follow `schema/talk_plan.schema.json` and `USAGE.md`. Define `report_goal`, structured `audience`, and `narrative.ordering_rationale`, `adaptation_summary`, `selection_rationale`, and `priority_stages` before layout. Adapt emphasis—not facts—to the talk type:
   - group meeting: progress/method, controls, current evidence, risks, and next discussion;
   - proposal: question/gap, feasibility of planned method, preliminary evidence only when supplied, and explicit risks;
   - defense: contribution, controls, results, innovation only when supported, and boundaries;
   - review: conclusion, strength/consistency of evidence, alternative explanations, and limitations.

   Give every modified slide exactly one page-level `claim`, an `audience_purpose`, a stage, a positive integer `time_seconds`, direct evidence, and a transition. The claim becomes the native title: outside the `title` stage it must be a specific source-bounded assertion, never a bare paper-section label such as `Methods` or `Results` (the validator raises `E_ACTION_TITLE`). Sum modified-slide seconds plus `reserved_qa_seconds` to the exact slot. Keep stages in question → gap → method → progress/result → innovation → limitation → conclusion order as applicable; put source-bound `other` backup material last. Fixed slide count includes retained and appended slides.

4. **Bind all displayed content and Q&A to exact evidence.** Every claim, bullet, source image, figure/table/formula/citation, and anticipated answer needs a contiguous source quote, source ID/hash, exact locator, and epistemic strength. PDF locators require a 1-based `pdf_page`; UTF-8 text locators require `lines`. Include section plus paragraph/panel/figure/table/equation/data-cell/citation identifiers as applicable. Give each evidence object a concise `short_citation`; the builder places it with the claim strength in a visible native-text evidence band. Keep at least one limitation stage visible. Never upgrade “suggested” to “demonstrated,” change units/conditions, or use related-work evidence as the study's result.

   Each `anticipated_qa` entry needs a concise answer, caveat, `answer_strength`, and `evidence_refs` in `slide_id/evidence_id` form. A `backup_slide_ids` pointer is valid only when that slide contributes one of the answer's evidence references. If evidence does not exist, state the uncertainty instead of preparing an answer or backup pointer.

   Speaker notes must contain `audience_cue`, substantive `talk_track`, `transition`, and `caveats`. The builder adds the planned seconds, Q&A keys, and evidence-map key. Notes must explain and connect, not duplicate visible text; planned allocation is not measured delivery time.

5. **Inspect the actual baseline and validate before building.** Use actual paths discovered from inputs:

   ```bash
   python3 /skills/weekly-skill/scripts/talk_pipeline.py inspect \
     --pptx "$TEMPLATE_OR_STARTING_DECK" \
     --output /app/work/baseline-inspection.json
   python3 /skills/weekly-skill/scripts/talk_pipeline.py validate-plan \
     --plan /app/work/plan-v1.json --root /input \
     --output /app/work/plan-v1-validation.json \
     --evidence-map /app/work/plan-v1-evidence-draft.json \
     --verify-quotes --strict
   ```

   Select real layouts from **every** master in the baseline. `layout` accepts an exact case-sensitive layout name or an exact package partname (for example `ppt/slideLayouts/slideLayout7.xml`, reported by `inspect`). If a name occurs on several masters, the validator warns (`W_LAYOUT_AMBIGUOUS`) and the builder refuses the ambiguous name; use the partname. Respect slide dimensions, master/layout/theme, footer/date/slide-number fields, and placeholder geometry. Source visuals must be real supplied images with path/hash, figure/table/data-cell evidence, alt text, caption, and explicit inch bounds. Only contain-fit source rasters are accepted; no generated charts, decorative substitutes, or unsupported redraws.

6. **Build a new editable version and both maps.** For `mode=create`, supply `template_path`; template sample slides are removed while master/layout/theme parts remain. For `mode=adapt`, supply `starting_deck_path`, original-slide target numbers, and an original copy:

   ```bash
   python3 /skills/weekly-skill/scripts/talk_pipeline.py build \
     --plan /app/work/plan-v1.json --root /input \
     --output /app/output/talk-v1.pptx \
     --evidence-map /app/output/evidence-map-v1.json \
     --qa-map /app/output/qa-map-v1.json \
     --audit /app/output/structural-audit-v1.json \
     --run-record /app/output/build-v1.json \
     --verify-quotes --strict
   ```

   Adapt additionally requires `--original-copy /app/output/starting-deck-original-v1.pptx`. Preserve the original and every unlisted slide. Outputs must be new; after any correction build `v2`, never overwrite evidence. Native placeholders/text/pictures, visible evidence bands, and actual notes placeholders remain editable. See `USAGE.md` for adaptation semantics and limits.

7. **Audit, really render, and inspect every page.** Resolve source, narrative, timing, bounds, and overflow issues rather than hiding them:

   ```bash
   python3 /skills/weekly-skill/scripts/talk_pipeline.py render \
     --pptx /app/output/talk-v1.pptx \
     --out-dir /app/output/render-v1 \
     --run-record /app/output/render-v1.json \
     --case-id CASE_ID_FROM_CASE_JSON \
     --renderer auto --preview-engine auto --dpi 144 --timeout 120
   ```

   Rendering detects LibreOffice or local PowerPoint COM and renders the actual exported PDF to one PNG per page using PyMuPDF or Poppler. Missing/failed tools produce nonzero actionable errors and honest run records; never rename images or claim nonexistent previews.

   Open every `slide-*.png`; compare the final PPTX, plan, Q&A map, and original sources. Review narrative fit, one-claim focus, order/transitions, evidence strength, limitations, values/units/conditions, figure/table/equation/citation identity, notes, fonts/glyphs, footers, clipping/overlap, and source-image aspect ratio. Technical checks never certify science or talk quality. Rerender a new version after every correction.

   Record what you actually saw in `/app/output/page-review-v1.json`: one ordered entry per final slide with `slide`, `status` (`pass`/`fail`/`unknown`), page-specific `observations`, and exactly the checks `audience_time`, `claims_sources`, `notes`, `layout_text`, `images_fonts`, `export_consistency` (each `pass`/`fail`/`unknown`/`not_applicable`). `audience_time` confirms the page still serves the fixed audience and fits its planned seconds; `claims_sources` confirms the rendered claim/citation/figure identity against the original source. A `pass` status is invalid while any check is unresolved. Do not copy a template review or mark pages you did not open.

8. **Finalize honestly.** Only after actual full-slide and source review may `--reviewed` be supplied, and `complete` additionally requires `--page-review` with the real per-page record:

   ```bash
   python3 /skills/weekly-skill/scripts/talk_pipeline.py finalize-result \
     --case /input/case.json --result /app/output/result.json \
     --run /app/output/build-v1.json --run /app/output/render-v1.json \
     --status complete --reviewed --page-review /app/output/page-review-v1.json \
     --review-note "Identify the actual final pages and source-to-claim/Q&A review performed"
   python3 /skills/weekly-skill/scripts/talk_pipeline.py check-result \
     --case /input/case.json --result /app/output/result.json \
     --output-root /app/output --report /app/output/result-check.json
   ```

   `complete` requires matching final build/render PPTX hashes, verified quotes, no structural errors, actual PPTX/evidence map/Q&A map/audit/PDF/all page PNGs, resolved original contract fields, genuine review attestation, and a valid all-`pass` per-page review record (a bare `--reviewed` attestation is capped to `partial`). Otherwise use `--status partial` (or `failed` if no usable result) with separate `missing_source`, `ambiguous_claim`, `tool_failure`, `render_failure`, layout/font, or contract uncertainties. Preserve successful artifacts after later failures. Never invent sources, references, timing, software state, review outcomes, or scores.

`USAGE.md` contains the complete invocation, schema, methods, dependencies and tested versions, fonts/template/export settings, limitations, failure handling, self-check, maintenance, and a clearly synthetic non-official example.
