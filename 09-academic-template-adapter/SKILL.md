---
name: academic-template-adapter
description: Adapt an entire editable academic PPTX to an actual PowerPoint template, or create from that template, with verified master/layout/placeholder/theme/footer/slide-size inheritance, documented slide-to-layout mapping, source-bound claims and figure/table numbering, stable slide/shape IDs, hash preconditions, original versions, whole-deck audits, and real PDF/page-PNG rendering. Use when an actual template and research sources are supplied, with a starting deck when adaptation is required. Do not use for simulated templates, decorative repainting, invented research or scores, unsupported claims, unreadable shrink-to-fit, scientific/aesthetic certification, or fabricated fonts/render/review state.
---

# Academic template adapter

Read `USAGE.md` before acting. The evaluator installs this package at `/skills/weekly-skill`; elsewhere substitute the copied Skill root. Bundled examples are **synthetic, non-official interface fixtures**, never research evidence or prepared answers.

## Required execution sequence

1. **Read actual inputs and save a valid partial immediately.** Read `/input/case.json`, `/input/task.md`, all relevant research files, and the harness-exposed `environment/resources.yaml`. Identify the actual editable template and actual starting deck from the case; never infer their contents from filenames. Work under `/app/work`, deliver under `/app/output`, use explicit paths, do not modify inputs, and do not use network or undeclared machine-specific resources.

   ```bash
   mkdir -p /app/work /app/output
   python3 /skills/weekly-skill/scripts/template_adapter.py init-result \
     --case /input/case.json --task /input/task.md --output /app/output/result.json
   python3 /skills/weekly-skill/scripts/template_adapter.py detect \
     --output /app/work/software.json
   ```

   Preserve `case_id`, the verbatim `output_contract`, and every original contract field. Null fields remain in `placeholder_fields` until real values exist. Save partial state after each successful stage; distinguish `missing_template`, `missing_source`, `ambiguous_claim`, `layout_issue`, `font_risk`, `contract_issue`, `tool_failure`, and `render_failure`.

2. **Inspect the real package and sources.** Set `ACTUAL_TEMPLATE` and, for adaptation, `ACTUAL_STARTING_DECK` from the input inventory. Inspect both when both exist. Record source/template SHA-256 values, slide size, masters, layouts, placeholder signatures, themes, footers, notes, media, stable presentation/shape IDs, and per-slide/per-shape hashes. Never substitute a default deck painted to resemble the template.

   ```bash
   python3 /skills/weekly-skill/scripts/template_adapter.py inspect \
     --pptx "$ACTUAL_TEMPLATE" --output /app/work/template-inspection.json
   python3 /skills/weekly-skill/scripts/template_adapter.py inspect \
     --pptx "$ACTUAL_STARTING_DECK" --output /app/work/starting-inspection.json
   ```

3. **Plan every source slide and its evidence.** Write `/app/work/plan-v1.json` following `schema/adaptation_plan.schema.json` and `USAGE.md`. Copy file hashes and required `base_preconditions` from the actual inspections. Map every source slide to an existing target layout with a recorded rationale; unlisted slides are content-retained, auto-mapped during cross-template import, and explicitly reported as lacking new plan-level evidence. Preserve source text/notes/media and stable IDs. Do not silently drop slides or rewrite scientific claims, numbers, units, figure/table numbers, or wording strength. Link every new factual title/bullet/caption to a contiguous source quote and exact locator. Resolve conflicts with a documented readable alternative and uncertainty, never concealment.

4. **Validate and build a new version from the actual baseline.** Prefer theme inheritance; normalize explicit old-theme residuals without shrinking below plan floors or stretching images. Use `contain` by default; `crop` needs a reason. The builder preserves actual master/layout/theme parts, relationship IDs, and unaddressed content, and audits every page.

   ```bash
   python3 /skills/weekly-skill/scripts/template_adapter.py validate \
     --plan /app/work/plan-v1.json --root /input \
     --output /app/work/validation-v1.json --verify-quotes --strict
   python3 /skills/weekly-skill/scripts/template_adapter.py build \
     --plan /app/work/plan-v1.json --root /input \
     --output /app/output/adapted-v1.pptx \
     --evidence-map /app/output/evidence-map-v1.json \
     --audit /app/output/structural-audit-v1.json \
     --run-record /app/output/build-v1.json \
     --original-copy /app/output/starting-original-v1.pptx \
     --verify-quotes --strict
   ```

   For `mode=create`, omit `--original-copy`; the template's sample slides are removed while its actual masters/layouts/themes remain. For `mode=adapt`, the original copy is mandatory. Outputs must be new: inspect the accepted base, write a new plan with fresh preconditions, and use `v2`, never overwrite history. A failed audit leaves valid partial artifacts and returns nonzero; resolve findings or retain an honest partial.

5. **Render the exact final PPTX and inspect every page.** A successful build is not render certification. Export a real PDF and one PNG per page using detected Office tools:

   ```bash
   python3 /skills/weekly-skill/scripts/template_adapter.py render \
     --pptx /app/output/adapted-v1.pptx --out-dir /app/output/render-v1 \
     --run-record /app/output/render-v1.json --case-id CASE_ID_FROM_CASE_JSON \
     --renderer auto --preview-engine auto --dpi 144 --timeout 120
   ```

   Open every `slide-*.png`; compare against the actual template, starting deck, sources, and evidence map. Check every inheritance relation, text edge, overflow/clipping, glyphs/font substitution, footer/page number, old-theme residual, image aspect/crop, figure/table number, notes, and retained content. Technical checks do not certify science or aesthetics. If a renderer fails, preserve its run record and valid PPTX/map/audit, report `render_failure`/`tool_failure`, and do not invent a PDF or preview.

6. **Finalize only with evidence.** Use `--reviewed` only after genuinely opening every final rendered page and checking source/inheritance relations.

   ```bash
   python3 /skills/weekly-skill/scripts/template_adapter.py finalize-result \
     --case /input/case.json --result /app/output/result.json \
     --run /app/output/build-v1.json --run /app/output/render-v1.json \
     --status complete --reviewed \
     --review-note "Identify the actual pages, sources, retention, and inheritance checks performed"
   python3 /skills/weekly-skill/scripts/template_adapter.py check-result \
     --case /input/case.json --result /app/output/result.json \
     --output-root /app/output --report /app/output/result-check.json
   ```

   `complete` requires matching final build/render PPTX hashes, verified evidence, clean structural audit, actual editable PPTX/map/audit/PDF/all page PNGs, original version for adaptation, all contract fields, and real review. Otherwise finalize `partial` (or `failed` when no usable result exists) with specific uncertainties and all valid partial artifacts.

`USAGE.md` contains triggers/non-triggers, full schema and methods, dependencies/versions, fonts/template/export parameters, failure recovery, limitations, a synthetic minimal example, self-checks, and maintenance rules.
