"""零错自检与变异注入：12 颗芯片基线 0 issue；39 类变异 100% 检出且错误码类别匹配。"""
from __future__ import annotations

import pytest

from chip2lib.check import lint_chip, verify_bundle
from chip2lib.mutate import MUTATIONS, make_bundle, run_mutations


def test_mutation_catalog_has_39_classes():
    assert len(MUTATIONS) == 39
    names = [m.name for m in MUTATIONS]
    assert len(names) == len(set(names))


def test_all_chips_zero_issues(chips):
    assert len(chips) == 12
    for c in chips:
        issues = lint_chip(c)
        assert issues == [], (c.mpn, [str(i) for i in issues])
        b = make_bundle(c)
        issues = verify_bundle(c, b.sym_text, b.fp_text)
        assert issues == [], (c.mpn, [str(i) for i in issues])


def test_mutation_suite_100_percent(chips):
    for c in chips:
        m = run_mutations(c)
        assert m["baseline_issues"] == 0, (c.mpn, m["baseline_detail"])
        assert m["classes_total"] == 39, c.mpn
        assert m["classes_applicable"] >= 35, c.mpn
        bad = [r for r in m["results"] if r.get("applicable") and not (r.get("detected") and r.get("code_match"))]
        assert not bad, (c.mpn, bad)
        assert m["classes_detected"] == m["classes_applicable"], c.mpn
        assert m["classes_code_matched"] == m["classes_applicable"], c.mpn
        assert m["detected_pct"] == 100.0


def test_ep_mutations_only_applicable_to_ep_chips(chips):
    names = {"fp.delete_ep", "fp.ep_size", "chip.ep_bigger_than_body", "chip.ep_pin_missing"}
    for c in chips:
        m = run_mutations(c)
        has_ep = bool(c.package.thermal_pad)
        for r in m["results"]:
            if r["name"] in names:
                assert bool(r["applicable"]) == has_ep, (c.mpn, r["name"])
                if has_ep:
                    assert r["detected"] and r["code_match"], (c.mpn, r["name"], r["codes"])


def test_zero_false_positives_on_shuffled_pin_order(chip_map):
    """引脚列表顺序打乱不应引入任何误报。"""
    c = chip_map["stm32f103vet6"].model_copy(deep=True)
    c.pins = list(reversed(c.pins))
    b = make_bundle(c)
    assert verify_bundle(c, b.sym_text, b.fp_text) == []


def test_targeted_mutation_codes(chip_map):
    c = chip_map["esp32-c3"]
    base = make_bundle(c)
    by_name = {m.name: m for m in MUTATIONS}
    cases = {
        "sym.delete_pin": "SYM_MISSING",
        "sym.name_empty": "SYM_NAME_MISMATCH",
        "fp.delete_ep": "FP_EP_MISSING",
        "fp.ep_size": "FP_EP_SIZE",
        "fp.courtyard_missing": "FP_COURT_MISSING",
        "fp.pad_type_invalid": "FP_PAD_TYPE",
        "chip.pitch_zero": "LINT_GEOM",
    }
    for mname, code in cases.items():
        b = base.clone()
        by_name[mname].fn(b)
        issues = verify_bundle(b.chip, b.sym_text, b.fp_text)
        assert code in {i.code for i in issues}, (mname, [i.code for i in issues])