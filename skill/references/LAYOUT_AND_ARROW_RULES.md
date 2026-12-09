# G02 Layout & Arrow Direction Reference Rules

This reference supplements `SKILL.md` when compiling prompts for platform image-generation models or auditing generated relationship diagrams.

## 1. Unambiguous Arrow Direction Phrasing

Image-generation models frequently invert arrows when given vague phrasing like "A connects to B" or "reverse the arrow between A and B". Always specify **both** the logical endpoints and the explicit geometric vector:

- **Good**: `Arrow E03: Tail starts at the BOTTOM border of "Input Signal A", line travels DOWNWARD-RIGHT, solid filled triangle arrowhead (▶) points into the TOP border of "Convergent Hub C".`
- **Bad**: `Fix the reversed arrow between A and C.` (Models often copy the old reversed arrow from `original.png`.)
- **Rule for corrected/reversed arrows**: NEVER describe the old wrong direction in the visual prompt—state ONLY the final correct `SOURCE ---> TARGET` direction and tag it `[CRITICAL - ARROWHEAD MUST POINT INTO TARGET]`.

## 2. Landscape-to-Portrait (`LR -> TB`) & Portrait-to-Landscape (`TB -> LR`) Anti-Crossing Norms

1. **Topological Layering First**:
   - Assign each node to a layer via Kahn topological sort so forward edges always flow monotonically (`Layer k -> Layer k+1` downward in `TB`, rightward in `LR`).
   - Within each layer, order nodes by the average position (barycenter) of their upstream/downstream neighbors to minimize diagonal crossings.
2. **Canvas Aspect Ratio Lock**:
   - `TB` / `portrait`: Target aspect ratio `W:H ≈ 2:3` to `3:4` (`H >= 1.3 * W`). Never squeeze a 5-layer vertical diagram into a square canvas.
   - `LR` / `landscape`: Target aspect ratio `W:H ≈ 3:2` to `16:10` (`W >= 1.35 * H`).
3. **Safe Margins & Wrapping**:
   - Reserve at least 6–8% blank margin on all four edges so no card border, arrowhead, or label touches the 2px outer frame.
   - Wrap long scientific phrases to 2–3 balanced lines inside rounded cards instead of shrinking font size below legibility or letting text overflow the box.

## 3. Special Relationship Visual Conventions

| Relation Type | Visual Style | Routing & Anchor Rule |
|---|---|---|
| **Normal Directed (`directed`)** | Solid line + filled triangular arrowhead (`▶`) at `target` | Exit `bottom` → enter `top` (`TB`), or exit `right` → enter `left` (`LR`). |
| **Converging Hub (`in-degree >= 2`)** | Multiple arrows entering one target box | Fan entry anchors evenly across 18%–82% of the target border so arrowheads never overlap into a blob. |
| **Branching Hub (`out-degree >= 2`)** | Multiple arrows leaving one source box | Fan exit anchors evenly across 18%–82% of the source border to prevent trunk tangles. |
| **Inhibition (`inhibition`)** | Solid line + perpendicular flat T-bar (`⊣`) touching `target` (often red/crimson `#B91C1C`) | Never use a pointed arrowhead for inhibition/suppression/blocking edges. |
| **Bidirectional (`bidirectional`)** | Solid line + filled arrowheads at both ends (`↔`) | Place between adjacent layers or side-by-side within the same layer with clear dual heads. |
| **Indirect / Putative (`dashed`)** | Dashed line (`--`) + filled arrowhead at `target` | Keep dash pitch wide enough to remain clearly dashed after rasterization. |
| **Feedback / Cycle Back-Edge** | Smooth curved arc routed outside the main layer column/row | Exit `right` → re-enter `right` (`TB`) or exit `bottom` → re-enter `bottom` (`LR`) so return arrows never slice through intermediate cards. |

## 4. VLM / OCR Read-Back Verification Checklist

When `environment/resources.yaml` exposes a VLM or OCR tool, verify `/app/output/figure.png` with these exact questions:
1. **Orientation**: Is the image clearly portrait (`H > W`) or landscape (`W > H`) matching `layout_plan.json`?
2. **Node Inventory**: List every text box visible in the image; confirm 1-to-1 match with `relations.json` (zero missing, zero garbled characters).
3. **Arrow Direction Audit**: For each edge in `relations.json`, confirm where the **pointed arrowhead** (or **T-bar**) lands—it MUST touch the `target` box, never the `source` box.
4. **Legibility**: Confirm zero overlapping text labels, zero arrows passing directly through text, and zero clipped edges.
