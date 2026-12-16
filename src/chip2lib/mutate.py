"""变异注入测试集（mutation testing）：39 类语义错误，逐项验证 check.py 能检出。

用法::

    from chip2lib.mutate import run_mutations
    rep = run_mutations(chip)   # dict，含 baseline_issues / detected / results

每个变异只破坏一个语义点（名称、脚号、焊盘几何、EP、courtyard、芯片卡不变量等），
期望：基线 0 issue；施加变异后 verify_bundle() 至少报出 1 条期望代码类别的 issue。
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from typing import Any, Callable

from .check import Issue, verify_bundle
from .eprj3 import compact, read_records, record
from .footprint import build_footprint
from .model import ChipSpec
from .symbol import build_symbol


# --------------------------------------------------------------------------- 文档读写辅助
class Doc:
    """eprj3 单文档（SYMBOL/FOOTPRINT）的可编辑记录表。"""

    def __init__(self, text: str) -> None:
        recs = read_records(text)
        self.dochead = recs[0][1]
        self.recs: list[tuple[dict, Any]] = [(dict(h), b) for h, b in recs[1:]]

    def dump(self) -> str:
        lines = ['{"type":"DOCHEAD"}||' + compact(self.dochead) + "|"]
        for i, (h, b) in enumerate(self.recs):
            lines.append(record(h.get("type", ""), i + 1, h.get("id"), b))
        return "\n".join(lines) + "\n"

    def find(self, type_: str, pred: Callable[[dict, Any], bool] | None = None) -> list[int]:
        out = []
        for i, (h, b) in enumerate(self.recs):
            if h.get("type") == type_ and (pred is None or pred(h, b)):
                out.append(i)
        return out

    def remove_id(self, id_: str) -> None:
        self.recs = [(h, b) for h, b in self.recs
                     if h.get("id") != id_ and not (isinstance(b, dict) and b.get("parentId") == id_)]

    def remove_index(self, idx: int) -> None:
        self.recs.pop(idx)


def _sym_pins(doc: Doc) -> list[tuple[str, int]]:
    """[(pin_id, attr_index_of_pin_name)]，按文档出现顺序。"""
    out = []
    for i, (h, b) in enumerate(doc.recs):
        if h.get("type") == "ATTR" and isinstance(b, dict) and b.get("key") == "Pin Name":
            out.append((str(b.get("parentId")), i))
    return out


def _attr_index(doc: Doc, pin_id: str, key: str) -> int | None:
    for i, (h, b) in enumerate(doc.recs):
        if h.get("type") == "ATTR" and isinstance(b, dict) and b.get("parentId") == pin_id and b.get("key") == key:
            return i
    return None


def _pin_num_of(doc: Doc, pin_id: str) -> int | None:
    i = _attr_index(doc, pin_id, "Pin Number")
    if i is None:
        return None
    try:
        return int(doc.recs[i][1]["value"])
    except Exception:  # noqa: BLE001
        return None


# --------------------------------------------------------------------------- 变异注册表
@dataclass
class Mutation:
    name: str
    description: str
    expect: tuple[str, ...]
    fn: Callable[["Bundle"], None]
    applies: Callable[[ChipSpec], bool] = lambda chip: True


@dataclass
class Bundle:
    chip: ChipSpec
    sym_text: str
    fp_text: str

    def clone(self) -> "Bundle":
        return Bundle(chip=self.chip.model_copy(deep=True), sym_text=self.sym_text, fp_text=self.fp_text)


def make_bundle(chip: ChipSpec) -> Bundle:
    return Bundle(chip=chip.model_copy(deep=True), sym_text=build_symbol(chip).text,
                  fp_text=build_footprint(chip).text)


# ---- 符号变异 ---------------------------------------------------------------
def _sym_rename_pin(b: Bundle) -> None:
    d = Doc(b.sym_text)
    pins = _sym_pins(d)
    d.recs[pins[0][1]][1]["value"] = str(d.recs[pins[0][1]][1]["value"]) + "X"
    b.sym_text = d.dump()


def _sym_swap_numbers(b: Bundle) -> None:
    d = Doc(b.sym_text)
    pins = _sym_pins(d)
    # 找两个名称不同的引脚交换脚号
    names = {pid: d.recs[ai][1]["value"] for pid, ai in pins}
    a = pins[0][0]
    cand = next((pid for pid, _ in pins[1:] if names[pid] != names[a]), None)
    if cand is None:
        cand = pins[1][0]
    ia, ib = _attr_index(d, a, "Pin Number"), _attr_index(d, cand, "Pin Number")
    va, vb = d.recs[ia][1]["value"], d.recs[ib][1]["value"]
    d.recs[ia][1]["value"], d.recs[ib][1]["value"] = vb, va
    b.sym_text = d.dump()


def _sym_delete_pin(b: Bundle) -> None:
    d = Doc(b.sym_text)
    pins = _sym_pins(d)
    d.remove_id(pins[len(pins) // 2][0])
    b.sym_text = d.dump()


def _sym_delete_power_pin(b: Bundle) -> None:
    d = Doc(b.sym_text)
    pins = _sym_pins(d)
    by_num = b.chip.pin_by_num()
    target = None
    for pid, _ai in pins:
        num = _pin_num_of(d, pid)
        if num in by_num and by_num[num].type in ("power_in", "power_out"):
            target = pid
            break
    # 无电源脚的小器件（如 2N7002）：退化为删除任意引脚
    if target is None:
        target = pins[0][0]
    d.remove_id(target)
    b.sym_text = d.dump()


def _sym_duplicate_pin(b: Bundle) -> None:
    d = Doc(b.sym_text)
    pins = _sym_pins(d)
    pid = pins[0][0]
    pin_i = d.find("PIN", lambda h, x: h.get("id") == pid)[0]
    h, body = d.recs[pin_i]
    new_id = pid + "d"
    d.recs.append(({"type": "PIN", "id": new_id}, copy.deepcopy(body)))
    for i, (hh, bb) in enumerate(list(d.recs)):
        if hh.get("type") == "ATTR" and isinstance(bb, dict) and bb.get("parentId") == pid \
                and hh.get("id") != new_id and i != pin_i:
            nb = copy.deepcopy(bb)
            nb["parentId"] = new_id
            d.recs.append(({"type": "ATTR", "id": str(hh.get("id")) + "d"}, nb))
    b.sym_text = d.dump()


def _sym_number_to_dup(b: Bundle) -> None:
    d = Doc(b.sym_text)
    pins = _sym_pins(d)
    i1 = _attr_index(d, pins[0][0], "Pin Number")
    i2 = _attr_index(d, pins[1][0], "Pin Number")
    d.recs[i2][1]["value"] = str(d.recs[i1][1]["value"])
    b.sym_text = d.dump()


def _sym_number_gap(b: Bundle) -> None:
    d = Doc(b.sym_text)
    pins = _sym_pins(d)
    i1 = _attr_index(d, pins[0][0], "Pin Number")
    d.recs[i1][1]["value"] = "999"
    b.sym_text = d.dump()


def _sym_name_empty(b: Bundle) -> None:
    d = Doc(b.sym_text)
    pins = _sym_pins(d)
    d.recs[pins[0][1]][1]["value"] = ""
    b.sym_text = d.dump()


def _sym_pin_length_zero(b: Bundle) -> None:
    d = Doc(b.sym_text)
    pin_i = d.find("PIN")[0]
    d.recs[pin_i][1]["length"] = 0
    b.sym_text = d.dump()


def _sym_rotation_invalid(b: Bundle) -> None:
    d = Doc(b.sym_text)
    pin_i = d.find("PIN")[0]
    d.recs[pin_i][1]["rotation"] = 45
    b.sym_text = d.dump()


def _sym_pin_overlap(b: Bundle) -> None:
    d = Doc(b.sym_text)
    idxs = d.find("PIN")
    # 找同列（x 相同）的两个引脚，把后者 y 改成前者 y → 热点重合
    pairs = [(i, j) for k, i in enumerate(idxs) for j in idxs[k + 1:]
             if abs(float(d.recs[i][1]["x"]) - float(d.recs[j][1]["x"])) < 1e-6]
    if pairs:
        i, j = pairs[0]
        d.recs[j][1]["y"] = d.recs[i][1]["y"]
    b.sym_text = d.dump()


# ---- 封装变异 ---------------------------------------------------------------
def _pad_records(d: Doc) -> list[int]:
    return d.find("PAD")


def _fp_delete_pad(b: Bundle) -> None:
    d = Doc(b.fp_text)
    d.recs.pop(_pad_records(d)[0])
    b.fp_text = d.dump()


def _fp_delete_ep(b: Bundle) -> None:
    d = Doc(b.fp_text)
    epn = str(b.chip.package.pin_count + 1)
    for i in _pad_records(d):
        if str(d.recs[i][1].get("num")) == epn:
            d.recs.pop(i)
            break
    b.fp_text = d.dump()


def _fp_ep_size(b: Bundle) -> None:
    d = Doc(b.fp_text)
    epn = str(b.chip.package.pin_count + 1)
    for i in _pad_records(d):
        if str(d.recs[i][1].get("num")) == epn:
            dp = d.recs[i][1]["defaultPad"]
            dp["width"] = round(float(dp["width"]) * 1.25, 3)
            dp["height"] = round(float(dp["height"]) * 1.25, 3)
            break
    b.fp_text = d.dump()


def _fp_duplicate_pad(b: Bundle) -> None:
    d = Doc(b.fp_text)
    i = _pad_records(d)[0]
    h, body = d.recs[i]
    d.recs.append(({"type": "PAD", "id": str(h.get("id")) + "d"}, copy.deepcopy(body)))
    b.fp_text = d.dump()


def _fp_remove_last_pad(b: Bundle) -> None:
    d = Doc(b.fp_text)
    epn = str(b.chip.package.pin_count + 1)
    idxs = _pad_records(d)
    pick = next((i for i in reversed(idxs) if str(d.recs[i][1].get("num")) != epn), idxs[-1])
    d.recs.pop(pick)
    b.fp_text = d.dump()


def _fp_add_extra_pad(b: Bundle) -> None:
    d = Doc(b.fp_text)
    i = _pad_records(d)[0]
    h, body = d.recs[i]
    nb = copy.deepcopy(body)
    nb["num"] = "999"
    d.recs.append(({"type": "PAD", "id": str(h.get("id")) + "x"}, nb))
    b.fp_text = d.dump()


def _fp_number_offset(b: Bundle) -> None:
    d = Doc(b.fp_text)
    for i in _pad_records(d):
        if str(d.recs[i][1].get("num")) == "1":
            d.recs[i][1]["num"] = "2"
            break
    b.fp_text = d.dump()


def _fp_pitch_scale(b: Bundle) -> None:
    d = Doc(b.fp_text)
    for i in _pad_records(d):
        d.recs[i][1]["centerX"] = round(float(d.recs[i][1]["centerX"]) * 1.10, 4)
    b.fp_text = d.dump()


def _fp_mirror_x(b: Bundle) -> None:
    d = Doc(b.fp_text)
    for i in _pad_records(d):
        d.recs[i][1]["centerX"] = round(-float(d.recs[i][1]["centerX"]), 4)
    b.fp_text = d.dump()


def _fp_mirror_y(b: Bundle) -> None:
    d = Doc(b.fp_text)
    for i in _pad_records(d):
        d.recs[i][1]["centerY"] = round(-float(d.recs[i][1]["centerY"]), 4)
    b.fp_text = d.dump()


def _fp_rotate_90(b: Bundle) -> None:
    d = Doc(b.fp_text)
    for i in _pad_records(d):
        body = d.recs[i][1]
        body["centerX"], body["centerY"] = body["centerY"], body["centerX"]
    b.fp_text = d.dump()


def _fp_pad_width_scaled(b: Bundle) -> None:
    d = Doc(b.fp_text)
    i = _pad_records(d)[0]
    dp = d.recs[i][1]["defaultPad"]
    dp["width"] = round(float(dp["width"]) * 0.6, 3)
    b.fp_text = d.dump()


def _fp_pad_length_scaled(b: Bundle) -> None:
    d = Doc(b.fp_text)
    i = _pad_records(d)[0]
    dp = d.recs[i][1]["defaultPad"]
    dp["height"] = round(float(dp["height"]) * 1.4, 3)
    b.fp_text = d.dump()


def _fp_pad_orientation_swapped(b: Bundle) -> None:
    d = Doc(b.fp_text)
    for i in _pad_records(d):
        dp = d.recs[i][1]["defaultPad"]
        dp["width"], dp["height"] = dp["height"], dp["width"]
    b.fp_text = d.dump()


def _fp_pad_type_invalid(b: Bundle) -> None:
    d = Doc(b.fp_text)
    i = _pad_records(d)[0]
    d.recs[i][1]["defaultPad"]["padType"] = "ROUND_RECT"
    b.fp_text = d.dump()


def _fp_pin1_quadrant(b: Bundle) -> None:
    d = Doc(b.fp_text)
    for i in _pad_records(d):
        if str(d.recs[i][1].get("num")) == "1":
            body = d.recs[i][1]
            body["centerX"] = abs(float(body["centerX"])) if float(body["centerX"]) < 0 else -abs(float(body["centerX"]))
            body["centerY"] = abs(float(body["centerY"])) if float(body["centerY"]) < 0 else -abs(float(body["centerY"]))
            break
    b.fp_text = d.dump()


def _court_idx(d: Doc) -> int | None:
    for i, (h, b) in enumerate(d.recs):
        if h.get("type") == "POLY" and isinstance(b, dict) and b.get("layerId") == 48:
            return i
    return None


def _fp_courtyard_missing(b: Bundle) -> None:
    d = Doc(b.fp_text)
    i = _court_idx(d)
    if i is not None:
        d.recs.pop(i)
    b.fp_text = d.dump()


def _fp_courtyard_shrunk(b: Bundle) -> None:
    d = Doc(b.fp_text)
    i = _court_idx(d)
    if i is None:
        return
    path = d.recs[i][1]["path"]
    nums = [v for v in path if isinstance(v, (int, float))]
    xs, ys = nums[0::2], nums[1::2]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    nxs = [round(cx + (x - cx) * 0.5, 4) for x in xs]
    nys = [round(cy + (y - cy) * 0.5, 4) for y in ys]
    it = iter(range(len(nums)))
    new_path = []
    for j, v in enumerate(path):
        if isinstance(v, (int, float)):
            k = next(it)
            new_path.append(nxs[k // 2] if k % 2 == 0 else nys[k // 2])
        else:
            new_path.append(v)
    d.recs[i][1]["path"] = new_path
    b.fp_text = d.dump()


# ---- 芯片卡变异 -------------------------------------------------------------
def _chip_pin_dup(b: Bundle) -> None:
    b.chip.pins[1].num = b.chip.pins[0].num


def _chip_pin_missing(b: Bundle) -> None:
    b.chip.pins.pop()


def _chip_pin_out_of_range(b: Bundle) -> None:
    b.chip.pins[0].num = 999


def _chip_lead_span_shrunk(b: Bundle) -> None:
    b.chip.package.lead_span = round(b.chip.package.body_l * 0.5, 3)


def _chip_pitch_zero(b: Bundle) -> None:
    b.chip.package.pitch = 0.0


def _chip_ep_bigger(b: Bundle) -> None:
    b.chip.package.ep_w = round(b.chip.package.body_w * 1.2, 3)


def _chip_pin_type_invalid(b: Bundle) -> None:
    b.chip.pins[0].type = "banana"  # type: ignore[assignment]


def _chip_citation_missing(b: Bundle) -> None:
    b.chip.pins[0].cite = None


def _chip_nc_flag_wrong(b: Bundle) -> None:
    b.chip.pins[0].nc = not b.chip.pins[0].nc


def _chip_ep_pin_missing(b: Bundle) -> None:
    epn = b.chip.ep_num
    b.chip.pins = [p for p in b.chip.pins if p.num != epn]


def _has_ep(chip: ChipSpec) -> bool:
    return chip.package.thermal_pad


def _has_lead_span(chip: ChipSpec) -> bool:
    return chip.package.family in ("qfp", "sop", "sot23", "sot223")


MUTATIONS: list[Mutation] = [
    # ---------------- 符号（11）
    Mutation("sym.rename_pin", "符号 Pin Name 改名（单字符漂移）", ("SYM_NAME_MISMATCH",), _sym_rename_pin),
    Mutation("sym.swap_numbers", "两个引脚交换 Pin Number", ("SYM_NAME_MISMATCH", "SYM_DUP_NUM"), _sym_swap_numbers),
    Mutation("sym.delete_pin", "删除一个 PIN 及其属性", ("SYM_MISSING",), _sym_delete_pin),
    Mutation("sym.delete_power_pin", "删除一个电源脚", ("SYM_MISSING",), _sym_delete_power_pin),
    Mutation("sym.duplicate_pin", "复制一个 PIN（同号双引脚）", ("SYM_DUP_NUM",), _sym_duplicate_pin),
    Mutation("sym.number_to_dup", "第二个引脚改成与第一个同号", ("SYM_DUP_NUM",), _sym_number_to_dup),
    Mutation("sym.number_gap", "一个引脚号改成越界值 999", ("SYM_EXTRA",), _sym_number_gap),
    Mutation("sym.name_empty", "清空一个 Pin Name", ("SYM_NAME_MISMATCH",), _sym_name_empty),
    Mutation("sym.pin_length_zero", "引脚长度置 0", ("SYM_GEOM_BAD",), _sym_pin_length_zero),
    Mutation("sym.rotation_invalid", "引脚旋转角改为 45°", ("SYM_GEOM_BAD",), _sym_rotation_invalid),
    Mutation("sym.pin_overlap", "两个引脚热点重合", ("SYM_OVERLAP",), _sym_pin_overlap),
    # ---------------- 封装（18）
    Mutation("fp.delete_pad", "删除一个普通焊盘", ("FP_PAD_MISSING",), _fp_delete_pad),
    Mutation("fp.delete_ep", "删除 EP 散热焊盘", ("FP_EP_MISSING",), _fp_delete_ep, _has_ep),
    Mutation("fp.ep_size", "EP 焊盘尺寸放大 25%", ("FP_EP_SIZE",), _fp_ep_size, _has_ep),
    Mutation("fp.duplicate_pad", "复制一个焊盘（重号）", ("FP_DUP_NUM",), _fp_duplicate_pad),
    Mutation("fp.remove_last_pad", "删除最后一个焊盘", ("FP_PAD_MISSING",), _fp_remove_last_pad),
    Mutation("fp.add_extra_pad", "追加编号 99 的多余焊盘", ("FP_PAD_EXTRA",), _fp_add_extra_pad),
    Mutation("fp.number_offset", "1 脚焊盘号改成 2 号", ("FP_DUP_NUM", "FP_PAD_MISSING"), _fp_number_offset),
    Mutation("fp.pitch_scale", "全部焊盘 X 坐标拉伸 10%（pitch 错）", ("FP_POS", "FP_PITCH"), _fp_pitch_scale),
    Mutation("fp.mirror_x", "全部焊盘 X 镜像", ("FP_POS",), _fp_mirror_x),
    Mutation("fp.mirror_y", "全部焊盘 Y 镜像", ("FP_POS",), _fp_mirror_y),
    Mutation("fp.rotate_90", "全部焊盘坐标 X/Y 互换（整体旋转 90°）", ("FP_POS",), _fp_rotate_90),
    Mutation("fp.pad_width_scaled", "一个焊盘宽度缩 40%", ("FP_PAD_SIZE",), _fp_pad_width_scaled),
    Mutation("fp.pad_length_scaled", "一个焊盘长度放大 40%", ("FP_PAD_SIZE",), _fp_pad_length_scaled),
    Mutation("fp.pad_orientation_swapped", "全部焊盘宽/高互换（朝向旋转 90°）", ("FP_PAD_ORIENT",), _fp_pad_orientation_swapped),
    Mutation("fp.pad_type_invalid", "焊盘 padType 写成非法值 ROUND_RECT", ("FP_PAD_TYPE",), _fp_pad_type_invalid),
    Mutation("fp.pin1_quadrant", "1 脚焊盘移到对角象限", ("FP_PIN1_QUADRANT", "FP_POS"), _fp_pin1_quadrant),
    Mutation("fp.courtyard_missing", "删除层 48 courtyard", ("FP_COURT_MISSING",), _fp_courtyard_missing),
    Mutation("fp.courtyard_shrunk", "courtyard 缩小到 50%（不覆盖焊盘）", ("FP_COURT_BAD",), _fp_courtyard_shrunk),
    # ---------------- 芯片卡（10）
    Mutation("chip.pin_dup", "芯片卡两个引脚同号", ("LINT_PIN_DUP",), _chip_pin_dup),
    Mutation("chip.pin_missing", "芯片卡缺最后一个引脚", ("LINT_PIN_MISSING",), _chip_pin_missing),
    Mutation("chip.pin_out_of_range", "芯片卡引脚号改为 999", ("LINT_PIN_MISSING", "LINT_PIN_EXTRA"), _chip_pin_out_of_range),
    Mutation("chip.lead_span_shrunk", "lead_span 小于塑封体宽（几何矛盾）", ("LINT_GEOM",), _chip_lead_span_shrunk, _has_lead_span),
    Mutation("chip.pitch_zero", "pitch 置 0", ("LINT_GEOM",), _chip_pitch_zero),
    Mutation("chip.ep_bigger_than_body", "EP 尺寸大于塑封体", ("LINT_GEOM",), _chip_ep_bigger, _has_ep),
    Mutation("chip.pin_type_invalid", "引脚类型写入非法枚举", ("LINT_PIN_TYPE",), _chip_pin_type_invalid),
    Mutation("chip.citation_missing", "去掉一个引脚的 data手册出处", ("LINT_CITE",), _chip_citation_missing),
    Mutation("chip.nc_flag_wrong", "nc 标志与类型不一致", ("LINT_NC_FLAG",), _chip_nc_flag_wrong),
    Mutation("chip.ep_pin_missing", "有散热焊盘但删掉 EP 引脚", ("LINT_PIN_MISSING", "LINT_THERMAL_EP"), _chip_ep_pin_missing, _has_ep),
]


# --------------------------------------------------------------------------- 运行器
def run_mutations(chip: ChipSpec) -> dict[str, Any]:
    base = make_bundle(chip)
    baseline: list[Issue] = verify_bundle(base.chip, base.sym_text, base.fp_text)
    results: list[dict[str, Any]] = []
    applicable = detected = code_matched = 0
    for m in MUTATIONS:
        if not m.applies(chip):
            results.append({"name": m.name, "description": m.description, "applicable": False,
                            "detected": None, "expect": list(m.expect), "codes": []})
            continue
        applicable += 1
        b = base.clone()
        try:
            m.fn(b)
        except Exception as exc:  # noqa: BLE001
            results.append({"name": m.name, "description": m.description, "applicable": True,
                            "detected": False, "expect": list(m.expect), "codes": [],
                            "error": f"mutation failed: {exc!r}"})
            continue
        issues = verify_bundle(b.chip, b.sym_text, b.fp_text)
        codes = sorted({i.code for i in issues})
        hit = len(issues) > 0
        match = any(c in m.expect for c in codes)
        detected += int(hit)
        code_matched += int(match)
        results.append({"name": m.name, "description": m.description, "applicable": True,
                        "detected": hit, "code_match": match, "expect": list(m.expect), "codes": codes})
    return {
        "mpn": chip.mpn,
        "package": chip.package.name,
        "baseline_issues": len(baseline),
        "baseline_detail": [str(i) for i in baseline],
        "classes_total": len(MUTATIONS),
        "classes_applicable": applicable,
        "classes_detected": detected,
        "classes_code_matched": code_matched,
        "detected_pct": round(100.0 * detected / applicable, 2) if applicable else 0.0,
        "results": results,
    }