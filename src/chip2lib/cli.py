"""``chip2lib`` 命令行入口：doctor / extract / build / check / mutate / rules / verify / bench。"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

import typer

from . import __version__
from .bench import CASE_ORDER, run_bench
from .builder import build_case_project, build_library_project
from .cases import CASES, load_chips, make_case
from .check import lint_chip, verify_bundle
from .extract.llm import PROVIDER_PRESETS, discover_providers
from .extract.pipeline import make_pin_defs, run_extract
from .lceda import LcedaCli, find_cli
from .model import ChipSpec
from .mutate import make_bundle, run_mutations
from .rules import benchmark_rules, derive_rules
from .verify import compare_design_nets, summarize_report, verify_project

app = typer.Typer(add_completion=False, help="Chip2Lib 芯库 — 数据手册 PDF → 嘉立创 EDA 专业版零错误器件库")


def _resolve_root(root: Optional[Path]) -> Path:
    cands = [Path(root) if root else None, Path.cwd(), Path(__file__).resolve().parents[2]]
    for c in cands:
        if c and (c / "chips").is_dir():
            return c
    return Path(root) if root else Path.cwd()


def _load_chip_map(root: Path) -> dict[str, ChipSpec]:
    return load_chips(root / "chips")


def _resolve_keys(keys: list[str], cmap: dict[str, ChipSpec], all_: bool) -> list[str]:
    if all_ or not keys:
        return sorted(cmap)
    out: list[str] = []
    for k in keys:
        kl = k.lower()
        hit = None
        for stem, c in cmap.items():
            if kl in (stem.lower(), c.mpn.lower(), c.lcsc.lower()):
                hit = stem
                break
        if hit is None:
            raise typer.BadParameter(f"未找到芯片 {k}（可选：{', '.join(sorted(cmap))}）")
        if hit not in out:
            out.append(hit)
    return out


@app.command()
def version() -> None:
    """显示版本。"""
    typer.echo(f"chip2lib {__version__}")


@app.command()
def doctor(
    root: Optional[Path] = typer.Option(None, "--root", help="项目根目录（含 chips/）"),
    cli_path: Optional[str] = typer.Option(None, "--cli", help="lceda-pro 可执行文件路径"),
) -> None:
    """检查运行环境：Python、lceda-pro CLI、数据手册、芯片卡与 LLM 提供方。"""
    root = _resolve_root(root)
    typer.echo(f"chip2lib {__version__}  root={root}")
    typer.echo(f"python: {sys.version.split()[0]} ({sys.executable})")
    try:
        exe = find_cli(cli_path)
        typer.echo(f"lceda-pro CLI: {exe}")
    except FileNotFoundError as exc:
        typer.echo(f"lceda-pro CLI: 未找到 — {exc}")
    chips = list((root / "chips").glob("*.yaml")) if (root / "chips").exists() else []
    datasheets = list((root / "datasheets").glob("*.pdf")) if (root / "datasheets").exists() else []
    cases = [p.name for p in (root / "cases").iterdir() if p.is_dir()] if (root / "cases").exists() else []
    typer.echo(f"chips: {len(chips)} 个 YAML；datasheets: {len(datasheets)} 份 PDF；cases: {len(cases)} 个工程")
    prov = discover_providers()
    if prov:
        typer.echo("LLM 兜底: " + ", ".join(f"{p.name}({p.model})" for p in prov))
    else:
        typer.echo("LLM 兜底: 未检测到 API Key（规则/表格确定性模式可用；设置 OPENAI_API_KEY 等环境变量启用）")
    typer.echo(f"LLM 预设: {', '.join(sorted(PROVIDER_PRESETS))}")


@app.command()
def extract(
    pdf: Path = typer.Argument(..., help="芯片数据手册 PDF 路径"),
    package: str = typer.Option("", "--package", "-p", help="封装名，如 LQFP-48 / QFN-32-EP(5x5)"),
    mpn: str = typer.Option("", "--mpn", "-m", help="芯片型号提示"),
    pins: int = typer.Option(0, "--pins", "-n", help="期望引脚数（含 EP 前的基础引脚数）"),
    use_llm: bool = typer.Option(True, "--llm/--no-llm", help="表格抽取失败时是否用 LLM 兜底"),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="抽取结果 JSON 输出路径"),
) -> None:
    """从 PDF 数据手册抽取引脚表（表格确定性优先，LLM 可选兜底）。"""
    res = run_extract(pdf, package_hint=package or None, mpn_hint=mpn or None,
                      expected_count=pins or None, use_llm=use_llm)
    typer.echo(f"method={res.method}  confidence={res.confidence}  page={res.page}  pins={len(res.pins)}")
    for w in res.warnings:
        typer.echo(f"  warn: {w}")
    for p in res.pins[:200]:
        typer.echo(f"  {p['num']:>3}  {p['name']:<24} {p['type']:<14} {(p.get('desc') or '')[:60]}")
    if out:
        out.write_text(json.dumps({"method": res.method, "confidence": res.confidence,
                                   "page": res.page, "warnings": res.warnings, "pins": res.pins},
                                  ensure_ascii=False, indent=2), encoding="utf-8")
        typer.echo(f"已写入 {out}")
    if not res.pins:
        raise typer.Exit(code=1)


@app.command()
def build(
    root: Optional[Path] = typer.Option(None, "--root", help="项目根目录（含 chips/）"),
    library: bool = typer.Option(False, "--library", help="生成纯库工程（全部芯片）"),
    case: Optional[list[str]] = typer.Option(None, "--case", help="生成指定案例工程（可多次指定）"),
    all_cases: bool = typer.Option(False, "--all-cases", help="生成全部 3 个案例"),
    out: Optional[Path] = typer.Option(None, "--out", help="输出目录（库工程或单案例覆盖目录）"),
    reproducible: bool = typer.Option(True, "--reproducible/--live-ms",
                                     help="确定性构建（固定时间戳与 id，逐字节可复现；默认开启）"),
) -> None:
    """把芯片卡写回为可直接用 lceda-pro 打开的 .eprj3 工程（库工程或案例工程）。"""
    root = _resolve_root(root)
    cmap = _load_chip_map(root)
    from .bench import REPRO_MS
    ms = REPRO_MS if reproducible else None
    if library or (not case and not all_cases):
        lib_out = out or (root / "dist" / "chip2lib_Library")
        rep = build_library_project(lib_out, list(cmap.values()), notes=[
            "库工程内嵌全部芯片的 SYMBOL / FOOTPRINT / DEVICE 文档，可在嘉立创 EDA 专业版中直接调用。",
            "复现：chip2lib build --library",
        ], ms=ms)
        typer.echo(f"library: {len(rep['chips'])} 颗芯片 -> {rep['path']}")
    slugs = list(CASE_ORDER) if all_cases else list(case or [])
    for slug in slugs:
        if slug not in CASES:
            raise typer.BadParameter(f"未知案例 {slug}（可选：{', '.join(CASE_ORDER)}）")
        cs = make_case(slug, cmap)
        main_key = {"ch32v203-minimal": "ch32v203c8t6", "esp32-c3-flash": "esp32-c3",
                    "ch340c-usb-uart": "ch340c"}[slug]
        out_dir = out if (out and len(slugs) == 1) else (root / "cases" / slug)
        rep = build_case_project(cs, cmap, out_dir, notes=derive_rules(cmap[main_key]), ms=ms)
        typer.echo(f"case {slug}: {rep['components']} 器件 / {rep['nets']} 网 / {rep['nc_pins']} NC / "
                   f"layout_issues={len(rep['layout_issues'])} -> {rep['path']}")


@app.command()
def check(
    keys: Optional[list[str]] = typer.Argument(None, help="芯片 key 或型号（缺省=全部）"),
    root: Optional[Path] = typer.Option(None, "--root", help="项目根目录（含 chips/）"),
    all_chips: bool = typer.Option(False, "--all", help="检查全部芯片"),
) -> None:
    """芯片卡 lint + 符号/封装/焊盘图形自检（零问题退出码 0）。"""
    root = _resolve_root(root)
    cmap = _load_chip_map(root)
    total = 0
    for key in _resolve_keys(list(keys or []), cmap, all_chips):
        c = cmap[key]
        issues = lint_chip(c)
        b = make_bundle(c)
        issues += verify_bundle(c, b.sym_text, b.fp_text)
        total += len(issues)
        status = "OK" if not issues else f"ISSUES={len(issues)}"
        typer.echo(f"{c.mpn:<20} {c.package.name:<18} pins={len(c.pins):>3}  {status}")
        for i in issues[:20]:
            typer.echo(f"    [{i.severity}] {i.code}: {i.message} ({i.where})")
    if total:
        raise typer.Exit(code=1)


@app.command()
def mutate(
    keys: Optional[list[str]] = typer.Argument(None, help="芯片 key 或型号（缺省=全部）"),
    root: Optional[Path] = typer.Option(None, "--root", help="项目根目录（含 chips/）"),
    all_chips: bool = typer.Option(False, "--all", help="全部芯片"),
    out: Optional[Path] = typer.Option(None, "--json", help="完整结果 JSON 输出路径"),
) -> None:
    """39 类变异注入测试：要求每颗芯片 100% 检出且错误码类别匹配、基线 0 误报。"""
    root = _resolve_root(root)
    cmap = _load_chip_map(root)
    results = []
    bad = False
    for key in _resolve_keys(list(keys or []), cmap, all_chips):
        c = cmap[key]
        m = run_mutations(c)
        results.append(m)
        ok = (m["classes_detected"] == m["classes_applicable"] == m["classes_code_matched"]
              and m["baseline_issues"] == 0)
        bad = bad or not ok
        typer.echo(f"{c.mpn:<20} 适用 {m['classes_applicable']:>2}/{m['classes_total']}  "
                   f"检出 {m['classes_detected']:>2}  代码匹配 {m['classes_code_matched']:>2}  "
                   f"基线 {m['baseline_issues']}  {'OK' if ok else 'FAIL'}")
        for r in m["results"]:
            if r.get("applicable") and not r.get("code_match"):
                typer.echo(f"    MISS {r['name']}: expect={r.get('expect')} got={r.get('codes')}")
    if out:
        out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        typer.echo(f"已写入 {out}")
    if bad:
        raise typer.Exit(code=1)


@app.command()
def rules(
    keys: Optional[list[str]] = typer.Argument(None, help="芯片 key 或型号（缺省=全部）"),
    root: Optional[Path] = typer.Option(None, "--root", help="项目根目录（含 chips/）"),
    all_chips: bool = typer.Option(False, "--all", help="全部芯片"),
    out_dir: Optional[Path] = typer.Option(None, "--out", help="规则卡输出目录（默认 rules/）"),
    benchmark: bool = typer.Option(False, "--benchmark", help="运行规则卡期望标签命中率基准"),
) -> None:
    """生成每颗芯片的设计约束规则卡（YAML + Markdown），并可运行召回基准。"""
    root = _resolve_root(root)
    cmap = _load_chip_map(root)
    out_dir = out_dir or (root / "rules")
    out_dir.mkdir(parents=True, exist_ok=True)
    for key in _resolve_keys(list(keys or []), cmap, all_chips):
        c = cmap[key]
        card = derive_rules(c)
        (out_dir / f"{key}.yaml").write_text(card.to_yaml(), encoding="utf-8")
        (out_dir / f"{key}.md").write_text(card.to_markdown(), encoding="utf-8")
        typer.echo(f"{c.mpn:<20} {len(card.rules):>2} 条规则 -> {out_dir / (key + '.yaml')}")
    if benchmark:
        rep = benchmark_rules(list(cmap.values()))
        typer.echo(f"\n规则卡基线: 命中 {rep['total_hit']}/{rep['total_expected']}  recall={rep['recall']}")
        for row in rep["rows"]:
            typer.echo(f"  {row['mpn']:<20} {row['hit']:>2}/{row['expected']:<2} recall={row['recall']:<6} "
                       f"bad_pin_refs={row['bad_pin_refs']} missed={row['missed']}")
        if rep["total_hit"] != rep["total_expected"]:
            raise typer.Exit(code=1)


@app.command()
def verify(
    project_dir: Path = typer.Argument(..., help=".eprj3 工程目录"),
    case: Optional[str] = typer.Option(None, "--case", help="按案例设计网表比对（ch32v203-minimal 等）"),
    root: Optional[Path] = typer.Option(None, "--root", help="项目根目录（含 chips/）"),
    out: Optional[Path] = typer.Option(None, "--json", help="报告 JSON 输出路径"),
) -> None:
    """用 lceda-pro 无头验证工程：format validate + 原理图/PCB DRC + 网表导出比对。"""
    root = _resolve_root(root)
    rep = verify_project(project_dir, timeout=200)
    s = summarize_report(rep)
    typer.echo(f"format_ok={s.get('format_ok')}  lceda_ok={s.get('lceda_ok')}  components={s.get('component_count')}  "
               f"connected_pins={s.get('connected_pins')}  sch_drc={s.get('sch_drc_count')}  "
               f"pcb_vs_sch_ok={(s.get('pcb_vs_sch') or {}).get('ok')}")
    ok = bool(s.get("format_ok") and s.get("lceda_ok") and s.get("sch_drc_count") == 0
              and (s.get("pcb_vs_sch") or {}).get("ok"))
    if rep.get("sch_drc_errors"):
        typer.echo("sch DRC: " + json.dumps(rep["sch_drc_errors"][:5], ensure_ascii=False)[:800])
    if s.get("error"):
        typer.echo("error: " + str(s["error"]))
        ok = False
    if case:
        cmap = _load_chip_map(root)
        cs = make_case(case, cmap)
        cmp_ = compare_design_nets(rep.get("netlist_parsed") or {}, cs.nets)
        typer.echo(f"design netlist: ok={cmp_['ok']} expected={cmp_['expected_pins']} actual={cmp_['actual_pins']} "
                   f"wrong={cmp_['wrong_pins']} missing={len(cmp_['missing'])} extra={len(cmp_['extra'])}")
        if not cmp_["ok"]:
            typer.echo(json.dumps(cmp_, ensure_ascii=False)[:1200])
            ok = False
    if out:
        out.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
        typer.echo(f"已写入 {out}")
    if not ok:
        raise typer.Exit(code=1)


@app.command()
def bench(
    root: Optional[Path] = typer.Option(None, "--root", help="项目根目录（含 chips/）"),
    skip_lceda: bool = typer.Option(False, "--skip-lceda", help="跳过 lceda-pro 无头实测（快速模式）"),
    out: Optional[Path] = typer.Option(None, "--out", help="基准输出目录（默认 bench/）"),
) -> None:
    """一键运行 A1–A9 验收基准，写出 bench/benchmark.json 与 bench/report.md。"""
    root = _resolve_root(root)
    b = run_bench(root, with_lceda=not skip_lceda, out_dir=out)
    for k, v in b["summary"].items():
        typer.echo(f"{k}: {'PASS' if v else ('TODO' if k == 'A9' else 'FAIL')}")
    typer.echo(f"报告: {Path(out) if out else root / 'bench'}/report.md（{b['elapsed_sec']}s）")
    if not all(v for k, v in b["summary"].items() if k != "A9"):
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()