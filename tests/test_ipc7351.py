"""IPC-7351B 焊盘计算器：4 个官方库实测锚点 + 结构不变量。"""
from __future__ import annotations

import pytest

from chip2lib.ipc7351 import compute_land_pattern
from chip2lib.model import ChipSpec, PackageSpec


def _pad1(chip):
    return compute_land_pattern(chip.package).pad_map()["1"]


def test_lqfp48_official_anchor(chip_map):
    p = _pad1(chip_map["ch32v203c8t6"])
    assert p.w == pytest.approx(0.270, abs=0.02)
    assert p.h == pytest.approx(1.500, abs=0.02)
    assert p.x == pytest.approx(-2.750, abs=0.02)
    assert p.y == pytest.approx(-4.250, abs=0.02)
    assert p.angle == 0


def test_sop28_official_anchor():
    pkg = PackageSpec(name="SOP-28", family="sop", pin_count=28, pitch=1.27,
                      body_w=17.9, body_l=7.5, lead_span=10.3, lead_width=0.4, lead_length=1.27)
    p = compute_land_pattern(pkg).pad_map()["1"]
    assert p.w == pytest.approx(0.630, abs=0.02)
    assert p.h == pytest.approx(1.615, abs=0.02)
    assert abs(p.y) == pytest.approx(4.958, abs=0.02)


def test_sot235_official_anchor(chip_map):
    p = _pad1(chip_map["me6211c33m5g-n"])
    assert p.w == pytest.approx(0.490, abs=0.02)
    assert p.h == pytest.approx(1.157, abs=0.02)
    assert abs(p.y) == pytest.approx(1.154, abs=0.02)


def test_qfn24_official_anchor(chip_map):
    p = _pad1(chip_map["mpu6050"])
    assert p.w == pytest.approx(0.280, abs=0.02)
    assert p.h == pytest.approx(0.800, abs=0.02)
    assert abs(p.x) == pytest.approx(2.000, abs=0.02)
    assert p.angle == 90


def test_all_chips_land_pattern_counts_and_ep(chips):
    for c in chips:
        lp = compute_land_pattern(c.package)
        assert len(lp.pads) == len(c.pins), c.mpn
        nums = sorted(int(p.num) for p in lp.pads)
        assert nums == list(range(1, len(c.pins) + 1)), c.mpn
        ep = lp.pad_map().get(str(c.package.pin_count + 1))
        if c.package.thermal_pad:
            assert ep is not None and ep.shape == "ROUND_RECT"
            assert ep.w == pytest.approx(c.package.ep_w, abs=0.01)
            assert ep.h == pytest.approx(c.package.ep_l, abs=0.01)
            assert ep.paste_expansion is not None and ep.paste_expansion < 0
        else:
            assert ep is None
        # 焊盘互不重叠（含 EP 在内的矩形两两不相交，容差 0.002mm）
        rects = []
        for p in lp.pads:
            if p.shape == "ROUND_RECT":
                x0, x1 = p.x - p.w / 2, p.x + p.w / 2
                y0, y1 = p.y - p.h / 2, p.y + p.h / 2
            elif p.angle == 0:
                x0, x1 = p.x - p.w / 2, p.x + p.w / 2
                y0, y1 = p.y - p.h / 2, p.y + p.h / 2
            else:
                x0, x1 = p.x - p.h / 2, p.x + p.h / 2
                y0, y1 = p.y - p.w / 2, p.y + p.w / 2
            rects.append((p.num, x0, y0, x1, y1))
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                na, ax0, ay0, ax1, ay1 = rects[i]
                nb, bx0, by0, bx1, by1 = rects[j]
                ox = min(ax1, bx1) - max(ax0, bx0)
                oy = min(ay1, by1) - max(ay0, by0)
                assert not (ox > 0.002 and oy > 0.002), (c.mpn, na, nb, ox, oy)
        # courtyard 必须包住所有焊盘
        cl, cb, cr, ct = lp.courtyard
        x0, y0, x1, y1 = lp.bbox
        assert cl <= x0 + 0.01 and cb <= y0 + 0.01 and cr >= x1 - 0.01 and ct >= y1 - 0.01, c.mpn


def test_dfns_vertical_columns(chip_map):
    lp = compute_land_pattern(chip_map["w25q64jvzpiq"].package)
    p = lp.pad_map()
    # WSON-8：左右两列沿 Y 排布，长边沿 X；pin1 在左上，逆时针编号
    for n in (1, 2, 3, 4):
        assert p[str(n)].angle == 90 and p[str(n)].x == pytest.approx(-2.75, abs=0.03)
        assert p[str(n)].y == pytest.approx(1.905 - (n - 1) * 1.27, abs=0.03)
    for n in (5, 6, 7, 8):
        assert p[str(n)].angle == 90 and p[str(n)].x == pytest.approx(2.75, abs=0.03)
        assert p[str(n)].y == pytest.approx(-1.905 + (n - 5) * 1.27, abs=0.03)
    assert p["1"].w == pytest.approx(0.5715, abs=0.01) and p["1"].h == pytest.approx(0.8, abs=0.01)