"""无头验证报告解析器：网表归一化、设计网表比对、PCB 焊盘网解析、报告汇总。"""
from __future__ import annotations

from chip2lib.verify import (
    compare_design_nets,
    compare_pin_nets,
    drc_errors,
    parse_netlist,
    parse_pcb_pad_nets,
    summarize_report,
)


def test_parse_netlist_lceda_shape():
    raw = {
        "components": {
            "gge1": {"props": {"Designator": "U1"},
                     "pinInfoMap": {"1": {"number": "1", "net": "3V3"},
                                    "2": {"number": "2", "net": "GND"},
                                    "3": {"number": "3", "net": ""}}},
            "gge2": {"props": {"Designator": "J1"},
                     "pinInfoMap": [{"number": 1, "net": "VBUS"}, {"number": 2, "net": "GND"}]},
        }
    }
    nl = parse_netlist(raw)
    assert nl["U1"] == {"1": "3V3", "2": "GND", "3": ""}
    assert nl["J1"] == {"1": "VBUS", "2": "GND"}
    assert parse_netlist(None) == {}
    assert parse_netlist({"components": []}) == {}


def test_compare_design_nets_ok_and_diff():
    expected = {"3V3": [("U1", 1), ("C1", 1)], "GND": [("U1", 2), ("C1", 2)]}
    good = {"U1": {"1": "3V3", "2": "GND", "3": ""}, "C1": {"1": "3V3", "2": "GND"}}
    r = compare_design_nets(good, expected)
    assert r["ok"] and r["expected_pins"] == 4 and r["actual_pins"] == 4
    # 错网
    bad = {"U1": {"1": "VBUS", "2": "GND"}, "C1": {"1": "3V3", "2": "GND"}}
    r2 = compare_design_nets(bad, expected)
    assert not r2["ok"] and r2["wrong_pins"] == 1 and r2["wrong"][0][:3] == ("U1", "1", "3V3")
    # 缺失
    r3 = compare_design_nets({"U1": {"1": "3V3", "2": "GND"}}, expected)
    assert not r3["ok"] and len(r3["missing"]) == 2
    # 多余
    r4 = compare_design_nets({**good, "R9": {"1": "X"}}, expected)
    assert not r4["ok"] and r4["extra"] == [("R9", "1", "X")]


def test_parse_pcb_pad_nets_synthetic():
    lines = [
        '{"type":"DOCHEAD"}||{"docType":"PCB"}|',
        '{"type":"COMPONENT","id":"c1"}||{"x":0}|',
        '{"type":"ATTR","id":"a1"}||{"parentId":"c1","key":"Designator","value":"U1"}|',
        '{"type":"PAD_NET","id":"[\\"PAD_NET\\",\\"c1\\",\\"1\\",\\"e9\\"]"}||{"padNet":"3V3"}|',
        '{"type":"PAD_NET","id":"[\\"PAD_NET\\",\\"c1\\",\\"2\\",\\"e10\\"]"}||{"padNet":"GND"}|',
    ]
    pcb = parse_pcb_pad_nets("\n".join(lines) + "\n")
    assert pcb == {"U1": {"1": "3V3", "2": "GND"}}
    assert parse_pcb_pad_nets("") == {}


def test_compare_pin_nets():
    sch = {"U1": {"1": "3V3", "2": "GND", "3": ""}}
    pcb = {"U1": {"1": "3V3", "2": "GND"}}
    r = compare_pin_nets(sch, pcb)
    assert r["ok"] and r["sch_pins"] == 2
    r2 = compare_pin_nets(sch, {"U1": {"1": "3V3", "2": "VBUS"}})
    assert not r2["ok"] and r2["diff"] == [("U1", "2", "GND", "VBUS")]


def test_drc_errors_shapes():
    assert drc_errors(None) == []
    assert drc_errors([]) == []
    assert drc_errors({"ok": True, "elapsed": 12}) == []
    assert drc_errors({"errors": [{"msg": "x"}]}) == [{"msg": "x"}]
    assert drc_errors({"problems": ["a"]}) == ["a"]
    assert drc_errors([{"a": 1}]) == [{"a": 1}]
    assert drc_errors({"weird": 1}) == [{"weird": 1}]


def test_summarize_report_strips_big_fields():
    rep = {
        "project": "x", "format_ok": True, "lceda_ok": True,
        "netlist": {"huge": 1},
        "netlist_parsed": {"U1": {"1": "3V3", "2": ""}, "U2": {"1": "3V3"}},
        "sch_drc_errors": [],
        "pcb_drc_errors": [
            "No Connection: U1.1", "Connection Error: U1.2", "Netlist Error: something",
            "Clearance violation",
        ],
        "pcb_pad_nets": {"U1": {"1": "3V3"}},
        "pcb_vs_sch": {"ok": True},
    }
    s = summarize_report(rep)
    assert "netlist" not in s and "pcb_pad_nets" not in s
    assert s["component_count"] == 2
    assert s["connected_pins"] == 2
    assert s["sch_drc_count"] == 0
    assert s["pcb_drc_count"] == 4
    assert s["pcb_drc_unrouted"] == 3
    assert s["pcb_drc_other"] == 1