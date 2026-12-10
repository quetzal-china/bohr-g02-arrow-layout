#!/usr/bin/env python3
"""Quantitative layout, orientation, edge-clipping, and palette consistency audit for G02.

Pure PIL + numpy + scipy (zero cv2). Hard-fails if target orientation (portrait vs landscape) is violated.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from scipy import ndimage


def _load_rgb(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"), dtype=np.uint8)


def _estimate_bg_rgb(arr: np.ndarray) -> np.ndarray:
    h, w, _ = arr.shape
    b = max(2, min(8, w // 50, h // 50))
    border = np.concatenate(
        [
            arr[:b, :, :].reshape(-1, 3),
            arr[-b:, :, :].reshape(-1, 3),
            arr[:, :b, :].reshape(-1, 3),
            arr[:, -b:, :].reshape(-1, 3),
        ],
        axis=0,
    )
    return np.median(border, axis=0).astype(np.float32)


def _color_hist_cosine(a: np.ndarray, b: np.ndarray, bins: int = 8) -> float:
    def _hist(img: np.ndarray) -> np.ndarray:
        q = (img.astype(np.int32) * bins) // 256
        idx = q[:, :, 0] * (bins * bins) + q[:, :, 1] * bins + q[:, :, 2]
        h = np.bincount(idx.ravel(), minlength=bins**3).astype(np.float64)
        norm = np.linalg.norm(h)
        return h / norm if norm > 0 else h

    ha = _hist(a)
    hb = _hist(b)
    return float(np.dot(ha, hb))


def _only_empty_rectangles(mask: np.ndarray, expected_nodes: int) -> bool:
    """Recognize disconnected rectangular placeholders without using plan coordinates."""
    labels, count = ndimage.label(mask)
    if count != expected_nodes:
        return False
    for ys, xs in ndimage.find_objects(labels):
        shape = mask[ys, xs]
        height, width = shape.shape
        if min(width, height) < 20:
            return False
        if not all(side.all() for side in (shape[0], shape[-1], shape[:, 0], shape[:, -1])):
            return False
        inset = max(3, min(width, height) // 10)
        core = shape[inset:-inset, inset:-inset]
        if not (shape.all() or not core.any()):
            return False
    return True


def verify_figure(
    candidate_path: Path,
    original_path: Path | None = None,
    layout_plan_path: Path | None = None,
    target_orientation: str = "auto",
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    if not candidate_path.exists() or candidate_path.stat().st_size == 0:
        return {
            "status": "FAIL",
            "errors": [f"Candidate figure missing or empty: {candidate_path}"],
            "warnings": [],
            "metrics": {},
        }

    plan: dict[str, Any] = {}
    if layout_plan_path and layout_plan_path.exists():
        plan = json.loads(layout_plan_path.read_text(encoding="utf-8"))

    # Resolve target orientation
    expected_orient = target_orientation.strip().lower()
    if expected_orient in ("tb", "bt", "vertical", "portrait"):
        expected_orient = "portrait"
    elif expected_orient in ("lr", "rl", "horizontal", "landscape"):
        expected_orient = "landscape"
    elif expected_orient == "auto":
        expected_orient = str(plan.get("target_orientation", "any")).lower()

    cand = _load_rgb(candidate_path)
    h, w, _ = cand.shape
    aspect = round(w / float(h), 4) if h > 0 else 0.0
    actual_orient = "landscape" if w > h * 1.02 else ("portrait" if h > w * 1.02 else "square")

    # 1. Resolution gate
    min_dim = min(w, h)
    if min_dim < 480:
        errors.append(f"resolution_too_low: {w}x{h} (min dimension {min_dim} < 480)")

    # 2. Strict target orientation gate
    if expected_orient == "portrait" and not (h > w * 1.02):
        errors.append(
            f"orientation_mismatch: expected portrait (H > W), got {w}x{h} ({actual_orient}, aspect={aspect})"
        )
    elif expected_orient == "landscape" and not (w > h * 1.02):
        errors.append(
            f"orientation_mismatch: expected landscape (W > H), got {w}x{h} ({actual_orient}, aspect={aspect})"
        )

    # 3. Non-background content density
    bg_rgb = _estimate_bg_rgb(cand)
    diff = np.linalg.norm(cand.astype(np.float32) - bg_rgb[None, None, :], axis=2)
    non_bg_mask = diff > 18.0
    non_bg_ratio = float(np.mean(non_bg_mask))
    if non_bg_ratio < 0.012:
        errors.append(f"nearly_blank_image: non_bg_ratio={non_bg_ratio:.4f} < 0.012")
    elif non_bg_ratio > 0.94:
        errors.append(f"overfilled_or_solid_image: non_bg_ratio={non_bg_ratio:.4f} > 0.94")

    # 4. 2px outer border edge-clipping check
    edge_strip = np.concatenate(
        [
            non_bg_mask[:2, :].ravel(),
            non_bg_mask[-2:, :].ravel(),
            non_bg_mask[:, :2].ravel(),
            non_bg_mask[:, -2:].ravel(),
        ]
    )
    border_clip_ratio = float(np.mean(edge_strip))
    if border_clip_ratio > 0.18:
        errors.append(f"edge_clipping_detected: 2px border non-bg ratio={border_clip_ratio:.4f} > 0.18")
    elif border_clip_ratio > 0.06:
        warnings.append(f"elevated_border_ink: 2px border non-bg ratio={border_clip_ratio:.4f}")

    # 5. Connected components on downsampled mask (ensure diagram has distinct elements, not a single blob)
    small_mask = np.asarray(
        Image.fromarray((non_bg_mask.astype(np.uint8) * 255)).resize((256, 256), Image.Resampling.NEAREST)
    ) > 127
    _, num_components = ndimage.label(small_mask)
    if int(num_components) < 2:
        warnings.append(f"low_visual_component_count: {int(num_components)}")

    # A deliberately narrow negative check. Only the exact placeholder pattern
    # is rejected here. Arbitrary valid artwork may use a different layout,
    # shapes and colors, so semantic checks still require visual readback.
    if plan.get("edges") and plan.get("nodes") and _only_empty_rectangles(non_bg_mask, len(plan["nodes"])):
        errors.append("empty_rectangular_placeholders: no visible text or connectors")

    # 6. Palette consistency against original.png (when provided)
    color_hist_cos: float | None = None
    if original_path and original_path.exists():
        orig = _load_rgb(original_path)
        color_hist_cos = round(_color_hist_cosine(orig, cand, bins=8), 4)
        if color_hist_cos < 0.20:
            warnings.append(f"low_palette_similarity_with_original: color_hist_cosine={color_hist_cos}")

    status = "PASS" if len(errors) == 0 else "FAIL"
    return {
        "status": status,
        "candidate_path": str(candidate_path),
        "expected_orientation": expected_orient,
        "actual_orientation": actual_orient,
        "metrics": {
            "width": w,
            "height": h,
            "aspect_ratio": aspect,
            "non_bg_ratio": round(non_bg_ratio, 4),
            "border_clip_ratio": round(border_clip_ratio, 4),
            "visual_component_count": int(num_components),
            "color_hist_cosine": color_hist_cos,
            "estimated_bg_rgb": [int(round(float(c))) for c in bg_rgb],
        },
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Quantitatively verify G02 relayout figure.png.")
    parser.add_argument("--original", default=None, help="Path to /input/original.png")
    parser.add_argument("--candidate", default="/app/output/figure.png", help="Path to candidate /app/output/figure.png")
    parser.add_argument("--layout-plan", default=None, help="Optional path to layout_plan.json")
    parser.add_argument("--target-orientation", default="auto", help="Expected orientation: portrait|landscape|TB|LR|auto")
    parser.add_argument("--out", default=None, help="Optional path to write verify_report.json")
    args = parser.parse_args()

    report = verify_figure(
        candidate_path=Path(args.candidate),
        original_path=Path(args.original) if args.original else None,
        layout_plan_path=Path(args.layout_plan) if args.layout_plan else None,
        target_orientation=args.target_orientation,
    )
    text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
