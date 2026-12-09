---
name: scientific-diagram-arrow-relayout
description: >-
  Correct directed arrows, connection endpoints, and relationship types while
  relayouting scientific flowcharts and mechanism diagrams between portrait (TB)
  and landscape (LR) orientations without dropping nodes, labels, or visual
  style. Produces figure.png, changes.md, and result.json.
---

# Scientific Relationship Diagram Arrow Correction & Layout Relayout (G02)

This skill guides an AI agent (including text-only terminal harnesses) through a deterministic 5-step closed loop for correcting arrow directions/endpoints and relayouting scientific relationship diagrams (`/input/original.png`) according to `/input/relations.json`.

All helper scripts live under `/skills/weekly-skill/scripts/` (or `./scripts/` relative to this file) and rely strictly on Python stdlib + `PIL + numpy + scipy + matplotlib` (**zero `cv2`**).

## Mandatory Step 0 — Read All Inputs & Environment Resources First

Before making any decision or calling any model, read:
1. `/input/task.md` — specific arrow corrections, target layout direction (portrait/vertical vs landscape/horizontal), and formatting requirements.
2. `/input/case.json` — `case_id`, `title`, `input_files`, `output_root` (`/app/output`), and `output_contract`.
3. `/input/relations.json` — authoritative node inventory, directed edges (`source -> target`), relation types/labels, and target layout hints.
4. `/input/capability_scope.json` — allowed modifications and strict scope boundaries.
5. `environment/resources.yaml` (check `/app/environment/resources.yaml` or `environment/resources.yaml`) — declared image-generation / image-editing APIs or CLIs and VLM / OCR verification tools.

## Non-Negotiable Scientific & Layout Rules

- **100% Directed Arrow & Endpoint Fidelity**: Every arrow tail MUST start at `source` and every arrowhead MUST point into `target` exactly as specified in `/input/relations.json`. Use filled triangles (`▶`) for normal activation/flow, flat T-bars (`⊣`) for inhibition/suppression, double heads (`↔`) for bidirectional relations, and dashed arrows for indirect/weak links.
- **Strict Target Orientation**: When vertical/portrait (`竖版`/`竖排`/`TB`) is requested, output `figure.png` MUST have `height > width` with top-to-bottom progression. When horizontal/landscape (`横版`/`横排`/`LR`) is requested, output `figure.png` MUST have `width > height` with left-to-right progression.
- **Zero Dropped Content**: NEVER delete, merge, or abbreviate nodes, labels, or edges to save space. Expand canvas dimensions, wrap multi-word labels cleanly, and increase inter-layer spacing instead.
- **Anti-Crossing & Anti-Occlusion**: Fan converging/branching arrows onto separate border anchor points; route skip-layer and feedback/cycle arrows cleanly around outer margins so arrows never cut across text boxes.
- **Visual Style Inheritance**: Preserve the background tone, color family, and scientific tone of `/input/original.png` unless `/input/task.md` requests a style change.
- **Honor `output_contract`**: Always generate actual files under `/app/output/` (`figure.png`, `changes.md`, and `result.json` containing `case_id` + all contract fields).

---

## 5-Step Closed-Loop Workflow

### Step 1 — Inspect Inputs, Relations, Original Image & Runtime Resources
Run `inspect_g02.py` to tolerantly parse `/input/relations.json` (across `nodes`/`edges`, `relations`, `connections`, `from`/`to`, `source`/`target`, and shorthand string schemas), measure `/input/original.png` (dimensions, orientation, background, dominant/accent palette), detect target orientation, and list available tools from `environment/resources.yaml`:

```bash
python3 /skills/weekly-skill/scripts/inspect_g02.py \
  --input-dir /input \
  --out /app/work/inspect_report.json
```

Review `/app/work/inspect_report.json`:
- Confirm `relations.node_count`, `relations.edge_count`, and every parsed edge's `source -> target` and `type`.
- Confirm `target_layout.orientation` (`portrait` or `landscape`) and `target_layout.flow_direction` (`TB`, `LR`, `BT`, `RL`).
- Check `resources.image_gen_tools` and `resources.vlm_ocr_tools`.

### Step 2 — Build Topological Layout Blueprint & Precision Prompt
Run `build_layout_plan.py` to execute Kahn topological layering (with cycle-breaking fallback for feedback loops), 2-pass barycenter crossing reduction, non-overlapping coordinate allocation, and precision prompt compilation:

```bash
python3 /skills/weekly-skill/scripts/build_layout_plan.py \
  --inspect-report /app/work/inspect_report.json \
  --out /app/work/layout_plan.json \
  --prompt-out /app/work/layout_prompt.txt
```
*(Pass `--flow-direction TB|LR|BT|RL` only if overriding auto-detection.)*

Consult `references/LAYOUT_AND_ARROW_RULES.md` for unambiguous arrow phrasing, converging/branching spacing, and cycle routing conventions.

### Step 3 — Generate `/app/output/figure.png`
1. **Primary path (platform image-generation / editing model)**: If `resources.image_gen_tools` is non-empty:
   - First optionally render a deterministic structural guide image to `/app/work/layout_guide.png` using `render_layout_fallback.py` (helps image models nail exact portrait/landscape geometry and zero arrow inversions).
   - Call the declared platform image-generation/editing model with `/input/original.png` as visual style reference (and `/app/work/layout_guide.png` if multi-image reference is supported), passing `/app/work/layout_prompt.txt` and matching the target portrait/landscape aspect ratio from `layout_plan.json`.
   - Save the generated image to `/app/output/figure.png`.
2. **Deterministic fallback path (`render_layout_fallback.py`)**: If `environment/resources.yaml` provides no image-generation tool, OR if repeated image-model generations still invert arrows or drop nodes, render a publication-grade vector-crisp PNG directly from `layout_plan.json`:

```bash
python3 /skills/weekly-skill/scripts/render_layout_fallback.py \
  --layout-plan /app/work/layout_plan.json \
  --output /app/output/figure.png
```

### Step 4 — Quantitative Layout Audit & Optional VLM/OCR Read-Back
Run `verify_g02.py` (zero `cv2`) to audit `/app/output/figure.png` against `layout_plan.json` and `/input/original.png`:

```bash
python3 /skills/weekly-skill/scripts/verify_g02.py \
  --original /input/original.png \
  --candidate /app/output/figure.png \
  --layout-plan /app/work/layout_plan.json \
  --out /app/work/verify_report.json
```

Check `/app/work/verify_report.json`:
- `status == "PASS"` — confirms strict target orientation (`H > W` for portrait/TB, `W > H` for landscape/LR), resolution >= 480px, non-blank content density, zero 2px edge clipping, multiple distinct visual components, and palette harmony.
- **If `resources.vlm_ocr_tools` is non-empty**: Call the environment's VLM/OCR tool on `/app/output/figure.png` to verify EVERY node label is present and spelled accurately, and EVERY arrow head points strictly from `source` to `target` (especially reversed/converging/inhibition edges).
- **Iterate up to 2–3 rounds** if `verify_g02.py` returns `FAIL` or VLM/OCR detects an inverted arrow, missing node, or overlapping label: refine the prompt (or fall back to `render_layout_fallback.py`) and re-verify.

### Step 5 — Write `changes.md` & Contract-Validated `result.json`
Once `/app/output/figure.png` passes verification, run `write_g02_outputs.py`:

```bash
python3 /skills/weekly-skill/scripts/write_g02_outputs.py \
  --case-json /input/case.json \
  --layout-plan /app/work/layout_plan.json \
  --verify-report /app/work/verify_report.json \
  --render-method image_gen_model
```
*(Use `--render-method deterministic_fallback` if produced via `render_layout_fallback.py`, and pass `--vlm-notes "..."` if VLM/OCR read-back was performed.)*

Confirm the script exits `0` and prints `"status": "OK"`, verifying:
- `/app/output/figure.png` exists and is non-empty.
- `/app/output/changes.md` exists and documents layout changes, complete node retention, every directed arrow/correction, and verification metrics.
- `/app/output/result.json` exists, is valid UTF-8 JSON (`allow_nan=False`), contains `case_id`, and matches every required field in `/input/case.json`'s `output_contract`.
