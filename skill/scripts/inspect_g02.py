#!/usr/bin/env python3
"""Inspect G02 case inputs: relations.json (multi-schema), original.png, capability_scope.json, and resources.yaml.

Pure PIL + numpy + stdlib (zero cv2). Outputs a structured JSON report for downstream layout planning.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image


IMAGE_GEN_KEYWORDS = (
    "image", "img", "edit", "gen", "flux", "gpt-image", "gemini", "imagen",
    "seedream", "qwen-image", "dall", "sdxl", "diffusion", "nanobanana",
)
VLM_OCR_KEYWORDS = (
    "vlm", "vision", "ocr", "paddleocr", "tesseract", "easyocr", "qwen-vl",
    "gpt-4o", "gemini", "claude", "multimodal", "read_image", "inspect_image",
)

PORTRAIT_PATTERNS = (
    r"竖版", r"竖排", r"纵向", r"从上到下", r"自上而下", r"垂直排列",
    r"\bportrait\b", r"\bvertical\b", r"\btop[-_\s]?to[-_\s]?bottom\b", r"\btb\b",
)
LANDSCAPE_PATTERNS = (
    r"横版", r"横排", r"横向", r"从左到右", r"自左向右", r"水平排列",
    r"\blandscape\b", r"\bhorizontal\b", r"\bleft[-_\s]?to[-_\s]?right\b", r"\blr\b",
)
BT_PATTERNS = (r"从下到上", r"自下而上", r"\bbottom[-_\s]?to[-_\s]?top\b", r"\bbt\b")
RL_PATTERNS = (r"从右到左", r"自右向左", r"\bright[-_\s]?to[-_\s]?left\b", r"\brl\b")


def _load_json_safe(path: Path) -> Any:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "_parse_error": str(exc),
            "_raw_preview": path.read_text(encoding="utf-8", errors="replace")[:500],
        }


def _find_resources_yaml(explicit: str | None) -> Path | None:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    candidates.extend([
        Path("/app/environment/resources.yaml"),
        Path("environment/resources.yaml"),
        Path("/environment/resources.yaml"),
        Path("/input/resources.yaml"),
    ])
    for cand in candidates:
        if cand.exists() and cand.is_file():
            return cand
    return None


def _parse_resources_yaml(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"found": False, "path": None, "image_gen_tools": [], "vlm_ocr_tools": [], "entries": []}
    raw = path.read_text(encoding="utf-8", errors="replace")
    parsed: Any = None
    try:
        import yaml  # type: ignore

        parsed = yaml.safe_load(raw)
    except Exception:
        parsed = None

    entries: list[dict[str, str]] = []
    if isinstance(parsed, dict):
        for key in ("resources", "tools", "models", "services", "endpoints"):
            val = parsed.get(key)
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, dict):
                        entries.append({str(k): str(v) for k, v in item.items()})
                    else:
                        entries.append({"name": str(item)})
            elif isinstance(val, dict):
                for k, v in val.items():
                    entries.append({"name": str(k), "detail": str(v)})
        if not entries:
            for k, v in parsed.items():
                entries.append({"name": str(k), "detail": str(v)[:200]})
    elif isinstance(parsed, list):
        for item in parsed:
            if isinstance(item, dict):
                entries.append({str(k): str(v) for k, v in item.items()})
            else:
                entries.append({"name": str(item)})
    else:
        current_item: dict[str, str] | None = None
        for line in raw.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith("- "):
                if current_item:
                    entries.append(current_item)
                current_item = {}
                rest = stripped[2:].strip()
                if ":" in rest:
                    k, v = rest.split(":", 1)
                    current_item[k.strip()] = v.strip().strip("\"'")
                else:
                    current_item["name"] = rest.strip("\"'")
            elif ":" in stripped:
                k, v = stripped.split(":", 1)
                val = v.strip().strip("\"'")
                if current_item is not None and (line.startswith(" ") or line.startswith("\t")):
                    if val:
                        current_item[k.strip()] = val
                else:
                    if current_item:
                        entries.append(current_item)
                        current_item = None
                    if val:
                        entries.append({k.strip(): val})
        if current_item:
            entries.append(current_item)

    image_gen_tools: list[dict[str, str]] = []
    vlm_ocr_tools: list[dict[str, str]] = []
    for entry in entries:
        blob = " ".join(entry.values()).lower()
        if any(kw in blob for kw in IMAGE_GEN_KEYWORDS):
            image_gen_tools.append(entry)
        if any(kw in blob for kw in VLM_OCR_KEYWORDS):
            vlm_ocr_tools.append(entry)

    return {
        "found": True,
        "path": str(path),
        "raw_lines": len(raw.splitlines()),
        "image_gen_tools": image_gen_tools,
        "vlm_ocr_tools": vlm_ocr_tools,
        "entries": entries[:40],
    }


def _discover_fonts() -> dict[str, list[str]]:
    search_dirs = [
        "/usr/share/fonts",
        "/usr/local/share/fonts",
        os.path.expanduser("~/.fonts"),
        "C:/Windows/Fonts",
    ]
    cjk_patterns = (
        "noto", "sourcehan", "wqy", "simhei", "simsun", "msyh", "yahei",
        "pingfang", "cjk", "droidsansfallback", "ukai", "uming", "stsong",
    )
    latin_patterns = (
        "dejavusans", "arial", "helvetica", "liberation", "nimbus",
        "calibri", "times", "roboto", "inter", "freesans",
    )

    cjk_fonts: list[str] = []
    latin_fonts: list[str] = []
    seen: set[str] = set()

    for base in search_dirs:
        if not os.path.isdir(base):
            continue
        for ext in ("*.ttf", "*.otf", "*.ttc"):
            for fpath in glob.glob(os.path.join(base, "**", ext), recursive=True):
                norm = fpath.replace("\\", "/")
                if norm in seen:
                    continue
                seen.add(norm)
                lname = os.path.basename(norm).lower()
                if any(p in lname for p in cjk_patterns):
                    cjk_fonts.append(norm)
                elif any(p in lname for p in latin_patterns):
                    latin_fonts.append(norm)

    return {
        "cjk": sorted(cjk_fonts)[:12],
        "latin": sorted(latin_fonts)[:12],
    }


def _inspect_image(img_path: Path) -> dict[str, Any]:
    if not img_path.exists():
        return {"exists": False, "path": str(img_path)}
    with Image.open(img_path) as im:
        width, height = im.size
        mode = im.mode
        fmt = im.format
        dpi = im.info.get("dpi")
        rgb = im.convert("RGB")
        arr = np.asarray(rgb, dtype=np.uint8)

    b = max(2, min(8, width // 50, height // 50))
    border_pixels = np.concatenate(
        [
            arr[:b, :, :].reshape(-1, 3),
            arr[-b:, :, :].reshape(-1, 3),
            arr[:, :b, :].reshape(-1, 3),
            arr[:, -b:, :].reshape(-1, 3),
        ],
        axis=0,
    )
    bg_rgb = [int(round(float(c))) for c in np.median(border_pixels, axis=0)]
    bg_hex = "#{:02x}{:02x}{:02x}".format(*bg_rgb)

    small = np.asarray(
        rgb.resize((min(width, 256), min(height, 256)), Image.Resampling.BILINEAR),
        dtype=np.uint8,
    )
    quant = (small // 32) * 32 + 16
    flat = quant.reshape(-1, 3)
    colors, counts = np.unique(flat, axis=0, return_counts=True)
    order = np.argsort(-counts)
    total = float(flat.shape[0])

    palette: list[dict[str, Any]] = []
    accent_palette: list[dict[str, Any]] = []
    bg_arr = np.array(bg_rgb, dtype=np.float32)

    for idx in order[:12]:
        col = [int(c) for c in colors[idx]]
        item = {
            "rgb": col,
            "hex": "#{:02x}{:02x}{:02x}".format(*col),
            "ratio": round(float(counts[idx]) / total, 4),
        }
        if len(palette) < 6:
            palette.append(item)
        dist = float(np.linalg.norm(np.array(col, dtype=np.float32) - bg_arr))
        sat = max(col) - min(col)
        if dist > 40.0 and (sat >= 20 or dist > 90.0) and len(accent_palette) < 6:
            accent_palette.append(item)

    aspect = round(width / float(height), 4) if height else 0.0
    orientation = "landscape" if width > height * 1.05 else ("portrait" if height > width * 1.05 else "square")

    return {
        "exists": True,
        "path": str(img_path),
        "bytes": img_path.stat().st_size,
        "format": fmt,
        "mode": mode,
        "width": width,
        "height": height,
        "aspect_ratio": aspect,
        "orientation": orientation,
        "dpi": [float(d) for d in dpi] if isinstance(dpi, (tuple, list)) else None,
        "estimated_bg_rgb": bg_rgb,
        "estimated_bg_hex": bg_hex,
        "dominant_palette": palette,
        "accent_palette": accent_palette,
    }


def _normalize_edge_type(raw_type: str | None, arrow_symbol: str | None = None) -> str:
    txt = f"{raw_type or ''} {arrow_symbol or ''}".strip().lower()
    if any(k in txt for k in ("inhibit", "suppress", "block", "repress", "antagon", "抑制", "阻断", "负调控", "-|", "⊣")):
        return "inhibition"
    if any(k in txt for k in ("bidir", "mutual", "double", "two-way", "two_way", "双向", "<->", "↔", "⇄")):
        return "bidirectional"
    if any(k in txt for k in ("dash", "indirect", "weak", "putative", "虚线", "间接", "-->")):
        return "dashed"
    return "directed"


def _parse_edge_string(raw: str, idx: int) -> dict[str, Any] | None:
    """Parse shorthand edge strings including leftward arrows and infix-labeled arrows."""
    s = raw.strip()
    if not s:
        return None

    # 1. Bidirectional infix: "A <--binds--> B" or "A <-binds-> B"
    m = re.match(r"^(.+?)\s+<--?\s*\[?([^\]\n<>|]+?)\]?\s*--?>\s*(.+)$", s)
    if m:
        src, label, tgt = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
        return {"id": f"E{idx:02d}", "source": src, "target": tgt, "type": "bidirectional", "label": label, "corrected": False, "note": ""}

    # 2. Leftward infix inhibition: "A |-inhibits- B" or "A |--inhibits-- B"
    m = re.match(r"^(.+?)\s+\|--?\s*\[?([^\]\n<>|]+?)\]?\s*--?\s*(.+)$", s)
    if m:
        tgt, label, src = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
        return {"id": f"E{idx:02d}", "source": src, "target": tgt, "type": "inhibition", "label": label, "corrected": False, "note": ""}

    # 3. Leftward infix directed: "A <--label-- B" or "A <-label- B"
    m = re.match(r"^(.+?)\s+<--?\s*\[?([^\]\n<>|]+?)\]?\s*--?\s*(.+)$", s)
    if m:
        tgt, label, src = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
        etype = _normalize_edge_type(label, "")
        return {"id": f"E{idx:02d}", "source": src, "target": tgt, "type": etype, "label": label, "corrected": False, "note": ""}

    # 4. Rightward infix (double-dash or single-dash preceded by whitespace so hyphenated names like LC-MS are safe)
    # Matches: "A --activates--> B", "A --[activates]--> B", "A -inhibits-| B", "A -activates-> B"
    m = re.match(r"^(.+?)\s+--\s*\[?([^\]\n<>|]+?)\]?\s*--(\||>)\s*(.+)$", s)
    if not m:
        m = re.match(r"^(.+?)\s+-\s*\[?([^-\n<>|\]]+?)\]?\s*-(\||>)\s*(.+)$", s)
    if m:
        src, label, end_cap, tgt = m.group(1).strip(), m.group(2).strip(), m.group(3).strip(), m.group(4).strip()
        etype = "inhibition" if end_cap == "|" else _normalize_edge_type(label, "")
        return {"id": f"E{idx:02d}", "source": src, "target": tgt, "type": etype, "label": label, "corrected": False, "note": ""}

    # 5. Simple arrows: bidirectional, leftward (swap endpoints!), rightward
    m = re.match(r"^(.+?)\s*(<->|↔|⇄|\|-|⊢|<--|<-|←|<=|-\||⊣|-->|->|→|=>)\s*(.+)$", s)
    if not m:
        return None
    left, sym, right = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
    label = ""
    if ":" in right and not right.startswith("http"):
        parts = right.split(":", 1)
        right = parts[0].strip()
        label = parts[1].strip()

    if sym in ("|-", "⊢"):
        src, tgt, etype = right, left, "inhibition"
    elif sym in ("<--", "<-", "←", "<="):
        src, tgt = right, left
        etype = "dashed" if sym == "<--" else "directed"
    else:
        src, tgt = left, right
        etype = _normalize_edge_type("", sym)

    return {
        "id": f"E{idx:02d}",
        "source": src,
        "target": tgt,
        "type": etype,
        "label": label,
        "corrected": False,
        "note": "",
    }


def parse_relations(raw_data: Any) -> dict[str, Any]:
    """Tolerantly parse relations.json across diverse node/edge schemas."""
    if not raw_data:
        return {"present": False, "nodes": [], "edges": [], "unparsed_relations": [], "layout_hints": {}, "metadata": {}}

    nodes_list: list[Any] = []
    edges_list: list[Any] = []
    unparsed_relations: list[str] = []
    layout_hints: dict[str, Any] = {}
    metadata: dict[str, Any] = {}

    if isinstance(raw_data, list):
        # Could be a list of edges or mixed items
        for idx, item in enumerate(raw_data, start=1):
            if isinstance(item, str):
                parsed = _parse_edge_string(item, idx)
                if parsed:
                    edges_list.append(parsed)
                elif item.strip():
                    unparsed_relations.append(item.strip())
            elif isinstance(item, dict):
                if any(k in item for k in ("source", "from", "src", "start", "origin")):
                    edges_list.append(item)
                else:
                    nodes_list.append(item)
    elif isinstance(raw_data, dict):
        # Extract layout hints and metadata
        for lk in ("target_layout", "layout", "orientation", "direction", "flow_direction", "aspect_ratio", "canvas", "style"):
            if lk in raw_data and raw_data[lk] is not None:
                layout_hints[lk] = raw_data[lk]
        for mk in ("title", "subtitle", "description", "notes", "correction_summary", "changes"):
            if mk in raw_data and raw_data[mk] is not None:
                metadata[mk] = raw_data[mk]

        # Extract nodes from common keys
        raw_nodes = None
        for nk in ("nodes", "entities", "items", "components", "modules", "vertices", "elements"):
            if nk in raw_data and raw_data[nk] is not None:
                raw_nodes = raw_data[nk]
                break
        if isinstance(raw_nodes, list):
            nodes_list = raw_nodes
        elif isinstance(raw_nodes, dict):
            for k, v in raw_nodes.items():
                if isinstance(v, dict):
                    item = dict(v)
                    item.setdefault("id", str(k))
                    nodes_list.append(item)
                else:
                    nodes_list.append({"id": str(k), "label": str(v)})

        # Extract edges from common keys
        raw_edges = None
        for ek in ("edges", "relations", "connections", "links", "arrows", "interactions", "flows", "corrected_edges"):
            if ek in raw_data and raw_data[ek] is not None:
                raw_edges = raw_data[ek]
                break
        if isinstance(raw_edges, list):
            edges_list = raw_edges
        elif isinstance(raw_edges, dict):
            for k, v in raw_edges.items():
                if isinstance(v, dict):
                    item = dict(v)
                    item.setdefault("id", str(k))
                    edges_list.append(item)

    # Normalize nodes
    norm_nodes: list[dict[str, Any]] = []
    node_id_set: set[str] = set()
    label_to_id: dict[str, str] = {}

    for idx, n in enumerate(nodes_list, start=1):
        if isinstance(n, str):
            nid = n.strip()
            label = nid
            group = ""
            layer_hint = None
            subtitle = ""
            color = None
        elif isinstance(n, dict):
            nid = str(n.get("id") or n.get("node_id") or n.get("key") or n.get("name") or n.get("label") or f"N{idx:02d}").strip()
            label = str(n.get("label") or n.get("text") or n.get("name") or n.get("title") or nid).strip()
            subtitle = str(n.get("subtitle") or n.get("sublabel") or n.get("detail") or "").strip()
            group = str(n.get("group") or n.get("category") or n.get("role") or n.get("type") or "").strip()
            layer_hint = n.get("layer") if isinstance(n.get("layer"), int) else (n.get("rank") if isinstance(n.get("rank"), int) else None)
            color = n.get("color") or n.get("fill")
        else:
            continue

        if nid in node_id_set:
            continue
        node_id_set.add(nid)
        label_to_id[label] = nid
        label_to_id[nid] = nid
        norm_nodes.append({
            "id": nid,
            "label": label,
            "subtitle": subtitle,
            "group": group,
            "layer_hint": layer_hint,
            "color": color,
        })

    # Normalize edges
    norm_edges: list[dict[str, Any]] = []
    for idx, e in enumerate(edges_list, start=1):
        if isinstance(e, str):
            parsed = _parse_edge_string(e, idx)
            if not parsed:
                if e.strip():
                    unparsed_relations.append(e.strip())
                continue
            e = parsed
        if not isinstance(e, dict):
            unparsed_relations.append(str(e))
            continue

        src_raw = e.get("source") or e.get("from") or e.get("src") or e.get("start") or e.get("origin") or e.get("tail")
        tgt_raw = e.get("target") or e.get("to") or e.get("dst") or e.get("end") or e.get("destination") or e.get("head")
        if src_raw is None or tgt_raw is None:
            unparsed_relations.append(json.dumps(e, ensure_ascii=False))
            continue

        src_s = str(src_raw).strip()
        tgt_s = str(tgt_raw).strip()
        src_id = label_to_id.get(src_s, src_s)
        tgt_id = label_to_id.get(tgt_s, tgt_s)

        # Auto-register any node referenced by edges but omitted in nodes list
        for cand_id, cand_raw in ((src_id, src_s), (tgt_id, tgt_s)):
            if cand_id not in node_id_set:
                node_id_set.add(cand_id)
                label_to_id[cand_id] = cand_id
                norm_nodes.append({
                    "id": cand_id,
                    "label": cand_raw,
                    "subtitle": "",
                    "group": "",
                    "layer_hint": None,
                    "color": None,
                })

        raw_type = e.get("type") or e.get("relation") or e.get("kind") or e.get("interaction") or e.get("arrow_type") or ""
        label = str(e.get("label") or e.get("text") or e.get("relation_label") or "").strip()
        if not label and isinstance(e.get("relation"), str) and e["relation"].lower() not in ("directed", "arrow", "normal", "edge"):
            label = e["relation"].strip()

        corrected_flag = bool(
            e.get("corrected")
            or e.get("is_corrected")
            or e.get("reversed")
            or e.get("fix")
            or e.get("previous_direction")
            or e.get("old_source")
            or e.get("old_target")
            or str(e.get("status", "")).lower() in ("fixed", "corrected", "reversed", "changed")
        )
        prev_dir = str(e.get("previous_direction") or "").strip()
        if not prev_dir and (e.get("old_source") or e.get("old_target")):
            prev_dir = f"{e.get('old_source', '?')} -> {e.get('old_target', '?')}"
        note = str(e.get("note") or e.get("reason") or e.get("issue") or prev_dir or "").strip()

        norm_edges.append({
            "id": str(e.get("id") or f"E{idx:02d}"),
            "source": src_id,
            "target": tgt_id,
            "type": _normalize_edge_type(str(raw_type)),
            "label": label,
            "corrected": corrected_flag,
            "previous_direction": prev_dir,
            "note": note,
        })

    return {
        "present": True,
        "node_count": len(norm_nodes),
        "edge_count": len(norm_edges),
        "nodes": norm_nodes,
        "edges": norm_edges,
        "unparsed_relations": unparsed_relations,
        "layout_hints": layout_hints,
        "metadata": metadata,
    }


def _detect_target_layout(
    relations_parsed: dict[str, Any],
    capability_scope: Any,
    case_json: Any,
    task_text: str,
    original_orientation: str,
) -> dict[str, str]:
    """Infer target orientation (portrait/landscape) and flow direction (TB/LR/BT/RL)."""
    sources: list[tuple[str, str]] = []
    lh = relations_parsed.get("layout_hints", {})
    if lh:
        sources.append(("relations.json", json.dumps(lh, ensure_ascii=False)))
    if capability_scope:
        sources.append(("capability_scope.json", json.dumps(capability_scope, ensure_ascii=False)))
    if task_text:
        sources.append(("task.md", task_text))
    if isinstance(case_json, dict) and case_json.get("title"):
        sources.append(("case.json:title", str(case_json["title"])))

    for src_name, blob in sources:
        if any(re.search(p, blob, re.IGNORECASE) for p in BT_PATTERNS):
            return {"orientation": "portrait", "flow_direction": "BT", "source": src_name}
        if any(re.search(p, blob, re.IGNORECASE) for p in RL_PATTERNS):
            return {"orientation": "landscape", "flow_direction": "RL", "source": src_name}
        has_portrait = any(re.search(p, blob, re.IGNORECASE) for p in PORTRAIT_PATTERNS)
        has_landscape = any(re.search(p, blob, re.IGNORECASE) for p in LANDSCAPE_PATTERNS)
        if has_portrait and not has_landscape:
            return {"orientation": "portrait", "flow_direction": "TB", "source": src_name}
        if has_landscape and not has_portrait:
            return {"orientation": "landscape", "flow_direction": "LR", "source": src_name}
        if has_portrait and has_landscape:
            # Disambiguate "横版改为竖版" vs "竖版改为横版"
            if re.search(r"(横版|横排|横向|landscape).{0,8}(改|转|变|调|重排|to|->).{0,8}(竖版|竖排|纵向|portrait)", blob, re.IGNORECASE):
                return {"orientation": "portrait", "flow_direction": "TB", "source": src_name}
            if re.search(r"(竖版|竖排|纵向|portrait).{0,8}(改|转|变|调|重排|to|->).{0,8}(横版|横排|横向|landscape)", blob, re.IGNORECASE):
                return {"orientation": "landscape", "flow_direction": "LR", "source": src_name}

    if original_orientation == "portrait":
        return {"orientation": "portrait", "flow_direction": "TB", "source": "preserve_original"}
    return {"orientation": "landscape", "flow_direction": "LR", "source": "preserve_original"}


def inspect_case(
    input_dir: Path,
    resources_yaml: str | None = None,
) -> dict[str, Any]:
    case_json = _load_json_safe(input_dir / "case.json")
    relations_raw = _load_json_safe(input_dir / "relations.json")
    capability_scope = _load_json_safe(input_dir / "capability_scope.json")
    task_md_path = input_dir / "task.md"
    task_text = task_md_path.read_text(encoding="utf-8", errors="replace") if task_md_path.exists() else ""

    original_path = input_dir / "original.png"
    if not original_path.exists() and isinstance(case_json, dict):
        for item in case_json.get("input_files", []):
            p = item.get("path", "") if isinstance(item, dict) else ""
            if p.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                cand = input_dir / Path(p).name
                if cand.exists():
                    original_path = cand
                    break

    image_info = _inspect_image(original_path)
    relations_parsed = parse_relations(relations_raw)
    target_layout = _detect_target_layout(
        relations_parsed=relations_parsed,
        capability_scope=capability_scope,
        case_json=case_json,
        task_text=task_text,
        original_orientation=image_info.get("orientation", "landscape"),
    )

    res_path = _find_resources_yaml(resources_yaml)
    resources_info = _parse_resources_yaml(res_path)

    return {
        "case_id": case_json.get("case_id") if isinstance(case_json, dict) else None,
        "title": case_json.get("title") if isinstance(case_json, dict) else None,
        "output_root": case_json.get("output_root", "/app/output") if isinstance(case_json, dict) else "/app/output",
        "output_contract": case_json.get("output_contract", {}) if isinstance(case_json, dict) else {},
        "input_files_present": sorted([p.name for p in input_dir.iterdir() if p.is_file()]) if input_dir.exists() else [],
        "image": image_info,
        "relations": relations_parsed,
        "target_layout": target_layout,
        "capability_scope": capability_scope,
        "task_excerpt": task_text[:2000],
        "system_fonts": _discover_fonts(),
        "resources": resources_info,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect G02 case inputs, relations, image metadata, and resources.")
    parser.add_argument("--input-dir", default="/input", help="Directory containing case.json, original.png, relations.json, etc.")
    parser.add_argument("--resources-yaml", default=None, help="Optional explicit path to environment/resources.yaml")
    parser.add_argument("--out", default=None, help="Optional path to write JSON report")
    args = parser.parse_args()

    report = inspect_case(Path(args.input_dir), args.resources_yaml)
    text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
