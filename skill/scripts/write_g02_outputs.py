#!/usr/bin/env python3
"""Write structured /app/output/changes.md and contract-validated /app/output/result.json for G02.

Validates every required file in output_contract exists and is non-empty, and enforces allow_nan=False.
"""
from __future__ import annotations

import argparse
import json
import re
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


def _index_readback(readback_data: Any) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], str]:
    """Index optional VLM/OCR readback JSON into (node_map, edge_map, summary_text)."""
    node_map: dict[str, dict[str, Any]] = {}
    edge_map: dict[str, dict[str, Any]] = {}
    summary = ""
    if not isinstance(readback_data, dict):
        return node_map, edge_map, summary

    summary = str(readback_data.get("summary") or readback_data.get("notes") or "").strip()

    raw_nodes = readback_data.get("nodes")
    if isinstance(raw_nodes, list):
        for item in raw_nodes:
            if isinstance(item, dict) and item.get("id"):
                node_map[str(item["id"])] = item
    elif isinstance(raw_nodes, dict):
        for k, v in raw_nodes.items():
            node_map[str(k)] = v if isinstance(v, dict) else {"observed_label": str(v), "verified": True}

    raw_edges = readback_data.get("edges")
    if isinstance(raw_edges, list):
        for item in raw_edges:
            if isinstance(item, dict) and item.get("id"):
                edge_map[str(item["id"])] = item
    elif isinstance(raw_edges, dict):
        for k, v in raw_edges.items():
            edge_map[str(k)] = v if isinstance(v, dict) else {"observed_direction": str(v), "verified": True}

    return node_map, edge_map, summary


def _parse_observed_direction(
    text: str,
    strip_trailing_paren: bool = False,
) -> tuple[str | None, str | None, str | None]:
    """Parse observed direction string like 'A -> B', 'B <- A', 'A -| B' into (src, tgt, type)."""
    s = text.strip()
    if strip_trailing_paren:
        s = re.sub(r"\s*\([^)]*\)\s*$", "", s).strip()
    m = re.match(r"^(.+?)\s*(<->|↔|⇄|\|-|⊢|<--|<-|←|<=|-\||⊣|-->|->|→|=>)\s*(.+)$", s)
    if not m:
        return None, None, None
    left, sym, right = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
    if sym in ("|-", "⊢"):
        return right, left, "inhibition"
    if sym in ("<--", "<-", "←", "<="):
        return right, left, "dashed" if sym == "<--" else "directed"
    if sym in ("<->", "↔", "⇄"):
        return left, right, "bidirectional"
    if sym in ("-|", "⊣"):
        return left, right, "inhibition"
    return left, right, "dashed" if sym == "-->" else "directed"


def _norm_token(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip()).lower()


def _matches_node(observed: str, node_id: str, node_label: str) -> bool:
    obs = _norm_token(observed)
    return obs in (_norm_token(node_id), _norm_token(node_label))


def _evaluate_edge_readback(
    edge: dict[str, Any],
    rb_e: dict[str, Any] | None,
    has_readback: bool,
) -> tuple[str, str | None]:
    """Compare observed readback edge against planned edge. Returns (cell_text, mismatch_error_or_None)."""
    if not has_readback:
        return "planned_from_relations (no visual readback attached)", None
    if rb_e is None:
        return "unverified_missing_readback", None

    eid = str(edge["id"])
    src_id = str(edge["source"])
    tgt_id = str(edge["target"])
    src_lbl = str(edge.get("source_label") or src_id)
    tgt_lbl = str(edge.get("target_label") or tgt_id)
    planned_type = str(edge.get("type", "directed")).lower()

    obs_src = rb_e.get("observed_source") or rb_e.get("source") or rb_e.get("from")
    obs_tgt = rb_e.get("observed_target") or rb_e.get("target") or rb_e.get("to")
    obs_type = rb_e.get("observed_type") or rb_e.get("type")
    obs_dir_str = str(rb_e.get("observed_direction") or rb_e.get("direction") or "").strip()

    if (obs_src is None or obs_tgt is None) and obs_dir_str:
        # First try exact unstripped parse so planned nodes like "Output (active)" match verbatim
        p_src, p_tgt, p_type = _parse_observed_direction(obs_dir_str, strip_trailing_paren=False)
        cand_src = obs_src if obs_src is not None else p_src
        cand_tgt = obs_tgt if obs_tgt is not None else p_tgt
        cand_type = obs_type if obs_type is not None else p_type

        exact_matched = (
            cand_src is not None
            and cand_tgt is not None
            and (
                (_matches_node(str(cand_src), src_id, src_lbl) and _matches_node(str(cand_tgt), tgt_id, tgt_lbl))
                or (_matches_node(str(cand_src), tgt_id, tgt_lbl) and _matches_node(str(cand_tgt), src_id, src_lbl))
            )
        )
        # Only strip trailing parenthesized annotation (e.g. "(downward)") if exact parse did not match planned nodes
        if not exact_matched and re.search(r"\([^)]*\)\s*$", obs_dir_str):
            s_src, s_tgt, s_type = _parse_observed_direction(obs_dir_str, strip_trailing_paren=True)
            alt_src = obs_src if obs_src is not None else s_src
            alt_tgt = obs_tgt if obs_tgt is not None else s_tgt
            if (
                alt_src is not None
                and alt_tgt is not None
                and (
                    (_matches_node(str(alt_src), src_id, src_lbl) and _matches_node(str(alt_tgt), tgt_id, tgt_lbl))
                    or (_matches_node(str(alt_src), tgt_id, tgt_lbl) and _matches_node(str(alt_tgt), src_id, src_lbl))
                )
            ):
                cand_src, cand_tgt = alt_src, alt_tgt
                if obs_type is None and s_type is not None:
                    cand_type = s_type

        obs_src, obs_tgt, obs_type = cand_src, cand_tgt, cand_type

    explicit_bad = (
        rb_e.get("verified") is False
        or str(rb_e.get("status", "")).lower() in ("mismatch", "fail", "wrong", "reversed", "inverted", "missing")
    )

    # Check actual endpoints if observed
    if obs_src is not None and obs_tgt is not None:
        obs_s_str, obs_t_str = str(obs_src).strip(), str(obs_tgt).strip()
        if planned_type == "bidirectional":
            forward_ok = _matches_node(obs_s_str, src_id, src_lbl) and _matches_node(obs_t_str, tgt_id, tgt_lbl)
            reverse_ok = _matches_node(obs_s_str, tgt_id, tgt_lbl) and _matches_node(obs_t_str, src_id, src_lbl)
            if not (forward_ok or reverse_ok):
                err = f"Edge {eid} endpoint mismatch: observed '{obs_s_str} <-> {obs_t_str}', expected '{src_lbl} <-> {tgt_lbl}'"
                return f"mismatch_readback({obs_s_str} -> {obs_t_str})", err
        else:
            forward_ok = _matches_node(obs_s_str, src_id, src_lbl) and _matches_node(obs_t_str, tgt_id, tgt_lbl)
            reversed_hit = _matches_node(obs_s_str, tgt_id, tgt_lbl) and _matches_node(obs_t_str, src_id, src_lbl)
            if reversed_hit:
                err = f"Edge {eid} REVERSED in readback: observed '{obs_s_str} -> {obs_t_str}', expected '{src_lbl} -> {tgt_lbl}'"
                return f"mismatch_readback(REVERSED: {obs_s_str} -> {obs_t_str})", err
            if not forward_ok:
                err = f"Edge {eid} endpoint mismatch: observed '{obs_s_str} -> {obs_t_str}', expected '{src_lbl} -> {tgt_lbl}'"
                return f"mismatch_readback({obs_s_str} -> {obs_t_str})", err

        if obs_type is not None:
            norm_obs_t = str(obs_type).strip().lower()
            if norm_obs_t and norm_obs_t != planned_type and not (planned_type == "dashed" and norm_obs_t == "directed"):
                err = f"Edge {eid} type mismatch: observed '{norm_obs_t}', expected '{planned_type}'"
                return f"mismatch_readback(type={norm_obs_t})", err

        if explicit_bad:
            err = f"Edge {eid} marked failed/mismatch in readback"
            return f"mismatch_readback({obs_dir_str or f'{obs_s_str} -> {obs_t_str}'})", err

        return f"verified_readback({obs_dir_str or f'{obs_s_str} -> {obs_t_str}'})", None

    # No endpoints provided in readback item
    if explicit_bad:
        err = f"Edge {eid} marked failed/mismatch in readback"
        return f"mismatch_readback({obs_dir_str or 'failed'})", err
    if rb_e.get("verified") is True:
        return f"verified_readback({obs_dir_str or 'confirmed'})", None
    return "unverified_missing_readback", None


def _build_changes_md(
    case_json: dict[str, Any],
    plan: dict[str, Any],
    verify_report: dict[str, Any],
    render_method: str,
    vlm_notes: str | None,
    readback_data: Any = None,
) -> tuple[str, list[str]]:
    case_id = case_json.get("case_id", "UNKNOWN")
    title = case_json.get("title") or plan.get("title") or "Relationship Diagram Relayout"
    orig_size = plan.get("original_size", [0, 0])
    canvas = plan.get("canvas", {})
    stats = plan.get("stats", {})
    metrics = verify_report.get("metrics", {})
    rb_nodes, rb_edges, rb_summary = _index_readback(readback_data)
    has_readback = readback_data is not None
    readback_mismatches: list[str] = []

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
        "| 节点 ID | 节点标签 | 所在层级 | 视觉回读核验状态 |",
        "|---|---|---|---|",
    ]

    for n in plan.get("nodes", []):
        sub = f" ({n['subtitle']})" if n.get("subtitle") else ""
        nid = str(n["id"])
        rb = rb_nodes.get(nid)
        if not has_readback:
            status_cell = "planned_from_relations (no visual readback attached)"
        elif rb is None:
            status_cell = "unverified_missing_readback"
        else:
            obs = str(rb.get("observed_label") or rb.get("text") or "").strip()
            if rb.get("verified") is False or str(rb.get("status", "")).lower() in ("mismatch", "missing", "fail"):
                status_cell = f"mismatch_readback (`{obs or 'missing'}`)"
                readback_mismatches.append(f"Node {nid} mismatch/missing in readback: observed='{obs}'")
            elif obs or rb.get("verified") is True:
                status_cell = f"verified_readback (`{obs or n['label']}`)"
            else:
                status_cell = "unverified_missing_readback"
        lines.append(f"| `{nid}` | {n['label']}{sub} | Layer {int(n.get('layer', 0)) + 1} | {status_cell} |")

    lines.extend([
        "",
        "## 3. 有向关系与箭头方向校正对照表",
        "| 边 ID | 原方向 / 问题 | 修正后方向 (Source → Target) | 关系类型 | 边标签 | 几何朝向 | 回读核验与备注 |",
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
        eid = str(e["id"])
        rb_cell, rb_err = _evaluate_edge_readback(e, rb_edges.get(eid), has_readback)
        if rb_err:
            readback_mismatches.append(rb_err)
        tags.append(rb_cell)
        note_str = "；".join(tags)
        prev_col = str(e.get("previous_direction") or "").strip()
        if not prev_col:
            prev_col = "原图方向/端点异常（需校正）" if e.get("corrected") else "原图关系保持"
        fixed_col = f"{e.get('source_label', e['source'])} → {e.get('target_label', e['target'])}"
        lines.append(
            f"| `{eid}` | {prev_col} | {fixed_col} "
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
    combined_vlm = "；".join(x for x in (rb_summary, (vlm_notes or "").strip()) if x)
    if combined_vlm:
        lines.append(f"- **VLM/OCR 回读核验**: {combined_vlm}")
    elif has_readback:
        lines.append(f"- **VLM/OCR 回读核验**: 已附加结构化回读证据（核验节点 {len(rb_nodes)} 项、有向边 {len(rb_edges)} 项，发现错配 {len(readback_mismatches)} 项）。")
    else:
        lines.append("- **VLM/OCR 回读核验**: 未附加视觉回读结果（`no visual readback attached`），以上表格为基于 `relations.json` 拓扑蓝图与定量像素审计的规划对照。")

    return "\n".join(lines) + "\n", readback_mismatches


def write_outputs(
    case_json_path: Path,
    output_dir: Path | None = None,
    layout_plan_path: Path | None = None,
    verify_report_path: Path | None = None,
    render_method: str = "image_gen_model",
    vlm_notes: str | None = None,
    readback_json_path: Path | None = None,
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
    readback_data = _load_json(readback_json_path)
    contract = case_json.get("output_contract", {})
    if not isinstance(contract, dict):
        contract = {}

    # Determine changes.md filename from output_contract
    changes_filename = "changes.md"
    if "changes" in contract:
        changes_filename, _, _ = _resolve_contract_entry("changes", contract["changes"])

    changes_md, readback_mismatches = _build_changes_md(
        case_json, plan, verify_report, render_method, vlm_notes, readback_data=readback_data
    )
    changes_path = out_root / changes_filename
    changes_path.parent.mkdir(parents=True, exist_ok=True)
    changes_path.write_text(changes_md, encoding="utf-8")

    if readback_mismatches:
        raise ValueError(
            "Readback verification mismatch(es) detected — blocking delivery: " + "; ".join(readback_mismatches)
        )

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
    parser.add_argument("--readback-json", default=None, help="Optional structured VLM/OCR read-back evidence JSON")
    args = parser.parse_args()

    try:
        summary = write_outputs(
            case_json_path=Path(args.case_json),
            output_dir=Path(args.output_dir) if args.output_dir else None,
            layout_plan_path=Path(args.layout_plan) if args.layout_plan else None,
            verify_report_path=Path(args.verify_report) if args.verify_report else None,
            render_method=args.render_method,
            vlm_notes=args.vlm_notes,
            readback_json_path=Path(args.readback_json) if args.readback_json else None,
        )
    except Exception as exc:
        print(json.dumps({"status": "ERROR", "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1

    print(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
