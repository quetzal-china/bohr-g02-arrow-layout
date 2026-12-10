#!/usr/bin/env python3
"""Deterministic publication-grade scientific relationship diagram renderer for G02.

Uses Pillow and the Python standard library. Can serve either as:
1. A deterministic fallback renderer when no image-generation model is available, OR
2. A high-precision structural guide image passed alongside original.png to a platform image-gen model.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import textwrap
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont


CJK_RE = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")


def _has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text))


def _select_fonts(needs_cjk: bool) -> tuple[str | None, str | None]:
    """Find system fonts by filename, keeping the Pillow default as a Latin fallback."""
    font_roots = [
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts",
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
        Path("/System/Library/Fonts"),
    ]
    installed = {
        item.name.lower(): str(item)
        for root in font_roots if root.is_dir()
        for item in root.rglob("*")
        if item.suffix.lower() in (".ttf", ".ttc", ".otf")
    }
    pairs = [
        ("notosanscjk-regular.ttc", "notosanscjk-bold.ttc"),
        ("sourcehansanssc-regular.otf", "sourcehansanssc-bold.otf"),
        ("msyh.ttc", "msyhbd.ttc"),
        ("pingfang.ttc", "pingfang.ttc"),
        ("wqy-microhei.ttc", "wqy-microhei.ttc"),
        ("simhei.ttf", "simhei.ttf"),
        ("simsun.ttc", "simsun.ttc"),
    ] if needs_cjk else []
    for regular, bold in pairs + [
        ("dejavusans.ttf", "dejavusans-bold.ttf"),
        ("arial.ttf", "arialbd.ttf"),
        ("liberationsans-regular.ttf", "liberationsans-bold.ttf"),
    ]:
        if regular in installed:
            return installed[regular], installed.get(bold, installed[regular])
    return None, None


@lru_cache(maxsize=128)
def _font(path: str | None, pixels: int) -> ImageFont.ImageFont:
    return ImageFont.truetype(path, pixels) if path else ImageFont.load_default(size=pixels)


def _wrap_label(text: str, columns: int) -> str:
    if _has_cjk(text):
        columns = max(1, int(columns * 0.62))
    lines = []
    for line in text.split("\n"):
        lines.extend(textwrap.wrap(line, width=columns, break_on_hyphens=False) or [""])
    return "\n".join(lines)


def _fit_text(draw: ImageDraw.ImageDraw, text: str, font_path: str | None, size: int,
              width: float, height: float) -> tuple[str, ImageFont.ImageFont, tuple[int, int, int, int], int]:
    """Fit actual glyph bounds in a reserved region, preserving all words."""
    while size >= 1:
        font = _font(font_path, size)
        spacing = max(1, size // 5)
        wraps = [None, *range(min(len(text) - 1, 80), 2, -1)]
        for columns in wraps:
            wrapped = text if columns is None else _wrap_label(text, columns)
            bounds = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=spacing)
            if bounds[3] - bounds[1] > height:
                break
            if bounds[2] - bounds[0] <= width:
                return wrapped, font, bounds, spacing
        size -= max(1, size // 8)
    raise ValueError("Cannot fit complete text in its allocated diagram region")


def _draw_centered_text(
    draw: ImageDraw.ImageDraw, center: tuple[float, float],
    fitted: tuple[str, ImageFont.ImageFont, tuple[int, int, int, int], int], fill: str,
) -> None:
    text, font, (left, top, right, bottom), spacing = fitted
    draw.multiline_text((center[0] - (left + right) / 2, center[1] - (top + bottom) / 2),
                        text, font=font, fill=fill, align="center", spacing=spacing)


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


def _sample_polyline(waypoints: list[tuple[float, float]], steps_per_seg: int = 16) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for a, b in zip(waypoints, waypoints[1:]):
        for i in range(steps_per_seg):
            t = i / float(steps_per_seg)
            pts.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
    if waypoints:
        pts.append(waypoints[-1])
    return pts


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
) -> tuple[list[tuple[float, float]], list[tuple[float, float]], bool]:
    """Return (control_or_waypoints, sampled_points, is_polyline), routing around all obstacles cleanly."""
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    ctrl = (0.5 * (start[0] + end[0]) + rad * dy, 0.5 * (start[1] + end[1]) - rad * dx)
    default_ctrl = [start, ctrl, end]
    default_pts = _sample_bezier(default_ctrl)

    if not obstacles or not _hits_any_obstacle(default_pts, obstacles, pad=10.0):
        return default_ctrl, default_pts, False

    # 1. Try smooth outer side-lane cubic Bezier candidates
    candidates: list[list[tuple[float, float]]] = []
    all_boxes = obstacles + [src_box, tgt_box]
    if orientation == "portrait":
        max_right = max(b["x"] + b["w"] for b in all_boxes)
        min_left = min(b["x"] for b in all_boxes)
        right_lane_x = min(canvas_w - 24.0, max_right + 78.0 + lane_idx * 26.0)
        left_lane_x = max(24.0, min_left - 78.0 - lane_idx * 26.0)

        s_r = (src_box["x"] + src_box["w"], src_box["cy"])
        e_r = (tgt_box["x"] + tgt_box["w"], tgt_box["cy"])
        right_cand = [s_r, (right_lane_x, s_r[1]), (right_lane_x, e_r[1]), e_r]

        s_l = (src_box["x"], src_box["cy"])
        e_l = (tgt_box["x"], tgt_box["cy"])
        left_cand = [s_l, (left_lane_x, s_l[1]), (left_lane_x, e_l[1]), e_l]

        candidates = [right_cand, left_cand] if (lane_idx % 2 == 0) else [left_cand, right_cand]
    else:
        max_bot = max(b["y"] + b["h"] for b in all_boxes)
        min_top = min(b["y"] for b in all_boxes)
        bot_lane_y = min(canvas_h - 24.0, max_bot + 78.0 + lane_idx * 26.0)
        top_lane_y = max(24.0, min_top - 78.0 - lane_idx * 26.0)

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
            return cand, pts, False

    # 2. Both default side lanes are obstructed (e.g. flanked by sibling nodes)!
    # Build outer-perimeter orthogonal corridor exiting into clear inter-layer gap and detouring outside all obstacles.
    corridors: list[list[tuple[float, float]]] = []
    if orientation == "portrait":
        going_down = tgt_box["cy"] >= src_box["cy"]
        s_exit = (src_box["cx"], src_box["y"] + src_box["h"]) if going_down else (src_box["cx"], src_box["y"])
        e_enter = (tgt_box["cx"], tgt_box["y"]) if going_down else (tgt_box["cx"], tgt_box["y"] + tgt_box["h"])
        gap_y_s = (s_exit[1] + 18.0) if going_down else (s_exit[1] - 18.0)
        gap_y_e = (e_enter[1] - 18.0) if going_down else (e_enter[1] + 18.0)
        outer_r = min(canvas_w - 14.0, max_right + 28.0 + lane_idx * 16.0)
        outer_l = max(14.0, min_left - 28.0 - lane_idx * 16.0)
        r_corridor = [s_exit, (s_exit[0], gap_y_s), (outer_r, gap_y_s), (outer_r, gap_y_e), (e_enter[0], gap_y_e), e_enter]
        l_corridor = [s_exit, (s_exit[0], gap_y_s), (outer_l, gap_y_s), (outer_l, gap_y_e), (e_enter[0], gap_y_e), e_enter]
        corridors = [r_corridor, l_corridor] if (lane_idx % 2 == 0) else [l_corridor, r_corridor]
    else:
        going_right = tgt_box["cx"] >= src_box["cx"]
        s_exit = (src_box["x"] + src_box["w"], src_box["cy"]) if going_right else (src_box["x"], src_box["cy"])
        e_enter = (tgt_box["x"], tgt_box["cy"]) if going_right else (tgt_box["x"] + tgt_box["w"], tgt_box["cy"])
        gap_x_s = (s_exit[0] + 18.0) if going_right else (s_exit[0] - 18.0)
        gap_x_e = (e_enter[0] - 18.0) if going_right else (e_enter[0] + 18.0)
        outer_b = min(canvas_h - 14.0, max_bot + 28.0 + lane_idx * 16.0)
        outer_t = max(14.0, min_top - 28.0 - lane_idx * 16.0)
        b_corridor = [s_exit, (gap_x_s, s_exit[1]), (gap_x_s, outer_b), (gap_x_e, outer_b), (gap_x_e, e_enter[1]), e_enter]
        t_corridor = [s_exit, (gap_x_s, s_exit[1]), (gap_x_s, outer_t), (gap_x_e, outer_t), (gap_x_e, e_enter[1]), e_enter]
        corridors = [b_corridor, t_corridor] if (lane_idx % 2 == 0) else [t_corridor, b_corridor]

    for corr in corridors:
        pts = _sample_polyline(corr)
        if not _hits_any_obstacle(pts, obstacles, pad=6.0):
            return corr, pts, True

    chosen_corr = corridors[0]
    return chosen_corr, _sample_polyline(chosen_corr), True


def _separate_shared_ports(
    routes: list[tuple[list[tuple[float, float]], list[tuple[float, float]], bool]],
    edges: list[dict[str, Any]],
    node_by_id: dict[str, dict[str, Any]],
) -> None:
    """Fan actual routed endpoints, including ports selected by the bypass router."""
    ports = defaultdict(list)
    for idx, (controls, samples, _) in enumerate(routes):
        for key, endpoint, neighbor in (("source", 0, 1), ("target", -1, -2)):
            node_id = edges[idx][key]
            box = node_by_id[node_id]["box"]
            x, y = controls[endpoint]
            distances = {
                "left": abs(x - box["x"]), "right": abs(x - box["x"] - box["w"]),
                "top": abs(y - box["y"]), "bottom": abs(y - box["y"] - box["h"]),
            }
            side = min(distances, key=distances.get)
            axis = int(side in ("left", "right"))
            along = controls[endpoint][axis]
            inward_sample = samples[neighbor]
            origin = samples[endpoint]
            angle = (inward_sample[axis] - origin[axis]) / max(math.dist(inward_sample, origin), 1e-8)
            ports[node_id, side].append((along, angle, idx, endpoint, axis))

    adjusted = {}
    for (node_id, side), entries in ports.items():
        positions = sorted(item[0] for item in entries)
        if not any(b - a < 26 for a, b in zip(positions, positions[1:])):
            continue
        # Ports at almost the same coordinate follow their tangent order to avoid local crossings.
        entries.sort(key=lambda item: (round(item[0] / 5), item[1], item[2], item[3]))
        box = node_by_id[node_id]["box"]
        for rank, (_, _, idx, endpoint, axis) in enumerate(entries):
            controls, _, is_polyline = routes[idx]
            coords = adjusted.setdefault(idx, list(controls))
            # Convert quadratic curves before shifting the two tangents independently.
            if not is_polyline and len(coords) == 3:
                first, middle, last = coords
                coords[:] = [
                    first,
                    tuple(a + (b - a) * 2 / 3 for a, b in zip(first, middle)),
                    tuple(a + (b - a) * 2 / 3 for a, b in zip(last, middle)),
                    last,
                ]
            port = _anchor_point(box, side, rank, len(entries))
            shift = port[axis] - coords[endpoint][axis]
            neighbor = 1 if endpoint == 0 else -2
            shifted = list(coords[neighbor])
            shifted[axis] += shift
            coords[endpoint] = port
            coords[neighbor] = tuple(shifted)

    for idx, coords in adjusted.items():
        _, old_samples, is_polyline = routes[idx]
        samples = _sample_polyline(coords) if is_polyline else _sample_bezier(coords)
        edge = edges[idx]
        obstacles = [n["box"] for key, n in node_by_id.items() if key not in (edge["source"], edge["target"])]
        if _hits_any_obstacle(samples, obstacles, pad=6.0) and not _hits_any_obstacle(old_samples, obstacles, pad=6.0):
            continue
        routes[idx] = (coords, samples, is_polyline)


def _draw_shaft(draw: ImageDraw.ImageDraw, points: list[tuple[float, float]],
                color: str, scale: int, dashed: bool) -> None:
    if not dashed:
        draw.line(points, fill=color, width=6 * scale, joint="curve")
        return

    dash_length, gap_length = 22 * scale, 12 * scale
    period = dash_length + gap_length
    travelled = 0.0
    for a, b in zip(points, points[1:]):
        length = math.dist(a, b)
        cursor = 0.0
        while cursor < length:
            phase = (travelled + cursor) % period
            visible = phase < dash_length
            limit = dash_length if visible else period
            step = min(length - cursor, max(1e-7, limit - phase))
            if visible:
                segment = [
                    (a[0] + (b[0] - a[0]) * t / length, a[1] + (b[1] - a[1]) * t / length)
                    for t in (cursor, cursor + step)
                ]
                draw.line(segment, fill=color, width=6 * scale)
            cursor += step
        travelled += length


def _draw_endpoint(draw: ImageDraw.ImageDraw, tip: tuple[float, float], before: tuple[float, float],
                   kind: str, color: str, scale: int) -> None:
    length = math.dist(tip, before)
    if length == 0:
        return
    ux, uy = (tip[0] - before[0]) / length, (tip[1] - before[1]) / length
    nx, ny = -uy * 13 * scale, ux * 13 * scale
    if kind == "inhibition":
        draw.line([(tip[0] - nx, tip[1] - ny), (tip[0] + nx, tip[1] + ny)],
                  fill=color, width=6 * scale)
    else:
        bx, by = tip[0] - ux * 25 * scale, tip[1] - uy * 25 * scale
        draw.polygon([tip, (bx - nx, by - ny), (bx + nx, by + ny)], fill=color)


def render_diagram(plan: dict[str, Any], output_path: Path, dpi: int = 150,
                   show_title: bool = True) -> dict[str, Any]:
    canvas = plan["canvas"]
    w, h = int(canvas["width"]), int(canvas["height"])
    scale = 2 if w * h <= 5_000_000 else 1
    img = Image.new("RGB", (w * scale, h * scale), canvas.get("background_hex", "#FFFFFF"))
    draw = ImageDraw.Draw(img)
    orientation = plan.get("target_orientation", "portrait")
    nodes = plan.get("nodes", [])
    edges = plan.get("edges", [])
    title = str(plan.get("title") or "").strip()
    all_text = " ".join([title] + [str(n.get(k) or "") for n in nodes for k in ("label", "subtitle")]
                        + [str(e.get("label") or "") for e in edges])
    regular, bold = _select_fonts(_has_cjk(all_text))

    if show_title and title:
        top_node_y = min((n["box"]["y"] for n in nodes), default=h * 0.15)
        height = max(12, min(h * 0.08, top_node_y - 18))
        fitted = _fit_text(draw, title, bold, min(38, max(27, w // 34)) * scale,
                           w * 0.88 * scale, height * scale)
        _draw_centered_text(draw, (w * 0.5 * scale, (height / 2 + 8) * scale), fitted, "#1E293B")

    node_by_id = {n["id"]: n for n in nodes}
    rendered_labels: dict[str, str] = {}
    for n in nodes:
        box = n["box"]
        x, y, bw, bh = (box[k] for k in ("x", "y", "w", "h"))
        rect = tuple(value * scale for value in (x, y, x + bw, y + bh))
        draw.rounded_rectangle(rect, radius=14 * scale, fill=n.get("fill_hex", "#EDF3F8"),
                               outline=n.get("border_hex", "#2B5C8F"), width=4 * scale)
        subtitle = str(n.get("subtitle") or "").strip()
        main = _fit_text(draw, n["label"], bold, 30 * scale,
                         (bw - 28) * scale, bh * (0.46 if subtitle else 0.78) * scale)
        _draw_centered_text(draw, (box["cx"] * scale, (y + bh * (0.31 if subtitle else 0.5)) * scale),
                            main, "#0F172A")
        rendered_labels[n["id"]] = main[0]
        if subtitle:
            sub = _fit_text(draw, subtitle, regular, 22 * scale, (bw - 28) * scale, bh * 0.34 * scale)
            _draw_centered_text(draw, (box["cx"] * scale, (y + bh * 0.75) * scale), sub, "#475569")

    side_assignments = []
    out_buckets: dict[tuple[str, str], list[int]] = defaultdict(list)
    in_buckets: dict[tuple[str, str], list[int]] = defaultdict(list)
    for idx, edge in enumerate(edges):
        u, v = edge["source"], edge["target"]
        s_side, t_side = _choose_sides(node_by_id[u]["box"], node_by_id[v]["box"],
                                       orientation, bool(edge.get("is_back_edge")))
        side_assignments.append((s_side, t_side))
        out_buckets[(u, s_side)].append(idx)
        in_buckets[(v, t_side)].append(idx)

    rerouted_lane_idx = 0
    routed_samples = {}
    badges = []
    routes = []
    for idx, edge in enumerate(edges):
        u, v = edge["source"], edge["target"]
        src_box, tgt_box = node_by_id[u]["box"], node_by_id[v]["box"]
        s_side, t_side = side_assignments[idx]
        outgoing, incoming = out_buckets[(u, s_side)], in_buckets[(v, t_side)]
        start = _anchor_point(src_box, s_side, outgoing.index(idx), len(outgoing))
        end = _anchor_point(tgt_box, t_side, incoming.index(idx), len(incoming))
        if edge.get("is_back_edge"):
            rad = -0.34 if orientation == "portrait" else 0.34
        elif edge.get("layer_span", 1) >= 2:
            rad = 0.22 if idx % 2 == 0 else -0.22
        elif abs(start[0] - end[0]) > 40 and abs(start[1] - end[1]) > 40:
            rad = 0.08 if start[0] < end[0] else -0.08
        else:
            rad = 0.0

        obstacles = [n["box"] for n in nodes if n["id"] not in (u, v)]
        controls, samples, is_polyline = _route_edge_curve(
            start, end, rad, src_box, tgt_box, obstacles, orientation, w, h, rerouted_lane_idx
        )
        if is_polyline or len(controls) == 4:
            rerouted_lane_idx += 1
        routes.append((controls, samples, is_polyline))

    _separate_shared_ports(routes, edges, node_by_id)
    for idx, (edge, (_, samples, _)) in enumerate(zip(edges, routes)):
        u, v = edge["source"], edge["target"]
        s_side, t_side = side_assignments[idx]
        outgoing, incoming = out_buckets[(u, s_side)], in_buckets[(v, t_side)]
        etype = edge.get("type", "directed")
        routed_samples[edge["id"]] = [[round(x, 2), round(y, 2)] for x, y in samples]
        points = [(x * scale, y * scale) for x, y in samples]
        color = "#B91C1C" if etype == "inhibition" else ("#1D4ED8" if edge.get("corrected") else "#334155")
        _draw_shaft(draw, points, color, scale, etype == "dashed")
        _draw_endpoint(draw, points[-1], points[-2], etype, color, scale)
        if etype == "bidirectional":
            _draw_endpoint(draw, points[0], points[1], etype, color, scale)

        label = str(edge.get("label") or "").strip()
        if label:
            rank = incoming.index(idx) if len(incoming) > 1 else outgoing.index(idx)
            fraction = 0.42 + 0.16 * (rank % 2) if max(len(incoming), len(outgoing)) > 1 else 0.5
            badges.append((points, fraction, label, color))

    occupied = [tuple(n["box"][axis] * scale for axis in ("x", "y")) +
                tuple((n["box"][pos] + n["box"][dim]) * scale for pos, dim in (("x", "w"), ("y", "h")))
                for n in nodes]
    for points, fraction, text, color in badges:
        fitted = _fit_text(draw, text, regular, 20 * scale, min(220, w * 0.16) * scale, 64 * scale)
        _, _, (left, top, right, bottom), _ = fitted
        rx, ry = (right - left) / 2 + 7 * scale, (bottom - top) / 2 + 6 * scale
        margin = 8 * scale
        candidates = []
        for portion in (fraction, 0.36, 0.64, 0.28, 0.72):
            x, y = points[round(portion * (len(points) - 1))]
            x = min(w * scale - margin - rx, max(margin + rx, x))
            y = min(h * scale - margin - ry, max(margin + ry, y))
            patch = (x - rx, y - ry, x + rx, y + ry)
            candidates.append((x, y, patch))
            if not any(patch[0] < b[2] and b[0] < patch[2] and patch[1] < b[3] and b[1] < patch[3]
                       for b in occupied):
                break
        else:
            x, y, patch = candidates[0]
        draw.rounded_rectangle(patch, radius=6 * scale, fill="#FFFFFF", outline=color, width=2 * scale)
        _draw_centered_text(draw, (x, y), fitted, "#0F172A")
        occupied.append(patch)

    if scale > 1:
        img = img.resize((w, h), Image.Resampling.LANCZOS)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path, dpi=(dpi, dpi))
    font = _font(regular, 20)
    return {
        "status": "OK", "output_path": str(output_path), "width": w, "height": h,
        "font_family": font.getname()[0], "node_count": len(nodes), "edge_count": len(edges),
        "rerouted_side_lane_edges": rerouted_lane_idx, "rendered_labels": rendered_labels,
        "routed_samples": routed_samples,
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
