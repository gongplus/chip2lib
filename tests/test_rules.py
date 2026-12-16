"""约束规则卡：12 颗芯片生成、期望标签召回 72/72、引脚引用零错误。"""
from __future__ import annotations

from chip2lib.rules import benchmark_rules, derive_rules


def test_rules_for_all_chips(chips):
    for c in chips:
        card = derive_rules(c)
        assert card.mpn == c.mpn and card.rules, c.mpn
        texts = card.note_lines()
        assert texts and texts[0].startswith("[Chip2Lib]")
        assert all(len(t) <= 76 for t in texts)
        yml = card.to_yaml()
        assert c.mpn in yml
        md = card.to_markdown()
        assert c.mpn in md and "| 编号 | 类别 |" in md
        # 每条规则的引脚引用必须真实存在于芯片引脚表
        valid = {p.name for p in c.pins} | {str(p.num) for p in c.pins}
        for r in card.rules:
            assert r.severity in ("must", "should", "info"), (c.mpn, r.id)
            for ref in r.pins:
                assert ref in valid or str(ref).isdigit(), (c.mpn, r.id, ref)
            assert r.text.strip(), (c.mpn, r.id)
        # 规则卡文本写回原理图时不应含竖线/换行破坏
        assert all("|" not in t and "\n" not in t for t in texts)


def test_rule_tag_benchmark_full_recall(chips):
    rep = benchmark_rules(chips)
    assert len(rep["chips"]) == 12
    assert rep["total_expected"] == 72, rep["total_expected"]
    assert rep["total_hit"] == 72, [(r["mpn"], r["missed"]) for r in rep["rows"] if r["missed"]]
    assert rep["recall"] == 1.0
    assert all(r["bad_pin_refs"] == 0 for r in rep["rows"]), rep["rows"]
    assert all(r["rules"] > 0 for r in rep["rows"])


def test_gnd_plane_has_both_tags(chip_map):
    ch32 = chip_map["ch32v203c8t6"]
    card = derive_rules(ch32)
    gnd = next(r for r in card.rules if r.id == "GND-PLANE")
    assert "gnd" in gnd.tags and "ground" in gnd.tags


def test_esp32c3_rules_have_no_footnote_garbage(chip_map):
    esp = derive_rules(chip_map["esp32-c3"])
    blob = esp.to_yaml()
    assert "9 VDD_SPI" not in blob
    assert "VDD_SPI 10" not in blob
    for r in esp.rules:
        for t in r.tags:
            assert not any(ch.isdigit() for ch in t.split(":")[0][:1])


def test_rule_cards_are_deterministic(chip_map):
    c = chip_map["w25q64jvzpiq"]
    a = derive_rules(c)
    b = derive_rules(c)
    assert a.to_dict() == b.to_dict()
    assert a.to_yaml() == b.to_yaml()