---
name: graphical-abstract-studio
description: >-
  Build or source-preservingly edit single-page, source-bound graphical
  abstracts, especially workorder graphical_abstract. Use when actual papers,
  data, task text, or an existing SVG must become one layered native SVG with a
  central message, problem-method-result-conclusion reading sequence, one
  primary finding, scoped qualifiers, sourced entities/relations/quantitative
  callouts, exact legend/units/scale, real PNG/PDF previews, provenance, version
  and export records. Distinguishes observed results from proposed mechanisms or
  inference; technical checks never replace scientific judgement. Not for
  posters, cover art, manuscripts, statistics, or decorative illustration.
---

# Graphical abstract studio

Read `USAGE.md`, `schema/graphical_abstract.schema.json`, and the actual case before
drawing. The bundled example is synthetic and non-official; never reuse its
scientific content in a case. Scripts resolve the schema from their own installed
Skill location, so all commands below use explicit absolute paths.

## Mandatory runtime sequence

1. **Inspect the real runtime and inputs.** Read `/input/case.json`,
   `/input/task.md`, every supplied paper/data/SVG, and `environment/resources.yaml`
   at its actual harness path (commonly `/app/environment/resources.yaml`; if it is
   absent, record that fact). Work under `/app/work`; deliver under `/app/output`.
   Do not use the network and do not infer content from filenames, domain labels, or
   this Skill. Probe the tools actually present; never invent availability, versions,
   dimensions, or scores.

2. **Save a contract-preserving partial result immediately.**

   ```sh
   python /skills/weekly-skill/scripts/render.py init-result \
     --case /input/case.json --output /app/output/result.json
   ```

   This preserves the original `case_id`, the verbatim `output_contract`, and every
   enumerable original contract field, with pending values null. Populate those same
   fields instead of inventing a replacement contract, and keep `status`, `sources`,
   `uncertainty`, `changes`, `artifacts`, `export_checks`, and `review` current after
   every material step. Re-running preserves existing work and refuses to mix cases.

3. **Extract the message before the layout.** From the actual materials write a
   reviewable ledger: one central message; the study scope/qualifiers; the problem,
   method, result, conclusion points; each entity and relation with direction and
   semantics; every displayed value/unit/comparison with a table-cell or page
   locator. Choose exactly **one primary finding** in the result section. Mark each
   statement `context`, `method`, `observed_result`, `interpretation`,
   `proposed_mechanism`, or `conclusion`. Map every conclusion card to its declared
   evidence with `conclusion_links` (`supports`, `qualifies`, or `limits`); the
   source belongs to problem/method/result and the target to conclusion. These
   thin grey traces are evidence chains, never new causal arrows. A source's own
   proposed mechanism is allowed but stays dashed and labelled; never present it
   as an observed result. For a sourced numeric comparison, prefer an `encodings`
   bar block: declare every exact value string, one shared unit, and an explicit
   sourced presentation axis. Values outside that axis or mixed units are errors,
   never silently clamped or converted. Do not add entities, decorative
   biological/chemical objects, numbers, or causal arrows that the sources do not
   support. Record missing evidence, ambiguity, and tool failure separately, and
   omit unresolved claims from the factual drawing.

4. **Write the JSON model.** Create `/app/work/abstract.json` conforming to the
   bundled schema. Declare each source with its real SHA-256 and give every
   scientific element a precise `evidence` object (`source_id`, exact `quote`, and a
   page/section/line/figure/panel/table/cell/SVG locator). Four sections are required
   in the order problem → method → result → conclusion, with one dominant
   `reading_direction`. Quantitative callouts keep values as exact strings; the
   renderer never computes, rounds, or infers statistics, and a missing unit must be
   justified with `unitless: true`.

5. **Validate and render the native SVG.**

   ```sh
   python /skills/weekly-skill/scripts/render.py validate \
     --spec /app/work/abstract.json --source-root /input \
     --audit /app/output/validation-audit.json

   python /skills/weekly-skill/scripts/render.py render \
     --spec /app/work/abstract.json --source-root /input \
     --output /app/output/abstract.svg --audit /app/output/render-audit.json
   ```

   Then run `python /skills/weekly-skill/scripts/render.py verify --spec /app/work/abstract.json --source-root /input --svg /app/output/abstract.svg --audit /app/output/reproduction-audit.json`.
   An unedited render must reproduce byte-for-byte; an addressed edited SVG instead
   uses its passed edit audit as version provenance. The SVG embeds the complete
   spec, schema/spec hashes, sources, and evidence ledger. Nonzero means act on the
   audit's error code and path. The SVG keeps editable
   text, stable IDs, semantic groups, named Inkscape-compatible layers, native
   markers, and embedded provenance. Relation semantics map only as
   `sequence`/`causal` → arrowhead at `to`, `inhibition` → end bar at `to`, and
   `association` → no marker; the visual key is generated from the same used
   encodings. A successful render is not scientific certification.

6. **Edit by addressed version, never by overwriting.** For an existing SVG, record
   its real SHA-256 and stable IDs, then use `edit_svg.py` with a new output path, a
   required `target_version`, explicit `before`/`after`, per-operation evidence and
   reason, and honest `confirmation` state. Only addressed text or existing
   attributes change; all other bytes, ordered IDs, and element structure are
   invariant. For multiline labels address the stable `tspan` line ID. Structural
   changes require a separately reviewed rebuild, not a claim of byte preservation.
   First obtain the actual IDs/current values read-only with
   `python /skills/weekly-skill/scripts/edit_svg.py inspect --source /app/work/abstract-v1.svg --audit /app/work/id-inventory.json`.
   Copy exact `before` values from that inventory. Bind evidence with a quote and
   precise locator, include its SHA-256 when available, and keep line locators exact;
   no-op edits and evidence/version mismatches fail.

   ```sh
   python /skills/weekly-skill/scripts/edit_svg.py \
     --source /app/work/abstract-v1.svg --plan /app/work/edit-plan.json \
     --source-root /input --output /app/output/abstract-v2.svg \
     --audit /app/output/edit-audit.json
   ```

7. **Export real previews with explicit requirements.** Use only detected CairoSVG,
   Inkscape, rsvg-convert, or PyMuPDF. Supply journal dimensions, DPI, font, and
   color requirements only when the task/template states them; otherwise the
   defaults are Skill preview presets and must be reported as assumptions.

   ```sh
   python /skills/weekly-skill/scripts/export_check.py \
     --svg /app/output/abstract.svg --output-dir /app/output --basename abstract \
     --audit /app/output/export-audit.json --dpi 300 --require-color RGB
   ```

   Add `--width-mm`/`--height-mm`, `--min-font-size-pt`, `--min-line-width-mm` only
   from a real requirement or a clearly labelled working choice, and
   `--thumbnail-width-mm` for a single-column/thumbnail legibility observation.
   Missing exporters, failed exports, unavailable font inspection, unverified color,
   decoded-blank PNG pixels, a zero-coverage PDF text layer, or failed thresholds
   remain visible as partial/failure states. PNG ink coverage and PDF text extraction
   are supporting observations, not scientific/visual certification. Never rename an
   SVG, create placeholders, or claim CMYK/font embedding without evidence.

8. **Inspect the actual previews and judge the science.** Open the PNG at final size
   and at single-column/thumbnail scale; inspect the PDF/SVG with available tools.
   Verify the central message and primary finding against the sources, every entity,
   relation direction/marker, value/unit/comparison, legend and scale label, scope
   qualifier, conclusion-to-evidence traces, exact bar/axis mappings, and
   observed-versus-proposed styling. Check clipping, overflow, overlap, arrow
   clearance/crossings, reading order, contrast, font substitution, sparse panels,
   and small-size readability. Resolve or explicitly justify every audit warning;
   iterate through new addressed versions and re-export.
   If no preview could be rendered, say that visual inspection was impossible. XML
   validity, a matching quote, or an export pass never proves scientific correctness.

9. **Finalize honestly and verify the result.** Reference the native editable SVG
   and only those PNG/PDF files that really exist, with hashes, source locators,
   version/edit records, uncertainty, unresolved omissions, tool failures, and
   genuine review state. Set `review.source_review` and `review.preview_review` to
   `completed_by_agent` only after actually doing that work. Use `complete` only when
   the requested scientific and artifact work is done and exports genuinely passed;
   otherwise keep an honest `partial`/`failed` status and preserve real artifacts.

   ```sh
   python /skills/weekly-skill/scripts/render.py check-result \
     --case /input/case.json --result /app/output/result.json \
     --audit /app/output/result-check-audit.json
   ```

   `check-result` verifies the contract fields, artifact existence/format/hash, real
   absolute source paths+hashes+used locators for `complete`, SVG provenance, and
   cross-checks a claimed passed export against the real audit,
   source-SVG hash, and preview hashes (stale same-path previews fail). For an
   unedited render add `{"reproduction":{"status":"passed","audit":"/app/output/reproduction-audit.json"}}`;
   its exact spec and delivered SVG hash must still match. For an edited pre-existing
   SVG, put the real passed audit in `changes`, for example
   `{"operation":"addressed_edit","audit":"/app/output/edit-audit.json"}`; its
   original and delivered hashes must still match. Embedded metadata alone is not
   sufficient for `complete`. The checker still does not certify
   science. Do not report benchmark scores or fabricate official results.
