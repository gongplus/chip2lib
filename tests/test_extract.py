"""手册抽取：12 颗芯片 PDF 可复现、8 颗确定性表格逐脚全等、脚注噪声清洗。"""
from __future__ import annotations

import hashlib

import pytest

from chip2lib.extract.pipeline import add_ep_pin, clean_desc, clean_pin_name, make_pin_defs, run_extract


def _sha(path):
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def test_datasheet_hashes_and_citations(root, chips):
    assert len(chips) == 12
    for c in chips:
        ds = root / c.datasheet.file
        assert ds.exists(), c.mpn
        assert _sha(ds) == c.datasheet.sha256, c.mpn
        assert len(c.pins) >= 3
        for p in c.pins:
            assert p.cite is not None and p.cite.page >= 1, (c.mpn, p.num)
            assert p.cite.bbox or p.cite.quote, (c.mpn, p.num)


def test_table_extraction_exact_for_deterministic_chips(root, chips):
    det = [c for c in chips if str(c.extracted_by).startswith("rules+tables")]
    assert len(det) >= 8
    for c in det:
        res = run_extract(root / c.datasheet.file, package_hint=c.package.name, mpn_hint=c.mpn,
                          expected_count=c.package.pin_count, use_llm=False)
        assert res.method == "tables", c.mpn
        pins = add_ep_pin(make_pin_defs(res.pins), c.package)
        got = {p.num: p for p in pins}
        saved = {p.num: p for p in c.pins}
        assert set(got) == set(saved), c.mpn
        for n in saved:
            assert got[n].name == saved[n].name, (c.mpn, n, got[n].name, saved[n].name)
            assert got[n].type == saved[n].type, (c.mpn, n, got[n].type, saved[n].type)


def test_esp32c3_pin18_footnote_cleaned(root):
    from chip2lib.cases import load_chips
    esp = load_chips(root / "chips")["esp32-c3"]
    p18 = esp.pin_by_num()[18]
    assert p18.name == "VDD_SPI"
    for p in esp.pins:
        assert "9 VDD_SPI" not in p.name
        assert not (p.name[:1].isdigit() and " " in p.name)


def test_clean_pin_name_rules():
    assert clean_pin_name("9 VDD_SPI 10") == "VDD_SPI"
    assert clean_pin_name("VDD_IO_1 VDD_") == "VDD_IO_1"
    assert clean_pin_name("VSS_1 VSS") == "VSS_1"
    assert clean_pin_name("PA0(4)") == "PA0"
    assert clean_pin_name("IO") == "IO"
    assert clean_desc("-VBAT --") == "VBAT"
    assert clean_desc("---VSS_4") == "VSS_4"
    assert clean_desc("-") == ""


def test_ch32_power_pin_types(chip_map):
    ch32 = chip_map["ch32v203c8t6"]
    for name in ("VDD_IO_1", "VDD_IO_3", "VSS_1", "VSS_2", "VSS_3", "VBAT", "VDDA", "VSSA"):
        hits = [p for p in ch32.pins if p.name == name]
        assert len(hits) == 1, name
        assert hits[0].type == "power_in", name
    # 不应残留破折号噪声
    for p in ch32.pins:
        assert not p.desc.startswith("-"), (p.num, p.desc)
        assert " VDD_" not in p.name and not p.name.endswith(" VSS")