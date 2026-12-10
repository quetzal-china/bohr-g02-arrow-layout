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
  --reference-mode dual \
  --out /app/work/layout_plan.json \
  --prompt-out /app/work/layout_prompt.txt
```
*(Pass `--flow-direction TB|LR|BT|RL` only if overriding auto-detection. **CRITICAL**: If the platform image tool only accepts a SINGLE reference image, pass `--reference-mode blueprint_only` so `layout_prompt.txt` tells the model to preserve every arrow in `/app/work/layout_blueprint.png` verbatim instead of contradicting it!)*

Consult `references/LAYOUT_AND_ARROW_RULES.md` for unambiguous arrow phrasing, converging/branching spacing, and cycle routing conventions.

### Step 3 — Generate Dual-Reference Blueprint & `/app/output/figure.png`
1. **ALWAYS render the deterministic topological blueprint first**:
   ```bash
   python3 /skills/weekly-skill/scripts/render_layout_fallback.py \
     --layout-plan /app/work/layout_plan.json \
     --output /app/work/layout_blueprint.png
   ```
   `/app/work/layout_blueprint.png` is a high-resolution (≥1200px) publication-grade structural reference locking the exact target orientation (`portrait`/`TB` or `landscape`/`LR`), every node box, and every authoritative directed arrow (`source -> target`, converging fans, branching, inhibition T-bars, bidirectional heads).
2. **Primary path (platform image-generation / editing model with Dual-Reference Conditioning)**: If `resources.image_gen_tools` is non-empty:
   - Pass **BOTH** `/input/original.png` (visual style, color palette & aesthetic reference ONLY) **AND** `/app/work/layout_blueprint.png` (strict spatial layout, orientation & 100% authoritative arrow-direction blueprint) together with `/app/work/layout_prompt.txt` to the declared image-generation model.
   - Match the target portrait/landscape aspect ratio from `layout_plan.json` and save the result to `/app/output/figure.png`.
   - *(If the platform image tool only accepts ONE reference image, re-run Step 2 with `--reference-mode blueprint_only` and pass `/app/work/layout_blueprint.png` + the updated `/app/work/layout_prompt.txt` so the prompt strictly locks the blueprint's arrows without contradiction.)*
3. **Deterministic fallback path**: If `environment/resources.yaml` provides no image-generation tool, OR if the image model still inverts arrows or drops nodes after retries, copy `/app/work/layout_blueprint.png` directly to `/app/output/figure.png` to guarantee 100% arrow and layout accuracy.

### Step 4 — Quantitative Audit & Mandatory Multi-Round VLM/OCR Read-Back
Run `verify_g02.py` (zero `cv2`) to audit `/app/output/figure.png` against `layout_plan.json` and `/input/original.png`:

```bash
python3 /skills/weekly-skill/scripts/verify_g02.py \
  --original /input/original.png \
  --candidate /app/output/figure.png \
  --layout-plan /app/work/layout_plan.json \
  --out /app/work/verify_report.json
```

Check `/app/work/verify_report.json`:
- `status == "PASS"` — confirms strict target orientation (`H > W` for portrait/TB, `W > H` for landscape/LR), resolution ≥ 480px, non-blank content density, zero 2px edge clipping, distinct visual components, and palette harmony.
- **Mandatory VLM/OCR Read-Back (whenever `resources.vlm_ocr_tools` is non-empty)**: Inspect `/app/output/figure.png` and verify all 3 items strictly against `/input/relations.json`:
  1. **Node Completeness**: Total node count and every node name are 100% present and legible.
  2. **Arrowhead Direction Fidelity**: For EVERY directed edge `source -> target`, the pointed arrowhead (or flat inhibition T-bar) lands strictly on `target` — pay extra attention to corrected/reversed and converging arrows!
  3. **Layout & Legibility**: Overall orientation (portrait vs landscape) matches target with zero text occlusion or overlapping labels.
- **Multi-Round Self-Correction (up to 3 rounds)**: If `verify_g02.py` returns `FAIL` OR any VLM/OCR check fails, immediately regenerate with tightened prompt + `/app/work/layout_blueprint.png` and re-verify. If an image model still fails arrow fidelity after 3 rounds, promote `/app/work/layout_blueprint.png` to `/app/output/figure.png` and re-verify so 100% accuracy is delivered.

### Step 5 — Write `changes.md` & Contract-Validated `result.json`
Once `/app/output/figure.png` passes verification, run `write_g02_outputs.py`:

```bash
python3 /skills/weekly-skill/scripts/write_g02_outputs.py \
  --case-json /input/case.json \
  --layout-plan /app/work/layout_plan.json \
  --verify-report /app/work/verify_report.json \
  --render-method image_gen_model
```
*(Use `--render-method deterministic_fallback` if produced via `render_layout_fallback.py`; pass `--readback-json /app/work/readback.json` and/or `--vlm-notes "..."` to record actual VLM/OCR observed node/arrow evidence in `changes.md`.)*

Confirm the script exits `0` and prints `"status": "OK"`, verifying:
- `/app/output/figure.png` exists and is non-empty.
- `/app/output/changes.md` exists and documents layout changes, complete node retention, every directed arrow/correction, and verification metrics.
- `/app/output/result.json` exists, is valid UTF-8 JSON (`allow_nan=False`), contains `case_id`, and matches every required field in `/input/case.json`'s `output_contract`.
