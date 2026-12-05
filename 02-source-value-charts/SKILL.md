---
name: source-value-chart
description: Generate or revise source-traceable line, scatter, and bar charts from actual CSV/JSON tables. Use when a task requires exact cell-to-mark provenance with bidirectional indexes and reverse lookup, independent CSV/XLSX/JSON cell reread audits, layered editable SVG, reproducible data/style specs, missing-value and series/axis checks, legibility/contrast warnings, real PNG/PDF previews, source-preserving versions, or an /app/output/result.json that preserves the case contract. Does not choose statistical methods, infer missing values, or certify scientific correctness.
---

# Source Value Chart

Read `USAGE.md`, the actual `/input/case.json`, `/input/task.md`, every relevant source file, and the harness-provided `environment/resources.yaml` before drawing. The files—not filenames, domain labels, this Skill, or prior cases—are the factual basis. Never use the bundled synthetic example as case data.

## Required execution workflow

1. **Establish provenance and a valid partial.** Inventory real sheets/tables, columns, rows, units, missing tokens, supplied error bars/significance labels, requested panels, dimensions, fonts, colors, and output fields. Keep inputs read-only and hash them. Create `/app/work` and `/app/output`. Initialize `/app/output/result.json` immediately, preserving `case_id` and every original `output_contract` field:

   ```sh
   python3 /skills/weekly-skill/scripts/finalize_result.py \
     --case /input/case.json --output /app/output/result.json \
     --initialize-only --status partial --note "Initialized before extraction."
   ```

2. **Build a source-bound spec in `/app/work`.** Use `/skills/weekly-skill/examples/synthetic_spec.json` only as syntax guidance and `/skills/weekly-skill/schemas/chart-spec.schema.json` as the interface. Use explicit absolute paths or paths relative to the spec. Encode real values in CSV/JSON; do not type chart values into geometry. For a direct, position-preserving spreadsheet extraction, `data.origin` may identify the verified original file/sheet/cells; otherwise cite the extracted table and record extraction provenance without inventing original locators.

3. **Generate a new version.** The output directory must be new/empty. Default behavior requests both previews. Add `--self-audit` whenever a declared `data.origin` or other independent source verification is needed (strongly recommended for any spreadsheet extraction):

   ```sh
   python3 /skills/weekly-skill/scripts/source_value_chart.py \
     --spec /app/work/chart-v1.json --output /app/output/chart-v1 \
     --self-audit --export png pdf --exporter auto
   ```

   Expected editable/reproducible outputs are `chart.svg`, `mapping.json` (with `cell_to_marks`, `mark_to_cells`, and `cell_to_omissions`), `reproduce.json`, exact input snapshots under `data/`, and `run.json`. `--self-audit` additionally writes `source_audit.json` after rereading every ledger cell from the real CSV/XLSX/JSON file. `chart.png` and `chart.pdf` are present only when export and checks actually succeed. Exit 4 can still leave a valid SVG/mapping/run partial; exit 5 means the independent source reread failed. Inspect `run.json` rather than hiding the failure. Do not overwrite a prior version.

4. **Verify provenance independently, then inspect.** Review the `--self-audit` report, or run the standalone audit when it was not requested (report paths are never overwritten), and use reverse lookups as needed:

   ```sh
   python3 /skills/weekly-skill/scripts/source_value_chart.py \
     --command audit --mapping /app/output/chart-v1/mapping.json \
     --report /app/work/source_audit-review.json
   python3 /skills/weekly-skill/scripts/source_value_chart.py \
     --command lookup --mapping /app/output/chart-v1/mapping.json --cell C9 \
     --report /app/work/lookup-C9.json
   ```

   Audit exit 0 means every reread locator matched exactly or was numerically identical with a disclosed literal-format difference; exit 2 means inconsistencies, exit 3 missing/unreadable sources. A `fail` audit blocks `complete`. Then open the rendered PNG/PDF/SVG and compare against the real source and task. Use every `mapping.json` locator to audit raw values, precision, signs, units, scales, categories, missing rows, series order, colors/markers, supplied error magnitudes, and literal significance text. Check legend/category agreement, axis labels/units/ticks, multipanel labels, clipping/overlap, CJK glyphs, dimensions/DPI, fonts, RGB colors, and line widths. The script checks mechanics, not scientific/statistical validity, semantic color assignment, or visual quality; `legibility_geometry_and_contrast` warnings are estimates, not a visual pass. Missing source, ambiguous mapping, and tool/export failure must be reported distinctly.

5. **Revise reproducibly.** If anything changes, preserve the original source, spec, SVG, ledger, and run record; create `chart-v2` with a new spec/source hash and rerun the same script. For data-only changes, reuse the same mapping/spec structure against the new immutable data version—never manually move a mark. `reproduce.json` plus `data/` supports a clean rerun into another new directory.

6. **Finalize honestly.** Populate task-specific contract fields without deleting unknown fields. Only after actual preview and source-ledger inspection may `--reviewed` be used:

   ```sh
   python3 /skills/weekly-skill/scripts/finalize_result.py \
     --case /input/case.json --run /app/output/chart-v1/run.json \
     --audit /app/output/chart-v1/source_audit.json \
     --output /app/output/result.json --reviewed --status complete \
     --require-exports
   ```

   If any source is absent, mapping is unresolved, the source audit fails or belongs to a different ledger, required contract content is unavailable, or PNG/PDF export is unavailable/failed/unverified, use `--status partial` (or `failed` when no usable result exists), name the exact limitation in `--uncertainty` (and the change in `--note`), and retain all usable artifacts. Do not leave an original contract field null in a `complete` result: provide its real value or an explicit not-applicable explanation. `--reviewed` records inspection, not scientific approval. Never fabricate values, locators, exporter/tool state, fonts, checks, benchmark scores, or completion.

See `USAGE.md` for data layouts, locators, export parameters, dependencies/fonts, failure codes, self-checks, maintenance, and the explicitly synthetic minimal example.
