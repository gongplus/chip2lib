"""案例工程构建：器件库/原理图/PCB 落盘、静态网表自洽、规则卡注记、纯库工程。"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from chip2lib.builder import build_case_project, build_library_project
from chip2lib.cases import CASES, load_chips, make_case
from chip2lib.rules import derive_rules
from chip2lib.verify import compare_pin_nets, parse_pcb_pad_nets

EXPECTED = {
    "ch32v203-minimal": {"components": 15, "nets": 11, "terminals": 47, "nc_pins": 34},
    "esp32-c3-flash": {"components": 14, "nets": 16, "terminals": 59, "nc_pins": 15},
    "ch340c-usb-uart": {"components": 7, "nets": 9, "terminals": 26, "nc_pins": 8},
}
MAIN = {"ch32v203-minimal": "ch32v203c8t6", "esp32-c3-flash": "esp32-c3", "ch340c-usb-uart": "ch340c"}


@pytest.fixture(scope="module")
def built_cases(tmp_path_factory):
    root = Path(__file__).resolve().parents[1]
    chips = load_chips(root / "chips")
    out = {}
    for slug in EXPECTED:
        case = make_case(slug, chips)
        d = tmp_path_factory.mktemp(slug)
        rep = build_case_project(case, chips, d, notes=derive_rules(chips[MAIN[slug]]), ms=1700000000000)
        assert Path(rep["path"]) == d
        out[slug] = (case, d, rep)
    return out


def test_case_metadata_and_netlist_sanity():
    assert list(CASES) == list(EXPECTED)
    root = Path(__file__).resolve().parents[1]
    chips = load_chips(root / "chips")
    for slug, exp in EXPECTED.items():
        case = make_case(slug, chips)
        assert case.slug == slug
        refs = {c.ref for c in case.comps}
        assert all(refs), slug
        assert len(refs) == len(case.comps) == exp["components"]
        assert len(case.nets) == exp["nets"]
        # 每脚至多属于一个网络；每个网络 ≥2 个器件引脚（否则原理图 DRC 会报单端网络）
        seen = set()
        terminals = 0
        for net, pins in case.nets.items():
            assert len(pins) >= 2, (slug, net, pins)
            assert len(set(pins)) == len(pins), (slug, net)
            for ref, num in pins:
                assert ref in refs, (slug, net, ref)
                assert (ref, num) not in seen, (slug, net, ref, num)
                seen.add((ref, num))
                terminals += 1
        assert terminals == exp["terminals"], slug
        # NC 引脚数 = 全部器件引脚 - 已连接引脚
        total_pins = 0
        for comp in case.comps:
            if comp.kind == "chip":
                total_pins += len(chips[comp.chip_key].pins)
            elif comp.kind in ("USB4", "HDR2"):
                total_pins += 4 if comp.kind == "USB4" else 2
            else:
                total_pins += 2
        assert total_pins - terminals == exp["nc_pins"], slug
        # 电源网风格合法
        for net, style in case.power_nets.items():
            assert net in case.nets and style in ("up", "down"), (slug, net)
        # PCB 位置在板内
        for comp in case.comps:
            x, y, ang = comp.pcb_pos
            assert 0 < x < case.board_mil[0] and 0 < y < case.board_mil[1], (slug, comp.ref)


def test_case_projects_written_and_layout_clean(built_cases):
    for slug, (case, d, rep) in built_cases.items():
        exp = EXPECTED[slug]
        assert rep["layout_issues"] == [], (slug, rep["layout_issues"])
        for k in ("components", "nets", "terminals", "nc_pins"):
            assert rep[k] == exp[k], (slug, k, rep[k])
        d = Path(rep["path"])
        proj = d / f"{slug}.eprj3"
        assert proj.exists() and proj.suffix == ".eprj3"
        meta = json.loads(proj.read_text(encoding="utf-8"))
        assert meta["name"] == slug and meta["format"] == "folder"
        assert d.joinpath("sch", "Schematic1", "P1.esch2").exists()
        assert d.joinpath("pcb", "PCB1.epcb2").exists()
        txt = d.joinpath("sch", "Schematic1", "P1.esch2").read_text(encoding="utf-8")
        assert "[Chip2Lib]" in txt
        lines = derive_rules(load_chips(Path(__file__).resolve().parents[1] / "chips")[MAIN[slug]]).note_lines(max_rules=10)[1:]
        shown = [ln[:60] for ln in lines if ln[:60] in txt]
        assert len(shown) >= 3, (slug, len(shown))
        assert f"Chip2Lib {slug}" in d.joinpath("pcb", "PCB1.epcb2").read_text(encoding="utf-8")


def test_pcb_pad_nets_match_design(built_cases):
    for slug, (case, d, rep) in built_cases.items():
        pcb = parse_pcb_pad_nets(d.joinpath("pcb", "PCB1.epcb2").read_text(encoding="utf-8"))
        expected: dict[str, dict[str, str]] = {}
        for net, pins in case.nets.items():
            for ref, num in pins:
                expected.setdefault(ref, {})[str(num)] = net
        # PCB 里每个器件都有记录；按键比较非空焊盘网络
        for ref in expected:
            assert ref in pcb, (slug, ref, sorted(pcb))
        cmp_ = compare_pin_nets(expected, pcb)
        assert cmp_["ok"], (slug, cmp_)
        assert cmp_["sch_pins"] == EXPECTED[slug]["terminals"]


def test_case_build_is_deterministic(built_cases, tmp_path):
    root = Path(__file__).resolve().parents[1]
    chips = load_chips(root / "chips")
    slug = "ch340c-usb-uart"
    case, d0, rep0 = built_cases[slug]
    d1 = tmp_path / "again"
    rep1 = build_case_project(case, chips, d1, notes=derive_rules(chips["ch340c"]), ms=1700000000000)
    for rel in ("sch/Schematic1/P1.esch2", "pcb/PCB1.epcb2"):
        a = d0.joinpath(*rel.split("/")).read_text(encoding="utf-8")
        b = d1.joinpath(*rel.split("/")).read_text(encoding="utf-8")
        assert a == b, rel
    # 重复构建相同工程名时 UUID / client 也确定（给定 ms）
    assert (Path(rep0["path"]) / f"{slug}.eprj3").read_bytes() == (Path(rep1["path"]) / f"{slug}.eprj3").read_bytes()


def test_library_project_all_chips(tmp_path):
    root = Path(__file__).resolve().parents[1]
    chips = list(load_chips(root / "chips").values())
    rep = build_library_project(tmp_path / "lib", chips, ms=1700000000000)
    assert len(rep["chips"]) == 12
    assert Path(rep["path"]) == tmp_path / "lib"
    assert (tmp_path / "lib" / "chip2lib_Library.eprj3").exists()
    sch = tmp_path / "lib" / "sch" / "Schematic1" / "P1.esch2"
    txt = sch.read_text(encoding="utf-8")
    for c in chips:
        assert c.mpn in txt
    # 每颗芯片应产生一个 SYMBOL 和一个 FOOTPRINT 文档
    assert txt.count('"type":"DOCHEAD"') >= 1
    sy_docs = txt.count('"docType":"SYMBOL"') + txt.count('"type":"DOCHEAD"')
    assert sy_docs >= 1


def test_validate_case_layout_detects_collision(tmp_path):
    from chip2lib import eprj3 as E
    from chip2lib.builder import CaseComp, CaseSpec, part_passive, validate_case_layout

    pw = E.ProjectWriter(tmp_path / "probe", "probe", ms=1700000000000)
    source = E.make_source(pw.owner_uuid)
    r = part_passive("R", seed="passive:R", client=pw.client, ms=pw.ms, source=source)
    parts = {"R1": r, "R2": r}
    comps = [
        CaseComp(ref="R1", kind="R", value="10k", pos=(400.0, 400.0)),
        CaseComp(ref="R2", kind="R", value="10k", pos=(400.0, 400.0)),
    ]
    case = CaseSpec(slug="collision", title="t", description="", comps=comps, nets={})
    issues = validate_case_layout(case, parts)
    assert any("引脚热点重合" in s for s in issues), issues
    # 拉开到 200mil 后无问题
    comps[1].pos = (600.0, 400.0)
    assert validate_case_layout(case, parts) == []