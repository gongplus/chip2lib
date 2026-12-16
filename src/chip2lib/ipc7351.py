"""IPC-7351B 风格焊盘图形计算器（Chip2Lib）。

所有尺寸单位 mm（输出再由 ``footprint.py`` 转 mil）。每一族的系数都以嘉立创 EDA
官方库（立创商城系统库）实测封装为锚点校准：

=================  ============================================================
族系                官方锚点（实测 pad，单位 mm）
=================  ============================================================
qfp / LQFP-48       OVAL 0.270 x 1.500，中心距 4.250 → 外缘 = LS/2 + 0.50，内缘 = W/2
qfn / QFN-24        RECT/OVAL 0.280 x 0.800，中心距 2.000 → 内/外缘 = W/2 ∓ 0.40
sop / SOP-28        OVAL 0.630 x 1.615，中心距 4.958 → 外缘 = LS/2 + 0.616，内缘 = W/2 + 0.40
sot23 / SOT-23-5    RECT 0.490 x 1.157，中心距 1.154 → 外缘 = LS/2 + 0.332，内缘 = W/2 - 0.275
=================  ============================================================

（sot223 / dfn 无公开锚点，按同一“趾/跟延伸量”思路给出命名参数。）
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .model import PackageSpec

# 密度等级对焊盘外延量的缩放（A=最宽松/最大焊盘，B=标称，C=高密度最小）
DENSITY_SCALE = {"A": 1.15, "B": 1.0, "C": 0.85}


@dataclass
class Pad:
    num: str
    x: float  # mm
    y: float  # mm
    w: float  # 切向短边 mm
    h: float  # 径向长边 mm
    angle: int = 0  # 0: 长边沿 Y；90: 长边沿 X
    shape: str = "OVAL"  # OVAL | RECT | ROUND_RECT
    radius: float = 0.0
    paste_expansion: float | None = None  # mm，负值=缩小钢网开窗


@dataclass
class LandPattern:
    family: str
    title: str
    pads: list[Pad]
    body_w: float
    body_l: float
    courtyard: tuple[float, float, float, float]  # (left, bottom, right, top) mm
    silk_lines: list[tuple[float, float, float, float]] = field(default_factory=list)
    silk_dot: tuple[float, float, float] | None = None  # (x, y, r) mm
    assembly_dot: tuple[float, float, float] | None = None
    reference: str = ""

    def pad_map(self) -> dict[str, Pad]:
        return {p.num: p for p in self.pads}

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        xs0 = min(p.x - (p.h if p.angle == 90 else p.w) / 2 for p in self.pads)
        xs1 = max(p.x + (p.h if p.angle == 90 else p.w) / 2 for p in self.pads)
        ys0 = min(p.y - (p.w if p.angle == 90 else p.h) / 2 for p in self.pads)
        ys1 = max(p.y + (p.w if p.angle == 90 else p.h) / 2 for p in self.pads)
        return (xs0, ys0, xs1, ys1)


def _r(x: float) -> float:
    return round(x + 0.0, 4)


def _gullwing(pkg: PackageSpec, *, w_factor: float, toe_ext: float, body_inset: float,
              across: float, pad_h_max: float | None = None) -> tuple[float, float, float]:
    """返回 (pad_w, pad_len, center_offset) —— 单侧鸥翼焊盘。across=跨行体宽（行距方向）。"""
    s = DENSITY_SCALE.get(pkg.density, 1.0)
    if pkg.lead_span is None:
        raise ValueError(f"{pkg.name}: {pkg.family} 封装需要 lead_span（引脚端到端跨度）")
    pad_w = w_factor * pkg.pitch
    if pad_h_max is not None:
        pad_w = min(pad_w, pad_h_max)
    inner = across / 2.0 + body_inset * s
    outer = pkg.lead_span / 2.0 + toe_ext * s
    pad_len = outer - inner
    if pad_len <= 0:
        raise ValueError(f"{pkg.name}: lead_span({pkg.lead_span}) 与体宽({across}) 矛盾，无法形成焊盘")
    return _r(pad_w), _r(pad_len), _r((outer + inner) / 2.0)


def compute_land_pattern(pkg: PackageSpec) -> LandPattern:
    fam = pkg.family
    n = pkg.pin_count
    if fam == "qfp":
        pad_w, pad_len, off = _gullwing(pkg, w_factor=0.54, toe_ext=0.50, body_inset=0.0, across=pkg.body_w)
        return _quad(pkg, pad_w, pad_len, off, off, shape="OVAL",
                     ref="LQFP-48_L7.0-W7.0-P0.50-LS9.0-BL：0.270x1.500 @4.250")
    if fam == "sop":
        pad_w, pad_len, off = _gullwing(pkg, w_factor=0.496, toe_ext=0.616, body_inset=0.40, across=pkg.body_l)
        return _dual(pkg, pad_w, pad_len, off, shape="OVAL",
                     ref="SOP-28_L17.9-W7.5-P1.27-LS10.3-BL：0.630x1.615 @4.958")
    if fam == "sot23":
        pad_w, pad_len, off = _gullwing(pkg, w_factor=0.516, toe_ext=0.332, body_inset=-0.275, across=pkg.body_l)
        if n not in (3, 5, 6, 8):
            raise ValueError(f"{pkg.name}: 不支持的 SOT-23 引脚数 {n}")
        lp = _dual(pkg, pad_w, pad_len, off, shape="RECT", top_spread_to_outer=True,
                   ref="SOT-23-5_L3.0-W1.7-P0.95-LS2.8-BL：0.490x1.157 @1.154")
        # 官方库 SOT-23-5 的第 4/5 脚比第 1~3 脚略长 0.018mm（历史遗留），这里统一取平均
        return lp
    if fam == "sot223":
        pad_w, pad_len, off = _gullwing(pkg, w_factor=0.54, toe_ext=0.45, body_inset=0.05,
                                        across=pkg.body_l, pad_h_max=1.0)
        pads: list[Pad] = []
        for i in range(3):
            pads.append(Pad("1" if i == 0 else "2" if i == 1 else "3", _r((i - 1) * pkg.pitch), _r(-off),
                            pad_w, pad_len, angle=0, shape="RECT"))
        # 散热耳（TAB）与 1~3 脚对侧居中
        tab_w = _r(min(3.2, pkg.body_w * 0.46))
        pads.append(Pad("4", 0.0, _r(off), tab_w, pad_len, angle=0, shape="RECT"))
        return _finish(pkg, pads, ref="SOT-223 3+tab（无官方锚点，按鸥翼延伸量推导）")
    if fam in ("qfn", "dfn"):
        s = DENSITY_SCALE.get(pkg.density, 1.0)
        pad_w = _r(0.56 * pkg.pitch)
        if pkg.lead_width:
            pad_w = _r(min(pad_w, max(0.45 * pkg.pitch, pkg.lead_width + 0.16)))
        if fam == "qfn":
            pad_len = _r(0.80 * s)
            # QFN 顶视 pin1 在左上角，逆时针编号：左列上→下、底排左→右、右列下→上、顶排右→左
            lp = _quad(pkg, pad_w, pad_len, None, None, shape="RECT", ep=True, start="left",
                       ref="QFN-24_L4.0-W4.0-P0.50-BL-EP2.7：0.280x0.800 @2.000")
            return lp
        # dfn（WSON/UDFN 等 SON 类）：两条纵列（左右），沿 Y 方向排布，长边沿 X
        return _dual_vertical(pkg, pad_w, pad_len=_r((pkg.lead_length or 0.5) + 0.20 * s),
                              ref="DFN/WSON 按体缘延伸 +0.05/趾 0.20 推导（WSON-8 6x5: pad 0.56x0.80 @ x=±2.75）")
    raise ValueError(f"不支持的封装族: {fam}")


def _ep_pad(pkg: PackageSpec, paste_shrink: float = 0.10) -> Pad | None:
    if not pkg.thermal_pad or pkg.ep_w is None or pkg.ep_l is None:
        return None
    return Pad(str(pkg.pin_count + 1), 0.0, 0.0, _r(pkg.ep_w), _r(pkg.ep_l), angle=0,
               shape="ROUND_RECT", radius=_r(min(pkg.ep_w, pkg.ep_l) * 0.08),
               paste_expansion=_r(-paste_shrink))


def _silk_for(pkg: PackageSpec, pads: list[Pad]) -> tuple[list[tuple[float, float, float, float]], tuple[float, float, float]]:
    """简单丝印：塑封体四角短线 + 1 脚圆点。"""
    hw, hl = pkg.body_w / 2.0, pkg.body_l / 2.0
    lines = [(-hw, hl, hw, hl), (hw, hl, hw, -hl), (hw, -hl, -hw, -hl), (-hw, -hl, -hw, hl)]
    p1 = next((p for p in pads if p.num == "1"), pads[0])
    # 1 脚点：本体角内侧
    sx = -hw + 0.45 if p1.x <= 0 else hw - 0.45
    sy = -hl + 0.45 if p1.y <= 0 else hl - 0.45
    return [(_r(a), _r(b), _r(c), _r(d)) for a, b, c, d in lines], (_r(sx), _r(sy), 0.15)


def _finish(pkg: PackageSpec, pads: list[Pad], ref: str, *, ep: bool = False) -> LandPattern:
    if ep:
        e = _ep_pad(pkg)
        if e is not None:
            pads.append(e)
    lines, dot = _silk_for(pkg, pads)
    lp = LandPattern(pkg.family, pkg.name, pads, pkg.body_w, pkg.body_l,
                     (0.0, 0.0, 0.0, 0.0), lines, dot, None, ref)
    l, b, r, t = lp.bbox
    lp.courtyard = (_r(l - 0.25), _r(b - 0.25), _r(r + 0.25), _r(t + 0.25))
    p1 = next(p for p in pads if p.num == "1")
    lp.assembly_dot = (_r(p1.x), _r(p1.y), 0.15)
    return lp


def _quad(pkg: PackageSpec, pad_w: float, pad_len: float, off_x: float | None, off_y: float | None, *,
          shape: str, ep: bool = False, ref: str = "", start: str = "bottom") -> LandPattern:
    n = pkg.pin_count
    if n % 4 != 0:
        raise ValueError(f"{pkg.name}: 四边封装 pin_count 需为 4 的倍数（当前 {n}）")
    k = n // 4
    if off_x is None:  # qfn：按体宽给中心距
        off_x = _r(pkg.body_w / 2.0 + (0.40 - pad_len / 2.0))
        off_y = _r(pkg.body_l / 2.0 + (0.40 - pad_len / 2.0))
    span_x = (k - 1) * pkg.pitch
    span_y = (k - 1) * pkg.pitch
    pads: list[Pad] = []
    num = 1
    # w=切向短边、h=径向长边；底/顶边径向为 Y → angle=0；左右列径向为 X → angle=90
    if start == "bottom":
        # QFP（官方 LQFP-48 锚点）：pin1 在左下角，底排左→右、右列下→上、顶排右→左、左列上→下
        for i in range(k):
            pads.append(Pad(str(num), _r(-span_x / 2 + i * pkg.pitch), _r(-off_y), pad_w, pad_len, 0, shape))
            num += 1
        for i in range(k):
            pads.append(Pad(str(num), _r(off_x), _r(-span_y / 2 + i * pkg.pitch), pad_w, pad_len, 90, shape))
            num += 1
        for i in range(k):
            pads.append(Pad(str(num), _r(span_x / 2 - i * pkg.pitch), _r(off_y), pad_w, pad_len, 0, shape))
            num += 1
        for i in range(k):
            pads.append(Pad(str(num), _r(-off_x), _r(span_y / 2 - i * pkg.pitch), pad_w, pad_len, 90, shape))
            num += 1
    else:
        # QFN（顶视 pin1 在左上角）：左列上→下、底排左→右、右列下→上、顶排右→左
        for i in range(k):
            pads.append(Pad(str(num), _r(-off_x), _r(span_y / 2 - i * pkg.pitch), pad_w, pad_len, 90, shape))
            num += 1
        for i in range(k):
            pads.append(Pad(str(num), _r(-span_x / 2 + i * pkg.pitch), _r(-off_y), pad_w, pad_len, 0, shape))
            num += 1
        for i in range(k):
            pads.append(Pad(str(num), _r(off_x), _r(-span_y / 2 + i * pkg.pitch), pad_w, pad_len, 90, shape))
            num += 1
        for i in range(k):
            pads.append(Pad(str(num), _r(span_x / 2 - i * pkg.pitch), _r(off_y), pad_w, pad_len, 0, shape))
            num += 1
    return _finish(pkg, pads, ref, ep=ep)


def _dual_vertical(pkg: PackageSpec, pad_w: float, *, pad_len: float, ref: str = "",
                   ep: bool = True) -> LandPattern:
    """两列纵排（SON/DFN/WSON）：左右两列沿 Y 排布，长边沿 X；pin1 左上角，逆时针编号。"""
    n = pkg.pin_count
    if n % 2 != 0:
        raise ValueError(f"{pkg.name}: DFN/SON 封装 pin_count 需为偶数（当前 {n}）")
    k = n // 2
    L = pkg.lead_length or 0.5
    off_x = _r(pkg.body_w / 2.0 - L / 2.0 + 0.05)
    span = (k - 1) * pkg.pitch
    pads: list[Pad] = []
    num = 1
    for i in range(k):  # 左列：上 → 下
        pads.append(Pad(str(num), _r(-off_x), _r(span / 2 - i * pkg.pitch), pad_w, pad_len, 90, "RECT"))
        num += 1
    for i in range(k):  # 右列：下 → 上
        pads.append(Pad(str(num), _r(off_x), _r(-span / 2 + i * pkg.pitch), pad_w, pad_len, 90, "RECT"))
        num += 1
    return _finish(pkg, pads, ref, ep=ep)


def _dual(pkg: PackageSpec, pad_w: float, pad_len: float, off_y: float, *, shape: str,
          top_spread_to_outer: bool = False, ep: bool = False, ref: str = "") -> LandPattern:
    n = pkg.pin_count
    nb = (n + 1) // 2  # 底排
    nt = n - nb  # 顶排
    pads: list[Pad] = []
    xs_b = [(-(nb - 1) / 2 + i) * pkg.pitch for i in range(nb)]
    for i, x in enumerate(xs_b):
        pads.append(Pad(str(i + 1), _r(x), _r(-off_y), pad_w, pad_len, 0, shape))
    if top_spread_to_outer:
        if nt == 1:
            xs_t = [0.0]
        elif nb > 1:
            lo, hi = xs_b[0], xs_b[-1]
            xs_t = [lo + (hi - lo) * i / (nt - 1) for i in range(nt)][::-1]  # 右 → 左
        else:
            xs_t = [0.0]
    else:
        xs_t = [((nt - 1) / 2 - i) * pkg.pitch for i in range(nt)]  # 右 → 左
    for i, x in enumerate(xs_t):
        pads.append(Pad(str(nb + 1 + i), _r(x), _r(off_y), pad_w, pad_len, 0, shape))
    return _finish(pkg, pads, ref, ep=ep)