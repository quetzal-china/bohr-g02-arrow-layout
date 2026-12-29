<p align="center">
  <img src="assets/hero-banner.svg" alt="Bohr G02 — Relationship Diagram Arrow Correction &amp; Layout Reflow" width="100%" />
</p>

<h1 align="center">Bohr G02 · Relationship Diagram Arrow Correction &amp; Layout Reflow</h1>

<p align="center">
  <strong>Deterministic directed-graph arrow correction and portrait/landscape layout reflow for scientific diagrams — Kahn topological layering, collision-free side-lane routing, dual-reference conditioning, and zero-<code>cv2</code> verification.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Bohrium%20G02%20Best-92.00%2F100%20%C2%B7%205%2F5-2B5E4E?style=flat-square&labelColor=141413" alt="Bohrium G02 best score 92.00/100" />
  <img src="https://img.shields.io/badge/Python-3.10%2B%20Zero%20cv2-55524C?style=flat-square&labelColor=141413" alt="Python 3.10+ Zero cv2" />
  <img src="https://img.shields.io/badge/Pytest-19%2F19%20Passed-2B5E4E?style=flat-square&labelColor=141413" alt="Pytest 19/19 Passed" />
  <img src="https://img.shields.io/badge/Harbor%20Pack-9%20UTF--8%20Files%20%C2%B7%20126.2%20KiB-C85D3E?style=flat-square&labelColor=141413" alt="Harbor Pack Verified" />
</p>

<p align="center">
  <a href="#why-bohr-g02">Problem vs. Solution</a> ·
  <a href="#before--after">Before &amp; After</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#verified-results">Verified Results</a> ·
  <a href="#repository-layout">Repository Layout</a>
</p>

```bash
# 1-line offline demo (requires pillow, numpy, scipy; zero cv2)
python -B examples/demo.py
```

---

## Why Bohr G02?

Asking multimodal image-editing models directly to "reverse these converging arrows and reflow this horizontal mechanism diagram into a vertical figure" routinely fails: models copy the old reversed arrowheads from `original.png`, crush parallel boxes together, slice skip-layer lines straight through intermediate labels, or return a landscape image when portrait was requested. **Bohr G02** replaces free-form prompt guessing with a deterministic, zero-`cv2`, 5-step closed loop.

| Scientific Diagram Reflow Challenge | Naive Prompt-Only Workflow | **Bohr G02 Closed-Loop Skill** |
|---|---|---|
| **Reversed & Converging Arrows** | Image models inherit old arrow directions from `original.png` or tangle arrowheads converging on one hub. | **Explicit Vector Prompts + Fanned Anchors**: Fans converging/branching endpoints across `18%–82%` of box borders, distinguishes filled triangles (`▶`), inhibition T-bars (`⊣`), bidirectional (`↔`), and dashed links, and tags corrected edges explicitly. |
| **Landscape ↔ Portrait Orientation Drift** | Reflowing `1400×800` → portrait often yields square or landscape canvases, or overlaps wide parallel rows. | **Dynamic Zero-Overlap Canvas + Hard Gate**: Kahn topological layering + 2-pass barycenter ordering dynamically scales canvas dimensions (`≥1200px`, zero overlap even with 7 parallel nodes), enforced by `verify_g02.py` (`orientation_mismatch` hard `FAIL`). |
| **Skip-Layer & Feedback Line Crossings** | Direct connectors and return cycles cut straight across intermediate node text boxes. | **Bounding-Box Collision Side-Lane Routing**: `render_layout_fallback.py` samples routed edges against intermediate node boxes and automatically pushes colliding skip-layer and feedback arcs into clean outer side lanes. |
| **Messy `relations.json` Schemas** | Rigid parsers break on `entities`/`connections`, `from`/`to`, leftward arrows, or infix labels. | **Tolerant Multi-Schema Parser**: Handles `A ← B` / `C <- D` endpoint swapping, extracts infix labels/types (`X --activates--> Y`, `P -inhibits-| Q`, `M <--feedback-- N`) with zero ghost nodes, and logs unparseable text to `unparsed_relations`. |
| **Single- vs. Dual-Reference Contradictions & Unverified Claims** | Passing a single blueprint with a dual-reference prompt tells the model to ignore its own blueprint; unverified logs claim arrows are fixed. | **Reference-Mode Compiler + Strict Readback Gate**: `--reference-mode dual|blueprint_only` eliminates prompt contradictions; `--readback-json` cross-checks every observed arrow and exits non-zero (withholding `result.json`) if any arrow is reversed. |
| **Minimal Sandbox Portability** | `import cv2` breaks in lightweight Linux/Harbor containers due to `libGL.so` and heavy wheels. | **100% Zero `cv2`**: Pure Python `stdlib + Pillow + NumPy + SciPy + Matplotlib`, locked by `sys.modules["cv2"] = None` regression testing and `tools/pack_check.py`. |

---

## Before & After

<p align="center">
  <img src="assets/before-after.svg" alt="Bohr G02 Before and After Arrow Correction and Portrait Reflow" width="100%" />
</p>

---

## Architecture

<p align="center">
  <img src="assets/architecture.svg" alt="Bohr G02 5-Step Closed-Loop Architecture" width="100%" />
</p>

### 5-Step Deterministic Pipeline (`skill/scripts/`)

1. **`inspect_g02.py`** — Tolerantly parses `/input/relations.json` across `nodes`/`entities`, `edges`/`relations`/`connections`, `source`/`target`, `from`/`to`, leftward shorthand arrows, and infix-labeled edges; measures `/input/original.png` dimensions, orientation, background, and accent palette; detects target flow (`TB`/`LR`/`BT`/`RL`); and inventories image-gen / VLM / OCR tools from `environment/resources.yaml`.
2. **`build_layout_plan.py`** — Runs Kahn topological layering (with deterministic cycle-breaking for feedback loops) and 2-pass barycenter crossing reduction, allocates non-overlapping coordinates on a `≥1200px` orientation-locked canvas (`layout_plan.json`), and compiles conflict-free prompts (`layout_prompt.txt`) for `--reference-mode dual`, `blueprint_only`, or `original_only`.
3. **`render_layout_fallback.py`** — Publication-grade deterministic renderer (Pillow + standard library) that builds `/app/work/layout_blueprint.png` (for dual-reference conditioning) or serves as an exact fallback renderer (`figure.png`), with CJK/Latin font selection, palette inheritance, fanned anchors, inhibition T-bars, bidirectional heads, and collision-free side-lane routing.
4. **`verify_g02.py`** — Zero-`cv2` quantitative auditor (`PIL + numpy + scipy`) enforcing strict target orientation (`H > W` for portrait, `W > H` for landscape), minimum resolution (`≥480px`), non-blank ink density, 2px outer border clipping, connected visual component count, and color-histogram cosine harmony with `original.png`.
5. **`write_g02_outputs.py`** — Generates structured `changes.md` (layout summary, full node retention table, before → after arrow table, metrics, and VLM/OCR readback status), blocks delivery with a non-zero exit if `--readback-json` detects a reversed arrow or corrupted/missing PNG, and writes contract-validated `result.json` (`allow_nan=False`).

---

## Quick Start

### Prerequisites

```bash
pip install pillow numpy scipy pytest
```

### One-Command CLI Demo

Run a complete landscape-to-portrait (`1400×800` → `1200×1536`) mechanism reflow, shorthand leftward/infix parser check, skip-layer clearance verification, orientation & reversed-arrow readback interception, and contract-validated output generation (uses an ephemeral temp directory by default; pass `--out-dir ./demo_out` to inspect the generated PNG and reports):

```bash
PYTHONDONTWRITEBYTECODE=1 python examples/demo.py
```

#### Verified Terminal Output Excerpt

```text
======================================================================================================
 BOHR G02 LIVE CLI DEMO | Scientific Diagram Arrow Correction & Layout Reflow (Zero cv2)
======================================================================================================
 Runtime Engine   : Python 3.13.17 | PIL + NumPy + SciPy | cv2 imported: False
 Input Diagram    : original.png (1400x800, landscape) -> Target: portrait (TB)
 Graph Topology   : 6 nodes, 7 edges | corrected=2 | converging=['N3', 'N5'] | back_edges=1
 Prompt Contracts : dual_ref=True | blueprint_only_no_contradiction=True | side_lane_rerouted=1 | skip_E5_clears_N4=True

+-------------------------+------------------------+-----------------------------------+--------------------------------------+
| Pipeline Stage / Gate   | Measured Output        | Key Metric / Evidence             | Verdict                              |
+-------------------------+------------------------+-----------------------------------+--------------------------------------+
| 1. Reflow & Render (TB) | 1200x1536 (portrait)   | clip=0.0000, hist_cos=1.000       | PASS (Zero Overlap / Clear Skip)     |
| 2. Shorthand Parser     | 4 edges, 0 ghost nodes | A<-B => B->A, unparsed=1          | PASS (Left Swap + Infix)             |
| 3. Gate: Wrong Orient   | 1400x800 (landscape)   | target=portrait (H > W)           | FAIL (Blocked: orientation_mismatch) |
| 4. Gate: Reversed Arrow | Readback E1: N3 -> N1  | Expected E1: N1 -> N3             | FAIL (Blocked: result.json withheld) |
| 5. Verified Delivery    | 6/6 nodes, 7/7 edges   | allow_nan=False, valid PNG header | PASS (Contract OK)                   |
+-------------------------+------------------------+-----------------------------------+--------------------------------------+

 Contract Deliverables:
   - figure.png      217,679 bytes  [OK]
   - changes.md        3,102 bytes  [OK]
   - result.json          89 bytes  [OK]

======================================================================================================
```

### Run Test Suite & Harbor Preflight Check

```bash
PYTHONDONTWRITEBYTECODE=1 pytest -v tests/test_g02.py
PYTHONDONTWRITEBYTECODE=1 python tools/pack_check.py
```

---

## Verified Results

Official scores and leaderboard position are recorded separately below. The local checks cover the submitted revision.

| Verification Dimension | Verified Result | Details |
|---|---|---|
| **Official best score** | **`92.00 / 100`** | [Attempt 153000](https://play.bohrium.com/api/attempts/153000) |
| **Latest official score** | **`90.00 / 100`** | [Attempt 153638](https://play.bohrium.com/api/attempts/153638), fifth submission (`5/5` used) |
| **G02 leaderboard** | **`#6 / 19`** | [Public leaderboard snapshot, 2026-12-10 15:35 UTC+8](https://play.bohrium.com/api/leaderboard?challenge_id=challenge-1233bebf) |
| **Automated Test Suite (`pytest -v`)** | **`19 / 19 PASSED`** | Covers `G02-R01` portrait reflow, portrait→landscape multi-schema branching, feedback cycle + inhibition T-bar + CJK, orientation failure gate, missing/corrupted PNG block, dual & `blueprint_only` prompt contracts, 7-node same-row zero overlap, leftward/infix parser, skip-layer side-lane clearance, reversed-arrow readback, preserved parenthesized labels, actual text bounds, shared-port separation, empty placeholder rejection, and execution with `cv2` and `matplotlib` disabled |
| **Harbor Pack Preflight (`pack_check.py`)** | **`ok: true` (0 errors)** | **`9`** pure UTF-8 text files in `skill/`, **`129,224` bytes (`126.2 KiB`)** total, `SKILL.md` = `112` lines, zero `__pycache__`/`.pyc`/binaries/symlinks/secrets/`cv2` |
| **CLI End-to-End Demo (`examples/demo.py`)** | **Exit `0`** | Portrait `1200×1536` (`border_clip_ratio=0.0000`, `color_hist_cosine=1.000`), skip-layer clearance verified, wrong-orientation & reversed-arrow gates blocked |

### Version History

| Version | Commit | Key Upgrade |
|---|---|---|
| **`v1`** | `860c584` | Initial 5-step zero-`cv2` closed loop: multi-schema parser, Kahn + barycenter layout planner, matplotlib fallback renderer, quantitative verifier, and contract writer |
| **`v2`** | `6c13456` | Dual-reference blueprint conditioning (`original.png` style + `layout_blueprint.png` geometry), crisp arrowheads, VLM readback protocol, and before/after `changes.md` table |
| **`v3`** | `b7e9a08` | Added `--reference-mode blueprint_only` conflict-free prompt mode, dynamic 7-node portrait zero-overlap canvas sizing, and structured `--readback-json` recording |
| **`v4`** | `59f8f22` | Added leftward-arrow & infix-label shorthand parsing (zero ghost nodes), bounding-box collision side-lane routing for skip-layer edges, and hard non-zero readback blocking on reversed arrows |

### Honest Limitations

- **Offline Deterministic Rendering vs. Platform Image Models**: Local tests and `examples/demo.py` validate the full closed loop using synthetic PNGs and `render_layout_fallback.py`; external multimodal image-generation and VLM/OCR APIs are invoked at evaluation time only when declared in `environment/resources.yaml`.
- **Fonts**: The fallback uses locally installed fonts. Install a CJK font such as Noto Sans CJK or Microsoft YaHei where Chinese labels are required.
- **Ultra-Dense Graphs (>25 Nodes)**: For very large, densely cross-connected graphs (>25 nodes with heavy multi-layer edge crossing), static layered coordinates remain overlap-free for node cards, but edge label placement may still benefit from platform image-model refinement or manual touch-ups.

---

## Repository Layout

Strict separation keeps [`skill/`](skill/) 100% pure UTF-8 Harbor-compliant and byte-for-byte locked to the verified submission, while visual assets and runnable demos live outside `skill/`:

```text
bohr-g02-arrow-layout/
├── skill/                                  # [LOCKED Harbor Submission Bundle — 9 pure UTF-8 text files, 126.2 KiB]
│   ├── SKILL.md                            # 5-step closed-loop entrypoint (114 lines)
│   ├── SUBMISSION.md                       # Bohrium submission report (好任务 / 好作品 / 好效果)
│   ├── GITHUB_URL.txt                      # Canonical repository URL
│   ├── references/
│   │   └── LAYOUT_AND_ARROW_RULES.md       # Unambiguous arrow phrasing, anti-crossing & VLM checklist
│   └── scripts/
│       ├── inspect_g02.py                  # Step 1: Multi-schema relations parser, image metrics & resource scan
│       ├── build_layout_plan.py            # Step 2: Kahn layering, barycenter sort, canvas sizing & prompt compiler
│       ├── render_layout_fallback.py       # Step 3: Zero-cv2 publication-grade renderer & side-lane collision router
│       ├── verify_g02.py                   # Step 4: Quantitative orientation, clipping, density & palette audit
│       └── write_g02_outputs.py            # Step 5: changes.md, VLM readback mismatch gate & contract result.json
├── examples/
│   └── demo.py                             # One-command CLI showcase (zero cv2, ephemeral temp dir by default)
├── assets/
│   ├── hero-banner.svg                     # Hero banner illustration
│   ├── before-after.svg                    # Before/After arrow correction & portrait reflow comparison
│   └── architecture.svg                    # 5-step closed-loop architecture diagram
├── tests/
│   └── test_g02.py                         # 19-test end-to-end, routing, readback & zero-cv2 regression suite
└── tools/
    └── pack_check.py                       # Harbor UTF-8 / zero-cv2 / secret-scan preflight checker
```
