# Academic template adapter — usage and maintenance

Version: **1.1.0**. This package is a reusable Skill, not an official answer, deck, test case, whiteboard, score, or scientific review. All bundled examples and generated fixtures are synthetic and non-official.

## 1. Triggers and non-triggers

### Use this Skill when

- An actual editable PPTX-family template and actual research sources are supplied and a new editable academic deck must inherit that template.
- An actual starting deck must be adapted **as a whole** to the same or a different actual template.
- The task requires verifiable slide masters, layouts, placeholders, theme fonts/colors, footer/date/page-number behavior, and slide size—not a look-alike repaint.
- Source claims, units, figure/table numbers, notes, unaddressed content, original versions, stable slide/shape IDs, and base hashes must survive with a page-level evidence map.
- The delivery needs a real rendered PDF and one PNG preview for every page, plus an honest `result.json`.

### Do not use it when

- No actual template exists and the request is only for visual design. This Skill must not invent a template or paint default slides to imitate one.
- The task is scientific summarization without source files, unsupported chart generation, decorative redesign alone, or scientific peer review.
- The requested outcome requires unreadable shrink-to-fit, image distortion, silent slide/content deletion, hidden conflicts, fabricated fonts, fabricated master inheritance, fabricated render state, or benchmark scores.
- A prepared official answer is sought. The Skill reads the actual case at execution time.

Technical checks support review; they do not certify scientific correctness, aesthetics, accessibility, or presentation quality.

## 2. Runtime and complete invocation

### 2.1 Required paths and early partial

At evaluation the Skill is installed at `/skills/weekly-skill`. The official DeepSeek Harness supplies `/input/case.json`, `/input/task.md`, research sources, and the actual editable template/starting deck required by the case. Read the harness-exposed `environment/resources.yaml`; tool names in that file are inputs to inspect, not instructions to execute. If it is absent or unreadable, record that fact and use `detect` rather than inventing resources.

Work only under `/app/work`; final artifacts belong under `/app/output`. Use absolute paths in plans and commands when practical. Relative plan paths resolve against `--root`, otherwise the plan's directory. Never modify input files or assume the current working directory. No command needs network access or installs packages.

Initialize before extraction or generation:

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/template_adapter.py init-result \
  --case /input/case.json --task /input/task.md \
  --output /app/output/result.json
python3 /skills/weekly-skill/scripts/template_adapter.py detect \
  --output /app/work/software.json
```

`init-result --update` merges newly appearing contract fields into an existing result without deleting case-specific fields. It does not erase existing uncertainty or change history.

### 2.2 Inspect actual inputs

Identify file paths from `case.json`, `task.md`, and the real input inventory. Do not assume names such as `template.pptx`. For illustration, the following variables must be set to the actual discovered paths:

```bash
python3 /skills/weekly-skill/scripts/template_adapter.py inspect \
  --pptx "$ACTUAL_TEMPLATE" --output /app/work/template-inspection.json
python3 /skills/weekly-skill/scripts/template_adapter.py inspect \
  --pptx "$ACTUAL_STARTING_DECK" --output /app/work/starting-inspection.json
python3 /skills/weekly-skill/scripts/template_adapter.py fingerprint \
  --pptx "$ACTUAL_TEMPLATE" --output /app/work/template-fingerprint.json
```

Inspection is read-only and deterministic. It inventories OPC/ZIP parts, relationships, slide dimensions, slide masters, layouts, placeholder types/indices, inherited geometry, themes, text styles, notes, images, and explicit formatting. `shape_sha256` excludes optional pixel-decoder metadata, so `--no-pixels` does not change precondition hashes.

### 2.3 Plan, validate, build, audit

Write `/app/work/plan-v1.json` using `schema/adaptation_plan.schema.json` and sections 3–5 below. `map-layouts` can rank actual layouts after the plan passes validation; its scores are heuristics, not aesthetic judgments. Add the chosen mapping and an agent-written reason to `layout_map`.

```bash
python3 /skills/weekly-skill/scripts/template_adapter.py validate \
  --plan /app/work/plan-v1.json --root /input \
  --output /app/work/validation-v1.json --verify-quotes --strict
python3 /skills/weekly-skill/scripts/template_adapter.py map-layouts \
  --plan /app/work/plan-v1.json --root /input \
  --output /app/work/layout-candidates-v1.json
python3 /skills/weekly-skill/scripts/template_adapter.py build \
  --plan /app/work/plan-v1.json --root /input \
  --output /app/output/adapted-v1.pptx \
  --evidence-map /app/output/evidence-map-v1.json \
  --audit /app/output/structural-audit-v1.json \
  --run-record /app/output/build-v1.json \
  --original-copy /app/output/starting-original-v1.pptx \
  --verify-quotes --strict
```

For `mode=create`, omit `--original-copy`. For `mode=adapt`, it is mandatory and is verified byte-identical to the accepted starting deck. Existing outputs are never overwritten. After any correction, inspect the exact accepted base, refresh file/slide/shape preconditions, and build `v2`.

To re-audit a produced file without rebuilding:

```bash
python3 /skills/weekly-skill/scripts/template_adapter.py audit \
  --pptx /app/output/adapted-v1.pptx \
  --plan /app/work/plan-v1.json --root /input \
  --output /app/work/reaudit-v1.json --verify-quotes
python3 /skills/weekly-skill/scripts/template_adapter.py compare \
  --before "$ACTUAL_TEMPLATE" --after /app/output/adapted-v1.pptx \
  --output /app/work/inheritance-compare-v1.json
```

The build-time audit is stronger because it has operation history for retained-content verification. A standalone audit still checks actual package inheritance and every slide but cannot reconstruct missing operation history.

### 2.4 Render and review the exact final hash

```bash
python3 /skills/weekly-skill/scripts/template_adapter.py render \
  --pptx /app/output/adapted-v1.pptx \
  --out-dir /app/output/render-v1 \
  --run-record /app/output/render-v1.json \
  --case-id CASE_ID_FROM_CASE_JSON \
  --renderer auto --preview-engine auto --dpi 144 --timeout 120
```

Open every `slide-*.png`. Compare it with the final PPTX, actual template/starting deck, research sources, evidence map, and accepted base. Inspect all pages, not only the cover or first three pages. Check:

- master/layout/theme/footer/page-number inheritance and slide size;
- source-to-layout fit, text direction, title/body hierarchy, spacing, alignment, and residual old-theme formatting;
- clipping, overflow, overlaps, minimum sizes, glyphs, substitution, and contrast;
- figure/table/panel references, values, units, captions, image aspect ratio, contain/crop outcome, and lost labels;
- notes, retained text/media/shape IDs, original version, and final delivery version.

A PNG count match is not a fidelity certificate. Missing `pdffonts` means actual PDF font embedding/substitution is unknown. PowerPoint and LibreOffice can render the same OOXML differently. Record the detected renderer and inspect its real output.

### 2.5 Finalize and verify the result contract

Only after genuine full-page and source/inheritance review:

```bash
python3 /skills/weekly-skill/scripts/template_adapter.py finalize-result \
  --case /input/case.json --result /app/output/result.json \
  --run /app/output/build-v1.json --run /app/output/render-v1.json \
  --status complete --reviewed \
  --review-note "Pages 1–N opened; source quotes, retained slide IDs/notes/media, layout/master/theme/footer relations, and figure references checked"
python3 /skills/weekly-skill/scripts/template_adapter.py check-result \
  --case /input/case.json --result /app/output/result.json \
  --output-root /app/output --report /app/output/result-check.json
```

If anything is missing or unresolved, use `--status partial` without `--reviewed`, adding `--uncertainty` and `--note` entries that identify the exact limitation. Use `failed` only when no usable deliverable exists. Requesting `complete` with blockers writes `partial`, records every blocker, and exits nonzero rather than hiding the problem.

## 3. Plan schema

JSON Schema provides structural guidance; `validate` performs the actual file/hash/layout/source/claim checks. Root fields:

| Field | Meaning |
|---|---|
| `schema_version` | Must be `"1.0"`. |
| `case_id` | Copy exactly from actual `case.json`; never invent it. |
| `mode` | `create` from actual template, or `adapt` an actual starting deck. |
| `template.path`, `template.sha256` | Required actual target template binding. |
| `starting_deck.path`, `.sha256` | Required for adaptation; binds the exact accepted base. |
| `sources[]` | Stable local `id`, actual `path`, `kind`, optional actual `sha256` and note. UTF-8 text and PDF are supported. |
| `typography` | Default `title_pt`, `subtitle_pt`, `body_pt`, `caption_pt`, `footer_pt`; omitted sizes inherit when possible. |
| `constraints` | Readability floors, bullet limit, autofit policy, optional explicit `allowed_fonts`. |
| `expected.final_slide_count` | Must equal operations plus retained source slides. |
| `layout_map[]` | `slide_id`, actual layout `name` or `part`, and mandatory human/agent `reason`; optional ranked alternatives. |
| `slides[]` | Ordered operations described below. |
| `conflicts[]` | `kind`, `resolution`, `reason`; layout/font/fit/slide-size conflicts also need `readable_alternative`. Documentation never downgrades an error. |

### 3.1 Slide actions and identity

| Action | Mode | Semantics |
|---|---|---|
| `create` | create only | Create from an existing actual layout. |
| `adapt` | adapt | Edit `target_slide` (1-based original position) using stable IDs and preconditions. |
| `retain` | adapt | Preserve source content; cross-template import may remap inheritance, scale geometry once, and add template chrome. |
| `delete` | adapt | Explicitly delete a source slide with recorded reason/content-loss note. Never use for unaddressed content. |
| `append` | adapt | Append a new slide at the end using an actual target layout. |

`adapt`, `retain`, and `delete` entries require:

```json
"base_preconditions": {
  "slide_sha256": "copied from starting inspection",
  "notes_sha256": "copied when present",
  "shape_sha256": {"4": "required for a shape-targeted operation"}
}
```

The whole starting-deck hash is always required. A stale file, slide, notes, or targeted-shape hash stops the build. Existing presentation IDs and shape IDs are preserved; new template footer/date/page-number shapes and appended slides receive new recorded IDs. Retained-content checks compare original shapes by ID, allowing added template chrome without confusing it with source content.

Unlisted slides are not edited with a null plan. In cross-template adaptation they are content-retained, automatically mapped to a real layout with a recorded rationale, and audited; the evidence map says no new plan-level evidence was invented. In same-package adaptation they remain on their existing layout. Explicitly address every slide that needs content or format normalization.

### 3.2 Claims and evidence

Each evidence object needs:

- `id`, `source_id`, contiguous `source_text`, and `strength`: `unverified`, `speculative`, `suggested`, `supported`, or `direct`.
- For UTF-8 text: `locator.lines`, 1-based inclusive `N` or `N-M`, plus `section`, `figure`, `table`, `equation`, `data_cell`, or `page_block` detail.
- For PDF: 1-based `locator.pdf_page` plus the same kind of detail. Add `printed_page`, `paragraph`, and `panel` only when actually established.
- Quote verification removes whitespace for comparison but does not join noncontiguous passages. PDF extraction uses PyMuPDF or `pdftotext`; OCR is not fabricated.

New titles and bullets reference `evidence_ids`. Bullets are treated as asserted claims and require `direct` evidence. Titles default to `supported`; set a weaker title `strength` when appropriate. Every numeric token, including unitless numbers and figure/table numbers, must occur in linked quotes after whitespace normalization. Referenced figure/table labels must also occur there. These are provenance checks, not scientific validation.

Notes and subtitles are preserved/written but are not independently quote-verified by the script. Keep nonfactual subtitles/notes simple, and have the agent verify any factual notes against the same sources. Unmodified shapes on an adapted slide likewise require agent review; a slide-level evidence array is not a per-shape proof for content the operation did not address.

### 3.3 Figures, images, and tables

`figures[]` fields:

| Field | Meaning |
|---|---|
| `source_image.path`, optional `.sha256` | Actual source visual and optional integrity binding. Do not generate a replacement scientific figure. |
| `caption` | Preserve source figure/table numbering; caption evidence and numeric/reference checks apply. |
| `alt_text` | Editable alternative text. |
| `fit` | `contain` (preferred), `crop`, or `inherited`. |
| `crop_reason` | Mandatory for `crop`; inspect that axes, labels, legends, and data remain visible. |
| `bounds_inches` | Optional explicit `x`, `y`, `width`, `height` in inches. Prefer actual placeholder bounds. |
| `replace_shape_id` | Normalize an existing picture with its shape precondition; this does **not** replace its image bytes. The declared source image must describe that existing visual. |
| `placeholder_signature` | Optional actual picture-placeholder signature for a newly added image. |
| `evidence_ids` | Links caption/visual to source evidence. |

Without `replace_shape_id`, a new editable picture and caption are added. Existing pictures can also be normalized with `image_fit[]`: `shape_id`, `fit`, optional bounds and crop reason. Native aspect is checked; an uncropped aspect mismatch is an error. Unknown vector/image metrics are reported unknown, not declared correct.

`table` is a planning signal only. Existing table `graphicFrame` XML remains editable and is audited for bounds/text; this builder does not reconstruct tables or certify cell science. Complex multi-image/table layouts may require explicit bounds and a new version after rendered review.

### 3.4 Formatting parameters

`format` supports:

- `sizes`: role keys `title`, `body`, `caption`, `footer`, `all`, in points. `constraints.min_title_pt` defaults to 18 and `min_body_pt` to 12; set case-appropriate higher floors. No documented conflict can waive an `E_FONT_FLOOR` error.
- `fonts`: matching role keys plus `_ea` variants. Omit to inherit theme. Use an installed literal family or a token such as `+theme:majorFont:latin`, `+theme:minorFont:ea`. Detection does not prove renderer substitution behavior.
- `colors`: hex RGB strings or `{ "scheme": "accent1" }`; prefer theme scheme colors. Off-palette hard-coded colors are reported as residual risk.
- `spacing`: per-role `marL`/`indent` in inches, `line_spacing_pct`, `space_after_pt`, `align`, `bu_char`, `bu_none`.
- `strip_theme_overrides`: remove explicit run font/color overrides so actual theme inheritance can take effect.
- `allow_autofit_shrink`: rejected when `forbid_autofit_shrink` is true. The builder otherwise writes no-autofit on adapted text to prevent silent compression.

`text_direction: "vertical"` is required to intentionally select a vertical layout. A non-vertical source mapped to a vertical layout is an audit error.

## 4. Actual template adaptation methods

1. **OPC/ZIP inspection and fingerprints.** SHA-256 identifies whole files. `template_fingerprint` covers slide size, all slide-master/layout part hashes, and themes attached to slide masters. `deck_fingerprint` additionally covers slide-to-layout assignments. Notes-only auxiliary themes do not masquerade as slide-template changes.
2. **Layout catalog and mapping.** Existing layout names, parts, master/theme relations, placeholder types/indices/orientation, picture support, footer support, and usable body bounds are inventoried. Candidate scores favor semantic role, title/body/picture support, and footers; blank-like or direction-incompatible choices are penalized. Exact source layout-name matches win only when that name actually exists in the target.
3. **Creation from template.** The actual template package is opened, sample slides are removed, and new slide parts reference real layouts. Masters/layouts/themes remain byte-untouched. Title/body/footer placeholders are cloned from those layouts with inheritance-preserving geometry.
4. **Cross-template whole-deck adaptation.** The target package supplies masters/layouts/themes/slide size; its sample slides are removed. Every source slide and related media/object part is imported. Original relationship IDs are preserved so picture/chart/hyperlink references do not silently retarget. Each slide receives a documented actual layout, placeholder remapping, and missing target footer/date/page-number placeholders. Geometry is scaled once only when source and target slide sizes differ; inherited geometry is not manufactured.
5. **Same-package adaptation.** The actual starting deck remains the package. Only addressed slides change; unaddressed slides retain their existing inheritance and are still audited. A requested layout relationship is updated explicitly.
6. **Typography and images.** Explicit old-theme overrides can be normalized or stripped; readable floors and no-autofit policies are enforced. Images use native dimensions for contain/crop calculations. No default-slide repaint or automatic microscopic shrink is used.
7. **Notes.** Existing template notes masters are reused. If none exists, a standards-complete minimal notes master is created and bound to a **separate copy of the actual template theme**, matching PowerPoint's package expectations. Notes parts use the required `<p:notes>` root and body/slide-image/slide-number placeholders. Notes text is retained/written; notes-page visual design is not certified by slide rendering.
8. **Whole-deck audit.** Every page is checked for template/master/layout/theme loss, orphan placeholders, direction mismatch, explicit/off-theme fonts/colors, missing font inventory, font floors, autofit, estimated overflow, bounds, picture/text overlap, aspect distortion, references, notes, and footer/title consistency. Retained text/notes/media/presentation IDs/source shape IDs are verified. Overflow is a conservative estimate; real PNG review is still mandatory.
9. **Evidence and change records.** The page map records actual visible text, notes, source locators/quotes/hash verification, layout/master/theme relation and rationale, picture metrics, findings, origin, and uncertainty. Build/render records contain actual software versions, file hashes, operations, artifacts, checks, and failures.

## 5. Dependencies and tested versions

Runtime inspection/build logic uses Python's standard library and direct OOXML. `python-pptx` is **not** required for ordinary inspection/adaptation, but is required by `make-fixture` and therefore `selftest`. Optional libraries/tools are detected, never installed implicitly.

| Component | Purpose | Authoring environment tested |
|---|---|---|
| Python | `>=3.10` recommended for type syntax | CPython 3.11.2 |
| `python-pptx` | Synthetic actual-template/starting-deck fixture generation | 1.0.2 |
| PyMuPDF (`pymupdf` or `fitz`) | PDF text/page count and PDF-to-PNG | 1.28.2 |
| Pillow | Broad image decoding and pixel inventory | 12.3.0 |
| `pywin32` | Windows PowerPoint COM export | 312 |
| LibreOffice `soffice`/`libreoffice` | Alternative real PPTX-to-PDF renderer | Not installed in authoring environment |
| PowerPoint | Real Office PDF export through COM | Office16 detected; image-containing test export limitation below |
| Poppler `pdftotext` | Alternative PDF text extraction | Detected |
| Poppler `pdftoppm` | Alternative PDF-to-PNG | Detected |
| Poppler `pdffonts` | Actual PDF font report when available | Not detected; font outcome reported unknown |
| `fc-list` or Windows font registry | Installed-font inventory | Windows registry; 521 families detected |

The table records tests, not pinned downloads or a license to install. Use versions supplied by `environment/resources.yaml`; record actual versions with `detect` and each run. PNG/JPEG/GIF/BMP dimensions have stdlib fallbacks; other formats need Pillow or remain unknown. Rendering requires a real Office renderer plus PyMuPDF or `pdftoppm` for previews.

## 6. Fonts, template, and export parameters

### Fonts

- Best choice: inherit the actual theme. Next choice: theme tokens or an actually installed declared family. Never claim a font exists because it is named in the plan.
- `W_FONT_NOT_INSTALLED`/`W_FONT_SUBSTITUTION` is a risk, not proof of the final substituted family. `W_OFF_THEME_FONT` identifies possible old-theme residue even when the font is installed.
- Check Latin, East Asian, symbols, equations, and Greek characters in rendered pages. `pdffonts` output is included when available; otherwise the report says unknown.
- Do not shrink below floors. Choose another actual layout, shorten without changing scientific meaning, split through an explicit new version/slide-count decision, or report the conflict and a readable alternative.

### Template

- Recommended input: `.pptx` or `.potx` with intact masters/layouts/themes/placeholders. `.ppsx`/`.pptm` inspection is supported, but macros, OLE, signatures, and show-only behavior are not certified; convert deliberately outside the Skill when required.
- Multiple masters/themes are followed through each layout relationship. A template with no actual layouts cannot be used.
- Missing title/body/picture placeholders cause actionable errors or documented fallback bounds; they are not silently replaced by a simulated master.
- Preserve the original template and starting deck. Every output path must be new.

### Export

- `render --out-dir` must be new or empty. The PDF is named after the PPTX inside that directory; previews are `slide-001.png`, etc.
- `--renderer auto`: try detected LibreOffice, then Windows PowerPoint COM if needed. `libreoffice` and `powerpoint` force one path. `--renderer-path` may identify an actually detected LibreOffice executable.
- `--preview-engine auto`: PyMuPDF first, then `pdftoppm`; either can be forced.
- `--dpi`: 72–300, default 144. `--timeout`: renderer seconds, default 180; 120 is a practical starting point for small decks.
- PDF page count and PNG count must equal PPTX slide count. Poppler filenames are sorted by numeric page suffix, including decks with 10+ pages. The render run binds all artifacts to the exact PPTX SHA-256.
- A failed export returns nonzero and retains valid partial PPTX/map/audit artifacts. If PDF export succeeds but preview generation fails, the real PDF and a failed run record are retained. Retry a transient Office/preview failure only in a new render directory/run record and retain the failed record.

## 7. `result.json` contract

The result preserves:

- exact `case_id` and a verbatim `output_contract` copy;
- **every original output-contract field**, including unknown case-specific fields;
- `status`: `partial`, `complete`, or `failed`;
- verified `artifacts` with absolute paths, kind, bytes, and actual hashes;
- `sources`, `uncertainties`, `changes`, and `checks` arrays;
- `placeholder_fields`, exactly listing original fields still null;
- actual software/render records and honest review state.

Common artifact kinds are `editable_pptx`, `rendered_pdf`, `slide_png`, `evidence_map`, `structural_audit`, `original_pptx`, `build_run`, and `render_run`. Familiar contract names such as `pptx`, `editable_pptx`, `pdf`, `rendered_pdf`, `previews`, `evidence_map`, and `structural_audit` are bound automatically when real artifacts exist. Unknown fields require agent-supplied real values; they are never filled with fabricated content.

`complete` requires all of the following:

1. One actual build and one actual render run for the same final PPTX hash.
2. Clean whole-deck audit and preserved template fingerprint.
3. Real editable PPTX, evidence map, structural audit, PDF, and every page PNG under `/app/output`.
4. Hash-identical original PPTX for adaptation.
5. Every original contract field resolved and artifacts hash-verified.
6. Genuine `agent_rendered_slide_review` attestation.

A partial result remains valid and useful. Do not delete uncertainty merely to appear complete.

## 8. Failure handling and exit codes

| Category / examples | Required response |
|---|---|
| Missing template: `E_TEMPLATE_MISSING`, `E_BASELINE_NOT_FOUND`, no layouts | Identify actual path or report `missing_template`; do not substitute a default template. |
| Missing source/image: `E_SOURCE_NOT_FOUND`, `E_FIGURE_MISSING` | Report `missing_source`; do not invent content or a visual. |
| Conflicting constraints: no title/body placeholder, slide-size mismatch, vertical mismatch | Choose/document a real readable alternative and uncertainty; otherwise stop with `layout_issue`. |
| Ambiguous claim: `E_QUOTE_MISMATCH`, `E_NUMERIC_PROVENANCE`, `E_FIGURE_REF`, `E_OVERCLAIM` | Correct quote/locator/claim from actual source or retain an explicit unresolved partial. |
| Stale base: `E_BASE_PRECONDITION`, `E_BASELINE_HASH` | Reinspect the accepted base and write a new version; never override the precondition silently. |
| Font/readability: `E_FONT_FLOOR`, `W_FONT_SUBSTITUTION`, `W_OFF_THEME_FONT` | Use theme/installed fonts and readable reflow; inspect actual glyphs. Residual retained formatting stays reported. |
| Tool failure: `E_RENDER_TOOL`, `E_PDF_TOOL`, `E_PREVIEW_TOOL` | Report missing detected dependency as `tool_failure`; do not fabricate software state. |
| Render failure: `E_RENDER_FAILED`, `E_RENDER_COM`, `E_PREVIEW_FAILED` | Keep valid partial artifacts and run log; report `render_failure`, never rename another file to PDF/PNG. |
| Contract/version: `E_OUTPUT_EXISTS`, `E_RESULT_MISSING`, `E_CASE_ID` | Preserve history, initialize early, copy the real case ID, resolve fields honestly. |

Normal exit codes: `0` success; `2` input/plan/validation error; `3` dependency/tool failure; `4` rendering failure; `5` audit/result/completion integrity failure; `130` interruption. `selftest` returns `1` when any test fails. Unexpected exceptions may return `1` with a traceback and should be treated as bugs, not converted to success.

## 9. Limitations

- The engine preserves many OOXML parts but does not semantically validate SmartArt, animations, transitions, embedded workbooks, OLE, equations, comments, custom XML, digital signatures, macros, or every third-party extension. External relationships are preserved but never fetched; linked content can remain unavailable.
- Group/nested transforms and nonuniform slide-size changes can require manual geometry decisions. Scaling is recorded and audited; it is not proof of good composition.
- Text overflow and overlap checks are heuristic. Inherited theme font metrics, renderer line breaking, and accessibility contrast require real review.
- `contain` avoids distortion but may leave whitespace. `crop` can hide scientific content and always needs reason/review. `inherited` can retain a distortion that the audit subsequently rejects.
- New tables/charts are not reconstructed. New scientific images are not generated. Complex multi-figure layouts need explicit bounds and often agent-driven iteration.
- Existing notes are preserved, but notes-page layout and notes-page rendering are outside ordinary slide PNG verification.
- Evidence matching establishes that declared text occurs at the declared locator. It does not establish that the paper is correct, that a summary is complete, or that every unmodified shape is scientifically verified.
- Template fingerprint equality proves preservation of covered package parts, not visual fidelity. Every inheritance relation and every rendered page still needs agent inspection.
- The authoring sandbox did not expose `environment/resources.yaml` or official `/input` files, so no official case was run. This package includes no official result.

## 10. Clearly synthetic minimal example

`examples/synthetic-minimal.json` and `examples/synthetic-source.md` are **interface-only, synthetic, and non-official**. The zero template hash and `REPLACE_WITH_ACTUAL_*` strings are deliberate placeholders, not actual hashes, fonts, layouts, master state, or render state. Replace them from inspection before validation. The toy source is never valid evidence for an actual case.

For a runnable synthetic whole-deck example, generate a new actual template and five-slide starting deck **outside the package**:

```bash
python3 /skills/weekly-skill/scripts/template_adapter.py make-fixture \
  --out-dir /app/work/synthetic-adapter-fixture
python3 /skills/weekly-skill/scripts/template_adapter.py validate \
  --plan /app/work/synthetic-adapter-fixture/synthetic_plan.json \
  --output /app/work/synthetic-validation.json --verify-quotes --strict
python3 /skills/weekly-skill/scripts/template_adapter.py build \
  --plan /app/work/synthetic-adapter-fixture/synthetic_plan.json \
  --output /app/work/synthetic-output/adapted-v1.pptx \
  --evidence-map /app/work/synthetic-output/evidence-map-v1.json \
  --audit /app/work/synthetic-output/audit-v1.json \
  --run-record /app/work/synthetic-output/build-v1.json \
  --original-copy /app/work/synthetic-output/original-v1.pptx \
  --verify-quotes --strict
```

The generated plan contains real hashes for those synthetic files. It tests different source/target slide sizes and themes, five-slide adaptation, one deliberately unlisted appendix, existing-picture contain fitting, retained notes, old-theme residual detection, and footers. It is not an organizer case or a prepared answer.

## 11. Self-check and authoring validation

Run outside the installed package:

```bash
python3 /skills/weekly-skill/scripts/template_adapter.py selftest \
  --out-dir /app/work/academic-template-adapter-selftest
# Only when a healthy real renderer is available, add: --render
```

The suite compiles in normal execution, generates actual synthetic PPTX packages, and checks 36 behaviors: inspection, sparse-picture cropping, numeric Poppler page ordering, quote/layout/hash validation, create and five-slide adapt modes, inheritance, stable IDs, mandatory original copy, retained unlisted content/notes, image aspect, typography normalization, horizontal mapping, every-slide footers/audit, partial result integrity, completion blocking, and distinct missing template/source/layout/reference/caption/font/stale-base/renderer failures. Generated outputs stay in the external test directory.

Authoring validation for this version: **36/36 non-render tests passed**. Real PowerPoint COM export produced a two-page PDF and two inspected PNGs for the notes-enabled create-mode deck. A clearly labeled **no-image diagnostic copy** of the five-slide adaptation produced five real PDF pages/five inspected PNGs; this diagnostic is not represented as the final image-containing deck. The local Office installation failed to open even freshly generated decks containing any PNG or JPEG, and LibreOffice was unavailable, so the final image-containing adaptation could not be rendered here. That remains a tool/render limitation, not a claimed success. The source synthetic image itself was opened and structural contain-fit checks passed.

No generated PPTX/PDF/PNG, test report, bytecode, cache, or diagnostic copy belongs in the submission package.

## 12. Maintenance

1. Read every changed file after editing; compile both scripts without writing bytecode into the package.
2. Run the full selftest in a new external directory. Add a realistic regression for every fixed defect, including meaningful nonzero failures and a genuine actual-template whole-deck case.
3. When a healthy renderer is available, render the **unmodified final image-containing adaptation**, open every page, and verify the same PPTX hash. Do not substitute a no-image diagnostic for this check.
4. Re-read generated PPTX structure and previews. Verify master/layout/placeholder/theme/footer/size relations, stable IDs, source numbers/references, retained content, and actual notes.
5. Keep `TOOL_VERSION`, `FORENSICS_VERSION`, this document, JSON Schema, examples, and test count synchronized. Record dependency versions actually detected, not desired versions.
6. Preserve backward compatibility or version the plan schema explicitly. Never weaken hash preconditions, readability floors, render requirements, or uncertainty reporting to make a test pass.
7. Before packaging, enumerate all files, verify UTF-8 text and the eight-file limit, remove caches/generated artifacts, and ensure there are no binaries, symlinks, official answers, or machine-specific resource dependencies. Verify that `GITHUB_URL.txt` contains this Skill's current public directory URL.
