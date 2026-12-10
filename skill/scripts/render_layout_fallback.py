#!/usr/bin/env python3
"""Deterministic publication-grade scientific relationship diagram renderer for G02.

Uses pure matplotlib (Agg) + numpy (zero cv2). Can serve either as:
1. A deterministic fallback renderer when no image-generation model is available, OR
2. A high-precision structural guide image passed alongside original.png to a platform image-gen model.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import textwrap
from collections import defaultdict
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch
from matplotlib.path import Path as MplPath
import numpy as np


CJK_RE = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")


def _has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text))


def _select_font_family(needs_cjk: bool) -> str:
    available = {f.name for f in fm.fontManager.ttflist}
    if needs_cjk:
        for cand in (
            "Noto Sans CJK SC",
            "Source Han Sans SC",
            "WenQuanYi Micro Hei",
            "WenQuanYi Zen Hei",
            "Microsoft YaHei",
            "SimHei",
            "PingFang SC",
            "Droid Sans Fallback",
            "STSong",
            "SimSun",
        ):
            if cand in available:
                return cand
    for cand in ("DejaVu Sans", "Arial", "Liberation Sans", "Helvetica"):
        if cand in available:
            return cand
    return "DejaVu Sans"


def _wrap_label(text: str, max_chars: int) -> str:
    if not text:
        return ""
    # CJK characters are roughly 1.8x wider than Latin characters
    eff_limit = max(6, int(max_chars * (0.62 if _has_cjk(text) else 1.0)))
    if len(text) <= eff_limit:
        return text
    if " " in text and not _has_cjk(text):
        return "\n".join(textwrap.wrap(text, width=eff_limit, break_long_words=False)[:3])
    chunks = [text[i : i + eff_limit] for i in range(0, len(text), eff_limit)]
    return "\n".join(chunks[:3])


def _anchor_point(
    box: dict[str, float],
    side: str,
    slot_idx: int,
    slot_total: int,
) -> tuple[float, float]:
    """Return boundary anchor point on a node box, fanned evenly when multiple edges share a side."""
    x, y, w, h = box["x"], box["y"], box["w"], box["h"]
    frac = (slot_idx + 1) / float(slot_total + 1)
    if side == "bottom":
        return (x + w * (0.18 + 0.64 * frac), y + h)
    if side == "top":
        return (x + w * (0.18 + 0.64 * frac), y)
    if side == "right":
        return (x + w, y + h * (0.18 + 0.64 * frac))
    if side == "left":
        return (x, y + h * (0.18 + 0.64 * frac))
    return (box["cx"], box["cy"])


def _choose_sides(
    src_box: dict[str, float],
    tgt_box: dict[str, float],
    orientation: str,
    is_back_edge: bool,
) -> tuple[str, str]:
    if is_back_edge:
        if orientation == "portrait":
            return ("right", "right")
        return ("bottom", "bottom")

    dx = tgt_box["cx"] - src_box["cx"]
    dy = tgt_box["cy"] - src_box["cy"]
    if orientation == "portrait":
        if abs(dy) >= 20:
            return ("bottom", "top") if dy > 0 else ("top", "bottom")
        return ("right", "left") if dx >= 0 else ("left", "right")
    else:
        if abs(dx) >= 20:
            return ("right", "left") if dx > 0 else ("left", "right")
        return ("bottom", "top") if dy >= 0 else ("top", "bottom")


def _sample_bezier(ctrl_pts: list[tuple[float, float]], n: int = 48) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    if len(ctrl_pts) == 3:
        p0, p1, p2 = ctrl_pts
        for i in range(n + 1):
            t = i / float(n)
            mt = 1.0 - t
            x = mt * mt * p0[0] + 2.0 * mt * t * p1[0] + t * t * p2[0]
            y = mt * mt * p0[1] + 2.0 * mt * t * p1[1] + t * t * p2[1]
            pts.append((x, y))
    elif len(ctrl_pts) == 4:
        p0, p1, p2, p3 = ctrl_pts
        for i in range(n + 1):
            t = i / float(n)
            mt = 1.0 - t
            x = (mt**3) * p0[0] + 3.0 * (mt**2) * t * p1[0] + 3.0 * mt * (t**2) * p2[0] + (t**3) * p3[0]
            y = (mt**3) * p0[1] + 3.0 * (mt**2) * t * p1[1] + 3.0 * mt * (t**2) * p2[1] + (t**3) * p3[1]
            pts.append((x, y))
    else:
        pts = list(ctrl_pts)
    return pts


def _hits_any_obstacle(
    points: list[tuple[float, float]],
    obstacles: list[dict[str, float]],
    pad: float = 10.0,
) -> bool:
    # Exclude exact endpoints (t=0, t=1) which sit on source/target borders
    interior = points[1:-1] if len(points) > 2 else points
    for x, y in interior:
        for b in obstacles:
            if (b["x"] - pad) <= x <= (b["x"] + b["w"] + pad) and (b["y"] - pad) <= y <= (b["y"] + b["h"] + pad):
                return True
    return False


def _route_edge_curve(
    start: tuple[float, float],
    end: tuple[float, float],
    rad: float,
    src_box: dict[str, float],
    tgt_box: dict[str, float],
    obstacles: list[dict[str, float]],
    orientation: str,
    canvas_w: float,
    canvas_h: float,
    lane_idx: int,
) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Return (bezier_control_points, sampled_points), pushing skip-layer edges to clear side lanes on collision."""
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    ctrl = (0.5 * (start[0] + end[0]) + rad * dy, 0.5 * (start[1] + end[1]) - rad * dx)
    default_ctrl = [start, ctrl, end]
    default_pts = _sample_bezier(default_ctrl)

    if not obstacles or not _hits_any_obstacle(default_pts, obstacles, pad=10.0):
        return default_ctrl, default_pts

    # Collision detected! Build clear outer side-lane cubic Bezier candidates staying strictly inside canvas
    candidates: list[list[tuple[float, float]]] = []
    if orientation == "portrait":
        max_right = max(b["x"] + b["w"] for b in obstacles + [src_box, tgt_box])
        min_left = min(b["x"] for b in obstacles + [src_box, tgt_box])
        right_lane_x = min(canvas_w - 28.0, max_right + 78.0 + lane_idx * 26.0)
        left_lane_x = max(28.0, min_left - 78.0 - lane_idx * 26.0)

        s_r = (src_box["x"] + src_box["w"], src_box["cy"])
        e_r = (tgt_box["x"] + tgt_box["w"], tgt_box["cy"])
        right_cand = [s_r, (right_lane_x, s_r[1]), (right_lane_x, e_r[1]), e_r]

        s_l = (src_box["x"], src_box["cy"])
        e_l = (tgt_box["x"], tgt_box["cy"])
        left_cand = [s_l, (left_lane_x, s_l[1]), (left_lane_x, e_l[1]), e_l]

        candidates = [right_cand, left_cand] if (lane_idx % 2 == 0) else [left_cand, right_cand]
    else:
        max_bot = max(b["y"] + b["h"] for b in obstacles + [src_box, tgt_box])
        min_top = min(b["y"] for b in obstacles + [src_box, tgt_box])
        bot_lane_y = min(canvas_h - 28.0, max_bot + 78.0 + lane_idx * 26.0)
        top_lane_y = max(28.0, min_top - 78.0 - lane_idx * 26.0)

        s_b = (src_box["cx"], src_box["y"] + src_box["h"])
        e_b = (tgt_box["cx"], tgt_box["y"] + tgt_box["h"])
        bot_cand = [s_b, (s_b[0], bot_lane_y), (e_b[0], bot_lane_y), e_b]

        s_t = (src_box["cx"], src_box["y"])
        e_t = (tgt_box["cx"], tgt_box["y"])
        top_cand = [s_t, (s_t[0], top_lane_y), (e_t[0], top_lane_y), e_t]

        candidates = [bot_cand, top_cand] if (lane_idx % 2 == 0) else [top_cand, bot_cand]

    for cand in candidates:
        pts = _sample_bezier(cand)
        if not _hits_any_obstacle(pts, obstacles, pad=8.0):
            return cand, pts

    # Fallback to first outer lane even if tightly packed
    chosen = candidates[0]
    return chosen, _sample_bezier(chosen)


def _draw_inhibition_tbar(
    ax: Any,
    prev_pt: tuple[float, float],
    end: tuple[float, float],
    color: str,
    bar_half_len: float = 14.0,
    lw: float = 3.6,
) -> None:
    """Draw a perpendicular flat T-bar at the target endpoint for inhibition edges."""
    tx = end[0] - prev_pt[0]
    ty = end[1] - prev_pt[1]
    norm = math.hypot(tx, ty) or 1.0
    ux, uy = tx / norm, ty / norm
    px, py = -uy, ux
    ax.plot(
        [end[0] - px * bar_half_len, end[0] + px * bar_half_len],
        [end[1] - py * bar_half_len, end[1] + py * bar_half_len],
        color=color,
        linewidth=lw,
        solid_capstyle="round",
        zorder=6,
    )


def render_diagram(
    plan: dict[str, Any],
    output_path: Path,
    dpi: int = 150,
    show_title: bool = True,
) -> dict[str, Any]:
    canvas = plan["canvas"]
    w = float(canvas["width"])
    h = float(canvas["height"])
    bg_hex = canvas.get("background_hex", "#FFFFFF")
    orientation = plan.get("target_orientation", "portrait")
    nodes: list[dict[str, Any]] = plan.get("nodes", [])
    edges: list[dict[str, Any]] = plan.get("edges", [])
    title = str(plan.get("title") or "").strip()

    all_text = " ".join(
        [title]
        + [n.get("label", "") + " " + n.get("subtitle", "") for n in nodes]
        + [e.get("label", "") for e in edges]
    )
    font_family = _select_font_family(_has_cjk(all_text))
    plt.rcParams["font.sans-serif"] = [font_family, "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    fig_w_in = w / float(dpi)
    fig_h_in = h / float(dpi)
    fig = plt.figure(figsize=(fig_w_in, fig_h_in), dpi=dpi, facecolor=bg_hex)
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0], facecolor=bg_hex)
    ax.set_xlim(0.0, w)
    ax.set_ylim(h, 0.0)
    ax.axis("off")

    # Optional title header inside safe top margin
    if show_title and title:
        ax.text(
            w * 0.5,
            h * 0.045,
            title,
            ha="center",
            va="center",
            fontsize=max(13, min(18, int(w / 72))),
            fontweight="bold",
            color="#1E293B",
            zorder=10,
        )

    node_by_id = {n["id"]: n for n in nodes}

    # Draw node cards with subtle shadow
    for n in nodes:
        box = n["box"]
        bx, by, bw, bh = box["x"], box["y"], box["w"], box["h"]
        border_hex = n.get("border_hex", "#2B5C8F")
        fill_hex = n.get("fill_hex", "#EDF3F8")

        shadow = FancyBboxPatch(
            (bx + 4.0, by + 5.0),
            bw,
            bh,
            boxstyle="round,pad=0.0,rounding_size=14",
            facecolor="#0F172A",
            edgecolor="none",
            alpha=0.07,
            zorder=2,
        )
        ax.add_patch(shadow)

        card = FancyBboxPatch(
            (bx, by),
            bw,
            bh,
            boxstyle="round,pad=0.0,rounding_size=14",
            facecolor=fill_hex,
            edgecolor=border_hex,
            linewidth=2.4,
            zorder=3,
        )
        ax.add_patch(card)

        max_chars = max(10, int(bw / 11.0))
        main_txt = _wrap_label(n["label"], max_chars)
        sub_txt = _wrap_label(n.get("subtitle", ""), max_chars + 4)

        if sub_txt:
            ax.text(
                box["cx"],
                box["cy"] - bh * 0.15,
                main_txt,
                ha="center",
                va="center",
                fontsize=max(11.5, min(14.5, bw / 18.0)),
                fontweight="bold",
                color="#0F172A",
                linespacing=1.22,
                zorder=4,
            )
            ax.text(
                box["cx"],
                box["cy"] + bh * 0.23,
                sub_txt,
                ha="center",
                va="center",
                fontsize=max(9.2, min(11.2, bw / 23.0)),
                color="#475569",
                linespacing=1.18,
                zorder=4,
            )
        else:
            ax.text(
                box["cx"],
                box["cy"],
                main_txt,
                ha="center",
                va="center",
                fontsize=max(11.5, min(15.0, bw / 17.5)),
                fontweight="bold",
                color="#0F172A",
                linespacing=1.24,
                zorder=4,
            )

    # Pre-group edges by (node_id, side) so anchors fan cleanly without colliding
    side_assignments: list[tuple[str, str]] = []
    out_buckets: dict[tuple[str, str], list[int]] = defaultdict(list)
    in_buckets: dict[tuple[str, str], list[int]] = defaultdict(list)

    for idx, e in enumerate(edges):
        s_side, t_side = _choose_sides(
            node_by_id[e["source"]]["box"],
            node_by_id[e["target"]]["box"],
            orientation,
            bool(e.get("is_back_edge", False)),
        )
        side_assignments.append((s_side, t_side))
        out_buckets[(e["source"], s_side)].append(idx)
        in_buckets[(e["target"], t_side)].append(idx)

    # Draw directed edges with collision-free side-lane routing
    rerouted_lane_idx = 0
    routed_samples: dict[str, list[tuple[float, float]]] = {}
    for idx, e in enumerate(edges):
        u, v = e["source"], e["target"]
        src_box = node_by_id[u]["box"]
        tgt_box = node_by_id[v]["box"]
        s_side, t_side = side_assignments[idx]

        out_list = out_buckets[(u, s_side)]
        in_list = in_buckets[(v, t_side)]
        start = _anchor_point(src_box, s_side, out_list.index(idx), len(out_list))
        end = _anchor_point(tgt_box, t_side, in_list.index(idx), len(in_list))

        is_back = bool(e.get("is_back_edge", False))
        layer_span = int(e.get("layer_span", 1))
        etype = e.get("type", "directed")

        if is_back:
            rad = -0.34 if orientation == "portrait" else 0.34
        elif layer_span >= 2:
            rad = 0.22 if (idx % 2 == 0) else -0.22
        elif abs(start[0] - end[0]) > 40 and abs(start[1] - end[1]) > 40:
            rad = 0.08 if start[0] < end[0] else -0.08
        else:
            rad = 0.0

        obstacles = [n["box"] for n in nodes if n["id"] not in (u, v)]
        ctrl_pts, sampled_pts = _route_edge_curve(
            start=start,
            end=end,
            rad=rad,
            src_box=src_box,
            tgt_box=tgt_box,
            obstacles=obstacles,
            orientation=orientation,
            canvas_w=w,
            canvas_h=h,
            lane_idx=rerouted_lane_idx,
        )
        if len(ctrl_pts) == 4:
            rerouted_lane_idx += 1
        routed_samples[e["id"]] = sampled_pts

        edge_color = "#B91C1C" if etype == "inhibition" else ("#1D4ED8" if e.get("corrected") else "#334155")
        linestyle = "--" if etype == "dashed" else "-"

        if etype == "inhibition":
            arrowstyle = "-"
        elif etype == "bidirectional":
            arrowstyle = "<|-|>,head_length=12.0,head_width=7.0"
        else:
            arrowstyle = "-|>,head_length=12.5,head_width=7.5"

        codes = (
            [MplPath.MOVETO, MplPath.CURVE4, MplPath.CURVE4, MplPath.CURVE4]
            if len(ctrl_pts) == 4
            else [MplPath.MOVETO, MplPath.CURVE3, MplPath.CURVE3]
        )
        mpl_path = MplPath(ctrl_pts, codes)
        patch = FancyArrowPatch(
            path=mpl_path,
            arrowstyle=arrowstyle,
            color=edge_color,
            linewidth=3.0,
            linestyle=linestyle,
            shrinkA=2.0,
            shrinkB=4.5 if etype != "inhibition" else 5.5,
            zorder=5,
        )
        ax.add_patch(patch)

        if etype == "inhibition":
            _draw_inhibition_tbar(ax, sampled_pts[-2], sampled_pts[-1], edge_color)

        # Edge label white pill badge positioned along actual routed curve
        elabel = str(e.get("label") or "").strip()
        if elabel:
            frac = 0.5
            if len(in_list) > 1 or len(out_list) > 1:
                rank_in = in_list.index(idx) if len(in_list) > 1 else out_list.index(idx)
                frac = 0.42 + 0.16 * (rank_in % 2)
            sample_i = min(len(sampled_pts) - 1, max(0, int(round(frac * (len(sampled_pts) - 1)))))
            mx, my = sampled_pts[sample_i]
            ax.text(
                mx,
                my,
                _wrap_label(elabel, 18),
                ha="center",
                va="center",
                fontsize=9.6,
                fontweight="medium",
                color="#0F172A",
                bbox=dict(
                    boxstyle="round,pad=0.32",
                    facecolor="#FFFFFF",
                    edgecolor=edge_color,
                    linewidth=1.1,
                    alpha=0.97,
                ),
                zorder=8,
            )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(output_path), dpi=dpi, facecolor=bg_hex)
    plt.close(fig)

    return {
        "status": "OK",
        "output_path": str(output_path),
        "width": int(round(w)),
        "height": int(round(h)),
        "font_family": font_family,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "rerouted_side_lane_edges": rerouted_lane_idx,
        "routed_samples": {eid: [[round(x, 2), round(y, 2)] for x, y in pts] for eid, pts in routed_samples.items()},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Render deterministic G02 relationship diagram from layout_plan.json.")
    parser.add_argument("--layout-plan", default="/app/work/layout_plan.json", help="Path to layout_plan.json")
    parser.add_argument("--output", default="/app/output/figure.png", help="Output PNG path")
    parser.add_argument("--dpi", type=int, default=150, help="Render DPI")
    parser.add_argument("--no-title", action="store_true", help="Omit title header")
    args = parser.parse_args()

    plan = json.loads(Path(args.layout_plan).read_text(encoding="utf-8"))
    summary = render_diagram(plan, Path(args.output), dpi=args.dpi, show_title=not args.no_title)
    print(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
