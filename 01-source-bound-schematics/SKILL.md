---
name: source-bound-schematics
description: >-
  Generate or source-preservingly edit source-bound scientific relationship,
  mechanism, containment, and process schematics, especially workorder
  editable_relationship_schematic. Use when actual papers, tables, task text,
  or existing SVG must become a layered native SVG with traceable entities,
  attributes, directions, relation markers, exact legends, real PNG/PDF previews,
  provenance, change records, and export checks. Technical checks never replace
  scientific judgement; not for statistical analysis, decorative art, or posters.
---

# Source-bound relationship schematics

Read `USAGE.md`, the bundled schema, and the actual case before drawing. The only
example is synthetic and non-official; never reuse its scientific content in a
case. All paths below are explicit runtime paths, not assumptions about the cwd.
Scripts resolve the schema relative to their own installed Skill location.

## Mandatory runtime sequence

1. **Inspect the actual runtime and inputs.** Read `/input/case.json`,
   `/input/task.md`, every provided source/artifact, and the provided
   `environment/resources.yaml` at its actual path (commonly
   `/app/environment/resources.yaml`; if absent, record that fact). Work only under `/app/work` and
   deliver under `/app/output`. Do not use the network. Do not infer paper content
   from a filename, a domain label, or this Skill. Detect installed software from
   resources and actual probes; never invent availability, versions, or scores.

2. **Save a contract-preserving partial result immediately.**

   ```sh
   python /skills/weekly-skill/scripts/render.py init-result \
     --case /input/case.json --output /app/output/result.json
   ```

   This preserves every original top-level `output_contract` key and the original
   `case_id`, with pending fields set to null. Populate those same fields rather
   than replacing them with a self-invented contract. Keep honest `status`,
   `sources`, `uncertainty`, `changes`, artifact paths, and export results current
   after each material step. Re-running `init-result` preserves existing work and
   refuses to mix case IDs.

3. **Extract before rendering.** Build a reviewable entity–attribute–relation
   ledger from the actual materials. Record exact local file plus page, section,
   line range, table/cell, or source SVG ID and an exact supporting quote. Capture
   entity identity, each displayed value/unit, containment, upstream/downstream
   direction, relation type, and version. Missing evidence, contradictory or
   ambiguous evidence, and tool failure are different states: report them
   separately. Never invent names, numbers, units, causality, locators, or human
   confirmation. Omit unresolved scientific claims from the factual drawing and
   explain the omission in `result.json`.

4. **Choose generation or addressed editing.**
   * For generation, write `/app/work/schematic.json` conforming to
     `schema/schematic.schema.json`. Coordinates are explicit absolute user units.
     Use `groups[].children` for containment, never a containment arrow. Each
     entity, attribute, group, relation type, and edge has its own evidence.
     Relation semantics map only as `directed` → arrowhead at `to`,
     `inhibition` → perpendicular end bar at `to`, or `undirected` → no marker.
     The used-relation legend is generated from the same declared types as edges.
   * For editing an existing SVG, first identify its exact version and stable IDs.
     Use `edit_svg.py` with a new output version, the source SHA-256, explicit
     `before`/`after`, per-operation evidence/reason, and real confirmation state.
     Never overwrite the source. Only addressed text or existing attributes may
     change; all other bytes, ordered IDs, and element structure are invariant.
     For renderer-created multiline labels, address the stable `tspan` line ID.
     Structural changes require a separately reviewed rebuild, not a false claim
     of byte-preserving editing.

5. **Render native SVG and retain the machine ledger.**

   ```sh
   python /skills/weekly-skill/scripts/render.py render \
     --spec /app/work/schematic.json --source-root /input \
     --output /app/output/figure.svg --audit /app/output/render-audit.json
   ```

   ```sh
   python /skills/weekly-skill/scripts/edit_svg.py \
     --source /app/work/source-v1.svg --plan /app/work/edit-plan.json \
     --source-root /input --output /app/output/figure-v2.svg \
     --audit /app/output/edit-audit.json
   ```

   Nonzero means act on the audit, not on the console exit alone. The SVG keeps
   text as text, stable IDs, named Inkscape-compatible layers, meaningful element
   groups, native markers, and embedded provenance metadata. A successful render
   is not scientific certification.

6. **Produce actual previews and technical checks.** Use only detected CairoSVG,
   Inkscape, rsvg-convert, or PyMuPDF. Supply task/template dimensions, DPI, font and color
   requirements when they exist; otherwise label script defaults as preview
   presets, never journal compliance.

   ```sh
   python /skills/weekly-skill/scripts/export_check.py \
     --svg /app/output/figure.svg --output-dir /app/output --basename figure \
     --audit /app/output/export-audit.json --dpi 300 --require-color RGB
   ```

   Add `--width-mm`/`--height-mm`, `--min-font-size-pt`, and
   `--min-line-width-mm` only from the real task/template or a clearly labelled
   working choice. Both PNG and PDF are attempted. Missing exporters, failed
   exports, unavailable PDF-font inspection/font inventory, unverified color, or
   failed checks must remain visible as partial/failure states; never rename an
   SVG, create placeholders, or claim CMYK/font embedding without evidence.

7. **Inspect the actual previews and judge the science.** Open the rendered PNG at
   final size and inspect the PDF/SVG with available tools. Verify every entity,
   attribute/value/unit, containment boundary, source→target direction,
   activation/inhibition/association marker, and legend/color/line mapping against
   the sources. Check clipping, overflow, overlaps, arrow clearance, crossings,
   grouping, font substitution, small-size readability, and whether the visual
   emphasis matches the mechanism. Iterate through new addressed versions and
   update records. If no preview could be rendered, state that visual inspection
   was not possible. XML validity, a matching quote, or an export pass never
   proves scientific correctness or good layout.

8. **Finalize honestly.** `/app/output/result.json` must contain the unchanged
   original `case_id` and **all** original `output_contract` fields, populated with
   actual deliverables or explained nulls. Reference the native editable SVG and
   only those PNG/PDF files that really exist. Include exact sources/locators,
   spec/source/output hashes when available, before/after and invariant records,
   uncertainty, unresolved ambiguity, missing sources, tool failures, export
   checks, and genuine human-review state. Use `complete` only when the requested
   scientific and artifact work is actually complete; otherwise use an honest
   partial/failed status. Keep valid partial JSON and real artifacts even on a
   late failure. Do not report benchmark scores or fabricate official results.
