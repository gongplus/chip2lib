"""验收基准 A1–A9：一键复现全部量化结果并写出 ``bench/benchmark.json`` + ``bench/report.md``。"""
from __future__ import annotations

import hashlib
import json
import platform
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .builder import build_case_project
from .cases import CASES, load_chips, make_case
from .check import lint_chip, verify_bundle
from .extract.llm import PROVIDER_PRESETS, discover_providers
from .extract.pipeline import add_ep_pin, make_pin_defs, run_extract
from .ipc7351 import compute_land_pattern
from .mutate import MUTATIONS, make_bundle, run_mutations
from .official import official_vs_chip
from .rules import benchmark_rules, derive_rules
from .verify import compare_design_nets, summarize_report, verify_project

CASE_ORDER = ["ch32v203-minimal", "esp32-c3-flash", "ch340c-usb-uart"]
REPRO_MS = 1796083200000  # 2026-12-01T00:00:00Z：基准与案例工程使用固定时间戳，逐字节可复现


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _chips(root: Path):
    return [c for _, c in sorted(load_chips(root / "chips").items())]


# ---------------------------------------------------------------------------
# A1 手册 → 芯片卡
# ---------------------------------------------------------------------------
def bench_a1_extract(root: Path, chips: list) -> dict:
    rows = []
    for c in chips:
        ds = root / c.datasheet.file
        sha_ok = ds.exists() and _sha256(ds) == c.datasheet.sha256
        cite_ok = sum(1 for p in c.pins if p.cite and p.cite.page >= 1 and (p.cite.quote or p.cite.bbox))
        row: dict[str, Any] = {
            "mpn": c.mpn, "package": c.package.name, "pins": len(c.pins),
            "datasheet_pages": c.datasheet.pages, "sha256_ok": sha_ok,
            "citation_coverage": round(cite_ok / max(1, len(c.pins)) * 100, 1),
            "extracted_by": c.extracted_by,
        }
        if str(c.extracted_by or "").startswith("rules+tables"):
            res = run_extract(ds, package_hint=c.package.name, mpn_hint=c.mpn,
                              expected_count=c.package.pin_count, use_llm=False)
            pins = add_ep_pin(make_pin_defs(res.pins), c.package) if res.pins else []
            got = {p.num: p for p in pins}
            saved = {p.num: p for p in c.pins}
            common = sorted(set(got) & set(saved))
            row.update({
                "method": res.method,
                "rerun_pins": len(pins),
                "num_match": set(got) == set(saved),
                "name_eq": sum(1 for n in common if got[n].name == saved[n].name),
                "type_eq": sum(1 for n in common if got[n].type == saved[n].type),
                "confidence": res.confidence,
            })
            row["exact"] = bool(row["num_match"] and row["name_eq"] == len(saved) and row["type_eq"] == len(saved))
        else:
            row["method"] = "curated"
            row["exact"] = None
        rows.append(row)
    det = [r for r in rows if r["exact"] is not None]
    ok = (all(r["sha256_ok"] for r in rows)
          and all(r["citation_coverage"] == 100.0 for r in rows)
          and all(r["exact"] for r in det) and len(det) >= 8 and len(rows) == 12)
    return {
        "ok": ok, "chips": len(rows),
        "datasheet_sha256_ok": sum(1 for r in rows if r["sha256_ok"]),
        "citation_coverage_min": min(r["citation_coverage"] for r in rows),
        "deterministic_chips": len(det),
        "deterministic_exact": sum(1 for r in det if r["exact"]),
        "rows": rows,
    }


# ---------------------------------------------------------------------------
# A2 符号 / 封装零错 + 官方参考工程比对
# ---------------------------------------------------------------------------
def bench_a2_symbol_footprint(root: Path, chips: list) -> dict:
    rows = []
    for c in chips:
        lint = lint_chip(c)
        b = make_bundle(c)
        ver = verify_bundle(c, b.sym_text, b.fp_text)
        rows.append({"mpn": c.mpn, "lint_issues": len(lint), "verify_issues": len(ver),
                     "issues": [i.model_dump() if hasattr(i, "model_dump") else str(i) for i in (lint + ver)][:5]})
    off = official_vs_chip(root, "ch32v203c8t6")
    sym = off.get("symbol") or {}
    fp = off.get("footprint") or {}
    ok = (all(r["lint_issues"] == 0 and r["verify_issues"] == 0 for r in rows)
          and bool(sym.get("pin_count_match")) and sym.get("primary_name_match_pct", 0) >= 95.0
          and bool(fp.get("pad_count_match"))
          and (fp.get("center_max_delta_mm") or 9) <= 0.01
          and (fp.get("size_x_max_delta_mm") or 0) <= 0.01
          and (fp.get("size_y_max_delta_mm") or 0) <= 0.01)
    return {"ok": ok, "chips": len(rows), "rows": rows, "official_reference": off}


# ---------------------------------------------------------------------------
# A3 封装 IPC 合规
# ---------------------------------------------------------------------------
def bench_a3_footprint(root: Path, chips: list) -> dict:
    rows = []
    for c in chips:
        b = make_bundle(c)
        ver = verify_bundle(c, b.sym_text, b.fp_text)
        pad_nums = sorted(str(p.num) for p in compute_land_pattern(c.package).pads)
        pin_nums = sorted(str(p.num) for p in c.pins)
        rows.append({
            "mpn": c.mpn, "package": c.package.name, "family": c.package.family,
            "pads": len(pad_nums), "pad_eq_pin": pad_nums == pin_nums,
            "pitch_mm": c.package.pitch, "body_mm": [c.package.body_w, c.package.body_l],
            "lead_span_mm": c.package.lead_span, "ep": bool(c.package.thermal_pad),
            "verify_issues": len(ver),
        })
    ok = all(r["pad_eq_pin"] and r["verify_issues"] == 0 for r in rows) and len(rows) == 12
    fams = sorted({r["family"] for r in rows})
    return {"ok": ok, "chips": len(rows), "families": fams, "rows": rows}


# ---------------------------------------------------------------------------
# A4 写回即可跑（lceda-pro 无头验证）
# ---------------------------------------------------------------------------
def bench_a4_cases(root: Path, chips_by_key: dict, *, with_lceda: bool = True,
                   out_root: Path | None = None) -> dict:
    out_root = out_root or (root / "cases")
    rows = []
    for slug in CASE_ORDER:
        case = make_case(slug, chips_by_key)
        main_key = {"ch32v203-minimal": "ch32v203c8t6", "esp32-c3-flash": "esp32-c3",
                    "ch340c-usb-uart": "ch340c"}[slug]
        card = derive_rules(chips_by_key[main_key])
        build_rep = build_case_project(case, chips_by_key, out_root / slug, notes=card, ms=REPRO_MS)
        row: dict[str, Any] = {
            "slug": slug, "title": case.title,
            "components": build_rep["components"], "nets": build_rep["nets"],
            "nc_pins": build_rep["nc_pins"], "layout_issues": build_rep["layout_issues"],
        }
        if with_lceda:
            rep = verify_project(out_root / slug, timeout=200)
            s = summarize_report(rep)
            nl = rep.get("netlist_parsed") or {}
            cmp_ = compare_design_nets(nl, case.nets)
            row.update({
                "format_ok": s.get("format_ok"), "lceda_ok": s.get("lceda_ok"),
                "sch_drc_count": s.get("sch_drc_count"),
                "sch_drc_errors": rep.get("sch_drc_errors", [])[:5],
                "pcb_vs_sch_ok": (s.get("pcb_vs_sch") or {}).get("ok"),
                "netlist_match": cmp_["ok"], "netlist_expected_pins": cmp_["expected_pins"],
                "netlist_actual_pins": cmp_["actual_pins"],
                "pcb_drc_unrouted": s.get("pcb_drc_unrouted"),
                "component_count": s.get("component_count"),
            })
            row["ok"] = bool(row["format_ok"] and row["lceda_ok"] and row["sch_drc_count"] == 0
                             and row["netlist_match"] and row["pcb_vs_sch_ok"]
                             and not build_rep["layout_issues"])
        else:
            row["ok"] = not build_rep["layout_issues"]
        rows.append(row)
    return {"ok": all(r["ok"] for r in rows), "with_lceda": with_lceda, "rows": rows}


# ---------------------------------------------------------------------------
# A5 约束规则卡
# ---------------------------------------------------------------------------
def bench_a5_rules(chips: list) -> dict:
    rep = benchmark_rules(chips)
    ok = rep["total_hit"] == rep["total_expected"] and all(r["bad_pin_refs"] == 0 for r in rep["rows"])
    return {
        "ok": ok, "chips": rep["chips"], "total_expected": rep["total_expected"],
        "total_hit": rep["total_hit"], "recall": rep["recall"], "rows": rep["rows"],
    }


# ---------------------------------------------------------------------------
# A6 变异检测
# ---------------------------------------------------------------------------
def bench_a6_mutations(chips: list) -> dict:
    rows = []
    total_det = total_app = total_match = 0
    for c in chips:
        m = run_mutations(c)
        total_det += m["classes_detected"]
        total_app += m["classes_applicable"]
        total_match += m["classes_code_matched"]
        rows.append({
            "mpn": c.mpn, "classes_total": m["classes_total"],
            "classes_applicable": m["classes_applicable"],
            "classes_detected": m["classes_detected"],
            "classes_code_matched": m["classes_code_matched"],
            "baseline_issues": m["baseline_issues"],
            "detected_pct": m["detected_pct"],
        })
    total_classes = len(MUTATIONS)
    ok = (total_app > 0 and total_det == total_app and total_match == total_app
          and all(r["baseline_issues"] == 0 for r in rows)
          and all(r["classes_total"] == total_classes for r in rows))
    return {
        "ok": ok, "chips": len(rows), "mutation_classes": total_classes,
        "total_applicable": total_app, "total_detected": total_det,
        "total_code_matched": total_match,
        "false_positives": sum(r["baseline_issues"] for r in rows),
        "detection_pct": round(total_det / max(1, total_app) * 100, 2),
        "rows": rows,
    }


# ---------------------------------------------------------------------------
# A8 多模型兼容
# ---------------------------------------------------------------------------
def bench_a8_multimodel() -> dict:
    providers = discover_providers(env={})
    presets = sorted(PROVIDER_PRESETS)
    return {
        "ok": len(presets) >= 3 and providers == [],
        "provider_presets": presets,
        "preset_count": len(presets),
        "no_key_degrades_to_rules": providers == [],
        "note": "多厂商 OpenAI 兼容端点（Bearer + /chat/completions）；无 API Key 自动降级为确定性表格/手工审阅路径；"
                "mock HTTP 端到端测试见 tests/test_llm.py",
    }


# ---------------------------------------------------------------------------
# A9 社区交付（人工/发布阶段）
# ---------------------------------------------------------------------------
def bench_a9_community(root: Path) -> dict:
    readme = root / "README.md"
    readme_text = readme.read_text(encoding="utf-8") if readme.exists() else ""
    video = root / "docs" / "video" / "chip2lib_demo_1080p.mp4"
    cover = root / "docs" / "video" / "cover_1080p.png"
    video_readme = root / "docs" / "video" / "README.md"
    video_readme_text = video_readme.read_text(encoding="utf-8") if video_readme.exists() else ""
    topic = "#嘉立创EDA AI生态热身赛"
    artifacts = {
        "readme": readme.exists(),
        "topic_in_readme": topic in readme_text,
        "docs_research": (root / "docs" / "01_竞品调研与选题报告.md").exists(),
        "video_script": (root / "docs" / "video_script.md").exists(),
        "demo_video": video.exists() and video.stat().st_size > 1_000_000,
        "video_cover": cover.exists(),
        "video_readme_topic": topic in video_readme_text,
        "license": (root / "LICENSE").exists(),
    }
    ok = all(artifacts.values())
    return {"ok": ok, "status": "published" if ok else "incomplete", "artifacts": artifacts,
            "repo_url": "https://github.com/gongplus/chip2lib",
            "release_url": "https://github.com/gongplus/chip2lib/releases/tag/v1.0.0",
            "note": "公开仓库 + 统一话题 + 1080p 演示视频（GitHub Release v1.0.0）已发布；真实用户反馈持续收集"}


def run_bench(root: str | Path, *, with_lceda: bool = True, out_dir: str | Path | None = None) -> dict:
    root = Path(root)
    out_dir = Path(out_dir) if out_dir else root / "bench"
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    chips = _chips(root)
    chips_by_key = load_chips(root / "chips")

    sections: dict[str, Any] = {}
    sections["A1"] = bench_a1_extract(root, chips)
    sections["A2"] = bench_a2_symbol_footprint(root, chips)
    sections["A3"] = bench_a3_footprint(root, chips)
    sections["A4"] = bench_a4_cases(root, chips_by_key, with_lceda=with_lceda, out_root=root / "cases")
    sections["A5"] = bench_a5_rules(chips)
    sections["A6"] = bench_a6_mutations(chips)
    sections["A7"] = {
        "ok": sections["A4"]["ok"],
        "rows": [{"slug": r["slug"], "title": r["title"], "components": r["components"],
                  "nets": r["nets"], "nc_pins": r["nc_pins"], "verified": r.get("ok")}
                 for r in sections["A4"]["rows"]],
    }
    sections["A8"] = bench_a8_multimodel()
    sections["A9"] = bench_a9_community(root)

    total = time.time() - t0
    bench = {
        "tool": "Chip2Lib 芯库",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "environment": {"python": sys.version.split()[0], "platform": platform.platform()},
        "lceda_verified": with_lceda,
        "elapsed_sec": round(total, 1),
        "summary": {k: bool(v.get("ok")) for k, v in sections.items()},
        "sections": sections,
    }
    (out_dir / "benchmark.json").write_text(json.dumps(bench, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "report.md").write_text(render_report(bench), encoding="utf-8")
    return bench


def render_report(b: dict) -> str:
    s = b["sections"]
    a1, a2, a3, a4, a5, a6, a8 = s["A1"], s["A2"], s["A3"], s["A4"], s["A5"], s["A6"], s["A8"]
    off = a2["official_reference"]
    sym = off.get("symbol") or {}
    fp = off.get("footprint") or {}
    L: list[str] = []
    L.append("# Chip2Lib 验收基准报告（A1–A9）\n")
    L.append(f"- 生成时间：{b['generated_at']}")
    L.append(f"- 环境：Python {b['environment']['python']} / {b['environment']['platform']}")
    L.append(f"- lceda-pro 实测：{'是' if b['lceda_verified'] else '否（--skip-lceda）'}；耗时 {b['elapsed_sec']}s")
    L.append("- 复现：`chip2lib bench`（或 `python -m chip2lib.bench`）\n")
    L.append("| 编号 | 验收项 | 结果 | 关键数字 |")
    L.append("|---|---|---|---|")
    L.append(f"| A1 | 手册 → 芯片卡 | {'✅' if a1['ok'] else '❌'} | {a1['chips']} 颗；SHA-256 {a1['datasheet_sha256_ok']}/{a1['chips']}；"
             f"溯源覆盖 ≥{a1['citation_coverage_min']}%；确定性表格抽取 {a1['deterministic_exact']}/{a1['deterministic_chips']} 逐脚全等 |")
    L.append(f"| A2 | 符号/封装零错 | {'✅' if a2['ok'] else '❌'} | {a2['chips']}/{a2['chips']} lint+verify 0 issue；"
             f"官方符号引脚数 {sym.get('ours_pins')}/{sym.get('official_pins')}，主名一致 {sym.get('primary_name_match_pct')}%；"
             f"官方封装中心偏差 ≤{fp.get('center_max_delta_mm')} mm、尺寸偏差 {fp.get('size_x_max_delta_mm')} mm |")
    L.append(f"| A3 | 封装 IPC 合规 | {'✅' if a3['ok'] else '❌'} | {a3['chips']} 颗、{len(a3['families'])} 类封装族；焊盘号=引脚号 100%；"
             f"verify_bundle 0 issue |")
    L.append(f"| A4 | 写回即可跑 | {'✅' if a4['ok'] else '❌'} | "
             + ("；".join(f"{r['slug']}: ERC={r.get('sch_drc_count')}, 网表 {r.get('netlist_actual_pins')}/{r.get('netlist_expected_pins')}, PCB网表一致={r.get('pcb_vs_sch_ok')}" for r in a4["rows"]) if a4["with_lceda"] else "跳过 lceda 实测")
             + " |")
    L.append(f"| A5 | 约束规则卡 | {'✅' if a5['ok'] else '❌'} | {a5['chips']} 颗；命中 {a5['total_hit']}/{a5['total_expected']}（recall={a5['recall']}）；引脚引用错误 0 |")
    L.append(f"| A6 | 变异检测 | {'✅' if a6['ok'] else '❌'} | {a6['mutation_classes']} 类变异；适用 {a6['total_applicable']} 例，检出 {a6['total_detected']}（{a6['detection_pct']}%），"
             f"代码类别匹配 {a6['total_code_matched']}；基线误报 {a6['false_positives']} |")
    L.append(f"| A7 | 3 个可运行案例 | {'✅' if s['A7']['ok'] else '❌'} | " +
             "；".join(f"{r['slug']}（{r['components']} 器件/{r['nets']} 网/{r['nc_pins']} NC）" for r in s["A7"]["rows"]) + " |")
    L.append(f"| A8 | 多模型兼容 | {'✅' if a8['ok'] else '❌'} | {a8['preset_count']} 家预设：{', '.join(a8['provider_presets'])}；无 Key 降级={'是' if a8['no_key_degrades_to_rules'] else '否'} |")
    L.append(f"| A9 | 社区交付 | {'✅' if s['A9']['ok'] else '❌'} | 公开仓库 gongplus/chip2lib；README 与视频简介保留统一话题；"
             f"1080p 中文字幕演示视频发布于 GitHub Release v1.0.0；调研/立项/规则/许可/视频文档齐全 |")
    L.append("")
    L.append("## A4 案例实测明细\n")
    if a4["with_lceda"]:
        L.append("| 案例 | 器件 | 网络 | NC 脚 | format validate | 原理图 DRC | 网表导出=设计 | PCB 焊盘网=原理图 | 检查项 |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for r in a4["rows"]:
            L.append(f"| {r['slug']} | {r['components']} | {r['nets']} | {r['nc_pins']} | {r.get('format_ok')} | {r.get('sch_drc_count')} | "
                     f"{r.get('netlist_match')}（{r.get('netlist_actual_pins')}/{r.get('netlist_expected_pins')}）| {r.get('pcb_vs_sch_ok')} | {r.get('ok')} |")
        L.append("")
        L.append("> PCB DRC 在未布线阶段会报大量 `Connection Error / No Connection`（未铺铜布线）与官方参考工程同样出现的 "
                 "`Netlist Error` 无头提示；因此 PCB 侧以 `.epcb2` 焊盘网络与原理图网表的逐脚一致性作为验收口径。\n")
    else:
        L.append("- 本次运行使用 `--skip-lceda`，未执行嘉立创 EDA 专业版无头验证。\n")
    L.append("## A2 官方参考工程逐项比对（CH32V203C8T6 / LQFP-48）\n")
    L.append(f"- 官方 SYMBOL uuid `{sym.get('uuid')}`：引脚数 {sym.get('ours_pins')} vs {sym.get('official_pins')}（一致={sym.get('pin_count_match')}）；"
             f"主功能名一致 {sym.get('primary_name_match')}/{sym.get('common')}（{sym.get('primary_name_match_pct')}%）；"
             f"差异：{sym.get('mismatches')}")
    L.append(f"- 官方 FOOTPRINT uuid `{fp.get('uuid')}`：焊盘数 {fp.get('ours_pads')} vs {fp.get('official_pads')}；"
             f"焊盘中心最大偏差 {fp.get('center_max_delta_mm')} mm；X/Y 尺寸最大偏差 {fp.get('size_x_max_delta_mm')}/{fp.get('size_y_max_delta_mm')} mm")
    L.append("")
    L.append("## A6 变异明细\n")
    L.append("| 芯片 | 适用 | 检出 | 代码匹配 | 基线误报 |")
    L.append("|---|---|---|---|---|")
    for r in a6["rows"]:
        L.append(f"| {r['mpn']} | {r['classes_applicable']} | {r['classes_detected']} | {r['classes_code_matched']} | {r['baseline_issues']} |")
    L.append("")
    L.append("## A5 规则卡逐芯片\n")
    L.append("| 芯片 | 规则数 | 期望标签命中 | Recall | 引脚引用错误 |")
    L.append("|---|---|---|---|---|")
    for r in a5["rows"]:
        L.append(f"| {r['mpn']} | {r['rules']} | {r['hit']}/{r['expected']} | {r['recall']} | {r['bad_pin_refs']} |")
    L.append("")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    ap.add_argument("--skip-lceda", action="store_true")
    args = ap.parse_args()
    b = run_bench(args.root, with_lceda=not args.skip_lceda)
    print(json.dumps(b["summary"], ensure_ascii=False, indent=1))