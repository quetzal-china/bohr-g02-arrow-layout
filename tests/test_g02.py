"""End-to-end and unit regression tests for G02 skill scripts (zero cv2)."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image, ImageDraw

ROOT_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT_DIR / "skill" / "scripts"


def _load_module(name: str):
    path = SCRIPTS_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_sample_diagram(path: Path, width: int, height: int, bg: tuple[int, int, int] = (248, 250, 252)) -> None:
    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)
    # Draw several colored boxes and lines to give realistic palette and non-blank content
    palette = [(43, 92, 143), (46, 125, 111), (184, 107, 43), (107, 78, 140)]
    cols = 4 if width >= height else 2
    rows = 1 if width >= height else 3
    idx = 0
    for r in range(rows):
        for c in range(cols):
            x0 = int(width * (0.08 + c * (0.84 / cols)))
            y0 = int(height * (0.15 + r * (0.70 / rows)))
            x1 = int(x0 + width * (0.65 / cols))
            y1 = int(y0 + height * (0.45 / rows))
            col = palette[idx % len(palette)]
            draw.rounded_rectangle([x0, y0, x1, y1], radius=12, fill=(235, 242, 248), outline=col, width=4)
            idx += 1
    draw.line([(width * 0.2, height * 0.5), (width * 0.8, height * 0.5)], fill=(51, 65, 85), width=4)
    img.save(path, format="PNG")


def test_g02_r01_landscape_to_portrait_converging_e2e(tmp_path: Path) -> None:
    """G02-R01 style: landscape -> portrait (TB) with reversed converging arrow correction."""
    inspect_g02 = _load_module("inspect_g02")
    build_layout_plan = _load_module("build_layout_plan")
    render_fallback = _load_module("render_layout_fallback")
    verify_g02 = _load_module("verify_g02")
    write_outputs = _load_module("write_g02_outputs")

    in_dir = tmp_path / "input"
    work_dir = tmp_path / "work"
    out_dir = tmp_path / "output"
    in_dir.mkdir()
    work_dir.mkdir()
    out_dir.mkdir()

    orig_png = in_dir / "original.png"
    _make_sample_diagram(orig_png, width=1400, height=800)

    case_json = {
        "case_id": "G02-R01",
        "topic_id": "G02",
        "title": "TFEE 机制图反向汇聚箭头校正与竖排",
        "output_contract": {
            "figure": {"type": "path", "required": True, "value": "figure.png"},
            "changes": {"type": "path", "required": True, "value": "changes.md"},
        },
        "output_root": str(out_dir),
    }
    (in_dir / "case.json").write_text(json.dumps(case_json, ensure_ascii=False, indent=2), encoding="utf-8")
    (in_dir / "task.md").write_text(
        "请将原横版 TFEE 机制图重排为竖版（从上到下），并修正反向汇聚箭头：两个上游因素应指向核心 TFEE 节点，再指向下游效应。",
        encoding="utf-8",
    )
    (in_dir / "capability_scope.json").write_text(
        json.dumps({"allowed": ["arrow_direction_fix", "portrait_relayout"], "forbid_drop_nodes": True}, ensure_ascii=False),
        encoding="utf-8",
    )
    relations_json = {
        "target_layout": "portrait",
        "nodes": [
            {"id": "N1", "label": "Thermal Fluctuation", "subtitle": "上游热扰动"},
            {"id": "N2", "label": "Electronic Coupling", "subtitle": "电子耦合"},
            {"id": "N3", "label": "TFEE Core Mechanism", "subtitle": "核心汇聚节点"},
            {"id": "N4", "label": "Enhanced Transport", "subtitle": "下游输运增强"},
        ],
        "edges": [
            {"id": "E1", "source": "N1", "target": "N3", "type": "directed", "label": "驱动", "corrected": True, "previous_direction": "N3 -> N1"},
            {"id": "E2", "source": "N2", "target": "N3", "type": "directed", "label": "协同汇聚", "corrected": True, "previous_direction": "N3 -> N2"},
            {"id": "E3", "source": "N3", "target": "N4", "type": "directed", "label": "促进"},
        ],
    }
    (in_dir / "relations.json").write_text(json.dumps(relations_json, ensure_ascii=False, indent=2), encoding="utf-8")

    # Step 1: inspect
    report = inspect_g02.inspect_case(in_dir)
    assert report["case_id"] == "G02-R01"
    assert report["image"]["orientation"] == "landscape"
    assert report["target_layout"]["orientation"] == "portrait"
    assert report["target_layout"]["flow_direction"] == "TB"
    assert report["relations"]["node_count"] == 4
    assert report["relations"]["edge_count"] == 3

    # Step 2: build layout plan & prompt
    plan, prompt = build_layout_plan.build_layout_plan(report)
    assert plan["target_orientation"] == "portrait"
    assert plan["canvas"]["height"] > plan["canvas"]["width"]
    assert "N3" in plan["stats"]["converging_nodes"]
    assert plan["stats"]["corrected_edge_count"] == 2
    assert "STRICT VERTICAL / PORTRAIT" in prompt
    assert "CRITICAL CORRECTION" in prompt

    plan_path = work_dir / "layout_plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    # Step 3: render fallback
    fig_path = out_dir / "figure.png"
    render_res = render_fallback.render_diagram(plan, fig_path)
    assert render_res["status"] == "OK"
    assert fig_path.exists() and fig_path.stat().st_size > 1000

    # Step 4: verify
    verify_res = verify_g02.verify_figure(fig_path, original_path=orig_png, layout_plan_path=plan_path)
    assert verify_res["status"] == "PASS", f"Verify failed: {verify_res}"
    assert verify_res["actual_orientation"] == "portrait"
    assert verify_res["metrics"]["height"] > verify_res["metrics"]["width"]
    verify_path = work_dir / "verify_report.json"
    verify_path.write_text(json.dumps(verify_res, ensure_ascii=False, indent=2), encoding="utf-8")

    # Step 5: write outputs
    out_res = write_outputs.write_outputs(
        case_json_path=in_dir / "case.json",
        output_dir=out_dir,
        layout_plan_path=plan_path,
        verify_report_path=verify_path,
        render_method="deterministic_fallback",
    )
    assert out_res["status"] == "OK"
    result_data = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    assert result_data["case_id"] == "G02-R01"
    assert result_data["figure"] == "figure.png"
    assert result_data["changes"] == "changes.md"

    changes_text = (out_dir / "changes.md").read_text(encoding="utf-8")
    assert "TFEE Core Mechanism" in changes_text
    assert "重点校正" in changes_text
    assert "汇聚边" in changes_text


def test_portrait_to_landscape_branching_multischema(tmp_path: Path) -> None:
    """Portrait -> Landscape (LR) with alternative relations.json schema (entities/connections/from/to/shorthand)."""
    inspect_g02 = _load_module("inspect_g02")
    build_layout_plan = _load_module("build_layout_plan")
    render_fallback = _load_module("render_layout_fallback")
    verify_g02 = _load_module("verify_g02")

    in_dir = tmp_path / "input"
    in_dir.mkdir()
    orig_png = in_dir / "original.png"
    _make_sample_diagram(orig_png, width=900, height=1400)

    (in_dir / "case.json").write_text(
        json.dumps({"case_id": "G02-T02", "title": "竖版转横版分支流程图"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (in_dir / "task.md").write_text("将竖版图调整为横版（从左到右）排布，保持全部分支关系。", encoding="utf-8")
    (in_dir / "relations.json").write_text(
        json.dumps({
            "entities": ["Sample Prep", "LC-MS Separation", "Pathway A", "Pathway B"],
            "connections": [
                {"from": "Sample Prep", "to": "LC-MS Separation", "label": "inject"},
                "LC-MS Separation -> Pathway A: Branch 1",
                "LC-MS Separation --> Pathway B: Indirect",
            ],
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    report = inspect_g02.inspect_case(in_dir)
    assert report["target_layout"]["orientation"] == "landscape"
    assert report["target_layout"]["flow_direction"] == "LR"
    assert report["relations"]["node_count"] == 4
    assert report["relations"]["edge_count"] == 3

    plan, _ = build_layout_plan.build_layout_plan(report)
    assert plan["canvas"]["width"] > plan["canvas"]["height"]
    assert "LC-MS Separation" in plan["stats"]["branching_nodes"]

    fig_path = tmp_path / "figure_lr.png"
    render_fallback.render_diagram(plan, fig_path)
    verify_res = verify_g02.verify_figure(fig_path, original_path=orig_png, target_orientation="LR")
    assert verify_res["status"] == "PASS", f"Verify failed: {verify_res}"
    assert verify_res["actual_orientation"] == "landscape"


def test_cycle_inhibition_bidirectional_cjk(tmp_path: Path) -> None:
    """Graph with feedback cycle, inhibition T-bar, bidirectional arrow, and CJK labels."""
    inspect_g02 = _load_module("inspect_g02")
    build_layout_plan = _load_module("build_layout_plan")
    render_fallback = _load_module("render_layout_fallback")
    verify_g02 = _load_module("verify_g02")

    in_dir = tmp_path / "input"
    in_dir.mkdir()
    orig_png = in_dir / "original.png"
    _make_sample_diagram(orig_png, width=1200, height=900)

    (in_dir / "case.json").write_text(json.dumps({"case_id": "G02-T03", "title": "环路反馈与抑制关系图"}, ensure_ascii=False), encoding="utf-8")
    (in_dir / "task.md").write_text("竖排输出，保留环路反馈与抑制作用。", encoding="utf-8")
    (in_dir / "relations.json").write_text(
        json.dumps({
            "nodes": [
                {"id": "A", "label": "信号输入 A"},
                {"id": "B", "label": "激酶复合物 B"},
                {"id": "C", "label": "转录因子 C"},
                {"id": "D", "label": "抑制蛋白 D"},
                {"id": "E", "label": "协同蛋白 E"},
            ],
            "edges": [
                {"source": "A", "target": "B", "type": "directed", "label": "激活"},
                {"source": "B", "target": "C", "type": "directed", "label": "磷酸化"},
                {"source": "C", "target": "A", "type": "directed", "label": "负反馈回路"},
                {"source": "D", "target": "B", "type": "inhibition", "label": "抑制"},
                {"source": "B", "target": "E", "type": "bidirectional", "label": "相互结合"},
            ],
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    report = inspect_g02.inspect_case(in_dir)
    plan, prompt = build_layout_plan.build_layout_plan(report)
    assert plan["stats"]["back_edge_count"] >= 1
    assert "FLAT T-BAR INHIBITION" in prompt
    assert "DOUBLE-HEADED ARROW" in prompt

    fig_path = tmp_path / "cycle_fig.png"
    render_fallback.render_diagram(plan, fig_path)
    verify_res = verify_g02.verify_figure(fig_path, original_path=orig_png, target_orientation="portrait")
    assert verify_res["status"] == "PASS", f"Verify failed: {verify_res}"


def test_verify_fails_on_wrong_orientation(tmp_path: Path) -> None:
    """Hard gate: requesting portrait but giving landscape (and vice versa) MUST return FAIL."""
    verify_g02 = _load_module("verify_g02")

    landscape_png = tmp_path / "wrong_landscape.png"
    _make_sample_diagram(landscape_png, width=1400, height=800)
    res_p = verify_g02.verify_figure(landscape_png, target_orientation="portrait")
    assert res_p["status"] == "FAIL"
    assert any("orientation_mismatch" in e for e in res_p["errors"])

    portrait_png = tmp_path / "wrong_portrait.png"
    _make_sample_diagram(portrait_png, width=800, height=1400)
    res_l = verify_g02.verify_figure(portrait_png, target_orientation="landscape")
    assert res_l["status"] == "FAIL"
    assert any("orientation_mismatch" in e for e in res_l["errors"])


def test_write_outputs_fails_on_missing_required_file(tmp_path: Path) -> None:
    """Hard gate: missing required output_contract file (figure.png) must raise FileNotFoundError."""
    write_outputs = _load_module("write_g02_outputs")

    out_dir = tmp_path / "output"
    out_dir.mkdir()
    case_path = tmp_path / "case.json"
    case_path.write_text(
        json.dumps({
            "case_id": "G02-MISSING",
            "output_root": str(out_dir),
            "output_contract": {
                "figure": {"type": "path", "required": True, "value": "figure.png"},
                "changes": {"type": "path", "required": True, "value": "changes.md"},
            },
        }),
        encoding="utf-8",
    )

    with pytest.raises(FileNotFoundError, match="figure"):
        write_outputs.write_outputs(case_json_path=case_path, output_dir=out_dir)


def test_zero_cv2_regression(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure every G02 script loads cleanly when cv2 is completely blocked (sys.modules['cv2'] = None)."""
    monkeypatch.setitem(sys.modules, "cv2", None)
    for mod_name in (
        "inspect_g02",
        "build_layout_plan",
        "render_layout_fallback",
        "verify_g02",
        "write_g02_outputs",
    ):
        mod = _load_module(mod_name)
        assert mod is not None


def test_dual_reference_blueprint_and_prompt_contract(tmp_path: Path) -> None:
    """Verify dual-reference prompt contract and >=1200px publication-grade layout_blueprint.png."""
    inspect_g02 = _load_module("inspect_g02")
    build_layout_plan = _load_module("build_layout_plan")
    render_fallback = _load_module("render_layout_fallback")
    verify_g02 = _load_module("verify_g02")

    in_dir = tmp_path / "input"
    in_dir.mkdir()
    orig_png = in_dir / "original.png"
    _make_sample_diagram(orig_png, width=1400, height=800)

    (in_dir / "case.json").write_text(json.dumps({"case_id": "G02-BLUEPRINT", "title": "双参考图蓝图测试"}, ensure_ascii=False), encoding="utf-8")
    (in_dir / "task.md").write_text("横版转竖版，修正汇聚箭头方向。", encoding="utf-8")
    (in_dir / "relations.json").write_text(
        json.dumps({
            "target_layout": "portrait",
            "nodes": [{"id": "U1", "label": "Upstream A"}, {"id": "U2", "label": "Upstream B"}, {"id": "HUB", "label": "Central Hub"}],
            "edges": [
                {"id": "E1", "source": "U1", "target": "HUB", "label": "activates", "corrected": True, "previous_direction": "HUB -> U1"},
                {"id": "E2", "source": "U2", "target": "HUB", "label": "co-activates", "corrected": True, "previous_direction": "HUB -> U2"},
            ],
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    report = inspect_g02.inspect_case(in_dir)
    plan, prompt = build_layout_plan.build_layout_plan(report)
    assert "Reference Image 1 (/input/original.png)" in prompt
    assert "Reference Image 2 (/app/work/layout_blueprint.png)" in prompt
    assert "DO NOT copy its old layout orientation or old wrong arrows" in prompt

    blueprint_path = tmp_path / "layout_blueprint.png"
    render_res = render_fallback.render_diagram(plan, blueprint_path)
    assert render_res["status"] == "OK"
    assert min(render_res["width"], render_res["height"]) >= 1200
    assert render_res["height"] > render_res["width"]

    verify_res = verify_g02.verify_figure(blueprint_path, original_path=orig_png, target_orientation="portrait")
    assert verify_res["status"] == "PASS", f"Blueprint verify failed: {verify_res}"


def test_changes_md_completeness_and_contract_validation(tmp_path: Path) -> None:
    """Verify changes.md has full before->after arrow comparison table and write_g02_outputs rejects corrupted PNG."""
    inspect_g02 = _load_module("inspect_g02")
    build_layout_plan = _load_module("build_layout_plan")
    render_fallback = _load_module("render_layout_fallback")
    verify_g02 = _load_module("verify_g02")
    write_outputs = _load_module("write_g02_outputs")

    in_dir = tmp_path / "input"
    work_dir = tmp_path / "work"
    out_dir = tmp_path / "output"
    in_dir.mkdir()
    work_dir.mkdir()
    out_dir.mkdir()

    orig_png = in_dir / "original.png"
    _make_sample_diagram(orig_png, width=1400, height=800)

    case_path = in_dir / "case.json"
    case_path.write_text(
        json.dumps({
            "case_id": "G02-CHANGES",
            "title": "对照表与契约完整性测试",
            "output_root": str(out_dir),
            "output_contract": {
                "figure": {"type": "path", "required": True, "value": "figure.png"},
                "changes": {"type": "path", "required": True, "value": "changes.md"},
            },
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    (in_dir / "task.md").write_text("竖版重排并修正反向箭头。", encoding="utf-8")
    (in_dir / "relations.json").write_text(
        json.dumps({
            "target_layout": "portrait",
            "nodes": [{"id": "A", "label": "Node Alpha"}, {"id": "B", "label": "Node Beta"}],
            "edges": [{"id": "E01", "source": "A", "target": "B", "label": "drives", "corrected": True, "previous_direction": "B -> A"}],
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    report = inspect_g02.inspect_case(in_dir)
    plan, _ = build_layout_plan.build_layout_plan(report)
    plan_path = work_dir / "layout_plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    # Corrupted PNG must be rejected
    bad_fig = out_dir / "figure.png"
    bad_fig.write_bytes(b"not-a-valid-png-image")
    with pytest.raises(FileNotFoundError, match="invalid image"):
        write_outputs.write_outputs(case_json_path=case_path, output_dir=out_dir, layout_plan_path=plan_path)

    # Render valid PNG and verify complete changes.md + result.json
    render_fallback.render_diagram(plan, bad_fig)
    verify_res = verify_g02.verify_figure(bad_fig, original_path=orig_png, layout_plan_path=plan_path)
    verify_path = work_dir / "verify_report.json"
    verify_path.write_text(json.dumps(verify_res, ensure_ascii=False, indent=2), encoding="utf-8")

    res = write_outputs.write_outputs(
        case_json_path=case_path,
        output_dir=out_dir,
        layout_plan_path=plan_path,
        verify_report_path=verify_path,
        render_method="dual_reference_image_gen",
        vlm_notes="VLM confirmed 2/2 nodes and E01 arrowhead strictly pointing A -> B.",
    )
    assert res["status"] == "OK"
    md = (out_dir / "changes.md").read_text(encoding="utf-8")
    assert "原方向 / 问题" in md
    assert "B -> A" in md
    assert "Node Alpha → Node Beta" in md
    assert "VLM confirmed 2/2 nodes" in md
    result_json = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    assert result_json == {"case_id": "G02-CHANGES", "figure": "figure.png", "changes": "changes.md"}


def test_seven_node_same_row_portrait_zero_overlap(tmp_path: Path) -> None:
    """Regression: 7 nodes in the same row in portrait mode MUST have zero bounding-box overlap and H > W."""
    inspect_g02 = _load_module("inspect_g02")
    build_layout_plan = _load_module("build_layout_plan")
    render_fallback = _load_module("render_layout_fallback")
    verify_g02 = _load_module("verify_g02")

    in_dir = tmp_path / "input"
    in_dir.mkdir()
    orig_png = in_dir / "original.png"
    _make_sample_diagram(orig_png, width=1400, height=800)

    nodes = [{"id": f"U{i}", "label": f"Factor {i}"} for i in range(1, 8)] + [{"id": "HUB", "label": "Convergent Hub"}]
    edges = [{"id": f"E{i}", "source": f"U{i}", "target": "HUB", "label": f"f{i}"} for i in range(1, 8)]

    (in_dir / "case.json").write_text(json.dumps({"case_id": "G02-7WIDE", "title": "7节点同行零重叠竖排"}, ensure_ascii=False), encoding="utf-8")
    (in_dir / "task.md").write_text("竖版排布，7个并行上游节点汇聚至核心节点。", encoding="utf-8")
    (in_dir / "relations.json").write_text(json.dumps({"target_layout": "portrait", "nodes": nodes, "edges": edges}, ensure_ascii=False), encoding="utf-8")

    report = inspect_g02.inspect_case(in_dir)
    plan, _ = build_layout_plan.build_layout_plan(report)
    assert plan["target_orientation"] == "portrait"
    assert plan["canvas"]["height"] > plan["canvas"]["width"]

    layer0 = sorted([n["box"] for n in plan["nodes"] if n["layer"] == 0], key=lambda b: b["x"])
    assert len(layer0) == 7
    for a, b in zip(layer0, layer0[1:]):
        gap = b["x"] - (a["x"] + a["w"])
        assert gap >= 30.0, f"Overlap or insufficient gap between adjacent boxes: gap={gap}, a={a}, b={b}"

    fig_path = tmp_path / "seven_wide_portrait.png"
    render_fallback.render_diagram(plan, fig_path)
    verify_res = verify_g02.verify_figure(fig_path, original_path=orig_png, target_orientation="portrait")
    assert verify_res["status"] == "PASS", f"Verify failed: {verify_res}"


def test_blueprint_only_prompt_no_contradiction_and_readback_json(tmp_path: Path) -> None:
    """Regression: blueprint_only prompt must not contradict itself; readback_json evidence recorded truthfully."""
    inspect_g02 = _load_module("inspect_g02")
    build_layout_plan = _load_module("build_layout_plan")
    render_fallback = _load_module("render_layout_fallback")
    verify_g02 = _load_module("verify_g02")
    write_outputs = _load_module("write_g02_outputs")

    in_dir = tmp_path / "input"
    work_dir = tmp_path / "work"
    out_dir = tmp_path / "output"
    in_dir.mkdir()
    work_dir.mkdir()
    out_dir.mkdir()

    orig_png = in_dir / "original.png"
    _make_sample_diagram(orig_png, width=1400, height=800)

    case_path = in_dir / "case.json"
    case_path.write_text(
        json.dumps({
            "case_id": "G02-SINGLE-REF",
            "title": "单图蓝图模式与回读证据测试",
            "output_root": str(out_dir),
            "output_contract": {
                "figure": {"type": "path", "required": True, "value": "figure.png"},
                "changes": {"type": "path", "required": True, "value": "changes.md"},
            },
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    (in_dir / "task.md").write_text("竖版排布。", encoding="utf-8")
    (in_dir / "relations.json").write_text(
        json.dumps({
            "target_layout": "portrait",
            "nodes": [{"id": "A", "label": "Input A"}, {"id": "B", "label": "Output B"}],
            "edges": [{"id": "E1", "source": "A", "target": "B", "corrected": True, "previous_direction": "B -> A"}],
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    report = inspect_g02.inspect_case(in_dir)
    plan, prompt = build_layout_plan.build_layout_plan(report, reference_mode="blueprint_only")
    assert plan["reference_mode"] == "blueprint_only"
    assert "NEVER invert, redirect, or ignore any arrow in the attached image" in prompt
    assert "DO NOT copy its old layout orientation or old wrong arrows" not in prompt
    assert "Reference Image 1" not in prompt

    plan_path = work_dir / "layout_plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    fig_path = out_dir / "figure.png"
    render_fallback.render_diagram(plan, fig_path)
    verify_res = verify_g02.verify_figure(fig_path, original_path=orig_png, layout_plan_path=plan_path)
    verify_path = work_dir / "verify_report.json"
    verify_path.write_text(json.dumps(verify_res, ensure_ascii=False, indent=2), encoding="utf-8")

    # 1) Without readback_json -> must truthfully state no visual readback attached
    write_outputs.write_outputs(
        case_json_path=case_path,
        output_dir=out_dir,
        layout_plan_path=plan_path,
        verify_report_path=verify_path,
    )
    md_no_rb = (out_dir / "changes.md").read_text(encoding="utf-8")
    assert "planned_from_relations (no visual readback attached)" in md_no_rb

    # 2) With readback_json -> must record actual VLM/OCR observed evidence
    rb_path = work_dir / "readback.json"
    rb_path.write_text(
        json.dumps({
            "summary": "VLM audited 2/2 nodes and 1/1 arrow.",
            "nodes": [
                {"id": "A", "observed_label": "Input A", "verified": True},
                {"id": "B", "observed_label": "Output B", "verified": True},
            ],
            "edges": [
                {"id": "E1", "observed_direction": "Input A -> Output B (downward)", "verified": True},
            ],
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    write_outputs.write_outputs(
        case_json_path=case_path,
        output_dir=out_dir,
        layout_plan_path=plan_path,
        verify_report_path=verify_path,
        readback_json_path=rb_path,
    )
    md_with_rb = (out_dir / "changes.md").read_text(encoding="utf-8")
    assert "verified_readback (`Input A`)" in md_with_rb
    assert "verified_readback(Input A -> Output B (downward))" in md_with_rb
    assert "VLM audited 2/2 nodes and 1/1 arrow." in md_with_rb


def test_shorthand_leftward_and_infix_relations_parsing() -> None:
    """Regression: leftward arrows swap endpoints; infix labels never create ghost nodes; unparseable items logged."""
    inspect_g02 = _load_module("inspect_g02")
    raw = {
        "edges": [
            "A ← B",
            "C <- D",
            "X --activates--> Y",
            "P -inhibits-| Q",
            "M <--feedback-- N",
            "unparseable_garbage_line",
        ]
    }
    parsed = inspect_g02.parse_relations(raw)
    edges = parsed["edges"]
    node_ids = {n["id"] for n in parsed["nodes"]}
    assert len(edges) == 5
    assert parsed["unparsed_relations"] == ["unparseable_garbage_line"]

    # Leftward arrows swapped to source=right, target=left
    assert (edges[0]["source"], edges[0]["target"]) == ("B", "A")
    assert (edges[1]["source"], edges[1]["target"]) == ("D", "C")

    # Infix-labeled arrows preserve pure endpoint names & extract label/type
    assert (edges[2]["source"], edges[2]["target"], edges[2]["label"], edges[2]["type"]) == ("X", "Y", "activates", "directed")
    assert (edges[3]["source"], edges[3]["target"], edges[3]["label"], edges[3]["type"]) == ("P", "Q", "inhibits", "inhibition")
    assert (edges[4]["source"], edges[4]["target"], edges[4]["label"]) == ("N", "M", "feedback")

    # Zero ghost nodes containing dashes
    assert all("--" not in nid and "-inhibits" not in nid for nid in node_ids)
    assert node_ids == {"A", "B", "C", "D", "X", "Y", "P", "Q", "M", "N"}


def test_skip_layer_edge_clears_intermediate_node_box(tmp_path: Path) -> None:
    """Regression: vertical chain A->B->C + skip-layer A->C must route cleanly around B with zero box intersection."""
    inspect_g02 = _load_module("inspect_g02")
    build_layout_plan = _load_module("build_layout_plan")
    render_fallback = _load_module("render_layout_fallback")
    verify_g02 = _load_module("verify_g02")

    in_dir = tmp_path / "input"
    in_dir.mkdir()
    orig_png = in_dir / "original.png"
    _make_sample_diagram(orig_png, width=1400, height=800)

    (in_dir / "case.json").write_text(json.dumps({"case_id": "G02-SKIP", "title": "跨层边绕行测试"}, ensure_ascii=False), encoding="utf-8")
    (in_dir / "task.md").write_text("竖版排布 A -> B -> C 且存在跨层边 A -> C。", encoding="utf-8")
    (in_dir / "relations.json").write_text(
        json.dumps({
            "target_layout": "portrait",
            "nodes": [
                {"id": "A", "label": "Upstream Trigger A"},
                {"id": "B", "label": "Intermediate Relay B"},
                {"id": "C", "label": "Downstream Effect C"},
            ],
            "edges": [
                {"id": "E1", "source": "A", "target": "B", "label": "step 1"},
                {"id": "E2", "source": "B", "target": "C", "label": "step 2"},
                {"id": "E3", "source": "A", "target": "C", "label": "direct bypass"},
            ],
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    report = inspect_g02.inspect_case(in_dir)
    plan, _ = build_layout_plan.build_layout_plan(report)
    fig_path = tmp_path / "skip_layer.png"
    render_res = render_fallback.render_diagram(plan, fig_path)
    assert render_res["status"] == "OK"
    assert render_res["rerouted_side_lane_edges"] >= 1

    box_b = next(n["box"] for n in plan["nodes"] if n["id"] == "B")
    e3_pts = render_res["routed_samples"]["E3"]
    pad = 8.0
    for x, y in e3_pts[1:-1]:
        inside_b = (box_b["x"] - pad) <= x <= (box_b["x"] + box_b["w"] + pad) and (box_b["y"] - pad) <= y <= (box_b["y"] + box_b["h"] + pad)
        assert not inside_b, f"Skip-layer edge E3 intersected intermediate node B box at ({x}, {y}), B={box_b}"
        assert 0.0 <= x <= plan["canvas"]["width"] and 0.0 <= y <= plan["canvas"]["height"]

    verify_res = verify_g02.verify_figure(fig_path, original_path=orig_png, target_orientation="portrait")
    assert verify_res["status"] == "PASS", f"Verify failed: {verify_res}"


def test_readback_reversed_arrow_blocks_delivery_nonzero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: readback observing reversed arrow B->A when plan expects A->B MUST block delivery with non-zero exit."""
    inspect_g02 = _load_module("inspect_g02")
    build_layout_plan = _load_module("build_layout_plan")
    render_fallback = _load_module("render_layout_fallback")
    verify_g02 = _load_module("verify_g02")
    write_outputs = _load_module("write_g02_outputs")

    in_dir = tmp_path / "input"
    work_dir = tmp_path / "work"
    out_dir = tmp_path / "output"
    in_dir.mkdir()
    work_dir.mkdir()
    out_dir.mkdir()

    orig_png = in_dir / "original.png"
    _make_sample_diagram(orig_png, width=1400, height=800)

    case_path = in_dir / "case.json"
    case_path.write_text(
        json.dumps({
            "case_id": "G02-REVERSED-BLOCK",
            "title": "回读反向箭头拦截测试",
            "output_root": str(out_dir),
            "output_contract": {
                "figure": {"type": "path", "required": True, "value": "figure.png"},
                "changes": {"type": "path", "required": True, "value": "changes.md"},
            },
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    (in_dir / "task.md").write_text("竖版排布。", encoding="utf-8")
    (in_dir / "relations.json").write_text(
        json.dumps({
            "target_layout": "portrait",
            "nodes": [{"id": "A", "label": "Node A"}, {"id": "B", "label": "Node B"}, {"id": "C", "label": "Node C"}],
            "edges": [
                {"id": "E1", "source": "A", "target": "B"},
                {"id": "E2", "source": "B", "target": "C"},
            ],
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    report = inspect_g02.inspect_case(in_dir)
    plan, _ = build_layout_plan.build_layout_plan(report)
    plan_path = work_dir / "layout_plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    fig_path = out_dir / "figure.png"
    render_fallback.render_diagram(plan, fig_path)
    verify_res = verify_g02.verify_figure(fig_path, original_path=orig_png, layout_plan_path=plan_path)
    verify_path = work_dir / "verify_report.json"
    verify_path.write_text(json.dumps(verify_res, ensure_ascii=False, indent=2), encoding="utf-8")

    # Readback observes E1 REVERSED (B -> A) without even setting verified=False, and omits E2!
    rb_path = work_dir / "readback_bad.json"
    rb_path.write_text(
        json.dumps({
            "nodes": [
                {"id": "A", "observed_label": "Node A"},
                {"id": "B", "observed_label": "Node B"},
                {"id": "C", "observed_label": "Node C"},
            ],
            "edges": [
                {"id": "E1", "observed_source": "B", "observed_target": "A"},
            ],
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "write_g02_outputs.py",
            "--case-json", str(case_path),
            "--output-dir", str(out_dir),
            "--layout-plan", str(plan_path),
            "--verify-report", str(verify_path),
            "--readback-json", str(rb_path),
        ],
    )
    exit_code = write_outputs.main()
    assert exit_code != 0, "Expected non-zero exit code when readback detects reversed arrow!"
    assert not (out_dir / "result.json").exists(), "result.json must NOT be written on readback mismatch!"
    md = (out_dir / "changes.md").read_text(encoding="utf-8")
    assert "mismatch_readback(REVERSED:" in md
    assert "unverified_missing_readback" in md


def test_readback_parenthesized_planned_node_name(tmp_path: Path) -> None:
    """v5 regression: planned target literally named 'Output (active)' must pass 'Input → Output (active)' readback."""
    inspect_g02 = _load_module("inspect_g02")
    build_layout_plan = _load_module("build_layout_plan")
    render_fallback = _load_module("render_layout_fallback")
    verify_g02 = _load_module("verify_g02")
    write_outputs = _load_module("write_g02_outputs")

    in_dir = tmp_path / "input"
    work_dir = tmp_path / "work"
    out_dir = tmp_path / "output"
    in_dir.mkdir()
    work_dir.mkdir()
    out_dir.mkdir()

    orig_png = in_dir / "original.png"
    _make_sample_diagram(orig_png, width=1400, height=800)

    case_path = in_dir / "case.json"
    case_path.write_text(
        json.dumps({
            "case_id": "G02-PAREN",
            "title": "括号节点名回读测试",
            "output_root": str(out_dir),
            "output_contract": {
                "figure": {"type": "path", "required": True, "value": "figure.png"},
                "changes": {"type": "path", "required": True, "value": "changes.md"},
            },
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    (in_dir / "task.md").write_text("竖版排布。", encoding="utf-8")
    (in_dir / "relations.json").write_text(
        json.dumps({
            "target_layout": "portrait",
            "nodes": [
                {"id": "N1", "label": "Input"},
                {"id": "N2", "label": "Output (active)"},
            ],
            "edges": [{"id": "E1", "source": "N1", "target": "N2"}],
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    report = inspect_g02.inspect_case(in_dir)
    plan, _ = build_layout_plan.build_layout_plan(report)
    plan_path = work_dir / "layout_plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    fig_path = out_dir / "figure.png"
    render_fallback.render_diagram(plan, fig_path)
    verify_res = verify_g02.verify_figure(fig_path, original_path=orig_png, layout_plan_path=plan_path)
    verify_path = work_dir / "verify_report.json"
    verify_path.write_text(json.dumps(verify_res, ensure_ascii=False, indent=2), encoding="utf-8")

    # Exact parenthesized target name must PASS
    rb_ok = work_dir / "rb_ok.json"
    rb_ok.write_text(
        json.dumps({
            "nodes": [
                {"id": "N1", "observed_label": "Input"},
                {"id": "N2", "observed_label": "Output (active)"},
            ],
            "edges": [{"id": "E1", "observed_direction": "Input → Output (active)"}],
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    res = write_outputs.write_outputs(
        case_json_path=case_path,
        output_dir=out_dir,
        layout_plan_path=plan_path,
        verify_report_path=verify_path,
        readback_json_path=rb_ok,
    )
    assert res["status"] == "OK"
    assert "verified_readback(Input → Output (active))" in (out_dir / "changes.md").read_text(encoding="utf-8")

    # Genuine reversal with parenthesized name must STILL be rejected
    rb_rev = work_dir / "rb_rev.json"
    rb_rev.write_text(
        json.dumps({
            "nodes": [{"id": "N1", "observed_label": "Input"}, {"id": "N2", "observed_label": "Output (active)"}],
            "edges": [{"id": "E1", "observed_direction": "Output (active) → Input"}],
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="REVERSED"):
        write_outputs.write_outputs(
            case_json_path=case_path,
            output_dir=out_dir,
            layout_plan_path=plan_path,
            verify_report_path=verify_path,
            readback_json_path=rb_rev,
        )


def test_long_scientific_label_no_3line_truncation(tmp_path: Path) -> None:
    """v5 regression: long scientific node label must wrap and scale dynamically with ZERO 3-line truncation."""
    import re

    inspect_g02 = _load_module("inspect_g02")
    build_layout_plan = _load_module("build_layout_plan")
    render_fallback = _load_module("render_layout_fallback")

    in_dir = tmp_path / "input"
    in_dir.mkdir()
    _make_sample_diagram(in_dir / "original.png", width=1400, height=800)

    long_label = (
        "Phosphorylated Mitogen-Activated Protein Kinase Cascade "
        "Regulatory Complex Subunit Alpha-2 (p-MAPK-RC-a2) Downstream Module"
    )
    (in_dir / "case.json").write_text(json.dumps({"case_id": "G02-LONGLBL"}, ensure_ascii=False), encoding="utf-8")
    (in_dir / "task.md").write_text("竖版排布。", encoding="utf-8")
    (in_dir / "relations.json").write_text(
        json.dumps({
            "target_layout": "portrait",
            "nodes": [
                {"id": "LONG1", "label": long_label},
                {"id": "N2", "label": "Target"},
            ],
            "edges": [{"id": "E1", "source": "LONG1", "target": "N2"}],
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    report = inspect_g02.inspect_case(in_dir)
    plan, _ = build_layout_plan.build_layout_plan(report)
    fig_path = tmp_path / "long_label.png"
    render_res = render_fallback.render_diagram(plan, fig_path)
    rendered = render_res["rendered_labels"]["LONG1"]
    assert re.sub(r"\s+", " ", rendered).strip() == long_label
    assert "Downstream Module" in rendered


def test_obstructed_side_lanes_use_outer_corridor_zero_crossing(tmp_path: Path) -> None:
    """v5 regression: when flanked on BOTH left & right by sibling nodes, outer corridor routes with 0 box crossings."""
    render_fallback = _load_module("render_layout_fallback")

    # Hand-crafted 3x3 grid in portrait: A (center top) -> C (center bottom) flanked by L0/R0, L1/B/R1, L2/R2
    w, h = 1200.0, 1620.0
    xs = [120.0, 460.0, 800.0]
    ys = [220.0, 740.0, 1260.0]
    bw, bh = 260.0, 130.0
    grid_names = [
        ["L0", "A", "R0"],
        ["L1", "B", "R1"],
        ["L2", "C", "R2"],
    ]
    nodes = []
    for r in range(3):
        for c in range(3):
            nid = grid_names[r][c]
            x, y = xs[c], ys[r]
            nodes.append({
                "id": nid,
                "label": nid,
                "subtitle": "",
                "layer": r,
                "slot": c,
                "box": {"x": x, "y": y, "w": bw, "h": bh, "cx": x + bw / 2.0, "cy": y + bh / 2.0},
                "border_hex": "#2B5C8F",
                "fill_hex": "#DCE8F3",
            })

    plan = {
        "title": "Obstructed Side-Lane Outer Corridor Test",
        "target_orientation": "portrait",
        "flow_direction": "TB",
        "canvas": {"width": int(w), "height": int(h), "background_hex": "#FAFBFC"},
        "nodes": nodes,
        "edges": [
            {"id": "E1", "source": "A", "target": "B", "type": "directed", "label": "", "layer_span": 1},
            {"id": "E2", "source": "B", "target": "C", "type": "directed", "label": "", "layer_span": 1},
            {"id": "E_SKIP", "source": "A", "target": "C", "type": "directed", "label": "detour", "layer_span": 2},
        ],
    }

    fig_path = tmp_path / "outer_corridor.png"
    render_res = render_fallback.render_diagram(plan, fig_path)
    assert render_res["status"] == "OK"
    assert render_res["rerouted_side_lane_edges"] >= 1

    obstacles = [n["box"] for n in nodes if n["id"] not in ("A", "C")]
    pts = render_res["routed_samples"]["E_SKIP"]
    pad = 4.0
    for x, y in pts[1:-1]:
        assert 0.0 <= x <= w and 0.0 <= y <= h, f"Out of canvas bounds: ({x}, {y})"
        for b in obstacles:
            inside = (b["x"] - pad) <= x <= (b["x"] + b["w"] + pad) and (b["y"] - pad) <= y <= (b["y"] + b["h"] + pad)
            assert not inside, f"E_SKIP crossed obstacle {b} at ({x}, {y})"

def test_empty_rectangle_placeholders_fail_but_alternative_layout_passes(tmp_path: Path) -> None:
    verify = _load_module("verify_g02")
    plan_path = tmp_path / "layout.json"
    plan_path.write_text(json.dumps({
        "target_orientation": "portrait",
        "nodes": [{"id": "A", "label": "Source"}, {"id": "B", "label": "Target"}],
        "edges": [{"source": "A", "target": "B"}],
    }), encoding="utf-8")
    path = tmp_path / "candidate.png"
    img = Image.new("RGB", (800, 1100), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((208, 200, 415, 320), outline="black", width=4)
    draw.rectangle((392, 711, 599, 831), fill="#172643")
    img.save(path)
    report = verify.verify_figure(path, layout_plan_path=plan_path)
    assert report["status"] == "FAIL"
    assert any("empty_rectangular_placeholders" in problem for problem in report["errors"])

    draw.text((264, 246), "Source", fill="black")
    draw.text((453, 751), "Target", fill="white")
    draw.line([(312, 321), (312, 490), (497, 490), (497, 706)], fill="black", width=4)
    draw.polygon([(497, 709), (486, 690), (508, 690)], fill="black")
    img.save(path)
    assert verify.verify_figure(path, layout_plan_path=plan_path)["status"] == "PASS"


def test_actual_pillow_text_bounds_fit_title_and_adjacent_cards(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    render = _load_module("render_layout_fallback")
    plan = {
        "canvas": {"width": 1200, "height": 1536},
        "title": "TFEE Mechanism Arrow Correction & Landscape-to-Portrait Reflow",
        "nodes": [
            {"id": "N1", "label": "Thermal Fluctuation", "subtitle": "Upstream Driver",
             "box": {"x": 114, "y": 241, "w": 300, "h": 140, "cx": 264, "cy": 311}},
            {"id": "N2", "label": "Electronic Coupling", "subtitle": "Co-Activator",
             "box": {"x": 450, "y": 241, "w": 300, "h": 140, "cx": 600, "cy": 311}},
        ],
    }
    original_draw_text = render._draw_centered_text
    actual_bounds = []

    def inspect_bounds(draw, center, fitted, fill):
        _, _, (left, top, right, bottom), _ = fitted
        rx, ry = (right - left) / 2, (bottom - top) / 2
        actual_bounds.append(tuple(value / 2 for value in
                                   (center[0] - rx, center[1] - ry, center[0] + rx, center[1] + ry)))
        original_draw_text(draw, center, fitted, fill)

    monkeypatch.setattr(render, "_draw_centered_text", inspect_bounds)
    assert render.render_diagram(plan, tmp_path / "figure.png")["status"] == "OK"
    header, *labels = actual_bounds
    assert 60 <= header[0] < header[2] <= 1140
    for node, main, sub in zip(plan["nodes"], labels[::2], labels[1::2]):
        box = node["box"]
        for left, top, right, bottom in (main, sub):
            assert box["x"] + 12 <= left < right <= box["x"] + box["w"] - 12
            assert box["y"] < top < bottom < box["y"] + box["h"]
        assert main[3] < sub[1]

def test_reciprocal_bypass_and_feedback_use_separate_outside_ports(tmp_path: Path) -> None:
    from math import dist

    render = _load_module("render_layout_fallback")
    plan = {
        "canvas": {"width": 1200, "height": 1536},
        "target_orientation": "portrait",
        "nodes": [
            {"id": node, "label": node, "box": {"x": 380, "y": y, "w": 440, "h": 140,
                                                "cx": 600, "cy": y + 70}}
            for node, y in (("A", 240), ("B", 650), ("C", 1060))
        ],
        "edges": [
            {"id": "single", "source": "A", "target": "B"},
            {"id": "skip", "source": "A", "target": "C", "type": "dashed", "layer_span": 2},
            {"id": "feedback", "source": "C", "target": "A", "is_back_edge": True},
        ],
    }
    result = render.render_diagram(plan, tmp_path / "shared_ports.png")["routed_samples"]
    skip, feedback = result["skip"], result["feedback"]
    single_edge_plan = {**plan, "edges": plan["edges"][:1]}
    single = render.render_diagram(single_edge_plan, tmp_path / "single_port.png")["routed_samples"]["single"]
    assert single[0] == [600, 380]
    assert single[-1] == result["single"][-1] == [600, 650]
    assert skip[0][0] == skip[-1][0] == feedback[0][0] == feedback[-1][0] == 820
    assert 240 < skip[0][1] < feedback[-1][1] - 25 < 380
    assert 1060 < feedback[0][1] < skip[-1][1] - 25 < 1200
    for path in (skip, feedback):
        assert max(dist(a, b) for a, b in zip(path, path[1:])) < 30
        assert not render._hits_any_obstacle(path, [plan["nodes"][1]["box"]], pad=10)
