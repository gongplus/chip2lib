"""与官方参考工程（四层板徽章）逐项对拍：符号引脚名与 LQFP-48 焊盘几何。"""
from __future__ import annotations

from pathlib import Path

from chip2lib.official import compare_footprint, compare_symbol, official_vs_chip, split_docs, symbol_pins
from chip2lib.model import ChipSpec


def test_official_symbol_and_footprint_match(root):
    rep = official_vs_chip(root, "ch32v203c8t6")
    sym = rep["symbol"]
    assert sym["official_pins"] == 48 and sym["ours_pins"] == 48
    assert sym["pin_count_match"] is True
    assert sym["name_exact"] == 26
    assert sym["primary_name_match"] == 46
    assert sym["primary_name_match_pct"] >= 95.0
    # 仅有的 2 处差异：官方写 VDD_VIO，我们按手册写 VDD_IO
    diff = {m["pin"]: m for m in sym["mismatches"]}
    assert set(diff) == {24, 48}, diff
    assert "VDD_IO" in diff[24]["chip2lib"] and "VDD_VIO" in diff[24]["official"]

    fp = rep["footprint"]
    assert fp["official_pads"] == 48 and fp["ours_pads"] == 48
    assert fp["pad_count_match"] is True
    assert fp["common"] == 48
    assert fp["center_max_delta_mm"] <= 0.01
    assert fp["size_x_max_delta_mm"] <= 0.01
    assert fp["size_y_max_delta_mm"] <= 0.01
    assert fp["uuid"] == "f3115d51c8c57bba"


def test_compare_symbol_primary_name_aliases():
    chip = ChipSpec.model_validate({
        "mpn": "T", "package": {"name": "LQFP-4", "family": "qfp", "pin_count": 4, "pitch": 0.5,
                                "body_w": 2, "body_l": 2, "lead_span": 3},
        "pins": [
            {"num": 1, "name": "PA0", "type": "bidirectional"},
            {"num": 2, "name": "VDD_IO_1", "type": "power_in"},
            {"num": 3, "name": "NRST", "type": "input"},
            {"num": 4, "name": "VSS", "type": "power_in"},
        ],
    })
    off = {1: {"name": "PA0/USART2_TX", "num": 1},
           2: {"name": "VDD_VIO_1", "num": 2},
           3: {"name": "NRST", "num": 3},
           4: {"name": "VSS/EP", "num": 4}}
    r = compare_symbol(off, chip)
    assert r["pin_count_match"] and r["common"] == 4
    assert r["name_exact"] == 1
    assert r["primary_name_match"] == 3
    assert len(r["mismatches"]) == 1 and r["mismatches"][0]["pin"] == 2


def test_compare_footprint_detects_shift():
    from chip2lib.ipc7351 import compute_land_pattern

    chip = ChipSpec.from_yaml(Path(__file__).resolve().parents[1] / "chips" / "ch32v203c8t6.yaml")
    land = compute_land_pattern(chip.package)
    off = {}
    for p in land.pads:
        (ow, oh) = (p.w, p.h) if p.angle == 0 else (p.h, p.w)
        off[str(p.num)] = {"x_mm": p.x + 0.05, "y_mm": p.y, "w_mm": ow, "h_mm": oh}
    r = compare_footprint(off, chip)
    assert r["pad_count_match"] and r["common"] == 48
    assert abs(r["center_max_delta_mm"] - 0.05) < 1e-3
    assert r["size_x_max_delta_mm"] == 0.0


def test_split_docs_finds_embedded(cls=None):
    text = (
        '{"type":"DOCHEAD","ticket":1}||{"docType":"SYMBOL","uuid":"aa","title":"X"}\n'
        '{"type":"ATTR","id":"1"}||{"value":"y"}\n'
    )
    docs = split_docs(text)
    assert len(docs) == 1 and docs[0][0]["docType"] == "SYMBOL" and docs[0][0]["uuid"] == "aa"
    pins = symbol_pins(
        '{"type":"PIN","id":"p1"}||{"x":0,"y":0,"rotation":0}\n'
        '{"type":"ATTR","id":"a1"}||{"parentId":"p1","key":"Pin Number","value":"1"}\n'
        '{"type":"ATTR","id":"a2"}||{"parentId":"p1","key":"Pin Name","value":"VDD"}\n'
    )
    assert set(pins) == {1}
    assert pins[1]["name"] == "VDD" and pins[1]["x"] == 0