"""与官方参考工程（嘉立创 4 层板徽章示例）内嵌器件库的逐项比对（benchmark A2）。"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from . import eprj3 as E
from .ipc7351 import compute_land_pattern
from .model import ChipSpec

MIL_PER_MM = 39.37007874015748


def split_docs(file_text: str) -> list[tuple[dict, str]]:
    """把 .esch2/.epcb2 按 DOCHEAD 切成 (dochead, 文档文本) 列表。"""
    docs: list[tuple[dict, list[str]]] = []
    cur: list[str] | None = None
    for line in file_text.splitlines():
        if not line.strip():
            continue
        if "||" in line and '"DOCHEAD"' in line.split("||", 1)[0]:
            rest = line.split("||", 1)[1].rstrip("|,")
            cur = [line]
            docs.append((json.loads(rest), cur))
        elif cur is not None:
            cur.append(line)
    return [(h, "\n".join(lines) + "\n") for h, lines in docs]


def find_docs(file_text: str, *, doc_type: str | None = None, title: str | None = None) -> list[tuple[dict, str]]:
    out: list[tuple[dict, str]] = []
    for head, txt in split_docs(file_text):
        if doc_type and head.get("docType") != doc_type:
            continue
        if title is not None:
            meta = None
            for h, b in E.read_records(txt):
                if h.get("type") == "META":
                    meta = b
                    break
            if not isinstance(meta, dict) or meta.get("title") != title:
                continue
        out.append((head, txt))
    return out


def symbol_pins(doc_text: str) -> dict[int, dict]:
    """官方 SYMBOL 文档 → {pin num: {name, x, y, rotation}}。"""
    raw: dict[str, dict] = {}
    attrs: dict[str, dict] = {}
    for head, body in E.read_records(doc_text):
        t = head.get("type")
        if t == "PIN":
            raw[head.get("id") or ""] = body or {}
        elif t == "ATTR" and isinstance(body, dict):
            pid = body.get("parentId")
            if pid in raw and body.get("key") in ("Pin Number", "Pin Name"):
                attrs.setdefault(pid, {})[body["key"]] = body.get("value")
    out: dict[int, dict] = {}
    for pid, pb in raw.items():
        a = attrs.get(pid, {})
        try:
            num = int(str(a.get("Pin Number")))
        except (TypeError, ValueError):
            continue
        out[num] = {"name": str(a.get("Pin Name") or ""), "x": pb.get("x", 0), "y": pb.get("y", 0),
                    "rotation": pb.get("rotation", 0)}
    return out


def footprint_pads(doc_text: str) -> dict[str, dict]:
    """官方 FOOTPRINT 文档 → {pad num: {x_mm, y_mm, w_mm, h_mm, shape, radius_mm}}。"""
    out: dict[str, dict] = {}
    for head, body in E.read_records(doc_text):
        if head.get("type") != "PAD" or not isinstance(body, dict):
            continue
        dp = body.get("defaultPad") or {}
        out[str(body.get("num"))] = {
            "x_mm": float(body.get("centerX", 0)) / MIL_PER_MM,
            "y_mm": float(body.get("centerY", 0)) / MIL_PER_MM,
            "w_mm": float(dp.get("width", 0)) / MIL_PER_MM,
            "h_mm": float(dp.get("height", 0)) / MIL_PER_MM,
            "shape": dp.get("padType"),
            "radius_mm": float(dp.get("radius", 0) or 0) / MIL_PER_MM,
            "pad_angle": body.get("padAngle", 0),
        }
    return out


def compare_symbol(official: dict[int, dict], chip: ChipSpec) -> dict:
    ours = {p.num: p for p in chip.pins}
    common = sorted(set(official) & set(ours))
    name_eq = 0
    name_ci = 0
    primary = 0
    mismatches: list[dict] = []

    def _primary(s: str) -> str:
        s = s.split("/")[0]
        return s.split("-")[0].strip().upper().replace("_", "")

    for n in common:
        on = official[n]["name"]
        mn = ours[n].name
        if on == mn:
            name_eq += 1
        if on.upper().replace(" ", "") == mn.upper().replace(" ", ""):
            name_ci += 1
        if _primary(on) == _primary(mn) or on.upper().startswith(mn.upper()):
            primary += 1
        else:
            mismatches.append({"pin": n, "official": on, "chip2lib": mn})
    return {
        "official_pins": len(official),
        "ours_pins": len(ours),
        "pin_count_match": len(official) == len(ours),
        "common": len(common),
        "name_exact": name_eq,
        "name_normalized": name_ci,
        "name_match_pct": round(name_ci / max(1, len(common)) * 100, 2),
        "primary_name_match": primary,
        "primary_name_match_pct": round(primary / max(1, len(common)) * 100, 2),
        "mismatches": mismatches[:20],
    }


def compare_footprint(official: dict[str, dict], chip: ChipSpec) -> dict:
    land = compute_land_pattern(chip.package)
    ours = {str(p.num): p for p in land.pads}
    common = sorted(set(official) & set(ours), key=lambda s: int(s) if s.isdigit() else 0)
    center_deltas: list[float] = []
    w_deltas: list[float] = []
    h_deltas: list[float] = []
    worst: dict[str, Any] | None = None
    for k in common:
        o, m = official[k], ours[k]
        # 官方 width/height 是渲染外延（X/Y），与 LandPattern 的 w/h（短边/长边）按实际外延比较
        if m.angle == 0:
            ow, oh = o["w_mm"], o["h_mm"]
        else:
            ow, oh = o["w_mm"], o["h_mm"]
        d_center = math.hypot(o["x_mm"] - m.x, o["y_mm"] - m.y)
        center_deltas.append(d_center)
        # 尺寸比较按「X 向 / Y 向」：LandPattern 的 w/h 与焊盘方向相关
        if m.angle == 0:
            mx, my = m.w, m.h
        else:
            mx, my = m.h, m.w
        w_deltas.append(abs(ow - mx))
        h_deltas.append(abs(oh - my))
        if worst is None or d_center > worst["center_delta_mm"]:
            worst = {"pad": k, "center_delta_mm": round(d_center, 4)}
    return {
        "official_pads": len(official),
        "ours_pads": len(ours),
        "pad_count_match": len(official) == len(ours),
        "common": len(common),
        "center_max_delta_mm": round(max(center_deltas), 4) if center_deltas else None,
        "center_mean_delta_mm": round(sum(center_deltas) / len(center_deltas), 4) if center_deltas else None,
        "size_x_max_delta_mm": round(max(w_deltas), 4) if w_deltas else None,
        "size_y_max_delta_mm": round(max(h_deltas), 4) if h_deltas else None,
        "worst_pad": worst,
    }


def official_vs_chip(root: str | Path, chip_key: str = "ch32v203c8t6") -> dict:
    """对官方参考工程内嵌的 CH32V203C8T6 符号 / LQFP-48 封装做逐项比对。"""
    root = Path(root)
    chip = ChipSpec.from_yaml(root / "chips" / f"{chip_key}.yaml")
    ref = root / "references" / "official-4layer-badge"
    sch = ref / "sch" / "Schematic1" / "P1.esch2"
    pcb = ref / "pcb" / "PCB1.epcb2"
    out: dict[str, Any] = {"chip": chip.mpn, "reference_dir": str(ref)}
    if sch.exists():
        sym_docs = find_docs(sch.read_text(encoding="utf-8", errors="replace"), doc_type="SYMBOL",
                             title="CH32V203C8T6")
        if sym_docs:
            head, doc = sym_docs[0]
            pins = symbol_pins(doc)
            out["symbol"] = {"uuid": head.get("uuid"), **compare_symbol(pins, chip)}
        else:
            out["symbol"] = {"error": "未找到官方 CH32V203C8T6 SYMBOL 文档"}
    if pcb.exists():
        fp_docs = find_docs(pcb.read_text(encoding="utf-8", errors="replace"), doc_type="FOOTPRINT",
                            title="LQFP-48_L7.0-W7.0-P0.50-LS9.0-BL")
        if fp_docs:
            head, doc = fp_docs[0]
            pads = footprint_pads(doc)
            out["footprint"] = {"uuid": head.get("uuid"), **compare_footprint(pads, chip)}
        else:
            out["footprint"] = {"error": "未找到官方 LQFP-48 FOOTPRINT 文档"}
    return out