#!/usr/bin/env python3
"""Build a deterministic topological layout blueprint and precision image-generation prompt for G02.

Supports TB (portrait), LR (landscape), BT, RL layouts, Kahn topological layering with cycle-breaking
fallback, barycenter crossing reduction, converging/branching/bidirectional/inhibition edges.
Zero cv2 dependencies.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Any


DEFAULT_ACCENT_HEXES = [
    "#2B5C8F",
    "#2E7D6F",
    "#B86B2B",
    "#6B4E8C",
    "#3B7A9E",
    "#9E4B5B",
]


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return (43, 92, 143)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _tint_hex(hex_color: str, factor: float = 0.86) -> str:
    """Blend hex color toward white for clean card fills."""
    r, g, b = _hex_to_rgb(hex_color)
    nr = int(round(r + (255 - r) * factor))
    ng = int(round(g + (255 - g) * factor))
    nb = int(round(b + (255 - b) * factor))
    return "#{:02x}{:02x}{:02x}".format(nr, ng, nb)


def _compute_layers_kahn(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> tuple[dict[str, int], set[int]]:
    """Assign each node a topological layer using Kahn's algorithm with cycle-breaking fallback.

    Returns (node_id -> layer_index, set_of_back_edge_indices).
    """
    node_ids = [n["id"] for n in nodes]
    order_index = {nid: i for i, nid in enumerate(node_ids)}

    adj: dict[str, list[tuple[str, int]]] = defaultdict(list)
    indeg: dict[str, int] = {nid: 0 for nid in node_ids}
    outdeg: dict[str, int] = {nid: 0 for nid in node_ids}

    for idx, e in enumerate(edges):
        u, v = e["source"], e["target"]
        if u == v:
            continue
        if e.get("type") == "bidirectional":
            # Orient bidirectional edge along input order for layering without creating a 2-cycle
            if order_index.get(u, 0) > order_index.get(v, 0):
                u, v = v, u
        adj[u].append((v, idx))
        indeg[v] = indeg.get(v, 0) + 1
        outdeg[u] = outdeg.get(u, 0) + 1

    # Kahn ordering with deterministic cycle-breaking
    rem_indeg = dict(indeg)
    visited: set[str] = set()
    topo_order: list[str] = []
    ready = deque(sorted([nid for nid in node_ids if rem_indeg[nid] == 0], key=lambda x: order_index[x]))

    while len(topo_order) < len(node_ids):
        if not ready:
            # Break cycle: pick unvisited node with smallest remaining in-degree, then largest out-degree
            candidates = [nid for nid in node_ids if nid not in visited]
            pick = min(candidates, key=lambda x: (rem_indeg[x], -outdeg[x], order_index[x]))
            ready.append(pick)
        u = ready.popleft()
        if u in visited:
            continue
        visited.add(u)
        topo_order.append(u)
        for v, _ in adj.get(u, []):
            if v not in visited:
                rem_indeg[v] = max(0, rem_indeg[v] - 1)
                if rem_indeg[v] == 0:
                    ready.append(v)

    topo_pos = {nid: i for i, nid in enumerate(topo_order)}
    back_edge_indices: set[int] = set()

    # Identify back-edges (including self-loops)
    dag_preds: dict[str, list[str]] = defaultdict(list)
    for idx, e in enumerate(edges):
        u, v = e["source"], e["target"]
        if u == v:
            back_edge_indices.add(idx)
            continue
        if e.get("type") == "bidirectional":
            if topo_pos[u] < topo_pos[v]:
                dag_preds[v].append(u)
            else:
                dag_preds[u].append(v)
            continue
        if topo_pos[u] >= topo_pos[v]:
            back_edge_indices.add(idx)
        else:
            dag_preds[v].append(u)

    # Longest-path layer assignment on the DAG backbone
    layer_of: dict[str, int] = {}
    hint_map = {n["id"]: n.get("layer_hint") for n in nodes}
    for nid in topo_order:
        preds = dag_preds.get(nid, [])
        if not preds:
            base = 0
        else:
            base = max(layer_of[p] + 1 for p in preds)
        hint = hint_map.get(nid)
        if isinstance(hint, int) and hint >= 0:
            base = max(base, hint)
        layer_of[nid] = base

    # Compress empty layers if any
    used_layers = sorted(set(layer_of.values()))
    remap = {old: new for new, old in enumerate(used_layers)}
    layer_of = {nid: remap[lv] for nid, lv in layer_of.items()}
    return layer_of, back_edge_indices


def _order_layers_barycenter(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    layer_of: dict[str, int],
    back_edge_indices: set[int],
) -> list[list[str]]:
    """Order nodes within each layer using 2-pass barycenter heuristic to reduce edge crossings."""
    order_index = {n["id"]: i for i, n in enumerate(nodes)}
    num_layers = (max(layer_of.values()) + 1) if layer_of else 0
    layers: list[list[str]] = [[] for _ in range(num_layers)]
    for n in nodes:
        layers[layer_of[n["id"]]].append(n["id"])

    if num_layers <= 1:
        return layers

    preds: dict[str, list[str]] = defaultdict(list)
    succs: dict[str, list[str]] = defaultdict(list)
    for idx, e in enumerate(edges):
        if idx in back_edge_indices:
            continue
        u, v = e["source"], e["target"]
        if layer_of.get(u, 0) < layer_of.get(v, 0):
            succs[u].append(v)
            preds[v].append(u)
        elif layer_of.get(v, 0) < layer_of.get(u, 0):
            succs[v].append(u)
            preds[u].append(v)

    for _ in range(2):
        # Forward sweep
        for lv in range(1, num_layers):
            prev_pos = {nid: i for i, nid in enumerate(layers[lv - 1])}
            layers[lv].sort(
                key=lambda nid: (
                    sum(prev_pos[p] for p in preds[nid] if p in prev_pos) / max(1, sum(1 for p in preds[nid] if p in prev_pos))
                    if any(p in prev_pos for p in preds[nid])
                    else order_index[nid],
                    order_index[nid],
                )
            )
        # Backward sweep
        for lv in range(num_layers - 2, -1, -1):
            next_pos = {nid: i for i, nid in enumerate(layers[lv + 1])}
            layers[lv].sort(
                key=lambda nid: (
                    sum(next_pos[s] for s in succs[nid] if s in next_pos) / max(1, sum(1 for s in succs[nid] if s in next_pos))
                    if any(s in next_pos for s in succs[nid])
                    else order_index[nid],
                    order_index[nid],
                )
            )

    return layers


def _edge_direction_phrase(
    src_box: dict[str, float],
    tgt_box: dict[str, float],
    flow_direction: str,
    is_back_edge: bool,
) -> str:
    dx = tgt_box["cx"] - src_box["cx"]
    dy = tgt_box["cy"] - src_box["cy"]
    # Note: y grows downward in image coordinates
    parts: list[str] = []
    if abs(dy) > 25:
        parts.append("DOWNWARD" if dy > 0 else "UPWARD")
    if abs(dx) > 25:
        parts.append("RIGHTWARD" if dx > 0 else "LEFTWARD")
    dir_str = "-" .join(parts) if parts else "ADJACENT"
    if is_back_edge:
        return f"{dir_str} (feedback/cycle return arc routed along the outer margin)"
    return dir_str


def build_layout_plan(
    inspect_report: dict[str, Any],
    flow_direction_override: str | None = None,
    reference_mode: str = "dual",
) -> tuple[dict[str, Any], str]:
    relations = inspect_report.get("relations", {})
    nodes: list[dict[str, Any]] = list(relations.get("nodes", []))
    edges: list[dict[str, Any]] = list(relations.get("edges", []))
    image_info = inspect_report.get("image", {})
    target_layout = dict(inspect_report.get("target_layout", {}))

    flow_dir = (flow_direction_override or target_layout.get("flow_direction") or "TB").upper()
    if flow_dir not in ("TB", "LR", "BT", "RL"):
        flow_dir = "TB"
    target_orientation = "portrait" if flow_dir in ("TB", "BT") else "landscape"

    layer_of, back_edge_indices = _compute_layers_kahn(nodes, edges)
    layers = _order_layers_barycenter(nodes, edges, layer_of, back_edge_indices)
    if flow_dir in ("BT", "RL"):
        layers = list(reversed(layers))
        layer_of = {nid: lv for lv, bucket in enumerate(layers) for nid in bucket}

    num_layers = max(1, len(layers))
    max_per_layer = max((len(b) for b in layers), default=1)

    # Dynamically size canvas from actual per-layer node counts + min_gap so ZERO box overlap is mathematically guaranteed
    min_gap_x = 40.0
    min_gap_y = 36.0
    min_box_w = 210.0
    min_box_h = 92.0
    if target_orientation == "portrait":
        req_usable_w = max_per_layer * min_box_w + max(0, max_per_layer - 1) * min_gap_x
        canvas_w = max(1200, int(math.ceil(req_usable_w / 0.84)))
        req_usable_h = num_layers * min_box_h + max(0, num_layers - 1) * 90.0
        min_h = int(math.ceil(canvas_w * 1.28))
        canvas_h = max(min_h, int(math.ceil(req_usable_h / 0.82)), 270 * num_layers + 320)
    else:
        req_usable_h = max_per_layer * min_box_h + max(0, max_per_layer - 1) * min_gap_y
        canvas_h = max(1200, int(math.ceil(req_usable_h / 0.82)))
        req_usable_w = num_layers * min_box_w + max(0, num_layers - 1) * 110.0
        min_w = int(math.ceil(canvas_h * 1.28))
        canvas_w = max(min_w, int(math.ceil(req_usable_w / 0.84)), 340 * num_layers + 320)

    # Inherit palette from original image
    bg_hex = image_info.get("estimated_bg_hex") or "#FFFFFF"
    bg_rgb = _hex_to_rgb(bg_hex)
    # If original bg is too dark, use clean scientific off-white for diagram legibility
    if sum(bg_rgb) / 3.0 < 180:
        bg_hex = "#FAFBFC"

    raw_accents = [p["hex"] for p in image_info.get("accent_palette", []) if isinstance(p, dict) and p.get("hex")]
    accent_hexes = raw_accents if len(raw_accents) >= 2 else DEFAULT_ACCENT_HEXES

    # Compute non-overlapping node boxes (image coordinates: origin top-left, y downward)
    margin_x = canvas_w * 0.08
    margin_top = canvas_h * 0.10
    margin_bottom = canvas_h * 0.08
    usable_w = canvas_w - 2 * margin_x
    usable_h = canvas_h - margin_top - margin_bottom

    node_by_id = {n["id"]: n for n in nodes}
    placed_nodes: list[dict[str, Any]] = []
    node_boxes: dict[str, dict[str, float]] = {}

    if target_orientation == "portrait":
        layer_step = usable_h / max(1, num_layers)
        box_h = min(175.0, max(min_box_h, layer_step * 0.44), max(60.0, layer_step - min_gap_y))
        for lv, bucket in enumerate(layers):
            k = len(bucket)
            col_step = usable_w / max(1, k)
            box_w = min(430.0, max(120.0, col_step - min_gap_x))
            cy = margin_top + (lv + 0.5) * layer_step
            accent = accent_hexes[lv % len(accent_hexes)]
            for slot, nid in enumerate(bucket):
                cx = margin_x + (slot + 0.5) * col_step
                n_meta = node_by_id[nid]
                border_hex = n_meta.get("color") or accent
                fill_hex = _tint_hex(border_hex, 0.80)
                box = {
                    "x": round(cx - box_w / 2.0, 2),
                    "y": round(cy - box_h / 2.0, 2),
                    "w": round(box_w, 2),
                    "h": round(box_h, 2),
                    "cx": round(cx, 2),
                    "cy": round(cy, 2),
                }
                node_boxes[nid] = box
                placed_nodes.append({
                    "id": nid,
                    "label": n_meta["label"],
                    "subtitle": n_meta.get("subtitle", ""),
                    "group": n_meta.get("group", ""),
                    "layer": lv,
                    "slot": slot,
                    "box": box,
                    "norm_center": [round(cx / canvas_w, 4), round(cy / canvas_h, 4)],
                    "border_hex": border_hex,
                    "fill_hex": fill_hex,
                })
    else:
        layer_step = usable_w / max(1, num_layers)
        box_w = min(360.0, max(min_box_w, layer_step * 0.56), max(120.0, layer_step - min_gap_x))
        for lv, bucket in enumerate(layers):
            k = len(bucket)
            row_step = usable_h / max(1, k)
            box_h = min(170.0, max(72.0, row_step - min_gap_y))
            cx = margin_x + (lv + 0.5) * layer_step
            accent = accent_hexes[lv % len(accent_hexes)]
            for slot, nid in enumerate(bucket):
                cy = margin_top + (slot + 0.5) * row_step
                n_meta = node_by_id[nid]
                border_hex = n_meta.get("color") or accent
                fill_hex = _tint_hex(border_hex, 0.80)
                box = {
                    "x": round(cx - box_w / 2.0, 2),
                    "y": round(cy - box_h / 2.0, 2),
                    "w": round(box_w, 2),
                    "h": round(box_h, 2),
                    "cx": round(cx, 2),
                    "cy": round(cy, 2),
                }
                node_boxes[nid] = box
                placed_nodes.append({
                    "id": nid,
                    "label": n_meta["label"],
                    "subtitle": n_meta.get("subtitle", ""),
                    "group": n_meta.get("group", ""),
                    "layer": lv,
                    "slot": slot,
                    "box": box,
                    "norm_center": [round(cx / canvas_w, 4), round(cy / canvas_h, 4)],
                    "border_hex": border_hex,
                    "fill_hex": fill_hex,
                })

    # Degree analysis for converging/branching highlights
    in_counts: dict[str, int] = defaultdict(int)
    out_counts: dict[str, int] = defaultdict(int)
    for e in edges:
        out_counts[e["source"]] += 1
        in_counts[e["target"]] += 1

    converging_nodes = [nid for nid, c in in_counts.items() if c >= 2]
    branching_nodes = [nid for nid, c in out_counts.items() if c >= 2]

    routed_edges: list[dict[str, Any]] = []
    for idx, e in enumerate(edges):
        u, v = e["source"], e["target"]
        src_box = node_boxes[u]
        tgt_box = node_boxes[v]
        is_back = idx in back_edge_indices
        layer_span = abs(layer_of.get(v, 0) - layer_of.get(u, 0))
        dir_phrase = _edge_direction_phrase(src_box, tgt_box, flow_dir, is_back)
        routed_edges.append({
            "id": e["id"],
            "source": u,
            "source_label": node_by_id[u]["label"],
            "target": v,
            "target_label": node_by_id[v]["label"],
            "type": e["type"],
            "label": e["label"],
            "corrected": bool(e.get("corrected", False)),
            "previous_direction": str(e.get("previous_direction") or ""),
            "note": e.get("note", ""),
            "is_back_edge": is_back,
            "layer_span": layer_span,
            "direction_phrase": dir_phrase,
            "converges_into_hub": v in converging_nodes,
            "branches_from_hub": u in branching_nodes,
        })

    ref_mode = reference_mode.strip().lower()
    if ref_mode not in ("dual", "blueprint_only", "original_only"):
        ref_mode = "dual"

    plan = {
        "case_id": inspect_report.get("case_id"),
        "title": inspect_report.get("title") or relations.get("metadata", {}).get("title") or "",
        "reference_mode": ref_mode,
        "original_orientation": image_info.get("orientation", "unknown"),
        "original_size": [image_info.get("width", 0), image_info.get("height", 0)],
        "target_orientation": target_orientation,
        "flow_direction": flow_dir,
        "orientation_source": target_layout.get("source", "default"),
        "canvas": {
            "width": canvas_w,
            "height": canvas_h,
            "aspect_ratio": round(canvas_w / float(canvas_h), 4),
            "background_hex": bg_hex,
        },
        "palette": {
            "background_hex": bg_hex,
            "accent_hexes": accent_hexes,
        },
        "stats": {
            "node_count": len(placed_nodes),
            "edge_count": len(routed_edges),
            "layer_count": num_layers,
            "max_nodes_per_layer": max_per_layer,
            "back_edge_count": len(back_edge_indices),
            "corrected_edge_count": sum(1 for e in routed_edges if e["corrected"]),
            "converging_nodes": converging_nodes,
            "branching_nodes": branching_nodes,
        },
        "nodes": placed_nodes,
        "edges": routed_edges,
    }

    prompt = _compile_layout_prompt(plan)
    return plan, prompt


def _compile_layout_prompt(plan: dict[str, Any]) -> str:
    orient_label = (
        f"STRICT VERTICAL / PORTRAIT ({plan['canvas']['width']}x{plan['canvas']['height']}, height > width, flow {plan['flow_direction']})"
        if plan["target_orientation"] == "portrait"
        else f"STRICT HORIZONTAL / LANDSCAPE ({plan['canvas']['width']}x{plan['canvas']['height']}, width > height, flow {plan['flow_direction']})"
    )
    ref_mode = plan.get("reference_mode", "dual")

    if ref_mode == "blueprint_only":
        header_lines = [
            "Polish and render this scientific relationship diagram using the SINGLE attached blueprint image (/app/work/layout_blueprint.png):",
            "- Attached Reference Image (/app/work/layout_blueprint.png): THIS IMAGE IS THE STRICT, AUTHORITATIVE TOPOLOGY, ORIENTATION & ARROW-DIRECTION BLUEPRINT.",
            "- MANDATORY: Keep EVERY node box position, EVERY node label, and EVERY arrowhead direction & endpoint from the attached blueprint 100% verbatim. NEVER invert, redirect, or ignore any arrow in the attached image.",
            "- Enhance visual polish (crisp publication typography, subtle gradients/shadows, clean scientific styling) using the color palette specified below.",
        ]
    elif ref_mode == "original_only":
        header_lines = [
            "Redraw and relayout this scientific relationship diagram using the SINGLE attached original figure (/input/original.png):",
            "- Attached Reference Image (/input/original.png): VISUAL STYLE & COLOR PALETTE REFERENCE ONLY. DO NOT copy its old layout orientation or old wrong arrows.",
            "- Build the new layout strictly according to the Target Canvas, Layer Inventory, and Directed Edge Checklist below.",
        ]
    else:
        header_lines = [
            "Redraw and relayout this scientific relationship diagram using TWO reference images with strict role separation:",
            "- Reference Image 1 (/input/original.png): VISUAL STYLE REFERENCE ONLY (inherit color palette, typography feel, scientific tone, and card aesthetics). DO NOT copy its old layout orientation or old wrong arrows.",
            "- Reference Image 2 (/app/work/layout_blueprint.png): STRICT TOPOLOGY, ORIENTATION & ARROW-DIRECTION BLUEPRINT. Follow its exact node layer positions, canvas orientation, and EVERY arrowhead direction & endpoint 100% verbatim.",
        ]

    lines: list[str] = header_lines + [
        "",
        "=== 1. TARGET CANVAS & ORIENTATION (MANDATORY) ===",
        f"- Output orientation: {orient_label}",
        f"- Visual style inheritance: Preserve the scientific illustration aesthetic, background ({plan['palette']['background_hex']}), and color family ({', '.join(plan['palette']['accent_hexes'][:4])}).",
        "- Margins: Leave at least 7% clean margin on all four sides; zero cropped text or clipped boxes.",
        "",
        "=== 2. COMPLETE NODE INVENTORY BY LAYER (DO NOT DROP OR MERGE ANY NODE) ===",
    ]

    by_layer: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for n in plan["nodes"]:
        by_layer[n["layer"]].append(n)

    axis_name = "Row (top to bottom)" if plan["target_orientation"] == "portrait" else "Column (left to right)"
    for lv in sorted(by_layer.keys()):
        items = by_layer[lv]
        desc = " | ".join(
            f"[{n['id']}] \"{n['label']}\"" + (f" ({n['subtitle']})" if n.get("subtitle") else "")
            for n in items
        )
        lines.append(f"- Layer {lv + 1} ({axis_name}): {desc}")

    lines.extend([
        "",
        "=== 3. DIRECTED EDGES & ARROWHEAD SPECIFICATION (100% DIRECTION FIDELITY) ===",
        "Every arrow tail MUST start at the SOURCE node border and the arrowhead MUST point into the TARGET node border:",
    ])

    for e in plan["edges"]:
        etype = e["type"]
        if etype == "inhibition":
            head_desc = "FLAT T-BAR INHIBITION ENDPOINT (⊣) touching target"
        elif etype == "bidirectional":
            head_desc = "DOUBLE-HEADED ARROW (↔) pointing to both nodes"
        elif etype == "dashed":
            head_desc = "DASHED LINE WITH SOLID ARROWHEAD pointing into target"
        else:
            head_desc = "SOLID FILLED ARROWHEAD (▶) pointing strictly into target"
        lbl = f" | Label: \"{e['label']}\"" if e["label"] else ""
        tag = " [CRITICAL CORRECTION - VERIFY DIRECTION]" if e["corrected"] else ""
        lines.append(
            f"- {e['id']}: \"{e['source_label']}\" ---> \"{e['target_label']}\" "
            f"| Direction: {e['direction_phrase']} | Style: {head_desc}{lbl}{tag}"
        )

    lines.extend([
        "",
        "=== 4. ANTI-CROSSING & LEGIBILITY CONSTRAINTS ===",
        "- Keep all node boxes well-separated with generous whitespace; zero overlapping cards or colliding labels.",
        "- Route converging arrows to distinct entry points on the target node border so arrowheads never overlap.",
        "- Route skip-layer or feedback/cycle arrows cleanly around outer margins with smooth curves so they never cut through text.",
        "- Render all scientific terms, symbols, and Chinese/English labels crisp, sharp, and verbatim.",
    ])

    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build topological layout plan and prompt for G02.")
    parser.add_argument("--inspect-report", default="/app/work/inspect_report.json", help="Path to inspect_report.json")
    parser.add_argument("--flow-direction", default=None, choices=["TB", "LR", "BT", "RL"], help="Optional flow direction override")
    parser.add_argument(
        "--reference-mode",
        default="dual",
        choices=["dual", "blueprint_only", "original_only"],
        help="Reference image attachment mode for prompt generation (default: dual)",
    )
    parser.add_argument("--out", default="/app/work/layout_plan.json", help="Output path for layout_plan.json")
    parser.add_argument("--prompt-out", default="/app/work/layout_prompt.txt", help="Output path for layout_prompt.txt")
    args = parser.parse_args()

    inspect_report = _load_json(Path(args.inspect_report))
    plan, prompt = build_layout_plan(
        inspect_report,
        flow_direction_override=args.flow_direction,
        reference_mode=args.reference_mode,
    )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")

    prompt_path = Path(args.prompt_out)
    prompt_path.parent.mkdir(parents=True, exist_ok=True)
    prompt_path.write_text(prompt, encoding="utf-8")

    print(json.dumps({
        "status": "OK",
        "target_orientation": plan["target_orientation"],
        "flow_direction": plan["flow_direction"],
        "canvas": plan["canvas"],
        "stats": plan["stats"],
        "plan_path": str(out_path),
        "prompt_path": str(prompt_path),
    }, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
