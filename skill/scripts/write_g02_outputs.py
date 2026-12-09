#!/usr/bin/env python3
"""Write structured /app/output/changes.md and contract-validated /app/output/result.json for G02.

Validates every required file in output_contract exists and is non-empty, and enforces allow_nan=False.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _load_json(path: Path | None) -> Any:
    if path is None or not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve_contract_entry(key: str, spec: Any) -> tuple[str, bool, bool]:
    """Return (relative_value, is_path, is_required)."""
    if isinstance(spec, dict):
        typ = str(spec.get("type", "path")).lower()
        is_path = typ in ("path", "file", "image", "json", "markdown", "md")
        required = bool(spec.get("required", True))
        val = spec.get("value") or spec.get("path") or spec.get("filename") or f"{key}.md"
        return str(val), is_path, required
    if isinstance(spec, str):
        return spec, True, True
    return str(spec), False, True


def _build_changes_md(
    case_json: dict[str, Any],
    plan: dict[str, Any],
    verify_report: dict[str, Any],
    render_method: str,
    vlm_notes: str | None,
) -> str:
    case_id = case_json.get("case_id", "UNKNOWN")
    title = case_json.get("title") or plan.get("title") or "Relationship Diagram Relayout"
    orig_size = plan.get("original_size", [0, 0])
    canvas = plan.get("canvas", {})
    stats = plan.get("stats", {})
    metrics = verify_report.get("metrics", {})

    lines: list[str] = [
        f"# 修改说明 — {case_id}: {title}",
        "",
        "## 1. 版面重排与执行摘要",
        f"- **案例编号**: `{case_id}`",
        f"- **生成方式**: `{render_method}`",
        f"- **原图尺寸与方向**: `{orig_size[0]}x{orig_size[1]}` (`{plan.get('original_orientation', 'unknown')}`)",
        f"- **目标版面与流向**: `{plan.get('target_orientation', 'unknown')}` / `{plan.get('flow_direction', 'TB')}`（目标画布 `{canvas.get('width', 0)}x{canvas.get('height', 0)}`）",
        f"- **拓扑分层统计**: 共 `{stats.get('node_count', 0)}` 个节点、`{stats.get('edge_count', 0)}` 条有向关系、分 `{stats.get('layer_count', 0)}` 层排布（回边/反馈边 `{stats.get('back_edge_count', 0)}` 条、重点校正边 `{stats.get('corrected_edge_count', 0)}` 条）。",
        f"- **定量核验状态**: `{verify_report.get('status', 'NOT_RUN')}`",
        "",
        "## 2. 节点完整性对照清单",
        "| 节点 ID | 节点标签 | 所在层级 | 保留状态 |",
        "|---|---|---|---|",
    ]

    for n in plan.get("nodes", []):
        sub = f" ({n['subtitle']})" if n.get("subtitle") else ""
        lines.append(f"| `{n['id']}` | {n['label']}{sub} | Layer {int(n.get('layer', 0)) + 1} | 完整保留 |")

    lines.extend([
        "",
        "## 3. 有向关系与箭头方向校正对照表",
        "| 边 ID | 原方向 / 问题 | 修正后方向 (Source → Target) | 关系类型 | 边标签 | 几何朝向 | 备注 |",
        "|---|---|---|---|---|---|---|",
    ])

    for e in plan.get("edges", []):
        tags: list[str] = []
        if e.get("corrected"):
            tags.append("重点校正")
        if e.get("converges_into_hub"):
            tags.append("汇聚边")
        if e.get("branches_from_hub"):
            tags.append("分支边")
        if e.get("is_back_edge"):
            tags.append("环路反馈边")
        if e.get("note") and e.get("note") != e.get("previous_direction"):
            tags.append(str(e["note"]))
        note_str = "；".join(tags) if tags else "按输入关系保留"
        prev_col = str(e.get("previous_direction") or "").strip()
        if not prev_col:
            prev_col = "原图方向/端点异常（需校正）" if e.get("corrected") else "原图关系保持"
        fixed_col = f"{e.get('source_label', e['source'])} → {e.get('target_label', e['target'])}"
        lines.append(
            f"| `{e['id']}` | {prev_col} | {fixed_col} "
            f"| `{e.get('type', 'directed')}` | {e.get('label') or '-'} | {e.get('direction_phrase', '-')} | {note_str} |"
        )

    lines.extend([
        "",
        "## 4. 定量版面审计与回读说明",
        f"- **实测输出分辨率与方向**: `{metrics.get('width', 0)}x{metrics.get('height', 0)}` (`{verify_report.get('actual_orientation', 'unknown')}`, aspect=`{metrics.get('aspect_ratio', 0)}`)",
        f"- **非空白内容占比 (`non_bg_ratio`)**: `{metrics.get('non_bg_ratio', 'N/A')}`",
        f"- **2px 边缘裁切率 (`border_clip_ratio`)**: `{metrics.get('border_clip_ratio', 'N/A')}`",
        f"- **与原图主色一致性 (`color_hist_cosine`)**: `{metrics.get('color_hist_cosine', 'N/A')}`",
    ])

    if verify_report.get("warnings"):
        lines.append(f"- **审计提示**: {'; '.join(str(w) for w in verify_report['warnings'])}")
    if vlm_notes:
        lines.append(f"- **VLM/OCR 回读核验**: {vlm_notes}")
    else:
        lines.append("- **VLM/OCR 回读核验**: 运行环境未提供或未触发 VLM/OCR 回读工具，以上结果基于拓扑蓝图与定量像素审计核验。")

    return "\n".join(lines) + "\n"


def write_outputs(
    case_json_path: Path,
    output_dir: Path | None = None,
    layout_plan_path: Path | None = None,
    verify_report_path: Path | None = None,
    render_method: str = "image_gen_model",
    vlm_notes: str | None = None,
) -> dict[str, Any]:
    case_json = _load_json(case_json_path)
    if not isinstance(case_json, dict):
        raise ValueError(f"Invalid or missing case.json at {case_json_path}")

    case_id = case_json.get("case_id")
    if not case_id:
        raise ValueError("case.json is missing required 'case_id'")

    out_root = output_dir if output_dir is not None else Path(case_json.get("output_root", "/app/output"))
    out_root.mkdir(parents=True, exist_ok=True)

    plan = _load_json(layout_plan_path) or {}
    verify_report = _load_json(verify_report_path) or {}
    contract = case_json.get("output_contract", {})
    if not isinstance(contract, dict):
        contract = {}

    # Determine changes.md filename from output_contract
    changes_filename = "changes.md"
    if "changes" in contract:
        changes_filename, _, _ = _resolve_contract_entry("changes", contract["changes"])

    changes_md = _build_changes_md(case_json, plan, verify_report, render_method, vlm_notes)
    changes_path = out_root / changes_filename
    changes_path.parent.mkdir(parents=True, exist_ok=True)
    changes_path.write_text(changes_md, encoding="utf-8")

    # Build result.json and verify all required contract paths exist and are non-empty
    result_payload: dict[str, Any] = {"case_id": case_id}
    missing_or_empty: list[str] = []

    for key, spec in contract.items():
        val, is_path, required = _resolve_contract_entry(key, spec)
        result_payload[key] = val
        if is_path:
            fpath = Path(val) if Path(val).is_absolute() else (out_root / val)
            if required and (not fpath.exists() or fpath.stat().st_size == 0):
                missing_or_empty.append(f"{key} -> {fpath}")
            elif fpath.exists() and fpath.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                # Verify image header is valid and non-corrupted
                from PIL import Image

                try:
                    with Image.open(fpath) as im:
                        im.verify()
                except Exception as exc:
                    missing_or_empty.append(f"{key} -> invalid image {fpath} ({exc})")

    if missing_or_empty:
        raise FileNotFoundError(
            "Required output_contract file(s) missing or empty: " + ", ".join(missing_or_empty)
        )

    result_path = out_root / "result.json"
    result_text = json.dumps(result_payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    result_path.write_text(result_text, encoding="utf-8")

    reloaded = json.loads(result_path.read_text(encoding="utf-8"))
    if reloaded.get("case_id") != case_id:
        raise RuntimeError("result.json round-trip case_id verification failed")

    return {
        "status": "OK",
        "case_id": case_id,
        "changes_path": str(changes_path),
        "result_json_path": str(result_path),
        "result_payload": reloaded,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Write changes.md and contract-validated result.json for G02.")
    parser.add_argument("--case-json", default="/input/case.json", help="Path to /input/case.json")
    parser.add_argument("--output-dir", default=None, help="Override output_root directory")
    parser.add_argument("--layout-plan", default="/app/work/layout_plan.json", help="Path to layout_plan.json")
    parser.add_argument("--verify-report", default="/app/work/verify_report.json", help="Path to verify_report.json")
    parser.add_argument("--render-method", default="image_gen_model", help="Method used to produce figure.png")
    parser.add_argument("--vlm-notes", default=None, help="Optional VLM/OCR read-back verification notes")
    args = parser.parse_args()

    try:
        summary = write_outputs(
            case_json_path=Path(args.case_json),
            output_dir=Path(args.output_dir) if args.output_dir else None,
            layout_plan_path=Path(args.layout_plan) if args.layout_plan else None,
            verify_report_path=Path(args.verify_report) if args.verify_report else None,
            render_method=args.render_method,
            vlm_notes=args.vlm_notes,
        )
    except Exception as exc:
        print(json.dumps({"status": "ERROR", "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1

    print(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
