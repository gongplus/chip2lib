"""语义级校验器（Chip2Lib「零错误」的判定核心）。

三层校验，全部纯函数、无 EDA 依赖，可被变异测试逐项证伪：
1. :func:`lint_chip`：芯片卡自身（引脚完整性/类型/溯源/几何一致性）；
2. :func:`verify_symbol`：生成/任意 SYMBOL 文档的引脚集合、名称、几何（集合==芯片卡）；
3. :func:`verify_footprint` + :func:`verify_land`：焊盘号集合、坐标/尺寸/朝向 vs IPC
   焊盘图形（镜像/旋转/错位/EP/间距/ courtyard）。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .eprj3 import read_records
from .ipc7351 import LandPattern, compute_land_pattern
from .model import ChipSpec

MIL_PER_MM = 39.37007874015748
ALLOWED_PIN_TYPES = {
    "input", "output", "bidirectional", "power_in", "power_out",
    "open_collector", "open_emitter", "passive", "no_connect", "unspecified",
}
ALLOWED_PAD_TYPES = {"RECT", "OVAL", "ELLIPSE", "POLYGON"}


@dataclass
class Issue:
    code: str
    severity: str  # "error" | "warning"
    message: str
    where: str = ""

    def __str__(self) -> str:
        loc = f" [{self.where}]" if self.where else ""
        return f"{self.code}{loc}: {self.message}"


def _err(code: str, msg: str, where: str = "") -> Issue:
    return Issue(code, "error", msg, where)


# --------------------------------------------------------------------------- 1. 芯片卡 lint
def lint_chip(chip: ChipSpec) -> list[Issue]:
    issues: list[Issue] = []
    pkg = chip.package
    if not chip.mpn:
        issues.append(_err("LINT_MPN", "mpn 为空"))
    pins = list(chip.pins)
    nums = [p.num for p in pins]
    if len(nums) != len(set(nums)):
        dup = sorted({n for n in nums if nums.count(n) > 1})
        issues.append(_err("LINT_PIN_DUP", f"引脚号重复: {dup}"))
    n = pkg.pin_count
    expect = set(range(1, n + 1)) | ({n + 1} if pkg.thermal_pad else set())
    missing = sorted(expect - set(nums))
    extra = sorted(set(nums) - expect)
    if missing:
        issues.append(_err("LINT_PIN_MISSING", f"缺少引脚号: {missing[:16]}"))
    if extra:
        issues.append(_err("LINT_PIN_EXTRA", f"多余引脚号: {extra[:16]}"))
    for p in pins:
        if p.type not in ALLOWED_PIN_TYPES:
            issues.append(_err("LINT_PIN_TYPE", f"非法引脚类型 {p.type!r}", f"pin {p.num}"))
        nm = (p.name or "").strip()
        if not nm:
            issues.append(_err("LINT_NAME_EMPTY", "引脚名为空", f"pin {p.num}"))
        elif nm != p.name or "  " in p.name:
            issues.append(_err("LINT_PIN_NAME", f"引脚名未规范化: {p.name!r}", f"pin {p.num}"))
        if (p.type == "no_connect") != bool(p.nc):
            issues.append(_err("LINT_NC_FLAG", f"nc={p.nc} 与 type={p.type} 不一致", f"pin {p.num}"))
        if p.cite is None or p.cite.page < 1:
            issues.append(_err("LINT_CITE", "缺少数据手册出处（cite.page）", f"pin {p.num}"))
        if p.type in ("power_in", "power_out") and not nm:
            issues.append(_err("LINT_PIN_NAME", "电源脚缺名", f"pin {p.num}"))

    # 几何一致性
    if pkg.pitch <= 0:
        issues.append(_err("LINT_GEOM", f"pitch 非法: {pkg.pitch}"))
    if pkg.body_w <= 0 or pkg.body_l <= 0:
        issues.append(_err("LINT_GEOM", f"塑封体尺寸非法: {pkg.body_w}x{pkg.body_l}"))
    fam = pkg.family
    if fam in ("qfp", "sop", "sot23", "sot223"):
        if pkg.lead_span is None:
            issues.append(_err("LINT_GEOM", f"{fam} 封装缺少 lead_span"))
        elif pkg.lead_span <= pkg.body_l:
            issues.append(_err("LINT_GEOM",
                               f"lead_span({pkg.lead_span}) 必须大于跨行体宽({pkg.body_l})"))
    if pkg.lead_width is not None and pkg.lead_width >= pkg.pitch:
        issues.append(_err("LINT_GEOM", f"lead_width({pkg.lead_width}) >= pitch({pkg.pitch})"))
    k = { "qfp": n // 4 if n % 4 == 0 else 0, "qfn": n // 4 if n % 4 == 0 else 0 }.get(fam)
    if fam in ("qfp", "qfn") and k == 0:
        issues.append(_err("LINT_GEOM", f"{fam} pin_count={n} 不是 4 的倍数"))
    if fam in ("sop", "sot23", "sot223", "dfn"):
        if fam == "sot223":
            k = n - 1
        else:
            k = (n + 1) // 2
    if k:
        span = (k - 1) * pkg.pitch
        limit = pkg.body_w + 0.3
        if span > limit:
            issues.append(_err("LINT_GEOM",
                               f"最外引脚跨距 {span:.3f} 超出塑封体方向尺寸 {pkg.body_w}（pitch/脚数矛盾）"))
    if pkg.thermal_pad:
        if pkg.ep_w is None or pkg.ep_l is None:
            issues.append(_err("LINT_GEOM", "thermal_pad=True 但缺 ep_w/ep_l"))
        else:
            if pkg.ep_w <= 0 or pkg.ep_l <= 0:
                issues.append(_err("LINT_GEOM", f"EP 尺寸非法: {pkg.ep_w}x{pkg.ep_l}"))
            if pkg.ep_w > pkg.body_w or pkg.ep_l > pkg.body_l:
                issues.append(_err("LINT_GEOM", f"EP({pkg.ep_w}x{pkg.ep_l}) 超出塑封体({pkg.body_w}x{pkg.body_l})"))
            if not any(p.num == n + 1 for p in pins):
                issues.append(_err("LINT_THERMAL_EP", f"有散热焊盘但缺 EP 引脚 #{n + 1}"))
    elif any(p.num == n + 1 for p in pins):
        issues.append(_err("LINT_THERMAL_EP", "存在 EP 引脚但 thermal_pad=False"))
    if chip.operating and chip.operating.vdd_min is not None and chip.operating.vdd_max is not None:
        if chip.operating.vdd_min >= chip.operating.vdd_max:
            issues.append(_err("LINT_OPERATING", f"vdd_min({chip.operating.vdd_min}) >= vdd_max({chip.operating.vdd_max})"))
    return issues


# --------------------------------------------------------------------------- 2. 符号校验
def parse_symbol(text: str) -> tuple[dict[str, dict], dict[str, dict[str, str]]]:
    """返回 (pin 图元字典, pin_id → {Pin Name, Pin Number, Pin Type})。"""
    pins: dict[str, dict] = {}
    attrs: dict[str, dict[str, str]] = {}
    for head, body in read_records(text):
        t = head.get("type")
        pid = head.get("id")
        if t == "PIN" and pid and isinstance(body, dict):
            pins[pid] = body
        elif t == "ATTR" and isinstance(body, dict) and body.get("parentId") in pins:
            par = body["parentId"]
            attrs.setdefault(par, {})[str(body.get("key", ""))] = str(body.get("value", ""))
    # PIN 记录可能出现在其 ATTR 之后（正常不会），二次遍历兜底
    for head, body in read_records(text):
        if head.get("type") == "ATTR" and isinstance(body, dict):
            par = body.get("parentId")
            if par in pins:
                attrs.setdefault(par, {})[str(body.get("key", ""))] = str(body.get("value", ""))
    return pins, attrs


def verify_symbol(chip: ChipSpec, sym_text: str) -> list[Issue]:
    issues: list[Issue] = []
    pins, attrs = parse_symbol(sym_text)
    by_num: dict[int, list[tuple[str, str]]] = {}  # num -> [(pin_id, name)]
    for pid, body in pins.items():
        a = attrs.get(pid, {})
        num_s = (a.get("Pin Number") or "").strip()
        name = a.get("Pin Name") or ""
        if not num_s.isdigit():
            issues.append(_err("SYM_NUMBER_BAD", f"Pin Number 非整数: {num_s!r}", pid))
            continue
        num = int(num_s)
        by_num.setdefault(num, []).append((pid, name))
        ln = float(body.get("length") or 0)
        rot = body.get("rotation")
        if ln <= 0:
            issues.append(_err("SYM_GEOM_BAD", f"引脚长度非法: {ln}", f"pin {num}"))
        if rot not in (0, 90, 180, 270):
            issues.append(_err("SYM_GEOM_BAD", f"引脚旋转角非法: {rot}", f"pin {num}"))
    # 重复号
    for num, lst in sorted(by_num.items()):
        if len(lst) > 1:
            issues.append(_err("SYM_DUP_NUM", f"符号中引脚号 {num} 出现 {len(lst)} 次", f"pin {num}"))
    chip_pins = {p.num: p for p in chip.pins}
    sym_nums = set(by_num)
    for num in sorted(set(chip_pins) - sym_nums):
        issues.append(_err("SYM_MISSING", f"符号缺少引脚 {num}（{chip_pins[num].name}）", f"pin {num}"))
    for num in sorted(sym_nums - set(chip_pins)):
        issues.append(_err("SYM_EXTRA", f"符号多出引脚 {num}", f"pin {num}"))
    # 名称一致性
    for num in sorted(sym_nums & set(chip_pins)):
        exp = chip_pins[num].name or str(num)
        for pid, name in by_num[num]:
            if name.strip() != exp.strip():
                issues.append(_err("SYM_NAME_MISMATCH", f"Pin Name {name!r} != 芯片卡 {exp!r}", f"pin {num}"))
    # 热点重叠 / 越界
    hotspots: dict[tuple[float, float], int] = {}
    for pid, body in pins.items():
        a = attrs.get(pid, {})
        num_s = (a.get("Pin Number") or "").strip()
        try:
            x = float(body.get("x", 0.0))
            y = float(body.get("y", 0.0))
        except (TypeError, ValueError):
            continue
        key = (round(x, 3), round(y, 3))
        if key in hotspots and num_s.isdigit() and hotspots[key] != int(num_s):
            issues.append(_err("SYM_OVERLAP", f"引脚 {num_s} 与 {hotspots[key]} 的接线热点重合于 {key}",
                               f"pin {num_s}"))
        hotspots[key] = int(num_s) if num_s.isdigit() else hotspots.get(key, -1)
    # bbox 包围所有引脚
    part_bbox = None
    for head, body in read_records(sym_text):
        if head.get("type") == "PART" and isinstance(body, dict) and "BBOX" in body:
            part_bbox = body["BBOX"]
            break
    if part_bbox and len(part_bbox) == 4:
        l, b, r, t = part_bbox
        for pid, body in pins.items():
            x, y = float(body.get("x", 0.0)), float(body.get("y", 0.0))
            if not (l - 1e-6 <= x <= r + 1e-6 and b - 1e-6 <= y <= t + 1e-6):
                a = attrs.get(pid, {})
                issues.append(_err("SYM_BBOX", f"引脚热点 ({x},{y}) 超出 PART BBOX {part_bbox}",
                                   f"pin {a.get('Pin Number', '?')}"))
    return issues


# --------------------------------------------------------------------------- 3. 封装校验
def parse_footprint(text: str) -> tuple[list[dict], list[dict]]:
    pads: list[dict] = []
    polys: list[dict] = []
    for head, body in read_records(text):
        t = head.get("type")
        if t == "PAD" and isinstance(body, dict):
            pads.append(body)
        elif t == "POLY" and isinstance(body, dict):
            polys.append(body)
    return pads, polys


def _pad_wh(pad: dict) -> tuple[float, float]:
    dp = pad.get("defaultPad") or {}
    return float(dp.get("width") or 0.0), float(dp.get("height") or 0.0)


def _rect_from_poly(poly: dict) -> tuple[float, float, float, float] | None:
    path = poly.get("path") or []
    nums = [v for v in path if isinstance(v, (int, float))]
    if len(nums) < 8:
        return None
    xs = nums[0::2]
    ys = nums[1::2]
    return (min(xs), min(ys), max(xs), max(ys))


def verify_land(chip: ChipSpec, land: LandPattern) -> list[Issue]:
    issues: list[Issue] = []
    exp_nums = {str(p.num) for p in land.pads}
    want = {str(i) for i in range(1, chip.package.pin_count + 1)}
    if chip.package.thermal_pad:
        want.add(str(chip.package.pin_count + 1))
    if exp_nums != want:
        issues.append(_err("LAND_NUMBERS", f"焊盘图形编号集合异常: 缺 {sorted(want - exp_nums)} 多 {sorted(exp_nums - want)}"))
    # 重叠/间距检查：任意两焊盘矩形不得相交（含 0.05mm 间隙）
    rects = []
    for p in land.pads:
        ex = p.h if p.angle == 90 else p.w
        ey = p.w if p.angle == 90 else p.h
        rects.append((p.num, p.x - ex / 2, p.y - ey / 2, p.x + ex / 2, p.y + ey / 2))
    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            a, b = rects[i], rects[j]
            dx = max(a[1], b[1]) - min(a[3], b[3])
            dy = max(a[2], b[2]) - min(a[4], b[4])
            if dx < 0.05 and dy < 0.05:
                issues.append(_err("LAND_OVERLAP", f"焊盘 {a[0]} 与 {b[0]} 间距不足（{max(dx, dy):.3f}mm）"))
    # 对称性：每个焊盘关于 Y 轴镜像位置应有另一焊盘（或自身在轴上）
    for p in land.pads:
        if abs(p.x) < 1e-6:
            continue
        if not any(abs(q.x + p.x) < 1e-3 and abs(q.y - p.y) < 1e-3 and
                   abs(q.w - p.w) < 1e-3 and abs(q.h - p.h) < 1e-3 for q in land.pads):
            issues.append(_err("LAND_ASYMMETRY", f"焊盘 {p.num} 关于 Y 轴无镜像配对", f"pad {p.num}"))
    # courtyard 覆盖
    l, b, r, t = land.courtyard
    bx0, by0, bx1, by1 = land.bbox
    if not (l <= bx0 - 0.05 and b <= by0 - 0.05 and r >= bx1 + 0.05 and t >= by1 + 0.05):
        issues.append(_err("LAND_COURT_COVER", f"courtyard {land.courtyard} 未覆盖焊盘外框 {land.bbox}"))
    return issues


def verify_footprint(chip: ChipSpec, fp_text: str, land: LandPattern | None = None) -> list[Issue]:
    issues: list[Issue] = []
    land = land or compute_land_pattern(chip.package)
    pads, polys = parse_footprint(fp_text)
    exp = land.pad_map()
    tol_mil = 0.05 * MIL_PER_MM  # 0.05mm
    by_num: dict[str, list[dict]] = {}
    for pad in pads:
        num = str(pad.get("num", ""))
        by_num.setdefault(num, []).append(pad)
        dp = pad.get("defaultPad") or {}
        pt = dp.get("padType")
        if pt not in ALLOWED_PAD_TYPES:
            issues.append(_err("FP_PAD_TYPE", f"padType {pt!r} 非法（客户端枚举仅 {sorted(ALLOWED_PAD_TYPES)}）", f"pad {num}"))
    for num, lst in sorted(by_num.items()):
        if len(lst) > 1:
            issues.append(_err("FP_DUP_NUM", f"焊盘号 {num} 重复 {len(lst)} 次", f"pad {num}"))
    exp_nums = set(exp)
    got_nums = set(by_num)
    for num in sorted(exp_nums - got_nums):
        code = "FP_EP_MISSING" if num == str(chip.package.pin_count + 1) else "FP_PAD_MISSING"
        issues.append(_err(code, f"缺少焊盘 {num}", f"pad {num}"))
    for num in sorted(got_nums - exp_nums):
        issues.append(_err("FP_PAD_EXTRA", f"多出焊盘 {num}", f"pad {num}"))

    for num in sorted(exp_nums & got_nums):
        lp = exp[num]
        want_w = (lp.h if lp.angle == 90 else lp.w) * MIL_PER_MM
        want_h = (lp.w if lp.angle == 90 else lp.h) * MIL_PER_MM
        want_x = lp.x * MIL_PER_MM
        want_y = lp.y * MIL_PER_MM
        for pad in by_num[num]:
            x = float(pad.get("centerX") or 0.0)
            y = float(pad.get("centerY") or 0.0)
            w, h = _pad_wh(pad)
            if abs(x - want_x) > tol_mil or abs(y - want_y) > tol_mil:
                issues.append(_err("FP_POS", f"焊盘中心 ({x:.1f},{y:.1f})mil 与期望 ({want_x:.1f},{want_y:.1f})mil 不符",
                                   f"pad {num}"))
            # 尺寸/朝向：期望焊盘的 X/Y 延伸
            dp = pad.get("defaultPad") or {}
            if abs(w - want_w) > tol_mil or abs(h - want_h) > tol_mil:
                # 区分「宽/长互换（朝向错）」与「尺寸错」
                swapped = abs(w - want_h) <= tol_mil and abs(h - want_w) <= tol_mil and abs(want_w - want_h) > 1e-6
                code = "FP_PAD_ORIENT" if swapped else "FP_PAD_SIZE"
                if lp.shape == "ROUND_RECT":
                    code = "FP_EP_SIZE"
                issues.append(_err(code,
                                   f"焊盘尺寸 {w:.1f}x{h:.1f}mil 与期望 {want_w:.1f}x{want_h:.1f}mil 不符",
                                   f"pad {num}"))
            if num == str(chip.package.pin_count + 1) and chip.package.thermal_pad:
                tp = pad.get("topPasteExpansion")
                if tp is None or float(tp) >= 0:
                    issues.append(_err("FP_EP_PASTE", f"EP 钢网开窗未收缩（topPasteExpansion={tp})", f"pad {num}"))
                if dp.get("padType") == "RECT" and float(dp.get("radius") or 0) <= 0:
                    issues.append(_err("FP_EP_RADIUS", "EP 圆角矩形 radius <= 0", f"pad {num}"))

    # 引脚间距（相邻同排焊盘中心距 == pitch）
    pitch_mil = chip.package.pitch * MIL_PER_MM
    if exp_nums <= got_nums and exp_nums:
        for num, lp in exp.items():
            for num2, lp2 in exp.items():
                if num >= num2:
                    continue
                # 预期相邻：同一行/列且相距一个 pitch
                d_exp = math.hypot(lp2.x - lp.x, lp2.y - lp.y)
                if abs(d_exp - chip.package.pitch) > 1e-3:
                    continue
                if lp2.angle != lp2.angle:
                    continue
                p1, p2 = by_num[num][0], by_num[num2][0]
                d_got = math.hypot(float(p2.get("centerX") or 0) - float(p1.get("centerX") or 0),
                                   float(p2.get("centerY") or 0) - float(p1.get("centerY") or 0))
                if abs(d_got - pitch_mil) > tol_mil:
                    issues.append(_err("FP_PITCH", f"焊盘 {num}–{num2} 中心距 {d_got:.1f}mil != pitch {pitch_mil:.1f}mil",
                                       f"pad {num}"))
                    break
            else:
                continue
            break

    # 1 脚象限：应与焊盘图形（IPC 计算）里 1 脚所在象限一致（可发现镜像/翻转/旋转）
    p1 = by_num.get("1")
    lp1 = exp.get("1")
    if p1 and lp1:
        x = float(p1[0].get("centerX") or 0.0)
        y = float(p1[0].get("centerY") or 0.0)
        bad = False
        if lp1.x < -1e-6 and not (x < 0):
            bad = True
        if lp1.x > 1e-6 and not (x > 0):
            bad = True
        if lp1.y < -1e-6 and not (y < 0):
            bad = True
        if lp1.y > 1e-6 and not (y > 0):
            bad = True
        if bad:
            issues.append(_err("FP_PIN1_QUADRANT",
                               f"1 脚焊盘 ({x:.1f},{y:.1f})mil 不在期望象限（应同号于 "
                               f"({lp1.x:.2f},{lp1.y:.2f})mm）", "pad 1"))

    # courtyard：层 48 的 poly 应覆盖焊盘外框且与其一致
    court = None
    for poly in polys:
        if poly.get("layerId") == 48:
            rect = _rect_from_poly(poly)
            if rect:
                court = rect
                break
    if court is None:
        issues.append(_err("FP_COURT_MISSING", "缺少层 48 courtyard 外形"))
    else:
        ext_x = []
        ext_y = []
        for pad in pads:
            x, y = float(pad.get("centerX") or 0.0), float(pad.get("centerY") or 0.0)
            w, h = _pad_wh(pad)
            ext_x += [x - w / 2, x + w / 2]
            ext_y += [y - h / 2, y + h / 2]
        if ext_x and (court[0] > min(ext_x) + 1e-6 or court[2] < max(ext_x) - 1e-6 or
                      court[1] > min(ext_y) + 1e-6 or court[3] < max(ext_y) - 1e-6):
            issues.append(_err("FP_COURT_BAD", f"courtyard {court} 未覆盖焊盘外框"))
        wc, hc = court[2] - court[0], court[3] - court[1]
        if wc > 4 * (max(ext_x) - min(ext_x) + 1) or hc > 4 * (max(ext_y) - min(ext_y) + 1):
            issues.append(_err("FP_COURT_BAD", f"courtyard 尺寸异常: {wc:.1f}x{hc:.1f}mil"))
    return issues


def verify_bundle(chip: ChipSpec, sym_text: str | None, fp_text: str | None,
                  land: LandPattern | None = None) -> list[Issue]:
    issues = lint_chip(chip)
    if sym_text is not None:
        issues += verify_symbol(chip, sym_text)
    if fp_text is not None:
        if land is None:
            try:
                land = compute_land_pattern(chip.package)
            except Exception as exc:  # noqa: BLE001
                issues.append(_err("LINT_GEOM", f"焊盘图形无法计算: {exc}"))
                return issues
        issues += verify_land(chip, land)
        issues += verify_footprint(chip, fp_text, land)
    return issues