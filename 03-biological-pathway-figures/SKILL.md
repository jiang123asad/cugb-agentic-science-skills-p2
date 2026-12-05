---
name: biological-mechanism-pathway
description: Build or edit source-bound biological mechanism and pathway figures with typed entities, compartment/membrane containment, explicit relation semantics, provenance, layered editable SVG, and checked SVG/PNG/PDF exports. Use for figure03-style paper mechanisms, receptor-to-nucleus pathways, complex membership, source-faithful SVG edits, or data-located expression/significance labels. Do not use for statistical analysis, experimental design, manuscript writing, decorative illustrations, or bitmap-only output.
---

# Biological mechanism pathway

Create an auditable scientific drawing, not a plausible-looking collection of nouns. The actual papers, data, and supplied SVG are truth. A tool exit or valid export never establishes biological correctness; native/LLM source judgement and preview inspection remain mandatory.

## Runtime contract

In the official harness the installed Skill is `/skills/weekly-skill`; original inputs are `/input/case.json`, `/input/task.md`, and the actual files under `/input`. Work only under `/app/work`; deliver actual case artifacts under `/app/output`.

1. Read `/input/case.json`, `/input/task.md`, every relevant input material, and the provided `environment/resources.yaml` at its harness-resolved path. Inventory real files and available PDF/SVG/export/font tools. Do not infer paper content from a filename, figure label, domain tag, or this Skill's synthetic example.
2. Preserve `case_id` and **every original `output_contract` field**. Never replace the case-specific contract with a generic one.
3. Save an honest partial result before extraction or conversion can fail:

```bash
python3 /skills/weekly-skill/scripts/pathway_tool.py init-result \
  --case /input/case.json --task /input/task.md \
  --output /app/output/result.json
```

Update this file as real state changes. Retain null placeholders only in `placeholder_fields`; remove them when the corresponding real value is supplied. A partial result must state precisely what is missing.
4. Use `/skills/weekly-skill/USAGE.md` for schema details, editing operations, dependencies, all commands, and failure recovery. The files under `/skills/weekly-skill/examples` are **synthetic interface examples only**, never case material or prepared answers.

No network is needed or permitted by the tooling. Do not install packages implicitly. If an exporter is unavailable, retain valid partial SVG/JSON outputs and report `export_failure`; do not fabricate a PDF/PNG by renaming another format.

## A. Read and bind evidence before drawing

1. Inspect the actual PDF pages, figures, captions, tables, source data, and existing SVG as required by `task.md`. Use tools declared in `environment/resources.yaml`; standard-library code in this Skill does not parse PDFs.
2. Create `/app/work/source_inventory.json` or equivalent notes with local path, SHA-256, document/version, and exact page/figure/panel/paragraph/table-row/cell locators. Preserve original input files unchanged. Where useful, save tool-derived text under `/app/work`, while retaining the original PDF/data locator and hash.
3. Transcribe exact entity names and modification/site labels from the sources. Distinguish gene, RNA/transcript, protein, complex, small molecule, cell type/context, process/state, and compartment. Do not normalize gene/protein typography, species prefix, aliases, family members, or complex names unless the source/task explicitly supports the chosen display.
4. Build a mechanism table before coordinates. For every element record:
   - stable ID and exact display label;
   - entity type and immediate `member_of` complex, if directly stated;
   - compartment and `location_role` (`soluble`, `membrane_bound`, `transmembrane`, surface, or unknown), with direct placement evidence;
   - relation, source/upstream, target/downstream, direction, certainty, and optional route compartments;
   - direct evidence or separately labelled inference;
   - exact data locator for every expression/significance/other value.
5. Preserve parallel branches and feedback only when supported. **Never compute transitive closure** and never convert a pathway's canonical topology, co-mention, correlation, membership, or A→B/B→C chain into an observed A→C edge.

### Evidence states are distinct

- `direct`: a source actually states the element/relation. Require `source_id`, precise `locator`, and contiguous verbatim `source_text`. For a direct displayed entity/compartment name, modification, edge label, or measurement display, the renderer also requires that exact text in `source_text`.
- `inference`: agent-proposed content with a rationale and valid `based_on` source/element references. It is not observed. Unapproved inference is excluded by default. `--show-unapproved-inference` is only for a review draft because it visibly marks every such element; never present that draft as observed. Link unresolved inference/uncertainty and unknown placement to open typed issues; set `blocks_completion: true` when the gap is central to the requested mechanism.
- Approved inference requires explicit user/task approval recorded in `approval.approved_by` and `approval.reference`. Never self-approve to make validation pass. Even approved inference remains dashed/purple and labelled as inference. An inferred entity/compartment also needs direct `name_evidence` for its exact name.
- `member_of`, declared physical compartment placement, and compartment `parent` containment require direct `membership_evidence`, `location_evidence`, and `parent_evidence`. If membership/containment is only inferred or ambiguous, omit that claim and open an `ambiguous_mechanism` issue instead of drawing observed containment. Modifications likewise require direct evidence.
- Measurements require direct data evidence and a row/cell/page locator. The renderer displays values as text; it does not calculate statistics or provide a continuous expression/significance color scale.

Classify problems honestly:
- `missing_evidence`: source/entity/direction/data locator is absent;
- `ambiguous_mechanism`: sources conflict or multiple mechanisms/directions/memberships remain plausible;
- `export_failure`: SVG/PNG/PDF conversion or rendering failed;
- `tool_failure`: parser/runtime/tool unavailable or crashed;
- `layout_issue`/`data_mapping`: crossing, overflow, unreadable density, or encoding disagreement.

Do not merge these into a generic warning and do not call a missing mechanism an export failure.

## B. Create or edit the native source

### New JSON-driven figure

Create `/app/work/pathway.json` using `schema/pathway.schema.json`. Give all nodes, compartments, and edges explicit finite bounds and stable IDs matching `[A-Za-z][A-Za-z0-9_.-]*`. `source` is upstream and `target` downstream for `source_to_target`; binding may be `undirected`. Unknown direction must be uncertain and explained.

Validate and save a useful SVG/ledger early:

```bash
python3 /skills/weekly-skill/scripts/pathway_tool.py validate \
  /app/work/pathway.json --source-root /input
python3 /skills/weekly-skill/scripts/pathway_tool.py render \
  /app/work/pathway.json --source-root /input \
  --svg /app/output/pathway.svg \
  --ledger /app/output/provenance.json
```

For UTF-8 text/CSV/SVG sources add `--verify-quotes`; for PDFs, verify quotations against the actual page with native/PDF tools because the standard library cannot check them. Use `--strict` only after resolving or deliberately disposing of all warnings. Keep the final JSON model as `/app/output/pathway.source.json` as well as the native SVG.

The SVG contains six stable ordinary SVG groups that are also real named Inkscape layers (`inkscape:groupmode="layer"`) for compartments, compartment labels, complexes, nodes, relations, and legend. Text remains text (not paths); endpoint arrowheads, T-bars, circles, diamonds, and chevrons are explicit editable geometry for renderer compatibility. The legend is generated from the same mappings as the figure. The ledger retains a complete semantic snapshot and evidence for every entity/relation, not just IDs. Do not add a post-hoc legend with different semantics.

### Source-preserving model or supplied-SVG edit

Never overwrite the input. `edit` applies allowlisted JSON operations and appends a revision containing the prior model hash plus before/after semantic snapshots; label/relation edits require replacement direct evidence. `svg-edit` edits an existing SVG by stable IDs, preserves an exact original copy, retains the SVG ID set, and writes a separate edit record. Its operations document can declare `sources`; use `--source-root` and `--verify-quotes` for text-like sources so edit quotations are actually checked rather than merely well-formed. See `USAGE.md` for operations.

For an existing SVG, also preserve its native layers/IDs where possible, check marker references, and reconcile any manually maintained legend. XML serialization can change formatting; the byte-identical original copy and hashes, not identical serialization of the edited file, are the preservation record.

## C. Export, inspect, and iterate

Produce actual exports and an honest report:

```bash
python3 /skills/weekly-skill/scripts/pathway_tool.py export \
  /app/output/pathway.svg --out-dir /app/output --basename pathway \
  --formats svg png pdf --dpi 160
python3 /skills/weekly-skill/scripts/pathway_tool.py check-exports \
  --svg /app/output/pathway.svg --png /app/output/pathway.png \
  --pdf /app/output/pathway.pdf --report /app/output/integrity.json
```

The exporter selects an available local Inkscape, CairoSVG, rsvg-convert, or PyMuPDF; record the actual tool/version, command, DPI, dimensions, hashes, and failures. If Poppler `pdftoppm` exists, export also creates `pathway.pdf_preview.png` by rendering the **actual PDF**. That PDF preview is distinct evidence from the SVG-derived PNG. Inspect fonts with available tools; no font is bundled.

Open and visually inspect both available PNG previews at full size and zoomed regions. Iterate on coordinates/routes and re-export when needed. Mandatory review:

- exact names, gene/protein/complex distinctions, modifications, and value locators;
- activation arrow vs inhibition T-bar vs binding circle vs modification diamond vs transport chevron; direction and upstream/downstream;
- transmembrane proteins actually cross the intended membrane; soluble entities are not embedded in it; nuclear/cytosolic/extracellular placement and complex containment are biologically correct;
- no unintended edge crossing, ambiguous endpoint, label clipping/overflow, overlap, tiny text, or misleading feedback;
- every line dash/color/marker/shape in the legend agrees with the figure; inferred/uncertain content cannot be mistaken for direct observation;
- SVG opens with editable text/layers and stable IDs, PDF pages render, and PNG dimensions/resolution meet `task.md`.

The validator catches several geometry/schema errors but not all crossings, semantic mistakes, or renderer/font defects. A passing integrity check is not scientific certification.

## D. Final result and stop criteria

Update `/app/output/result.json` with the original contract fields plus honest `status`, `sources`, `uncertainties`, `changes`, and actual artifact paths. Include source/version/edit/export records and unresolved exclusions. Use `complete` only when every required output exists and central scientific/contract requirements are satisfied; any central open model issue/result uncertainty must have `blocks_completion: true` and prevents the combined audit from accepting completion. Use `partial` when some useful artifacts exist but evidence, ambiguity, or export remains unresolved; use `failed` when the requested task cannot be completed. Preserve successful artifacts after later failures.

```bash
python3 /skills/weekly-skill/scripts/pathway_tool.py check-result \
  --case /input/case.json --result /app/output/result.json \
  --output-root /app/output --model /app/output/pathway.source.json \
  --ledger /app/output/provenance.json --svg /app/output/pathway.svg \
  --export-report /app/output/pathway.export.json --source-root /input
```

This combined final audit checks nested contract types/required fields, real declared files and SVG/PNG/PDF integrity, optional artifact hashes, exact model/ledger/SVG/export hash agreement, and unresolved issues explicitly marked `blocks_completion`. Add `--verify-quotes` for text-like sources; `--strict` also rejects model warnings. For a supplied-SVG-only edit, omit `--model` and use the actual SVG edit record instead of inventing a source model.

Read back the final JSON/SVG, compare hashes and source/edit records, and ensure previews correspond to the final SVG. Do not invent runtime state, software availability, source data, uncertainty resolution, benchmark scores, or reviewer approval.
