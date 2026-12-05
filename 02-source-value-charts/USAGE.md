# SOURCE VALUE CHART — Usage, Method, Limits, and Self-Check

**Skill name:** `source-value-chart`  
**Skill version:** 1.1.0 (report the hash of `scripts/source_value_chart.py` when version prose and the actual script differ)
**Scope:** deterministic, source-traceable creation/revision of line, scatter, and bar scientific charts from real CSV/JSON tables, with native editable SVG, machine-readable provenance, honest previews, and contract-preserving result assembly.  
**Out of scope:** selecting statistical methods, computing statistics, deciding what an error bar or significance mark means, scientific/domain validation, or certifying publication suitability.

---

## 1. Non-negotiable execution rules

1. **Read the actual case and sources.** Open `/input/case.json`, `/input/task.md`, all referenced/attached source files, and the harness-provided `environment/resources.yaml`. Resolve the actual absolute resources file rather than assuming its location or contents. A domain name, case title, or this Skill never supplies data.
2. **Do not alter inputs.** Read sources read-only. Record SHA-256 and byte counts before transformation. Keep any conversion output in `/app/work` or a new version directory and disclose it.
3. **Distinguish three conditions explicitly:**
   - missing source: expected file/sheet/table/row/column/task artifact does not exist;
   - ambiguity: more than one plausible column/table/panel/layout/locator exists and no explicit choice was given;
   - tool/export failure or unavailability: rendering/validation failed or no supported exporter/font checker was available.
   Do not collapse these into a generic “error” or solve them by guessing.
4. **Never fabricate** values, cell locators, category names, series order, colors, significance/error-bar meaning, fonts, exporter state, benchmark scores, or `complete` status. Missing, unknown, and not-assessed must remain explicit.
5. **Save valid partials early.** Initialize `result.json` before long work and improve it incrementally.
6. **A mark or label without a real locator is not acceptable.** If a required chart element cannot be mapped to an actual source field or an explicit spec string, produce a partial and state what is missing.
7. **No bitmap-only delivery.** Layered native SVG plus its mapping is the minimum. PNG/PDF are previews/additional exports, not replacements.

## 2. Files in this Skill

| File | Purpose |
|---|---|
| `SKILL.md` | Minimal executable agent workflow; only `name`/`description` frontmatter. |
| `USAGE.md` | This full method, interface, limits, dependencies, failure handling, and maintenance guide. |
| `GITHUB_URL.txt` | Public GitHub directory for this competition Skill. |
| `scripts/source_value_chart.py` | Standard-library chart generator, validation, ledger writer with bidirectional indexes, snapshotter, optional exporter/checker, independent CSV/XLSX/JSON source reread audit, and reverse lookup. |
| `scripts/finalize_result.py` | Early partial initialization, audit-gated final contract-preserving result verification (plain field and JSON-Schema object contracts). |
| `schemas/chart-spec.schema.json` | Optional machine-readable interface for the chart JSON. Runtime uses built-in semantic checks; an external validator, if installed, can additionally validate it. |
| `schemas/mapping-ledger.schema.json` | Optional machine-readable interface for `mapping.json`; not required to execute. |
| `examples/synthetic_spec.json` | Clearly labelled non-official synthetic example. It is **not** data, an answer, or a template for assumed units. |
| `examples/synthetic_data.csv` | Invented values paired with the synthetic example. |

There is deliberately no binary, symlink, rendered package output, hidden test, or prepared case answer in this Skill. `GITHUB_URL.txt` contains the current public directory URL.

## 3. Runtime interface

The installed Skill root is `/skills/weekly-skill`. Use absolute paths; commands do not depend on the current working directory.

### 3.1 Chart generation

```sh
python3 /skills/weekly-skill/scripts/source_value_chart.py \
  --spec /app/work/chart-v1.json \
  --output /app/output/chart-v1 \
  --export png pdf --exporter auto
```

- `--spec`: explicit chart JSON path. Relative `data.path` values resolve against the **spec file directory**, not the current directory.
- `--output`: a new or empty version directory. Existing non-empty output is refused to protect versions; create `chart-v2`, `chart-v3`, etc. On failure the directory may contain only `failure.json` plus, if it had been reached, usable chart outputs.
- `--export png pdf`: default. Use only what the task actually allows. PNG/PDF are still expected for challenge previews; omitting them is disclosed and does not permit `complete` final status.
- `--exporter auto|inkscape|rsvg-convert|cairosvg|pymupdf|none`: only detected tools are used. `auto` checks command-line Inkscape, rsvg-convert, CairoSVG, then importable PyMuPDF/fitz. `none` explicitly skips previews and is reflected in limits/status. The default is preferable; let `run.json` say `partial` if no tool exists.
- `--export-timeout`: per-export subprocess timeout, default 60 s.
- `--self-audit`: after writing `mapping.json`, independently reread every ledger locator from the actual CSV/XLSX/JSON files, verify frozen SHA-256 values, and write `source_audit.json`. Recommended for every declared `data.origin` and for final delivery verification. A `fail` audit leaves usable artifacts but forces `run.json.status="partial"` and exit 5.
- `--command generate|audit|lookup`: `generate` is the default described above. `audit` and `lookup` require `--mapping <mapping.json>` and accept `--report <new.json>`; neither modifies the source or ledger, and an existing report path is refused.

Successful requested scope writes:

- `chart.svg` — layered native SVG, editable `<text>`, stable panel/series/mark IDs, no `<image>`;
- `mapping.json` — every drawn mark and every missing-value omission with exact locators/raw tokens/values and geometry, plus regenerated `cell_to_marks`, `mark_to_cells`, and `cell_to_omissions` indexes;
- `source_audit.json` — only with `--self-audit` or a standalone `--command audit --report`; per-locator reread outcomes, counts, source hashes, issues, and explicit limits;
- `reproduce.json` — spec snapshot whose `data.path` points to exact copied sources under `data/`;
- `data/source-NN.ext` — byte-for-byte parsed-source snapshots used to redraw; verified `data.origin` original files are also copied as byte-for-byte `data/original-NN.ext` snapshots and referenced locally by `reproduce.json`;
- `run.json` — status, hashes, checks, warnings, uncertainty, changes, export commands/results;
- `chart.png`/`chart.pdf` — only actual exports, with recorded tool, command, SHA-256, size, dimension/DPI/PDF checks;
- `failure.json` — on validation/source/internal failure, including when usable partial chart artifacts were already written.

Exit codes are deliberately non-zero and actionable:

| Code | Meaning | Do this |
|---|---|---|
| 0 | Requested scope completed, including all requested export checks. | Still perform human/agent visual and source review. |
| 2 | Invalid/ambiguous input or internal chart-generation defect (`failure.json` has `invalid_input` or `internal_error`). | Read the exact file/cell/path message; fix spec/source reference or report ambiguity; never invent a value. |
| 3 | Missing source file/declared origin (`missing_source`). | Verify actual file/sheet/table, extract if a resource exists, or report missing source. |
| 4 | Chart/SVG/ledger/run are written but one or more requested exports are unavailable, failed, or did not pass checks. | Inspect `run.exports`; try a real available exporter from `environment/resources.yaml` or report partial. |
| 5 | `--self-audit` found source-reread errors (for example wrong origin offsets, changed sources, or mismatched literals). Artifacts remain usable as a partial. | Read `source_audit.json`; correct the provenance/spec and regenerate a new version. Never edit the ledger to agree with a guess. |
| 10 | Unexpected internal defect; `failure.json` is written when possible. | Preserve command/spec/output and use a partial; do not claim completion. |

### 3.1a Independent source reread audit

```sh
python3 /skills/weekly-skill/scripts/source_value_chart.py \
  --command audit --mapping /app/output/chart-v1/mapping.json \
  --report /app/output/chart-v1/source_audit.json
```

The audit rereads stored literals from the actual files named by the ledger (CSV logical A1 cells, XLSX worksheet cells including shared/inline/numeric/cached values, JSON pointers), checks frozen source SHA-256 values, and reports exact matches, decimal-equivalent literal differences (for example XLSX `1.5` versus extracted `1.50`), blank/missing representations, zeros, non-finite literals, mismatches, and unreadable/missing files. With a declared `data.origin`, both the original cell and the extracted cell are checked, so a wrong `header_row`/`first_column`/sheet or a non-position-preserving extraction is detected instead of being trusted. `origin_offset_suspected` is added when most declared-origin cells disagree. Spec-authored series labels are reviewed in the spec, not treated as table cells.

Audit exit codes: `0` no errors (warnings allowed and disclosed); `2` inconsistencies such as raw-literal mismatches or changed source hashes; `3` missing/unreadable sources. `audit_schema` is `source-value-chart-source-audit-1.0`. The audit proves locator/literal agreement only; it does not infer Excel display formats/dates, choose units, or establish scientific validity.

### 3.1b Bidirectional indexes and reverse lookup

`mapping.json` contains three indexes generated from the same locators as the marks (never curated separately): `cell_to_marks`, `mark_to_cells`, and `cell_to_omissions`. Keys are `file|sheet-or--|cell`; omissions receive deterministic `omission-NNNN` IDs. Examples:

```sh
# Cell to every mark/omission that uses it (A1 shorthand or a full index key).
python3 /skills/weekly-skill/scripts/source_value_chart.py \
  --command lookup --mapping /app/output/chart-v1/mapping.json --cell C9 \
  --report /app/work/lookup-C9.json
# Mark to its exact cells/raw values; --row 9 and --file /path/source.csv are also supported.
python3 /skills/weekly-skill/scripts/source_value_chart.py \
  --command lookup --mapping /app/output/chart-v1/mapping.json \
  --mark panel-01-series-treated-r000009-point --report /app/work/lookup-mark.json
```

Lookup exit codes: `0` at least one match, `2` no match or invalid query. Use it to answer "where did this mark come from?" and "what else uses this cell?" during source review and revision locality checks.

### 3.2 Result initialization/finalization

Valid early partial:

```sh
python3 /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json \
  --output /app/output/result.json \
  --initialize-only --status partial \
  --note "Initialized before extraction."
```

Finalization after charting:

```sh
python3 /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json \
  --output /app/output/result.json \
  --run /app/output/chart-v1/run.json \
  --audit /app/output/chart-v1/source_audit.json \
  --status complete --reviewed --require-exports
```

`finalize_result.py`:

- preserves the actual `case_id`;
- preserves and rewrites `output_contract` verbatim, and creates every field name it lists (dictionary key, list/descriptor `field`/`name`/`key`, or a JSON-Schema `{"type":"object","properties":{...}}` contract). JSON-Schema object/array shapes are instantiated and explicit `const`/`default` values are honored, but unknown scalars remain null so placeholders cannot pass as results;
- accepts `--audit <source_audit.json>`: verifies its schema, records it as a `source_reread_audit` artifact/check, requires it to reference the same `mapping.json` hash as `--run`, and caps `complete` to `partial` on a failed audit or a ledger mismatch. Contract fields named `source_audit`, `audit_report`, or `source_reread_audit` are bound only to this verified report;
- never discards existing result content;
- caps `complete` to `partial` when an original contract field is still null; populate each field with an actual result or an explicit not-applicable explanation rather than leaving an unexplained placeholder;
- adds/updates honest `status`, `artifacts`, `sources`, `uncertainty`, `changes`, and a `source_value_chart` object with checks/exports/warnings/notes;
- verifies each run artifact’s existence and SHA-256;
- when a contract field is null, binds common names such as `editable_svg`, `png_preview`, `pdf_preview`, `mapping_ledger`, and `reproduce_spec` only to verified run artifacts; it never overwrites an agent value or invents a missing export;
- requires `png` and `pdf` actually `exported` before it will retain `complete`; without `--require-exports` it still caps status to `partial`;
- treats `--reviewed` as an agent attestation that the rendered preview and source-to-mark ledger were actually inspected; it is not a scientific/statistical certification;
- allows explicit `--status partial|failed` and repeated `--note` strings for change/operational history, plus `--uncertainty` strings for persistent current limitations. Initialization notes remain in `changes`, not stale `uncertainty`; use `--uncertainty` for unresolved missing sources, ambiguity, export failures, or other limitations that must survive finalization.

Exit codes: `0` result written and verification passed; `2` missing/invalid case/run/result/audit or an unsafe flag; `5` result written but a declared artifact is missing/changed, a required contract field is absent, a supplied audit fails or belongs to a different ledger, or a `complete` result still has unresolved null contract fields (status is partial); `6` `--require-exports` found missing/unsuccessful PNG or PDF (result status is partial). Rerunning is idempotent: existing fields are retained, repeated identical source/artifact/check entries are deduplicated.

## 4. Spec and data method

### 4.1 Required source facts to encode

Before writing a spec, establish from the actual table and task:

- exact file path, sheet/table, columns, physical/logical rows, header row;
- exact category, series, x, y, error-magnitude, and supplied label tokens, including case/spacing and original order;
- decimal precision/sign/exponent as written; a token like `1.00` must not become the claim that the source stored `1`;
- explicit missing convention (`""`, `NA`, etc. via `missing_tokens`); missing is never converted to zero;
- units, axis scales, supplied tick labels, supplied range, panel labels/order, dimensions, colors, markers, line weights, fonts, and significance/error-bar definitions. The renderer does not convert units, choose error models, calculate new labels, or reorder silently.

### 4.2 Chart types and layouts

Numeric configuration fields may be JSON numbers or decimal strings; use strings for exact axis/tick precision. `reproduce.json` intentionally serializes numeric configuration as decimal strings to preserve the parsed lexemes and remains accepted by the same script.

`panels[].type` supports `line`, `scatter`, and `bar`. Each panel has its own immutable `data`, axes, and ordered `series`. A multipanel figure requires every panel `label`, and labels must be unique. Supported layout properties include global `title`, `canvas`, `style`, `layout.columns`, panel padding, legend visibility, and grid visibility. Rendering order is background, title, panel label/title, legend, grid, axes, ticks, axis labels, error bars, data marks, annotations.

- `line`: numeric or categorical x; adjacent valid source rows connect. Missing x/y breaks a segment rather than bridging.
- `scatter`: numeric x, visible marker; row order is retained unless `x.order="ascending"` is explicitly requested.
- `bar`: categorical x and linear y including a zero baseline. Duplicate category/series pairs are rejected. Series bars are grouped in spec order.
- x scale/category/order and y scale/range are explicit or derived only by documented deterministic rules. Log axes require positive values/endpoints; automatic log ticks are powers of 10 and require at least two in-range decades unless explicit ticks are supplied.
- `category_order`, when used, must include every observed category exactly once. Default category ticks show every category; explicit category ticks may be an ordered subset for legibility, but unknown/duplicate category names fail. Every category remains in the ledger, and the agent must inspect whether hiding a tick is acceptable.
- Explicit `min`/`max`/`ticks` are used as supplied. Automatic linear domains include supplied error-bar endpoints and, for bars, zero; optional padding is visible in `mapping.json`.
- Axis labels use the exact `label`, optionally displayed with the exact `(unit)` if `unit` is present. No implicit scale prefix/unit conversion is applied.

### 4.3 Series, colors, markers, error bars, labels

`series` is an explicit array. Its order is the draw/legend order and is recorded. Long format uses `series_column` plus per-series exact `match`; every observed series value must map to exactly one series. Wide format omits `series_column` and gives each series its own `y_column` (and optional `x_column`). Exact `filters` may select rows before mapping; omitted source rows otherwise fail rather than disappearing.

Each series requires a stable `id`, real label, explicit six-digit RGB `color`, and explicit marker (`circle`, `square`, `triangle`, `diamond`, `cross`, `x`, `none`; scatter forbids `none`). For bars the ledger’s `mark_shape` is `bar`, and the legend uses a square swatch in the same color; `marker` remains recorded for semantic review.

Error entries are **supplied magnitudes** with `mode: "magnitude"` and either one symmetric `column` or `lower_column`/`upper_column`. The renderer draws lower/upper offsets as supplied and stores the exact raw tokens. It does not calculate confidence intervals, convert standard deviations/errors to intervals, assume independence, or interpret significance. Negative magnitudes fail. A missing error value retains the point, omits only the error bar, and records a warning.

`significance_column` text is reproduced literally from the source (including `*`, `†`, Unicode, and spacing) at the point/bar error top. It is labelled `supplied_significance_label` and `interpretation: "not assessed"`. It is never inferred, normalized, or used as a statistical claim.

### 4.4 Source locators and precision

`mapping.json` locator fields always include `file`, `sheet`, `table`, `row`, `column`, `cell`, `raw`, `value`, and `missing`.

- CSV: `row` is the 1-based logical CSV record including header row 1; `cell` is A1-style from the logical row; `physical_line_end` discloses multiline-field handling. For a directly position-preserving extraction, a verified `data.origin.file/sheet/header_row/first_column` makes `file/sheet/cell` point at the original position while `extracted_file/extracted_cell` points at the extraction. Origin is provenance supplied by verified evidence, not a parser guarantee: never set it after reordering, partial export, styling changes that alter cell positions, or uncertain column/row offsets.
- JSON: `row` is the 1-based index in the selected array and `cell` is an RFC 6901 JSON pointer such as `/rows/0/y`.
- Series labels cite the spec pointer. Series categories cite actual series-column cells. Every line segment maps four x/y endpoints; every point, bar, error bar, and supplied label maps its source roles.
- Numeric `raw` preserves the source token; numeric `value` is a canonical decimal string (for example raw `1.00`, value `"1"`). Both, plus exact SVG geometry strings, are in the ledger. Decimal arithmetic is used for coordinates; no source mark value is silently rounded.

### 4.5 Determinism and reproduction

For identical spec/source bytes, tool version, and requested scope, SVG and mapping geometry are deterministic. Every generation performs a second independent in-memory render and compares SVG bytes plus every mark ID/geometry (`deterministic_rerender`); a mismatch aborts rather than delivering a nondeterministic chart. `run.json` records Python/platform versions and file hashes but no timestamp. `reproduce.json` + `data/` can be rerun with:

```sh
python3 /skills/weekly-skill/scripts/source_value_chart.py \
  --spec /app/output/chart-v1/reproduce.json \
  --output /app/output/chart-v1-reproduction-check \
  --export png pdf --exporter auto
```

Compare `chart.svg` ignoring only the expected `data-spec-sha256` of the snapshot, compare mark IDs/geometry/source roles/raw values in `mapping.json`, and inspect the new preview. The reproduction check is another version directory; it does not overwrite v1 and is not a formal hidden answer.

## 5. Mechanical checks and human/agent review

`source_value_chart.py` records pass/fail/unknown/not-assessed for:

- XML validity, unique IDs, expected viewBox, no embedded raster image;
- explicit editable text font properties, positive stroke widths;
- `deterministic_rerender`: a second independent render must be byte-identical with identical mark IDs/geometry;
- all drawn marks carrying source locators; missing-value omissions counted and disclosed; bidirectional indexes regenerated from those locators;
- `legibility_geometry_and_contrast`: deterministic estimated text-box overflow, tick/legend collision, minimum font size, and series/background contrast screen. Warnings are estimates and require preview inspection, not silent acceptance;
- `source_reread_audit` when requested: independent cell reread results and frozen hash verification; `fail` blocks completion;
- spec series order/colors/markers equality (mechanical, not semantic correctness);
- requested export file signature, size/hash, PNG dimensions, chunk boundaries/CRCs/IDAT/IEND and pHYs DPI metadata, PDF header/EOF/page/MediaBox dimensions, and `pdffonts` embedding when available;
- RGB hex/background usage; export color space remains **unknown** unless independently verified;
- font availability only when `fc-match` exists; otherwise unknown;
- scientific/statistical correctness: **not assessed**; visual overlap/glyph/source mapping: **required agent inspection**.

After export, actually open the PNG/PDF/SVG and check:

1. title, panel labels, series labels, axis labels/units, tick values and ranges, category order;
2. each audited mark against `mapping.json` and the original cell (spot-check at minimum extremes, negatives, zeros, missing rows, all errors/significance, and every series/panel);
3. legend/color/marker-to-series agreement and exact ordering;
4. clipping, label overlap, long labels, CJK/special glyph boxes, DPI/size, background, minimum line visibility, and task-required style;
5. that no requested value/label/unit is absent or changed;
6. all `warnings` and the meaning of unknown checks.

Then populate task fields and finalize. `--reviewed` must be omitted until this inspection is truly done. If reviewers later find an issue, preserve the bad version and create a corrected new version with a change record rather than editing history.

## 6. Data/style edits and version preservation

- Preserve every original input, prior `chart.svg`, `mapping.json`, `reproduce.json`, `data/`, `run.json`, and `result.json` state.
- Create a new output directory per version; the generator refuses an existing non-empty directory.
- For data changes, copy the new immutable data version, change only its path/hash/version reference in a copied spec, and rerun the same script. Do not redraw manually or reuse a stale ledger. Re-run the source audit on the new ledger (it detects changed source hashes and raw-literal drift) and use `--command lookup --cell/--mark` to confirm that only the intended cells and their dependent marks changed.
- For style/layout/label edits, copy and change the spec; rerun.
- Record `operation`, old/new spec/source SHA-256 hashes, reason, and who/what approved ambiguous choices in `result.json` changes/notes.
- If the task explicitly asks for a direct image edit, first establish whether an editable source exists. If not, produce a reproducible vector reconstruction mapped to actual values, or honestly state that the source cannot be recovered; do not invent points from pixels and do not deliver a bitmap-only patch as an editable result.

## 7. Dependencies, fonts, and export parameters

### 7.1 Required runtime

- Python 3.10+ (tested with Python 3.11.2), standard library only for chart generation/result assembly.
- Explicit local paths; no network, package installation, current-directory, HOME, or undocumented author file dependency.
- Optional detected exporters: Inkscape, rsvg-convert, CairoSVG CLI, PyMuPDF/fitz. Optional font checker `fc-match`; optional PDF font checker `pdffonts`. Availability/absence is recorded; absence yields honest partial, not fabricated previews.
- Optional JSON Schema validator if already installed; schemas are documentation/interface artifacts and the scripts do not require one.

Inspect `environment/resources.yaml` for the actual names/paths/licenses of these tools and fonts. Do not assume a tool exists because it exists on another machine.

### 7.2 Fonts

- SVG text is real `<text>` and references `style.font_family`; it is not outlined or embedded. This preserves editability but means a viewer must have the font or a substitute.
- Check the actual environment for installed fonts, including CJK coverage (for example system-installed Noto Sans CJK SC/Source Han Sans if present). Do not invent an availability claim or download fonts. `fc-match` result is a hint, not proof of full glyph coverage or rendering quality.
- Prefer a font actually listed in resources.yaml and required by the task/template. Record requested family, fallback, and unknowns. If PDF font embedding is task-required and `pdffonts`/export evidence is unavailable, keep status partial and explain.
- Fonts used are external environment resources; this Skill bundles none and asserts no license. Record the actual source/license if the task requires disclosure.

### 7.3 Canvas, size, DPI, color, and lines

- `canvas.width/height` use explicit `units` (`mm`, `cm`, `in`, `pt`, `px`; px is treated as 1/96 inch physically). `canvas.dpi` is requested export DPI (72–2400).
- PNG checks are pixel dimensions and optional pHYs metadata against physical size/DPI; PDF checks header/EOF, detected page count, and MediaBox width/height in points. A compressed/odd PDF may remain `unknown` and status partial/check-failed rather than passing falsely.
- Colors are explicit `#RRGGBB` RGB. Transparent background is supported in SVG/PNG as rendered by the exporter; PDF transparency/color space is not certified. CMYK, ICC profiles, and spot colors require a separate qualified workflow and honest status.
- Line widths/weights are explicit positive points and validated against `style.minimum_line_width_pt`; visible-thinness and print behavior still require preview inspection.
- `style.minimum_font_size_pt` (default 6, nonnegative) sets the threshold for the estimated minimum-font warning; set the task's required final-size minimum (for example 7 pt) explicitly. Font metrics, substitution, and actual glyph boxes still require rendered inspection.

## 8. Explicitly synthetic minimal example

**This example and its outputs are invented solely to show syntax. It is not official case data, not a scientific result, and must never be copied as a real answer.**

`examples/synthetic_data.csv` (invented):

```csv
time_h,group,response,supplied_error,supplied_label
0,control,1.00,0.10,
1,control,1.50,0.10,
2,control,NA,0.10,
3,control,2.25,0.20,
0,treated,1.20,0.10,
1,treated,1.90,0.15,
2,treated,2.10,0.10,
3,treated,2.80,0.20,*
```

`examples/synthetic_spec.json` encodes a long-format line panel, exact x ticks 0–3, supplied error magnitudes, a literal final treated `*`, explicit series order/colors/markers, and a visibly synthetic title. An illustrative successful run into a new directory would contain:

- `chart.svg`: editable layered line chart, two series, one gap at control/time 2, error bars, one literal `*`, panel `a`;
- `mapping.json`: e.g. treated row 9 x cell `A9` raw `"3"`, y cell `C9` raw `"2.80"`/value `"2.8"`, error cell `D9` raw `"0.20"`, label cell `E9` raw `"*"`;
- `data/source-00.csv`, `reproduce.json`, `run.json`;
- requested `chart.png`/`chart.pdf` only if a real exporter actually succeeds.

You may run it for interface self-test:

```sh
python3 /skills/weekly-skill/scripts/source_value_chart.py \
  --spec /skills/weekly-skill/examples/synthetic_spec.json \
  --output /app/work/synthetic-interface-check \
  --self-audit --export png pdf --exporter auto
```

Label the directory/note clearly as a synthetic interface check. Do not put it, or any of its artifacts, into `/app/output` as case work. The same interface accepts a synthetic JSON rows array; `cell` locators become pointers, not spreadsheet addresses.

**Actually executed local verification (2026-12-05, Python 3.11.2, PyMuPDF exporter, no official case data):** baseline generation with `--self-audit --export png pdf` exited 0, reread 64/64 cells exactly, and produced a 1654×1123 px PNG (300 DPI pHYs, CRC/chunk checks passed) plus a one-page PDF with matching MediaBox. Rerunning `reproduce.json` into a new directory reproduced identical SVG/mark geometry and re-exported both previews. A position-preserving synthetic XLSX origin passed with 128/128 exact cell rereads (original plus extraction). Deliberately changing `origin.header_row` from 1 to 2 produced exit 5 with 56 raw-literal mismatches; a hand-tampered ledger raw value produced standalone audit exit 2; missing source and non-numeric generation produced exits 3 and 2 with `failure.json`. A dense-category synthetic spec produced 27 estimated text-collision and 2 overflow warnings rather than a false visual pass. A JSON rows source passed 64/64 pointer-cell rereads, and cell/mark/row lookups resolved marks and missing-value omissions (unknown mark exited 2). Editing one synthetic value from 2.80 to 3.00 in a new version changed only the three treated row-9 dependent marks, left every v1 hash and control-series geometry unchanged, and re-exported successfully; requesting unavailable Inkscape exited 4 with SVG/mapping retained and no preview files. Contract initialization/finalization with a JSON-Schema contract and a passing audit completed, while the failed origin audit kept the result partial. These are interface facts, not benchmark scores or scientific results.

## 9. Maintenance and extension

- Keep frontmatter limited to `name`/`description`; keep the lowercase kebab name unchanged so agents can trigger it.
- Before changing scripts, run compilation and the bundled synthetic interface plus a deliberate missing-source and invalid/non-numeric case in a temporary directory. Also exercise `--self-audit` with a position-preserving XLSX original, a wrong-origin-offset negative case, a tampered-ledger audit, a cell/mark reverse lookup, and a dense-label legibility warning. Compare mark IDs/geometry/raw ledgers for unchanged inputs. Never leave generated test outputs, XLSX fixtures, `__pycache__`, or binaries in the Skill package.
- If adding chart types, extend schema, renderer, ledger mark types, axis checks, and export checks together; keep unknown features failing rather than silently approximating.
- Preserve backward compatibility of `run_schema`, `ledger_version`, and locator conventions. Increment versions and describe incompatibility rather than changing meaning silently.
- New optional exporters must be explicitly detected, command-recorded, signature/dimension checked, and allowed to yield partial/unknown. Never use a bitmap screenshot as the editable deliverable.
- Keep documentation synchronized with actual behavior; report script SHA-256 in work notes if docs and runtime differ.

## 10. Known limits

- Chart families are line, scatter, and bar only. No boxplot, heatmap, violin, histogram, pie, response surface, image panels, or bracket-based significance annotations are implemented; attempting them fails instead of inventing geometry.
- The generator still plots from CSV/JSON, not directly from XLSX/ODS/PDF. Use an available/declared extraction tool to create a position-preserving CSV/JSON, preserve originals, and set origin only when the mapping is verified. The restored audit can independently reread XLSX originals (shared/inline/numeric/cached cell text) to verify that mapping; it does not reconstruct Excel display number formats, dates, formulas without cached values, or unsupported encodings. Without such evidence, cite the extraction and report uncertainty.
- No statistical computation, p-value/significance interpretation, normalization, aggregation, outlier removal, smoothing, error propagation, unit conversion, or value completion is performed.
- Automatic numeric ticks and domains are convenience choices, not source facts; explicit supplied ticks/ranges are the correct way to preserve task scales. Automatic linear labels may have more decimals than raw source values; replace them with explicit ticks when the task demands exact tick wording.
- Log support is for positive values, decade auto-ticks, and explicit ticks; bars cannot use log y. Asymmetric errors must already be supplied as magnitudes.
- The renderer supports at most 12 panels with explicit per-series colors; series count is otherwise bounded by available layout/legibility rather than a separate fixed limit. Very dense/long labels can still overlap. Automated warnings do not prove legibility.
- Native SVG is the editable source. PDF text editability, font embedding, color profile, transparency, and renderer pixel-level fidelity vary and may remain unknown without extra tools.
- Encoding is UTF-8/UTF-8-sig by default (other CSV codecs can be explicitly named); CSV delimiters/quotes follow standard parsing, but spreadsheet-specific oddities still require source inspection.
- Very large tables can produce large ledgers; the target is auditable per-mark provenance, not compact output. Audit issue details are capped at 200 entries (truncation counted), and legibility issue details at 80, so use the counts and regenerate after fixes rather than treating a truncated report as exhaustive.
- Legibility/contrast findings use deterministic estimated text boxes, not renderer font metrics; rotated-tick collision estimates are skipped and left to visual review. The audit verifies stored literals and hashes, not unit semantics, statistical meaning, or whether an extraction was scientifically appropriate.
- `complete` means the requested mechanical pipeline and required previews/contract fields are present and reviewed. It never means statistical validity, publication acceptance, or an exhaustive absence of visual defects.
